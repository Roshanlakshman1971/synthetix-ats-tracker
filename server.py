"""
Zero-Dependency Local HTTP Server for the Live ATS Tracker Website.
Serves index.html and stitch_ui/ assets at http://127.0.0.1:8080 (configurable via HOST/PORT)
and exposes:
  - POST /api/analyze       (parse + multi-factor ATS evaluation)
  - POST /api/rewrite       (parse + before/after ATS evaluation + human-voice rewrite)
  - POST /api/download-docx (styled single-column .docx generation)
"""

import json
import os
import posixpath
import threading
import time
from http.server import SimpleHTTPRequestHandler, HTTPServer
from urllib.parse import unquote

from ats_engine import (
    PreRenderBlockedError,
    evaluate_resume_against_jd,
    render_structured_resume_to_markdown,
    rewrite_resume_human_and_ats_optimized,
)
from resume_generator import generate_ats_docx_bytes
from resume_parser import parse_resume_structure

HOST = os.environ.get("HOST", "127.0.0.1")
PORT = int(os.environ.get("PORT", "8080"))
MAX_BODY_BYTES = 5 * 1024 * 1024  # 5 MB
BASE_DIR = os.path.dirname(os.path.abspath(__file__))

_SESSION_LOCK = threading.Lock()
_LATEST_SESSION = None
_SESSION_VERSION = 0
_LAST_RESET_AT = 0


def _set_latest_session(session_payload):
    global _LATEST_SESSION, _SESSION_VERSION, _LAST_RESET_AT
    with _SESSION_LOCK:
        _SESSION_VERSION += 1
        now_ms = int(time.time() * 1000)
        if session_payload is None:
            _LATEST_SESSION = None
            _LAST_RESET_AT = now_ms
            return None, _SESSION_VERSION, _LAST_RESET_AT
        enriched = dict(session_payload)
        enriched["session_version"] = _SESSION_VERSION
        enriched["updated_at"] = now_ms
        _LATEST_SESSION = enriched
        return enriched, _SESSION_VERSION, _LAST_RESET_AT


def _get_latest_session_state():
    with _SESSION_LOCK:
        return {
            "session": _LATEST_SESSION,
            "session_version": _SESSION_VERSION,
            "reset_at": _LAST_RESET_AT,
        }


class PayloadTooLargeError(Exception):
    """Raised when an incoming HTTP request body exceeds MAX_BODY_BYTES."""


class ATSRequestHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=BASE_DIR, **kwargs)

    def _is_allowed_static_path(self, raw_path: str) -> bool:
        clean_path = unquote(raw_path.split("?", 1)[0].split("#", 1)[0])
        normalized = posixpath.normpath(clean_path)
        if normalized in ("/", "/index.html", "/data.html", "/ats-shared.js"):
            return True
        if normalized == "/stitch_ui" or normalized.startswith("/stitch_ui/"):
            rel_path = normalized.lstrip("/")
            full_path = os.path.realpath(os.path.join(BASE_DIR, rel_path))
            allowed_root = os.path.realpath(os.path.join(BASE_DIR, "stitch_ui"))
            return full_path == allowed_root or full_path.startswith(allowed_root + os.sep)
        return False

    def do_GET(self):
        clean_path = unquote(self.path.split("?", 1)[0].split("#", 1)[0])
        if clean_path == "/api/latest-session":
            self._send_json(200, _get_latest_session_state())
            return
        if not self._is_allowed_static_path(self.path):
            self.send_error(404, "File not found")
            return
        super().do_GET()

    def do_DELETE(self):
        clean_path = unquote(self.path.split("?", 1)[0].split("#", 1)[0])
        if clean_path == "/api/latest-session":
            _, version, reset_at = _set_latest_session(None)
            self._send_json(200, {"ok": True, "session_version": version, "reset_at": reset_at})
            return
        self._send_json(404, {"error": "Endpoint not found"})

    def do_HEAD(self):
        if not self._is_allowed_static_path(self.path):
            self.send_error(404, "File not found")
            return
        super().do_HEAD()

    def _read_json_body(self):
        raw_len = self.headers.get("Content-Length", "0")
        try:
            length = int(raw_len)
        except ValueError as exc:
            raise ValueError(f"Invalid Content-Length header: {raw_len}") from exc

        if length < 0:
            raise ValueError("Content-Length cannot be negative.")
        if length > MAX_BODY_BYTES:
            raise PayloadTooLargeError(
                f"Request body too large ({length} bytes). Maximum allowed size is {MAX_BODY_BYTES} bytes (5 MB)."
            )

        body = self.rfile.read(length) if length > 0 else b"{}"
        parsed = json.loads(body.decode("utf-8"))
        if not isinstance(parsed, dict):
            raise ValueError("JSON request body must be an object.")
        return parsed

    def _send_json(self, status_code: int, payload: dict):
        encoded = json.dumps(payload).encode("utf-8")
        self.send_response(status_code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)

    def do_POST(self):
        try:
            data = self._read_json_body()
        except PayloadTooLargeError as exc:
            self._send_json(413, {"error": str(exc)})
            return
        except Exception as exc:
            self._send_json(400, {"error": f"Invalid JSON payload: {exc}"})
            return

        if self.path == "/api/reset-session":
            _, version, reset_at = _set_latest_session(None)
            self._send_json(200, {"ok": True, "session_version": version, "reset_at": reset_at})
            return

        if self.path in ("/api/analyze", "/api/rewrite"):
            resume_text = data.get("resume_text")
            jd_text = data.get("jd_text")
            if not isinstance(resume_text, str):
                self._send_json(400, {"error": "Invalid 'resume_text': expected a string."})
                return
            if not isinstance(jd_text, str):
                self._send_json(400, {"error": "Invalid 'jd_text': expected a string."})
                return

            role_title = data.get("role_title", "")
            company_name = data.get("company_name", "")
            file_meta = data.get("file_meta") if isinstance(data.get("file_meta"), dict) else {}
            if not isinstance(role_title, str):
                role_title = str(role_title)
            if not isinstance(company_name, str):
                company_name = str(company_name)

            try:
                if self.path == "/api/analyze":
                    parsed = parse_resume_structure(resume_text, file_meta)
                    evaluation = evaluate_resume_against_jd(parsed, jd_text, role_title)
                    self._send_json(200, {"parsed": parsed, "evaluation": evaluation})
                    return

                parsed = parse_resume_structure(resume_text, file_meta)
                eval_before = evaluate_resume_against_jd(parsed, jd_text, role_title)
                base_profile = data.get("base_profile") if isinstance(data.get("base_profile"), dict) else None
                base_profile_path = data.get("base_profile_path") if isinstance(data.get("base_profile_path"), str) else None
                confirm_unverified = bool(data.get("confirm_unverified", False))
                tailored = rewrite_resume_human_and_ats_optimized(
                    parsed_resume=parsed,
                    ats_eval=eval_before,
                    jd_text=jd_text,
                    target_role_title=role_title,
                    company_name=company_name,
                    base_profile=base_profile,
                    base_profile_path=base_profile_path,
                    confirm_unverified=confirm_unverified,
                )
                after_md = tailored.get("markdown_text") or render_structured_resume_to_markdown(
                    tailored,
                    allow_unconfirmed=True,
                )
                tailored_parsed = parse_resume_structure(
                    after_md,
                    {"filename": "tailored_resume.docx"},
                )
                eval_after = evaluate_resume_against_jd(tailored_parsed, jd_text, role_title)
                saved_session, version, _ = _set_latest_session(
                    {
                        "filename": file_meta.get("filename") or "Uploaded_Resume",
                        "resume_text": resume_text,
                        "jd_text": jd_text,
                        "role_title": role_title,
                        "company_name": company_name,
                        "parsed": parsed,
                        "eval_before": eval_before,
                        "tailored": tailored,
                        "eval_after": eval_after,
                        "verification_gate": tailored.get("verification_gate"),
                        "render_blocked": tailored.get("render_blocked", False),
                        "requires_confirmation": tailored.get("requires_confirmation", False),
                        "engine_mode": "server",
                    }
                )
                response_payload = {
                    "parsed": parsed,
                    "eval_before": eval_before,
                    "tailored": tailored,
                    "eval_after": eval_after,
                    "verification_gate": tailored.get("verification_gate"),
                    "render_blocked": tailored.get("render_blocked", False),
                    "requires_confirmation": tailored.get("requires_confirmation", False),
                    "session_version": version,
                    "updated_at": saved_session["updated_at"],
                }
                self._send_json(200, response_payload)
                return
            except Exception as exc:
                self._send_json(500, {"error": f"Analysis failed: {exc}"})
                return

        if self.path == "/api/download-docx":
            try:
                allow_unconfirmed = bool(data.get("confirm_unverified") or data.get("hallucination_confirmed"))
                docx_bytes = generate_ats_docx_bytes(data, allow_unconfirmed=allow_unconfirmed)
                self.send_response(200)
                self.send_header(
                    "Content-Type",
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                )
                self.send_header("Content-Length", str(len(docx_bytes)))
                self.end_headers()
                self.wfile.write(docx_bytes)
                return
            except PreRenderBlockedError as exc:
                self._send_json(
                    409,
                    {
                        "error": str(exc),
                        "requires_confirmation": True,
                        "hallucination_guardrail": exc.guardrail_report,
                    },
                )
                return
            except Exception as exc:
                self._send_json(500, {"error": f"DOCX generation failed: {exc}"})
                return

        self._send_json(404, {"error": "Endpoint not found"})


if __name__ == "__main__":
    print(f"Starting Live ATS Tracker Website at http://{HOST}:{PORT}")
    server = HTTPServer((HOST, PORT), ATSRequestHandler)
    server.serve_forever()
