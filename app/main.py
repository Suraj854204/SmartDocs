"""HTTP API and static UI."""
import base64
import csv
import hashlib
import hmac
import io
import os
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .db import Database
from .extract import (ExtractionError, gemini_check, gemini_extract, grounding_warnings, normalise,
                      settings)
from .service import Refused, Service

STATIC = Path(__file__).parent / "static"
MAX_BYTES = 10 * 1024 * 1024
MAGIC = {b"%PDF-": ("application/pdf", ".pdf"), b"\x89PNG\r\n\x1a\n": ("image/png", ".png"),
         b"\xff\xd8\xff": ("image/jpeg", ".jpg")}


class Edit(BaseModel):
    version: int
    actor: str
    changes: dict


class Reread(BaseModel):
    version: int
    actor: str


class Decision(BaseModel):
    version: int
    actor: str
    action: str
    note: str = ""
    acknowledged: bool = False


def sniff(content):
    """Trust the file's first bytes, not the name or the browser's content type."""
    for magic, kind in MAGIC.items():
        if content.startswith(magic):
            return kind
    return None


def actor_name(value):
    name = value.strip()[:60]
    if not name:
        raise HTTPException(400, "Enter your name first.")
    return name


def csv_safe(value):
    """Stop spreadsheet formula injection from text printed on an invoice."""
    text = "" if value is None else str(value)
    return "'" + text if text.startswith(("=", "+", "-", "@", "\t", "\r")) else text


def create_app(data_dir=None, extractor=gemini_extract, today=None):
    data_dir = Path(data_dir or os.getenv("DATA_DIR", "data"))
    uploads = data_dir / "uploads"
    uploads.mkdir(parents=True, exist_ok=True)
    service = Service(Database(data_dir / "invoices.db"), today)
    app = FastAPI(title="Invoice Review Desk")

    @app.middleware("http")
    async def guard(request: Request, call_next):
        password = os.getenv("APP_PASSWORD", "")
        if password and request.url.path != "/health":
            try:
                raw = base64.b64decode(request.headers.get("authorization", "")[6:]).decode()
                supplied = raw.split(":", 1)[1]
            except (ValueError, IndexError):
                supplied = ""
            if not hmac.compare_digest(supplied.encode(), password.encode()):
                return Response(status_code=401, headers={"WWW-Authenticate": 'Basic realm="Invoice Review Desk"'})
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    def guarded(call):
        try:
            return call()
        except Refused as error:
            raise HTTPException(error.status, str(error)) from error

    def read_file(content, mime):
        try:
            data = extractor(content, mime)
            data["warnings"] = data["warnings"] + grounding_warnings(data, content, mime)
            return data, None
        except ExtractionError as error:
            return normalise({"document_type": None}), str(error)

    @app.get("/health")
    def health():
        return {"ok": True}

    @app.get("/api/ai")
    def ai_status():
        key, models = settings()
        return {"configured": bool(key), "model": models[0]}

    @app.post("/api/ai/test")
    def ai_test():
        return gemini_check()

    @app.post("/api/invoices/{invoice_id}/reread")
    def reread(invoice_id: int, body: Reread):
        actor = actor_name(body.actor)
        guarded(lambda: service.check_rereadable(invoice_id, body.version))  # before spending an AI call
        record = service.get(invoice_id)
        extension = next(ext for mime, ext in MAGIC.values() if mime == record["mime"])
        content = (uploads / (record["file_hash"] + extension)).read_bytes()
        data, error = read_file(content, record["mime"])
        guarded(lambda: service.reread(invoice_id, body.version, data, error, actor))
        return service.get(invoice_id)

    @app.get("/api/invoices")
    def invoices():
        return service.list()

    @app.post("/api/invoices")
    def upload(file: UploadFile = File(...)):
        content = file.file.read(MAX_BYTES + 1)
        if len(content) > MAX_BYTES:
            raise HTTPException(413, "File is larger than 10 MB.")
        kind = sniff(content)
        if not kind:
            raise HTTPException(415, "Upload a PDF, PNG or JPEG.")
        digest = hashlib.sha256(content).hexdigest()
        (uploads / (digest + kind[1])).write_bytes(content)
        data, error = read_file(content, kind[0])
        name = Path(file.filename or "upload").name[:120]
        return service.get(service.create(name, kind[0], digest, data, error))

    @app.get("/api/invoices/{invoice_id}")
    def invoice(invoice_id: int):
        return guarded(lambda: service.get(invoice_id))

    @app.get("/api/invoices/{invoice_id}/file")
    def original(invoice_id: int):
        record = guarded(lambda: service.get(invoice_id))
        extension = next(ext for mime, ext in MAGIC.values() if mime == record["mime"])
        return FileResponse(uploads / (record["file_hash"] + extension), media_type=record["mime"])

    @app.patch("/api/invoices/{invoice_id}")
    def edit(invoice_id: int, body: Edit):
        actor = actor_name(body.actor)
        current = guarded(lambda: service.get(invoice_id))
        # Re-shape the clerk's input the same way as AI output, so types stay predictable.
        cleaned = normalise({**current["data"], **body.changes})
        changes = {key: cleaned[key] for key in body.changes if key in cleaned}
        guarded(lambda: service.edit(invoice_id, body.version, changes, actor))
        return service.get(invoice_id)

    @app.post("/api/invoices/{invoice_id}/decision")
    def decide(invoice_id: int, body: Decision):
        if body.action not in ("approve", "needs_human", "reject"):
            raise HTTPException(400, "Unknown action.")
        actor = actor_name(body.actor)
        guarded(lambda: service.decide(invoice_id, body.version, body.action, actor, body.note, body.acknowledged))
        return service.get(invoice_id)

    @app.get("/api/export.csv")
    def export():
        out = io.StringIO()
        writer = csv.writer(out)
        columns = ["vendor_name", "invoice_number", "invoice_date", "due_date", "currency", "total"]
        writer.writerow(["id", *columns])
        for record in service.list():
            if record["status"] == "approved":
                writer.writerow([record["id"], *[csv_safe(record["data"].get(c)) for c in columns]])
        return Response(out.getvalue(), media_type="text/csv",
                        headers={"Content-Disposition": "attachment; filename=approved-invoices.csv"})

    app.mount("/", StaticFiles(directory=STATIC, html=True), name="static")
    return app
