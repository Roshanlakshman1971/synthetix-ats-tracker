# Synthetix ATS Tracker & Human-Voice Resume Rewriter

Synthetix ATS Tracker is an enterprise Applicant Tracking System (ATS) simulator, structural resume auditor, and human-voice resume rewriter. It scores any `.pdf`, `.docx`, `.txt`, or `.md` resume against a target job description, flags parser blockers and AI clichés, and generates clean single-column `.docx`, `.md`, and `.txt` resumes ready for submission.

## Features

### 4-Stage Workflow
1. **Stage 1 — Deep Resume Scan & Structural Audit (`resume_parser.py`)**: Extracts text from `.pdf`, `.docx`, `.txt`, and `.md` files and audits for unfilled placeholders (`[Insert %]`, `[TBD]`), DOCX tables, contact details hidden in Word headers/footers, scanned image PDFs, missing standard section headings, and low quantified metric density.
2. **Stage 2 — Job Description Intake & ATS Profile Detection (`ats_engine.py`)**: Identifies the target ATS profile (**Workday**, **Oracle Taleo / iCIMS**, **Greenhouse / Lever**, or **Enterprise Hybrid**) and extracts weighted requirements (`Critical`, `High`, `Standard`) across a 35+ skill/acronym taxonomy plus dynamic domain keywords.
3. **Stage 3 — Multi-Factor ATS Scoring (0–100)**: Evaluates the resume across 5 weighted pillars:
   - **Keywords & Hard Skills Match (40%)** — Checks exact terms, acronym pairs (e.g., `ServiceNow (SNOW)`, `Root Cause Analysis (RCA)`, `Mean Time to Resolve (MTTR)`, `Service Level Agreement (SLA)`), and priority weights.
   - **Role & Headline Alignment (20%)** — Compares your headline and summary against the target role title and role family.
   - **Quantified Impact & Metrics (15%)** — Measures concrete numbers, percentages, currency, and time/volume outcomes.
   - **Human Voice & Active Tone (15%)** — Flags generic AI buzzwords (*"spearheaded"*, *"utilized"*, *"leveraging"*, *"results-driven"*) and passive phrasing.
   - **ATS Parseability & Hygiene (10%)** — Verifies standard section headings, contact info placement, zero tables, and zero placeholders.
4. **Stage 4 — Human-Voice Resume Rewriter & File Generator (`resume_generator.py`)**: Rewrites the uploaded resume in crisp XYZ impact style (*Accomplished X, measured by Y, by doing Z*) without inventing metrics, marks unquantified bullets for review, and exports single-column `.docx`, `.md`, and `.txt` files into `./output/` while verifying the Before vs. After score jump.

## Setup

```bash
# 1. Create and activate a virtual environment
python3 -m venv .venv
source .venv/bin/activate        # On Windows: .venv\Scripts\activate

# 2. Install dependencies
pip install -r requirements.txt
```

## Optional Gemini AI Configuration

Synthetix ATS Tracker works **fully offline** using its built-in deterministic ATS scoring and human-voice XYZ rewrite engine—no API key is required.

If you want optional Gemini 2.5 Flash semantic rewriting on top of the deterministic engine, set the `GEMINI_API_KEY` environment variable (or paste it in the Streamlit sidebar):

```bash
export GEMINI_API_KEY="your-api-key-here"
```

## Running the App

### 1. Local Web Dashboard (`server.py` + `index.html`)
```bash
python server.py
```
Then open `http://localhost:8080` in your browser. Supports drag-and-drop PDF/DOCX/TXT/MD scanning, live keyword radar, inline editing, and `.docx`, `.pdf` (print), `.md`, and `.zip` exports.

### 2. Streamlit Web App (`app.py`)
```bash
streamlit run app.py
```

### 3. Command-Line Tracker (`cli_tracker.py`)
```bash
python cli_tracker.py
```
Or pass arguments directly:
```bash
python cli_tracker.py --resume sample_roshan_resume.md --jd-file path/to/jd.txt --role "Incident Manager" --company "Acme"
```

## API Endpoints (`server.py`)

When running `python server.py`, the following `POST` endpoints are exposed on `http://localhost:8080`:

### `POST /api/analyze`
Parses a resume and evaluates it against a job description.

```json
{
  "resume_text": "# JANE DOE\nSenior Incident Manager\njane@example.com | 9876543210 | Bengaluru\n...",
  "jd_text": "Looking for a Major Incident Manager with ServiceNow (SNOW), ITIL, RCA, and MTTR experience.",
  "role_title": "Major Incident Manager",
  "file_meta": {
    "filename": "resume.docx"
  }
}
```

### `POST /api/rewrite`
Runs the full parse, before-score evaluation, human-voice XYZ rewrite, and after-score verification.

```json
{
  "resume_text": "# JANE DOE\nSenior Incident Manager\njane@example.com | 9876543210 | Bengaluru\n...",
  "jd_text": "Looking for a Major Incident Manager with ServiceNow (SNOW), ITIL, RCA, and MTTR experience.",
  "role_title": "Major Incident Manager",
  "company_name": "Acme Corp",
  "file_meta": {
    "filename": "resume.docx"
  }
}
```

### `POST /api/download-docx`
Generates and returns a styled, single-column `.docx` binary (`application/vnd.openxmlformats-officedocument.wordprocessingml.document`) from a structured resume payload.

```json
{
  "name": "JANE DOE",
  "headline": "Major Incident Manager | ServiceNow (SNOW) | ITIL",
  "contact_line": "9876543210 | jane@example.com | Bengaluru",
  "summary": "Major Incident Manager leading P1/P2 bridge calls and RCA workflows...",
  "core_skills": {
    "ITSM & Operations": ["ServiceNow (SNOW)", "ITIL Framework", "Root Cause Analysis (RCA)"]
  },
  "experience": [
    {
      "role": "Incident Manager",
      "company": "Acme Corp",
      "dates": "01/2023 - Present",
      "location": "Bengaluru",
      "bullets": [
        "Led P1/P2 incident bridges in ServiceNow (SNOW), cutting MTTR by 28%."
      ]
    }
  ],
  "achievements": [],
  "education": ["B.E. Computer Science — 2020"],
  "certifications": [],
  "languages": "English (Proficient)"
}
```

## Project Structure

```text
.
├── app.py                     # Streamlit web interface with optional Gemini API key input
├── ats_engine.py              # ATS profile detection, 5-pillar scoring, and human-voice XYZ rewriter
├── cli_tracker.py             # 4-stage interactive/argument-driven terminal CLI
├── index.html                 # Dark-mode web dashboard (client-side + server.py integration)
├── server.py                  # Zero-dependency HTTP server serving index.html and /api/* endpoints
├── resume_parser.py           # PDF, DOCX, TXT, and MD text extractor and structural ATS auditor
├── resume_generator.py        # Single-column DOCX (python-docx + native OpenXML fallback), MD, and TXT exporter
├── sample_roshan_resume.md    # Bundled sample resume for quick testing
├── requirements.txt           # Python dependencies
├── output/                    # Generated tailored resumes (.docx, .md, .txt)
└── stitch_ui/                 # Source UI design assets
```

## Limitations

- **Deterministic vs. AI Rewriting**: Without `GEMINI_API_KEY`, the local rewriter preserves your original bullet wording, strips AI clichés, and appends `[Add metric: ...]` markers rather than paraphrasing complex sentences semantically.
- **Scanned Image PDFs**: PDFs without an embedded selectable text layer (image-only scans) cannot be parsed reliably without external OCR.
- **ATS Simulation Scope**: Scoring models common enterprise ATS rules (Workday, Taleo, Greenhouse, Lever) based on public parsing patterns and keyword/structure heuristics; individual employer configurations may vary.
- **Local Server Binding**: `server.py` binds to `127.0.0.1:8080` for local use only and does not include authentication or HTTPS for public hosting.

## Running Tests

Install development dependencies and run the test suite with `pytest`:

```bash
pip install -r requirements-dev.txt
pytest
```
