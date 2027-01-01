"""Joins the pure rules to storage and owns the review workflow."""
import json
import sqlite3
from datetime import date

from . import db, duplicates, rules

EDITABLE = ["document_type", "vendor_name", "vendor_tax_id", "invoice_number", "purchase_order",
            "invoice_date", "due_date", "currency", "subtotal", "discount", "adjustment", "total",
            "bank_account", "line_items", "taxes"]
CORE = {"vendor_name", "invoice_number", "invoice_date", "currency", "total", "bank_account",
        "document_type", "line_items"}


class Refused(Exception):
    def __init__(self, message, status=409):
        super().__init__(message)
        self.status = status


def assess(record, others, today):
    issues = rules.validate(record["data"], today)
    issues += duplicates.check_history(record, others)
    if record["extract_error"]:
        issues.insert(0, rules.review("extraction_failed", record["extract_error"]))
    changed = sorted(f for f in CORE if record["ai_data"].get(f) != record["data"].get(f))
    if changed:
        names = ", ".join(c.replace("_", " ") for c in changed)
        issues.append(rules.review("edited_by_clerk", f"Changed from the AI reading: {names}."))
    reasons = second_approval_reasons(record, issues)
    due = rules.parse_iso(record["data"].get("due_date"))
    return {"verdict": rules.verdict(issues), "issues": issues,
            "days_to_due": (due - today).days if due else None,
            "two_person": bool(reasons), "two_person_reasons": reasons}


def second_approval_reasons(record, issues):
    """Money goes wrong through big sums, new bank accounts and hand-changed figures."""
    reasons = []
    if rules.needs_second_approval(record["data"]):
        reasons.append("large amount")
    if any(i["code"] == "bank_changed" for i in issues):
        reasons.append("new bank account for this supplier")
    for field, label in (("total", "total"), ("bank_account", "bank account")):
        before = record["ai_data"].get(field)
        if before is not None and record["data"].get(field) != before:
            reasons.append(f"{label} changed by hand")
    return reasons


def person(name):
    return " ".join(name.split()).casefold()


class Service:
    def __init__(self, database, today=None):
        self.db = database
        self._today = today

    def today(self):
        return self._today or date.today()

    def create(self, filename, mime, file_hash, data, error, actor="system"):
        with self.db.connect(write=True) as conn:
            cursor = conn.execute(
                "INSERT INTO invoices (filename, mime, file_hash, ai_data, data, extract_error, created_at) "
                "VALUES (?,?,?,?,?,?,?)",
                (filename, mime, file_hash, json.dumps(data), json.dumps(data), error, db.now()))
            db.log(conn, cursor.lastrowid, actor, "uploaded", error or "read by AI")
            return cursor.lastrowid

    def check_rereadable(self, invoice_id, version):
        with self.db.connect() as conn:
            self._check_rereadable(conn, invoice_id, version)

    def _check_rereadable(self, conn, invoice_id, version):
        record = self._open(conn, invoice_id, version)
        if not record["extract_error"]:
            raise Refused("The AI has already read this document.")
        if any(record["data"].get(f) != record["ai_data"].get(f) for f in EDITABLE):
            raise Refused("Fields were typed by hand. A new AI reading would overwrite them.")
        return record

    def reread(self, invoice_id, version, data, error, actor):
        with self.db.connect(write=True) as conn:
            self._check_rereadable(conn, invoice_id, version)
            conn.execute("UPDATE invoices SET ai_data = ?, data = ?, extract_error = ?, version = version + 1, "
                         "first_approver = NULL, status = CASE status WHEN 'awaiting_second' THEN 'pending' "
                         "ELSE status END WHERE id = ?", (json.dumps(data), json.dumps(data), error, invoice_id))
            db.log(conn, invoice_id, actor, "read again", error or "read by AI")

    def list(self):
        with self.db.connect() as conn:
            records = db.all_records(conn)
        related = duplicates.candidate_finder(records)
        return [{**r, **assess(r, related(r), self.today())} for r in records]

    def get(self, invoice_id):
        with self.db.connect() as conn:
            record = db.get_record(conn, invoice_id)
            if not record:
                raise Refused("No such invoice.", 404)
            others = db.all_records(conn)
            events = [dict(e) for e in conn.execute(
                "SELECT at, actor, action, detail FROM events WHERE invoice_id = ? ORDER BY id", (invoice_id,))]
        return {**record, **assess(record, others, self.today()), "events": events,
                "supplier": duplicates.supplier_history(record, others)}

    def _open(self, conn, invoice_id, version):
        record = db.get_record(conn, invoice_id)
        if not record:
            raise Refused("No such invoice.", 404)
        if record["version"] != version:
            raise Refused("Someone else changed this invoice. Reload it and look again.")
        if record["status"] in ("approved", "rejected"):
            raise Refused(f"This invoice is already {record['status']} and is locked.")
        return record

    def edit(self, invoice_id, version, changes, actor):
        with self.db.connect(write=True) as conn:
            record = self._open(conn, invoice_id, version)
            data = dict(record["data"])
            diffs = []
            for field, value in changes.items():
                if field not in EDITABLE or data.get(field) == value:
                    continue
                diffs.append(f"{field}: {json.dumps(data.get(field))} -> {json.dumps(value)}")
                data[field] = value
            if diffs:
                # A correction cancels a first approval: the second person must not sign different figures.
                conn.execute("UPDATE invoices SET data = ?, version = version + 1, first_approver = NULL, "
                             "status = CASE status WHEN 'awaiting_second' THEN 'pending' ELSE status END WHERE id = ?",
                             (json.dumps(data), invoice_id))
                db.log(conn, invoice_id, actor, "corrected", "; ".join(diffs))

    def decide(self, invoice_id, version, action, actor, note="", acknowledged=False):
        """approve | needs_human | reject. The verdict is recomputed here, never taken from the browser."""
        try:
            with self.db.connect(write=True) as conn:
                record = self._open(conn, invoice_id, version)
                result = assess(record, db.all_records(conn), self.today())
                if action == "approve":
                    if result["verdict"] == "blocked":
                        raise Refused("Blocked: this cannot be approved. Reject it or escalate.")
                    if result["verdict"] == "review" and not (acknowledged and note.strip()):
                        raise Refused("Tick the confirmation and write what you checked.", 400)
                    status = "approved"
                    first = record["first_approver"]
                    if record["status"] == "awaiting_second":
                        if person(actor) == person(first):
                            raise Refused("A different person must give the second approval.")
                    elif result["two_person"]:
                        status, first = "awaiting_second", actor
                else:
                    if not note.strip():
                        raise Refused("Write a short reason.", 400)
                    status = {"needs_human": "needs_human", "reject": "rejected"}[action]
                    first = None
                data = record["data"]
                conn.execute(
                    "UPDATE invoices SET status = ?, version = version + 1, vendor_key = ?, number_key = ?, "
                    "first_approver = ? WHERE id = ?",
                    (status, duplicates.vendor_key(data.get("vendor_name")),
                     duplicates.number_key(data.get("invoice_number")), first, invoice_id))
                codes = ",".join(i["code"] for i in result["issues"]) or "none"
                db.log(conn, invoice_id, actor, status, f"{note.strip()} [open checks: {codes}]")
        except sqlite3.IntegrityError:
            raise Refused("The database refused a second approval of the same invoice.") from None
