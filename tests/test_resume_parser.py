from pathlib import Path

from resume_parser import (
    PLACEHOLDER_REGEX,
    extract_text_from_file,
    parse_resume_structure,
)

REPO_ROOT = Path(__file__).resolve().parent.parent


def test_placeholder_regex_and_audit_flag_placeholders():
    samples = ["[Insert %]", "TBD", "TODO"]
    for token in samples:
        assert PLACEHOLDER_REGEX.search(token), f"Expected PLACEHOLDER_REGEX to match {token!r}"

    resume_text = """# JORDAN RAO
Operations Analyst
jordan@example.com | 9876543210 | Bengaluru

## SUMMARY
Improved SLA compliance by [Insert %] with TBD automation and TODO follow-up.

## EXPERIENCE
Analyst | OpsCo
01/2023 - Present | Bengaluru
- Handled 120+ tickets per week.

## SKILLS
SQL, Python

## EDUCATION
BCA — 2022
"""
    parsed = parse_resume_structure(resume_text)
    found_upper = {p.upper() for p in parsed["placeholders_found"]}
    assert "[INSERT %]" in found_upper
    assert "TBD" in found_upper
    assert "TODO" in found_upper
    assert any("Unfilled placeholder text detected" in issue for issue in parsed["audit_issues"])


def test_parse_sample_roshan_resume_sections():
    sample_path = REPO_ROOT / "sample_roshan_resume.md"
    raw_text, meta = extract_text_from_file(str(sample_path), sample_path.name)
    parsed = parse_resume_structure(raw_text, meta)

    assert parsed["candidate_name"] == "ROSHAN L"
    sections = parsed["sections"]
    for expected_section in ("summary", "experience", "education", "achievements", "skills", "certifications", "languages"):
        assert expected_section in sections
        assert sections[expected_section].strip()
