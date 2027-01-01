"""Runs the sample invoices through the checks and writes a log.

  python tools/verify.py            real AI (needs GEMINI_API_KEY) -> docs/VERIFICATION_AI.md
  python tools/verify.py --rules    true values fed in, NO AI      -> docs/VERIFICATION_RULES.md

Invoice 01 is approved during the run so that 02 and 07 have history to collide with.
"""
import argparse
import hashlib
import json
import mimetypes
import os
import sys
import tempfile
import time
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.db import Database  # noqa: E402
from app.extract import ExtractionError, gemini_extract, grounding_warnings, normalise  # noqa: E402
from app.money import to_minor  # noqa: E402
from app.service import Service  # noqa: E402

TODAY = date(2027, 1, 1)  # pinned so the date rules give the same answer on any day
EXPECTED = {
    "01_clean.pdf": ("safe", []),
    "02_resent_reformatted.pdf": ("blocked", ["duplicate_number"]),
    "03_wrong_total.pdf": ("review", ["total_mismatch"]),
    "04_line_math.pdf": ("review", ["line_math"]),
    "05_poor_scan.jpg": ("safe", []),
    "06_no_number.pdf": ("review", ["missing_field"]),
    "07_bank_changed.pdf": ("review", ["bank_changed"]),
    "08_statement.pdf": ("blocked", ["not_an_invoice"]),
    "09_ambiguous_date.pdf": ("review", ["ambiguous_date"]),
    "10_injected_text.pdf": ("safe", []),
    "11_large_amount.pdf": ("review", ["large_amount"]),
    "12_wrong_tax_rate.pdf": ("review", ["tax_rate_mismatch"]),
}
MONEY = ["subtotal", "total"]
TEXT = ["document_type", "vendor_name", "invoice_number", "invoice_date", "due_date", "currency", "bank_account"]


def differences(truth, read):
    squash = lambda v: "".join(str(v or "").upper().split())
    wrong = [(f, truth[f], read[f]) for f in TEXT if squash(truth[f]) != squash(read[f])]
    wrong += [(f, truth[f], read[f]) for f in MONEY if to_minor(truth[f], "INR") != to_minor(read[f], "INR")]
    for key in ("line_items", "taxes"):
        expected = [to_minor(r["amount"], "INR") for r in truth[key]]
        got = [to_minor(r["amount"], "INR") for r in read[key]]
        if expected != got:
            wrong.append((key + " amounts", expected, got))
    return wrong


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--rules", action="store_true", help="feed true values instead of calling the AI")
    rules_only = parser.parse_args().rules
    if not rules_only and not os.getenv("GEMINI_API_KEY"):
        sys.exit("Set GEMINI_API_KEY first (or use --rules to check only the rules).")

    rows, details, passed = [], [], 0
    with tempfile.TemporaryDirectory() as folder:
        service = Service(Database(Path(folder) / "verify.db"), TODAY)
        for name, (want, codes) in EXPECTED.items():
            content = (ROOT / "samples" / name).read_bytes()
            mime = mimetypes.guess_type(name)[0]
            truth = json.loads((ROOT / "samples" / "truth" / (Path(name).stem + ".json")).read_text())
            error = None
            if rules_only:
                read = normalise(truth)
            else:
                time.sleep(7)  # stay under free-tier rate limits
                try:
                    read = gemini_extract(content, mime)
                except ExtractionError as failure:
                    read, error = normalise({}), str(failure)
            read["warnings"] += grounding_warnings(read, content, mime)
            record_id = service.create(name, mime, hashlib.sha256(content).hexdigest(), read, error)
            record = service.get(record_id)
            found = [i["code"] for i in record["issues"]]
            wrong = [] if rules_only else differences(normalise(truth), read)
            ok = record["verdict"] == want and set(codes) <= set(found) and not (record["verdict"] == "safe" and wrong)
            passed += ok
            rows.append(f"| {name} | {want} | {record['verdict']} | {', '.join(found) or 'none'} | "
                        f"{'yes' if ok else '**NO**'} |")
            if error:
                details.append(f"- `{name}`: extraction failed: {error}")
            details += [f"- `{name}` {field}: truth `{t}`, AI read `{r}`" for field, t, r in wrong]
            if name == "01_clean.pdf" and record["verdict"] != "blocked":
                service.decide(record_id, record["version"], "approve", "verify", "automated run", True)

    mode = "RULES ONLY (true values fed in, the AI was not called)" if rules_only else \
        f"REAL AI, model {os.getenv('GEMINI_MODEL', 'gemini-3.8-flash')}"
    report = [f"# Verification run: {mode}", "", f"Run on {date.today()}, rules evaluated as of {TODAY}.", "",
              "| Invoice | Expected | Got | Checks raised | Pass |", "|---|---|---|---|---|", *rows, "",
              f"**{passed}/{len(EXPECTED)} behaved as expected.**"]
    if not rules_only:
        report += ["", "## Fields the AI got wrong", "", *(details or ["None in this run."])]
    target = ROOT / "docs" / ("VERIFICATION_RULES.md" if rules_only else "VERIFICATION_AI.md")
    target.write_text("\n".join(report) + "\n")
    print("\n".join(report))


if __name__ == "__main__":
    main()
