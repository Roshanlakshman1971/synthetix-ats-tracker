"""
Zero-Dependency Local HTTP Server for the Live ATS Tracker Website.
Serves index.html at http://localhost:8080 and exposes:
  - POST /api/analyze       (parse + multi-factor ATS evaluation)
  - POST /api/rewrite       (parse + before/after ATS evaluation + human-voice rewrite)
  - POST /api/download-docx (styled single-column .docx generation)
"""

import json
import os
from http.server import SimpleHTTPRequestHandler, HTTPServer

from ats_engine import evaluate_resume_against_jd, rewrite_resume_human_and_ats_optimized
from resume_generator import generate_ats_docx_bytes
from resume_parser import parse_resume_structure

PORT = 8080
BASE_DIR = os.path.dirname(os.path.abspath(__file__))


class ATSRequestHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=BASE_DIR, **kwargs)

    def _read_json_body(self):
        length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(length) if length > 0 else b"{}"
        return json.loads(body.decode("utf-8"))

    def _send_json(self, status_code: int, payload: dict):
        encoded = json.dumps(payload).encode("utf-8")
        self.send_response(status_code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)

    def do_POST(self):
        try:
            data = self._read_json_body()
        except Exception as exc:
            self._send_json(400, {"error": f"Invalid JSON payload: {exc}"})
            return

        if self.path == "/api/analyze":
            resume_text = data.get("resume_text", "")
            jd_text = data.get("jd_text", "")
            role_title = data.get("role_title", "")
            file_meta = data.get("file_meta") or {}

            parsed = parse_resume_structure(resume_text, file_meta)
            evaluation = evaluate_resume_against_jd(parsed, jd_text, role_title)
            self._send_json(200, {"parsed": parsed, "evaluation": evaluation})
            return

        if self.path == "/api/rewrite":
            resume_text = data.get("resume_text", "")
            jd_text = data.get("jd_text", "")
            role_title = data.get("role_title", "")
            company_name = data.get("company_name", "")
            file_meta = data.get("file_meta") or {}

            parsed = parse_resume_structure(resume_text, file_meta)
            eval_before = evaluate_resume_against_jd(parsed, jd_text, role_title)
            tailored = rewrite_resume_human_and_ats_optimized(
                parsed_resume=parsed,
                ats_eval=eval_before,
                jd_text=jd_text,
                target_role_title=role_title,
                company_name=company_name,
            )
            tailored_parsed = parse_resume_structure(
                tailored.get("markdown_text", ""),
                {"filename": "tailored_resume.docx"},
            )
            eval_after = evaluate_resume_against_jd(tailored_parsed, jd_text, role_title)
            self._send_json(
                200,
                {
                    "parsed": parsed,
                    "eval_before": eval_before,
                    "tailored": tailored,
                    "eval_after": eval_after,
                },
            )
            return

        if self.path == "/api/download-docx":
            docx_bytes = generate_ats_docx_bytes(data)
            self.send_response(200)
            self.send_header(
                "Content-Type",
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
            self.send_header("Content-Length", str(len(docx_bytes)))
            self.end_headers()
            self.wfile.write(docx_bytes)
            return

        self._send_json(404, {"error": "Endpoint not found"})


if __name__ == "__main__":
    print(f"Starting Live ATS Tracker Website at http://localhost:{PORT}")
    server = HTTPServer(("127.0.0.1", PORT), ATSRequestHandler)
    server.serve_forever()
