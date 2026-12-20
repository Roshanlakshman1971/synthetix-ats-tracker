import io
import json
import os
import shutil
import subprocess
import tempfile
import threading
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from http.server import HTTPServer

import docx
import pytest

import server as srv
from resume_generator import _generate_docx_native_openxml, generate_ats_docx_bytes


@pytest.fixture()
def live_server():
    """Starts a real ATSRequestHandler HTTPServer on an ephemeral localhost port."""
    srv._set_latest_session(None)
    httpd = HTTPServer(("127.0.0.1", 0), srv.ATSRequestHandler)
    port = httpd.server_address[1]
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        httpd.shutdown()
        httpd.server_close()


def _http_json(url: str, method: str = "GET", payload=None):
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Content-Type": "application/json"} if data is not None else {}
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=15) as resp:
        return resp.status, dict(resp.headers), json.loads(resp.read().decode("utf-8"))


def test_session_endpoints_lifecycle_and_versioning(live_server):
    # 1. GET /api/latest-session starts with session=None
    status, headers, body = _http_json(f"{live_server}/api/latest-session")
    assert status == 200
    assert headers.get("Cache-Control") == "no-store"
    assert body["session"] is None
    v0 = body["session_version"]

    # 2. POST /api/rewrite stores latest session and increments session_version
    sample_path = os.path.join(srv.BASE_DIR, "sample_roshan_resume.md")
    with open(sample_path, encoding="utf-8") as fh:
        resume_text = fh.read()

    rw_payload = {
        "resume_text": resume_text,
        "jd_text": "Role: Senior Technical Support Engineer\nCompany: Razorpay\nRequirements: ServiceNow, ITIL, SLA, Python, SQL, REST APIs",
        "role_title": "Senior Technical Support Engineer",
        "company_name": "Razorpay",
        "file_meta": {"filename": "Roshan_Resume.md"},
    }
    status, headers, rw = _http_json(f"{live_server}/api/rewrite", method="POST", payload=rw_payload)
    assert status == 200
    assert headers.get("Cache-Control") == "no-store"
    assert rw["tailored"]["name"] == "ROSHAN L"
    assert rw["session_version"] == v0 + 1
    assert isinstance(rw["updated_at"], int) and rw["updated_at"] > 0

    # 3. GET /api/latest-session returns exact stored session with matching version & timestamp
    status, _, latest = _http_json(f"{live_server}/api/latest-session")
    assert status == 200
    assert latest["session_version"] == rw["session_version"]
    assert latest["session"]["filename"] == "Roshan_Resume.md"
    assert latest["session"]["company_name"] == "Razorpay"
    assert latest["session"]["role_title"] == "Senior Technical Support Engineer"
    assert latest["session"]["updated_at"] == rw["updated_at"]
    assert latest["session"]["session_version"] == rw["session_version"]

    # 4. DELETE /api/latest-session clears session and advances version + reset_at
    status, _, del_res = _http_json(f"{live_server}/api/latest-session", method="DELETE")
    assert status == 200
    assert del_res["ok"] is True
    assert del_res["session_version"] == rw["session_version"] + 1
    assert del_res["reset_at"] > 0

    status, _, after_del = _http_json(f"{live_server}/api/latest-session")
    assert status == 200
    assert after_del["session"] is None
    assert after_del["reset_at"] == del_res["reset_at"]

    # 5. Re-run rewrite then test POST /api/reset-session
    status, _, rw2 = _http_json(f"{live_server}/api/rewrite", method="POST", payload=rw_payload)
    assert status == 200
    assert rw2["session_version"] > del_res["session_version"]

    status, _, reset_res = _http_json(f"{live_server}/api/reset-session", method="POST", payload={})
    assert status == 200
    assert reset_res["ok"] is True
    assert reset_res["session_version"] > rw2["session_version"]

    status, _, after_reset = _http_json(f"{live_server}/api/latest-session")
    assert status == 200
    assert after_reset["session"] is None


def test_static_allowlist_serves_pages_and_shared_js_without_sample_leaks(live_server):
    for path in ("/", "/index.html", "/data.html", "/ats-shared.js"):
        with urllib.request.urlopen(f"{live_server}{path}", timeout=10) as resp:
            assert resp.status == 200
            text = resp.read().decode("utf-8")
            assert "Alex Chen" not in text
            assert "FinPay" not in text

    with pytest.raises(urllib.error.HTTPError) as exc:
        urllib.request.urlopen(f"{live_server}/server.py", timeout=10)
    assert exc.value.code == 404


@pytest.mark.parametrize(
    "case_name,resume_text,jd_text,expected_min_roles",
    [
        (
            "single_role_no_skills",
            "JANE DOE\njane.doe@example.com\n\nSUMMARY\nOperations specialist streamlining workflows.\n\nEXPERIENCE\nCoordinator | Acme Corp | 2023 - Present\n- Managed 50 client accounts and cut response time by 25%.\n",
            "Operations Coordinator with CRM and Excel reporting",
            1,
        ),
        (
            "three_plus_roles",
            (
                "PRIYA NAIR\npriya@example.com\n\nEXPERIENCE\n"
                "Lead Engineer | AlphaTech | 2024 - Present\n- Built Python APIs serving 100k users.\n"
                "Senior Developer | BetaCorp | 2022 - 2024\n- Reduced SQL latency by 45%.\n"
                "Developer | GammaSoft | 2020 - 2022\n- Deployed Docker containers on AWS.\n"
                "Intern | DeltaLabs | 2019 - 2020\n- Automated regression scripts in Python.\n\n"
                "SKILLS\nPython, SQL, Docker, AWS"
            ),
            "Hiring Lead Backend Engineer with Python, SQL, AWS, Docker, Kubernetes",
            3,
        ),
        (
            "empty_jd",
            "SAM LEE\nsam@example.com\n\nEXPERIENCE\nAnalyst | Northwind | 2022 - Present\n- Automated Excel dashboards for 12 teams.\n",
            "",
            1,
        ),
        (
            "very_short_jd",
            "SAM LEE\nsam@example.com\n\nEXPERIENCE\nAnalyst | Northwind | 2022 - Present\n- Automated Python ETL pipelines saving 10 hours/week.\n",
            "Python",
            1,
        ),
        (
            "special_chars_long_line_non_english",
            (
                "JOSÉ MÜLLER 田中\n"
                "jose@example.com | München / 東京\n\n"
                "SUMMARY\n"
                "Développeur & architecte <C++> \"cloud\" café — " + ("architecture " * 40) + "\n\n"
                "EXPERIENCE\n"
                "Ingénieur Senior | Société Générale & Co. | 2021 - Present\n"
                "- Built APIs with 99.9% SLA & handled <script>alert(1)</script> safely\x00\x07.\n\n"
                "LANGUAGES\n"
                "English, Français, 日本語, हिन्दी\n"
            ),
            "Développeur Senior <C++> & Cloud — Français / 日本語",
            1,
        ),
    ],
)
def test_rewrite_and_docx_edge_cases(live_server, case_name, resume_text, jd_text, expected_min_roles):
    status, _, rw = _http_json(
        f"{live_server}/api/rewrite",
        method="POST",
        payload={
            "resume_text": resume_text,
            "jd_text": jd_text,
            "role_title": "Target Role",
            "company_name": "Target Co",
            "file_meta": {"filename": f"{case_name}.txt"},
        },
    )
    assert status == 200
    assert 0 <= rw["eval_before"]["overall_score"] <= 100
    assert 0 <= rw["eval_after"]["overall_score"] <= 100
    assert len(rw["tailored"]["experience"]) >= expected_min_roles

    # Export DOCX through real HTTP endpoint
    export_payload = dict(rw["tailored"], confirm_unverified=True, hallucination_confirmed=True)
    req = urllib.request.Request(
        f"{live_server}/api/download-docx",
        data=json.dumps(export_payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        assert resp.status == 200
        docx_bytes = resp.read()
    _assert_valid_docx_bytes(docx_bytes)


def _assert_valid_docx_bytes(docx_bytes: bytes):
    assert docx_bytes[:2] == b"PK"
    with zipfile.ZipFile(io.BytesIO(docx_bytes), "r") as zf:
        assert zf.testzip() is None
        names = set(zf.namelist())
        assert "[Content_Types].xml" in names
        assert "_rels/.rels" in names
        assert "word/document.xml" in names
        assert "word/styles.xml" in names
        assert "word/_rels/document.xml.rels" in names
        for name in names:
            if name.endswith(".xml") or name.endswith(".rels"):
                ET.fromstring(zf.read(name))

    parsed_doc = docx.Document(io.BytesIO(docx_bytes))
    assert len(parsed_doc.paragraphs) >= 3

    if shutil.which("textutil"):
        with tempfile.NamedTemporaryFile(suffix=".docx", delete=False) as tf:
            tf.write(docx_bytes)
            temp_path = tf.name
        try:
            res = subprocess.run(
                ["textutil", "-convert", "txt", "-stdout", temp_path],
                capture_output=True,
                text=True,
                timeout=10,
            )
            assert res.returncode == 0, f"macOS textutil failed: {res.stderr}"
            assert len(res.stdout.strip()) > 10
        finally:
            os.unlink(temp_path)


def test_docx_generators_sanitize_control_chars_and_list_languages():
    tricky_payload = {
        "name": "José\x00 Müller <Lead>",
        "headline": "Senior Engineer & Architect\x07",
        "contact_line": "jose@example.com | München",
        "summary": "Delivered 99.9% uptime\x08 across microservices.",
        "core_skills": {"Core & Cloud": ["Python", "C++ <20>", "AWS\x0c"]},
        "experience": [
            {
                "role": "Lead Engineer",
                "company": "Société & Co.",
                "dates": "2022 - Present",
                "location": "",
                "bullets": ["Reduced latency by 40% & fixed \x01 edge cases."],
            }
        ],
        "achievements": ["Award: Reduced cost by $50k"],
        "education": ["M.Sc. Computer Science — TU München"],
        "certifications": ["AWS Solutions Architect"],
        "languages": ["English", "Français", "日本語"],
    }
    _assert_valid_docx_bytes(generate_ats_docx_bytes(tricky_payload, allow_unconfirmed=True))
    _assert_valid_docx_bytes(_generate_docx_native_openxml(tricky_payload))
