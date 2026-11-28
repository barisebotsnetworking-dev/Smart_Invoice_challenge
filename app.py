"""SmartInvoice Flask app: routes only. Rules live in services/, SQL in database/db.py.

The extractor reads; Python rules decide the verdict; the clerk approves. The tool never triggers payment.
"""
import json
import logging
import os
import re
import sqlite3
import threading
import time
import uuid
from collections import defaultdict, deque
from datetime import date
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from flask import Flask, Response, g, jsonify, render_template, request, send_from_directory, session
from werkzeug.exceptions import HTTPException
from werkzeug.middleware.proxy_fix import ProxyFix

from config import Config
from database import db
from services import sample_service
from services.document_service import (GateError, PrepareError, compute_grounding, enforce_file_cap,
                                       extract_document, gate, prepare, save_previews)
from services.edits import DATE_FIELDS, MONEY_FIELDS, TEXT_FIELDS, apply_edits
from services.extractors import get_extractor
from services.extractors.base import ExtractionError, ExtractionResult
from services.parsers import parse_normalized
from services.schemas import InvoiceExtractionSchema
from services.validation_service import ValidationContext, approve_gate, evaluate

log = logging.getLogger("smartinvoice")

ID_RE = re.compile(r"^[0-9a-f]{32}$")
UPLOAD_ENDPOINTS = {"upload", "sample"}
NOT_FOUND_TEXT = "Not found."


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str, fields: Optional[dict] = None,
                 detail: Optional[dict] = None):
        super().__init__(message)
        self.status, self.code, self.message, self.fields, self.detail = status, code, message, fields, detail


def _error_body(code: str, message: str, fields=None, detail=None) -> dict:
    body: Dict[str, Any] = {"code": code, "message": message}
    if fields:
        body["fields"] = fields
    if detail:
        body["detail"] = detail
    return {"error": body}


class RateLimiter:
    """Per-IP rolling 60 s window, per process (one gunicorn worker)."""

    def __init__(self):
        self._hits: Dict[tuple, deque] = defaultdict(deque)
        self._lock = threading.Lock()

    def check(self, ip: str, bucket: str, limit: int) -> Optional[int]:
        """Returns None when allowed, else the seconds to wait."""
        now = time.monotonic()
        with self._lock:
            q = self._hits[(ip, bucket)]
            while q and now - q[0] >= 60:
                q.popleft()
            if len(q) >= limit:
                return max(1, int(60 - (now - q[0])) + 1)
            q.append(now)
            return None


class CachingExtractor:
    """Wraps the real extractor with the (file_hash, engine_id) cache and, for Gemini only, the usage caps."""

    def __init__(self, inner, conn, cfg, session_id: str, today: date):
        self.inner, self.conn, self.cfg, self.session_id, self.today = inner, conn, cfg, session_id, today
        self.engine_id = inner.engine_id

    def extract(self, doc) -> ExtractionResult:
        try:
            hit = db.cache_get(self.conn, doc.file_hash, self.engine_id)
        except sqlite3.Error:
            log.warning("cache read failed", exc_info=True)
            hit = None
        if hit:
            return ExtractionResult(schema=InvoiceExtractionSchema.model_validate(hit["schema"]),
                                    engine_id=self.engine_id, candidates=hit.get("candidates") or {},
                                    meta=hit.get("meta") or {})
        if self.engine_id.startswith("gemini"):
            if not db.usage_try_consume(self.conn, self.today.isoformat(), self.session_id,
                                        self.cfg.DAILY_LIVE_CAP, self.cfg.SESSION_LIVE_CAP):
                raise ExtractionError("ENGINE_CAP")
        res = self.inner.extract(doc)
        if res.meta.get("pages_read") == res.meta.get("pages_total"):  # truncated reads are never cached
            try:
                db.cache_put(self.conn, doc.file_hash, self.engine_id, res.to_raw_json())
            except sqlite3.Error:
                log.warning("cache write failed", exc_info=True)
        return res


# ---------------------------------------------------------------- pure helpers


def ledger_columns(values: dict) -> Dict[str, Optional[str]]:
    """Columns the duplicate check reads. Refreshed on every validate so clerk edits count."""
    tax = values.get("vendor_tax_id") or {}
    tax_v = None if tax.get("readability") == "uncertain" else tax.get("value")  # conflicting ids: names decide
    total = values.get("total_amount") or {}
    norm = total.get("normalized")
    return {"vendor_name": (values.get("vendor_name") or {}).get("value"), "vendor_tax_id": tax_v,
            "invoice_number": (values.get("invoice_number") or {}).get("value"),
            "invoice_date": (values.get("invoice_date") or {}).get("value"),
            "total_amount": norm if parse_normalized(norm) is not None else None,
            "currency": values.get("currency")}


def build_ctx(row: dict, values: dict) -> ValidationContext:
    raw = json.loads(row.get("raw_ai_json") or "{}")
    meta = raw.get("meta") or {}
    return ValidationContext(
        source_kind=row["source_kind"], fallback=bool(row["fallback"]), fallback_reason=row.get("fallback_reason"),
        file_hash=row.get("file_hash"),
        grounding=compute_grounding(values, row.get("doc_text") or "", row["source_kind"]),
        candidates=json.loads(row.get("candidates_json") or "{}"),
        pages_read=meta.get("pages_read", 1), pages_total=meta.get("pages_total", 1),
        ocr_conf=meta.get("ocr_mean_conf"),
        partial_text_layer=any(str(w).startswith("PARTIAL_TEXT_LAYER") for w in meta.get("warnings", [])),
        initial_verdict=row.get("initial_verdict"))


def clean_values(values: dict) -> dict:
    return {k: v for k, v in values.items() if k != "_edited"}


def edit_diff(raw_schema: dict, final: dict) -> dict:
    """{field: {before, after}} at leaf level, comparing the untouched extractor output with the final values."""
    diff: Dict[str, dict] = {}

    def leaf(src: dict, key: str):
        f = src.get(key)
        if key in MONEY_FIELDS:
            return (f or {}).get("normalized")
        if key in TEXT_FIELDS or key in DATE_FIELDS:
            return (f or {}).get("value")
        return src.get(key)

    keys = list(TEXT_FIELDS) + list(DATE_FIELDS) + list(MONEY_FIELDS) + [
        "currency", "line_items", "has_handwritten_notes", "document_category"]
    edited = final.get("_edited") or {}
    for k in keys:
        b, a = leaf(raw_schema, k), leaf(final, k)
        if b != a or edited.get(k):
            diff[k] = {"before": b, "after": a}
    return diff


class Services:
    """Per-app state shared by the routes."""

    def __init__(self, cfg, extractor, today_fn: Callable[[], date], sample_dir):
        self.cfg, self.extractor, self.today_fn, self.sample_dir = cfg, extractor, today_fn, sample_dir
        self.limiter = RateLimiter()


def create_app(cfg=None, *, extractor=None, today_fn: Optional[Callable[[], date]] = None) -> Flask:
    cfg = cfg or Config
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    app = Flask(__name__)
    if not os.getenv("SECRET_KEY"):
        log.warning("SECRET_KEY is not set: using a random per-boot key, sessions reset on restart")
    app.config.update(
        SECRET_KEY=cfg.SECRET_KEY, SESSION_COOKIE_SAMESITE="Lax", SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SECURE=bool(cfg.TRUST_PROXY), MAX_CONTENT_LENGTH=cfg.MAX_CONTENT_LENGTH)
    if cfg.TRUST_PROXY:
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1)  # type: ignore[method-assign]
    os.makedirs(cfg.UPLOAD_DIR, exist_ok=True)
    db.init_db(cfg.DATABASE_PATH)
    svc = Services(cfg, extractor or get_extractor(cfg), today_fn or date.today, getattr(cfg, "SAMPLE_DIR", None))
    app.extensions["svc"] = svc
    log.info("engine: %s", svc.extractor.engine_id)

    def conn() -> sqlite3.Connection:
        if "db" not in g:
            g.db = db.connect(cfg.DATABASE_PATH)
        return g.db

    @app.teardown_appcontext
    def _close(_exc):
        c = g.pop("db", None)
        if c is not None:
            c.close()

    # ------------------------------------------------------------ request hooks

    @app.before_request
    def _session_and_limits():
        g.had_cookie = "sid" in session
        if not g.had_cookie:
            session["sid"] = uuid.uuid4().hex
        if request.method == "POST":
            upload = request.endpoint in UPLOAD_ENDPOINTS
            wait = svc.limiter.check(request.remote_addr or "?", "upload" if upload else "write",
                                     cfg.UPLOAD_RATE_PER_MIN if upload else cfg.WRITE_RATE_PER_MIN)
            if wait is not None:
                resp = jsonify(_error_body("RATE_LIMITED", "Too many requests. Wait a moment and try again."))
                resp.status_code = 429
                resp.headers["Retry-After"] = str(wait)
                return resp
        return None

    @app.after_request
    def _headers(resp: Response):
        resp.headers["X-Content-Type-Options"] = "nosniff"
        return resp

    # ------------------------------------------------------------ errors

    def wants_json() -> bool:
        return request.path.startswith("/api/")

    @app.errorhandler(ApiError)
    def _api_error(e: ApiError):
        resp = jsonify(_error_body(e.code, e.message, e.fields, e.detail))
        resp.status_code = e.status
        return resp

    @app.errorhandler(HTTPException)
    def _http_error(e: HTTPException):
        codes = {404: "NOT_FOUND", 405: "METHOD_NOT_ALLOWED", 413: "TOO_LARGE", 429: "RATE_LIMITED"}
        if wants_json():
            msg = "The file is larger than 10 MB." if e.code == 413 else (e.description or "Error")
            resp = jsonify(_error_body(codes.get(e.code or 0, "HTTP_ERROR"), msg))
            resp.status_code = e.code or 500
            return resp
        return Response(NOT_FOUND_TEXT if e.code == 404 else (e.description or "Error"), status=e.code or 500,
                        mimetype="text/plain")

    @app.errorhandler(Exception)
    def _unexpected(e: Exception):
        log.error("unhandled error on %s", request.path, exc_info=True)
        if wants_json():
            resp = jsonify(_error_body("INTERNAL", "Something went wrong. Try again."))
            resp.status_code = 500
            return resp
        return Response("Something went wrong. Try again.", status=500, mimetype="text/plain")

    # ------------------------------------------------------------ shared logic

    def today_for(row: Optional[dict]) -> date:
        if row and row.get("as_of"):
            return date.fromisoformat(row["as_of"])
        return svc.today_fn()

    def sid() -> str:
        return session["sid"]

    def evaluate_values(c, row: dict, values: dict, ack: Optional[set] = None, note: Optional[str] = None):
        ctx = build_ctx(row, values)
        ledger = db.ledger_rows(c, row["session_id"])
        result = evaluate(values, ctx, ledger, current_id=row["id"], today=today_for(row),
                          po_threshold=cfg.PO_THRESHOLD, stale_days=cfg.STALE_DAYS)
        decision = approve_gate(result, ack or set(), note, initial_verdict=row.get("initial_verdict"))
        return result, ctx, decision

    def state_of(row: dict, values: dict, result, ctx, decision) -> dict:
        previews = json.loads(row.get("preview_paths") or "[]")
        return {
            "id": row["id"], "status": row["status"], "verdict": result.verdict, "status_label": result.status_label,
            "engine": row.get("model_used"), "replayed": bool(row.get("replayed")),
            "recorded_label": row.get("recorded_label"), "source_kind": row["source_kind"],
            "fallback": bool(row["fallback"]), "fallback_reason": row.get("fallback_reason"),
            "as_of": row.get("as_of"), "page_urls": [f"/files/{row['id']}/{i + 1}.png" for i in range(len(previews))],
            "values": clean_values(values), "edited": sorted((values.get("_edited") or {}).keys()),
            "candidates": ctx.candidates, "grounding": ctx.grounding,
            "issues": [i.to_dict() for i in result.issues], "duplicates": result.duplicates,
            "computed": result.computed, "initial_verdict": row.get("initial_verdict"),
            "approve": {"allowed": decision.allowed and row["status"] == "pending", "unacked": decision.unacked,
                        "needs_override_note": decision.needs_override_note,
                        "edited_after_red": decision.edited_after_red},
            "reviewer_name": row.get("reviewer_name"), "approved_at": row.get("approved_at"),
            "reject_reason": row.get("reject_reason"),
        }

    def load_state(c, row: dict, ack=None, note=None) -> dict:
        values = json.loads(row["final_values_json"])
        result, ctx, decision = evaluate_values(c, row, values, ack, note)
        return state_of(row, values, result, ctx, decision)

    def create_row(c, session_id: str, *, invoice_id: str, values: dict, candidates: dict, raw_ai: dict,
                   engine_id: str, source_kind: str, fallback: bool, fallback_reason: Optional[str],
                   file_hash: Optional[str], doc_text: str, page_count: int, file_name: Optional[str],
                   previews: List[str], replayed: bool = False, as_of: Optional[str] = None,
                   recorded_label: Optional[str] = None) -> dict:
        row = {
            "id": invoice_id, "session_id": session_id, "file_hash": file_hash, "status": "pending",
            "model_used": engine_id, "raw_ai_json": json.dumps(raw_ai), "final_values_json": json.dumps(values),
            "source_kind": source_kind, "fallback": int(fallback), "fallback_reason": fallback_reason,
            "replayed": int(replayed), "as_of": as_of, "recorded_label": recorded_label,
            "candidates_json": json.dumps(candidates), "doc_text": doc_text, "page_count": page_count,
            "created_at": db.now_iso(), "file_path": file_name, "preview_paths": json.dumps(previews)}
        result, ctx, _ = evaluate_values(c, row, values)
        row.update(ledger_columns(values))
        row.update(verdict=result.verdict, initial_verdict=result.verdict,
                   initial_issue_ids_json=json.dumps([i.id for i in result.issues]),
                   validation_snapshot_json=json.dumps({"verdict": result.verdict,
                                                        "issues": [i.to_dict() for i in result.issues]}))
        with db.tx(c):
            db.insert_invoice(c, row)
        enforce_file_cap(cfg.UPLOAD_DIR, cfg.MAX_STORED_FILES)
        return row

    def owned(invoice_id: str) -> dict:
        if not ID_RE.match(invoice_id or ""):
            raise ApiError(404, "NOT_FOUND", "Invoice not found.")
        row = db.get_invoice(conn(), invoice_id, sid())
        if row is None:
            raise ApiError(404, "NOT_FOUND", "Invoice not found.")
        return row

    def json_body() -> dict:
        if not request.is_json:
            raise ApiError(415, "BAD_CONTENT_TYPE", "Send application/json.")
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            raise ApiError(400, "BAD_JSON", "The request body is not valid JSON.")
        return data

    def acks_of(data: dict) -> set:
        a = data.get("acknowledged", [])
        if a is None:
            a = []
        if not isinstance(a, list) or len(a) > 100 or not all(isinstance(x, str) and len(x) <= 80 for x in a):
            raise ApiError(422, "INVALID_EDIT", "Invalid acknowledgements.",
                           fields={"acknowledged": "At most 100 ids of at most 80 characters."})
        return set(a)

    def note_of(data: dict) -> Optional[str]:
        n = data.get("override_note")
        return n if isinstance(n, str) else None

    # ------------------------------------------------------------ pages

    @app.get("/")
    def index():
        mine, seeded = db.list_invoices(conn(), sid())
        return render_template("index.html", mine=mine, seeded=seeded, samples=sample_service.sample_buttons(),
                               engine=svc.extractor.engine_id)

    @app.get("/review/<invoice_id>")
    def review(invoice_id: str):
        row = owned(invoice_id)
        return render_template("review.html", state=load_state(conn(), row))

    @app.get("/files/<invoice_id>/<int:n>.png")
    def preview(invoice_id: str, n: int):
        row = owned(invoice_id)
        names = json.loads(row.get("preview_paths") or "[]")
        if not 1 <= n <= len(names):
            raise ApiError(404, "NOT_FOUND", "Preview not found.")
        return send_from_directory(cfg.UPLOAD_DIR, names[n - 1], mimetype="image/png")

    @app.get("/healthz")
    def healthz():
        return jsonify({"ok": True})

    @app.get("/api/session")
    def api_session():
        return jsonify({"cookie_ok": bool(g.had_cookie)})

    # ------------------------------------------------------------ create

    @app.post("/api/upload", endpoint="upload")
    def upload():
        f = request.files.get("file")
        if f is None:
            raise ApiError(400, "NO_FILE", "Choose a file to upload.")
        raw = f.read()
        c = conn()
        invoice_id = uuid.uuid4().hex
        extractor_ = CachingExtractor(svc.extractor, c, cfg, sid(), svc.today_fn())
        try:
            out = extract_document(raw, cfg, extractor_)
        except GateError as e:
            raise ApiError(e.http_status, e.code, e.message) from e
        ext = gate(raw).ext
        file_name = f"{invoice_id}{ext}"
        os.makedirs(cfg.UPLOAD_DIR, exist_ok=True)
        Path(cfg.UPLOAD_DIR, file_name).write_bytes(raw)
        previews = save_previews(out.doc, invoice_id, cfg.UPLOAD_DIR) if out.doc is not None else []
        values = out.result.schema.model_dump()
        row = create_row(
            c, sid(), invoice_id=invoice_id, values=values, candidates=out.result.candidates,
            raw_ai=out.result.to_raw_json(), engine_id=out.result.engine_id, source_kind=out.source_kind,
            fallback=out.fallback, fallback_reason=out.fallback_reason, file_hash=out.file_hash,
            doc_text=out.doc_text, page_count=out.doc.page_count if out.doc is not None else 0,
            file_name=file_name, previews=previews)
        log.info("upload %s session=%s engine=%s fallback=%s", invoice_id, sid()[:8], row["model_used"],
                 out.fallback_reason)
        resp = jsonify(load_state(c, row))
        resp.status_code = 201
        return resp

    @app.post("/api/samples/<key>", endpoint="sample")
    def sample(key: str):
        if key not in sample_service.SAMPLES:
            raise ApiError(404, "UNKNOWN_SAMPLE", "Unknown sample.")
        try:
            s = sample_service.load(key, svc.sample_dir)
        except sample_service.SampleUnavailable as e:
            log.error("sample %s unavailable: %s", key, e)
            raise ApiError(500, "SAMPLE_UNAVAILABLE", "This sample is not available on the server.") from e
        rec, raw = s["recording"], s["file_bytes"]
        invoice_id = uuid.uuid4().hex
        g_ = gate(raw)
        file_name = f"{invoice_id}{g_.ext}"
        os.makedirs(cfg.UPLOAD_DIR, exist_ok=True)
        Path(cfg.UPLOAD_DIR, file_name).write_bytes(raw)
        previews: List[str] = []
        try:  # previews only, no OCR
            doc = prepare(raw, g_.kind, cfg, deadline=time.monotonic() + cfg.OCR_DEADLINE_SECONDS)
            previews = save_previews(doc, invoice_id, cfg.UPLOAD_DIR)
        except (PrepareError, GateError):
            log.warning("sample preview failed for %s", key, exc_info=True)
        raw_ai = rec["raw_ai_json"]
        row = create_row(
            conn(), sid(), invoice_id=invoice_id, values=raw_ai["schema"], candidates=raw_ai.get("candidates") or {},
            raw_ai=raw_ai, engine_id=rec["engine_id"], source_kind=rec["source_kind"], fallback=False,
            fallback_reason=None, file_hash=rec["file_hash"], doc_text=rec.get("doc_text") or "",
            page_count=rec["page_count"], file_name=file_name, previews=previews, replayed=True,
            as_of=rec["generated_on"], recorded_label=rec.get("recorded_label") or sample_service.RECORDED_LABEL)
        resp = jsonify(load_state(conn(), row))
        resp.status_code = 201
        return resp

    # ------------------------------------------------------------ read, validate, decide

    @app.get("/api/invoices/<invoice_id>")
    def get_state(invoice_id: str):
        return jsonify(load_state(conn(), owned(invoice_id)))

    @app.post("/api/validate")
    def validate():
        data = json_body()
        row = owned(str(data.get("invoice_id") or ""))
        ack, note = acks_of(data), note_of(data)
        if row["status"] != "pending":
            raise ApiError(409, "NOT_PENDING", "This invoice has already been decided.")
        edits = data.get("edits") or {}
        if not isinstance(edits, dict):
            raise ApiError(422, "INVALID_EDIT", "Edits must be an object.", fields={"edits": "Expected an object."})
        values, errors = apply_edits(json.loads(row["final_values_json"]), edits)
        if errors:
            raise ApiError(422, "INVALID_EDIT", "Some values are not valid.", fields=errors)
        c = conn()
        result, ctx, decision = evaluate_values(c, row, values, ack, note)
        with db.tx(c):
            db.update_working(c, row["id"], values_json=json.dumps(values), verdict=result.verdict,
                              snapshot_json=json.dumps({"verdict": result.verdict,
                                                        "issues": [i.to_dict() for i in result.issues]}),
                              ledger=ledger_columns(values))
        row["final_values_json"] = json.dumps(values)
        return jsonify(state_of(row, values, result, ctx, decision))

    @app.post("/api/invoices/<invoice_id>/approve")
    def approve(invoice_id: str):
        data = json_body()
        row = owned(invoice_id)
        name = data.get("reviewer_name")
        name = name.strip() if isinstance(name, str) else ""
        if not 1 <= len(name) <= 80:
            raise ApiError(400, "REVIEWER_REQUIRED", "Enter your name (1 to 80 characters) to approve.")
        ack, note = acks_of(data), note_of(data)
        if row["status"] != "pending":
            raise ApiError(409, "NOT_PENDING", "This invoice has already been decided.")
        c = conn()
        values = json.loads(row["final_values_json"])
        result, _ctx, decision = evaluate_values(c, row, values, ack, note)
        if decision.unacked:
            raise ApiError(409, "ISSUES_NOT_ACKNOWLEDGED", "Tick every flagged issue before approving.",
                           detail={"unacked": decision.unacked})
        if not decision.allowed:
            raise ApiError(422, "OVERRIDE_NOTE_REQUIRED",
                           "A supervisor override note of 10 to 500 characters is required.")
        raw_schema = json.loads(row["raw_ai_json"]).get("schema") or {}
        issue_ids = [i.id for i in result.issues]
        snapshot = {
            "verdict": result.verdict, "status_label": result.status_label, "initial_verdict": row["initial_verdict"],
            "initial_issue_ids": json.loads(row.get("initial_issue_ids_json") or "[]"),
            "edited_after_red": decision.edited_after_red, "issues": [i.to_dict() for i in result.issues],
            "acknowledged": [i for i in issue_ids if i in ack],
            "override_note_present": bool((note or "").strip()), "as_of": row.get("as_of"),
            "engine_id": row.get("model_used")}
        stored_note = (note or "").strip() if decision.needs_override_note else None
        at = db.approve(c, row["id"], sid(), reviewer_name=name, override_note=stored_note,
                        edit_diff_json=json.dumps(edit_diff(raw_schema, values)), snapshot_json=json.dumps(snapshot),
                        values_json=json.dumps(values), verdict=result.verdict)
        if at is None:
            raise ApiError(409, "NOT_PENDING", "This invoice has already been decided.")
        return jsonify({"status": "approved", "verdict": result.verdict, "approved_at": at,
                        "export_url": f"/api/invoices/{row['id']}/export"})

    @app.post("/api/invoices/<invoice_id>/reject")
    def reject(invoice_id: str):
        data = json_body()
        row = owned(invoice_id)
        reason = data.get("reason")
        reason = reason.strip() if isinstance(reason, str) else None
        if reason and len(reason) > 500:
            raise ApiError(422, "INVALID_EDIT", "The reason is too long.", fields={"reason": "At most 500 characters."})
        name = data.get("reviewer_name")
        name = name.strip()[:80] if isinstance(name, str) and name.strip() else None
        if not db.reject(conn(), row["id"], sid(), reviewer_name=name, reason=reason or None):
            raise ApiError(409, "NOT_PENDING", "This invoice has already been decided.")
        return jsonify({"status": "rejected"})

    @app.get("/api/invoices/<invoice_id>/export")
    def export(invoice_id: str):
        row = owned(invoice_id)
        if row["status"] != "approved":
            raise ApiError(409, "NOT_APPROVED", "Only approved invoices can be exported.")
        body = {
            "export_version": 1, "invoice_id": row["id"], "status": row["status"], "verdict": row["verdict"],
            "engine_id": row.get("model_used"), "reviewer_name": row.get("reviewer_name"),
            "approved_at": row.get("approved_at"), "override_note": row.get("override_note"),
            "source": {"file_hash": row.get("file_hash"), "source_kind": row["source_kind"],
                       "replayed": bool(row.get("replayed"))},
            "values": clean_values(json.loads(row["final_values_json"])),
            "edit_diff": json.loads(row.get("edit_diff_json") or "{}"),
            "validation_snapshot": json.loads(row.get("validation_snapshot_json") or "{}"),
            "notice": "This tool does not trigger payment."}
        resp = Response(json.dumps(body, indent=2, ensure_ascii=False), mimetype="application/json")
        resp.headers["Content-Disposition"] = f'attachment; filename="invoice-{row["id"]}.json"'
        return resp

    @app.post("/api/reset")
    def reset():
        n, files = db.delete_session(conn(), sid())
        for name in files:
            try:
                (Path(cfg.UPLOAD_DIR) / Path(name).name).unlink(missing_ok=True)
            except OSError:
                log.warning("could not delete a stored file", exc_info=True)
        return jsonify({"deleted": n})

    return app


app = create_app()

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=int(os.getenv("PORT", "5000")), debug=False)
