import json
import os
import tempfile
from pathlib import Path

from ats_engine import (
    ANTI_AI_BLOCKLIST,
    DEFAULT_BASE_PROFILE_PATH,
    MAX_BULLETS_PER_ROLE,
    TAILORING_SYSTEM_PROMPT,
    PreRenderBlockedError,
    audit_anti_ai_blocklist,
    audit_structural_and_lexical_diversity,
    audit_triplet_enforcement,
    evaluate_resume_against_jd,
    extract_jd_requirements,
    load_base_profile,
    render_structured_resume_to_markdown,
    rewrite_resume_human_and_ats_optimized,
    run_dual_persona_simulation_gate,
    run_hallucination_guardrail,
)
from resume_generator import generate_ats_docx_bytes, save_tailored_resume_files
from resume_parser import extract_text_from_file, parse_resume_structure

REPO_ROOT = Path(__file__).resolve().parent.parent


def test_base_profile_json_exists_and_maps_sample_resume():
    assert os.path.exists(DEFAULT_BASE_PROFILE_PATH)
    profile = load_base_profile(DEFAULT_BASE_PROFILE_PATH)
    assert profile["name"] == "ROSHAN L"
    companies = {e["company"] for e in profile["experience"]}
    assert {"Wipro Technology", "DXC Technology", "Hewlett Packard Enterprise"}.issubset(companies)
    assert "40%" in profile["verified_metrics"]


def test_system_prompt_contains_all_five_pipeline_rules():
    for phrase in (
        "Triplet Enforcement",
        "Negative Constraint",
        "spearheaded",
        "orchestrated",
        "leveraged",
        "delved",
        "testament to",
        "fostered",
        "pivotal",
        "synergy",
        "Structural & Lexical Diversity",
        "Dual-Persona Simulation Gate",
        "Parser Check",
        "Hiring Manager Skim Test",
        "Hallucination Guardrail",
    ):
        assert phrase in TAILORING_SYSTEM_PROMPT


def test_anti_ai_blocklist_detects_and_strips_all_eight_terms():
    jd = "Looking for Incident Manager with ServiceNow (SNOW) and SLA management."
    resume_text = """# ALEX RAO
Incident Manager
alex@example.com | 9876543210 | Bengaluru

## SUMMARY
Pivotal leader who fostered synergy and delved into ServiceNow workflows as a testament to execution.

## EXPERIENCE
Incident Manager | TechOps
01/2022 - Present | Bengaluru
- Spearheaded ServiceNow incident tracking and cut MTTR by 25%.
- Orchestrated P1/P2 bridge calls and maintained 99% SLA compliance.
- Leveraged SQL scripts to automate 40+ weekly reports.

## SKILLS
ServiceNow, SQL, SLA

## EDUCATION
B.Tech — 2020
"""
    parsed = parse_resume_structure(resume_text)
    eval_before = evaluate_resume_against_jd(parsed, jd, "Incident Manager")

    # Ensure audit catches all 8 blocklist words on raw text
    raw_audit = audit_anti_ai_blocklist({"summary": resume_text, "experience": []})
    assert raw_audit["passed"] is False
    assert set(ANTI_AI_BLOCKLIST).issubset(set(raw_audit["blocked_terms_found"]))

    # Ensure rewritten resume passes Anti-AI blocklist completely
    rewritten = rewrite_resume_human_and_ats_optimized(parsed, eval_before, jd, "Incident Manager")
    gate = rewritten["verification_gate"]
    assert gate["anti_ai_blocklist"]["passed"] is True
    assert gate["anti_ai_blocklist"]["blocked_terms_found"] == []


def test_triplet_enforcement_checks_skill_action_outcome():
    jd = "Need Python, SQL, and ServiceNow (SNOW) experience."
    reqs = extract_jd_requirements(jd)["requirements"]
    candidate_data = {
        "experience": [
            {
                "role": "Operations Analyst",
                "company": "OpsCorp",
                "dates": "01/2023 - Present",
                "bullets": [
                    "Automated ServiceNow (SNOW) ticket triage using Python scripts, increasing team efficiency by 40%.",
                    "Used SQL for daily reporting.",
                ],
            }
        ]
    }
    audit = audit_triplet_enforcement(candidate_data, reqs)
    assert audit["triplet_compliant_bullets"] == 1
    assert "Python" in audit["jd_skills_with_triplet"]
    assert "ServiceNow (SNOW)" in audit["jd_skills_with_triplet"]
    assert any("SQL" in s for s in audit["jd_skills_mentioned_without_triplet"])
    assert audit["passed"] is False


def test_structural_and_lexical_diversity_caps_bullets_at_five_and_checks_length_variation():
    jd = "Looking for Incident Manager with ServiceNow, SQL, Python, SLA, and RCA."
    resume_text = """# PRIYA NAIR
Incident Manager
priya@example.com | 9876543210 | Bengaluru

## SUMMARY
Incident Manager with ServiceNow, SQL, and Python experience.

## EXPERIENCE
Lead Analyst | CloudWorks
01/2022 - Present | Bengaluru
- Cut ServiceNow MTTR by 25% across P1 tickets.
- Automated weekly SLA compliance dashboards in SQL and Python for 12 enterprise client accounts, saving 15 hours of manual reporting work every week.
- Led RCA reviews for 40+ P1/P2 incidents.
- Built Python scripts to clean ticket logs for 300+ users.
- Maintained 98% SLA compliance across L1/L2 queues.
- Documented standard operating procedures for onboarding.
- Attended weekly team sync meetings.

## SKILLS
ServiceNow, SQL, Python, SLA, RCA

## EDUCATION
B.E. — 2020
"""
    parsed = parse_resume_structure(resume_text)
    eval_before = evaluate_resume_against_jd(parsed, jd, "Incident Manager")
    rewritten = rewrite_resume_human_and_ats_optimized(parsed, eval_before, jd, "Incident Manager")

    assert len(rewritten["experience"][0]["bullets"]) == MAX_BULLETS_PER_ROLE
    div = rewritten["verification_gate"]["structural_lexical_diversity"]
    assert div["within_cap"] is True
    assert div["has_punchy_short"] is True
    assert div["has_contextual_detail"] is True
    assert div["has_length_variation"] is True
    assert div["passed"] is True


def test_dual_persona_gate_extracts_entities_and_reorders_for_page1_visibility():
    jd = "Hiring Incident Manager skilled in ServiceNow (SNOW), Python, and SLA compliance."
    parsed = parse_resume_structure(
        """# KIRAN DESAI
Operations Analyst
kiran@example.com | 9876543210 | Bengaluru

## SUMMARY
Operations analyst supporting enterprise teams.

## EXPERIENCE
Senior Analyst | AlphaCorp
01/2023 - Present | Bengaluru
- Handled daily inbox routing for internal staff.
- Supported onboarding documentation for new hires.
- Automated ServiceNow (SNOW) SLA tracking with Python, boosting efficiency by 40%.

## SKILLS
Soft Skills: Communication, Time Management
Technical Skills: Python, ServiceNow (SNOW), SLA

## EDUCATION
BCA — 2021
"""
    )
    eval_before = evaluate_resume_against_jd(parsed, jd, "Incident Manager")
    rewritten = {
        "name": "KIRAN DESAI",
        "headline": "Incident Manager",
        "contact_line": "9876543210 | kiran@example.com | Bengaluru",
        "summary": "Operations analyst supporting enterprise teams.",
        "core_skills": {
            "Soft Skills": ["Communication", "Time Management"],
            "Technical Skills": ["Python", "ServiceNow (SNOW)", "SLA"],
        },
        "experience": [
            {
                "role": "Senior Analyst",
                "company": "AlphaCorp",
                "dates": "01/2023 - Present",
                "location": "Bengaluru",
                "bullets": [
                    "Handled daily inbox routing for internal staff.",
                    "Supported onboarding documentation for new hires.",
                    "Automated ServiceNow (SNOW) SLA tracking with Python, boosting efficiency by 40%.",
                ],
            }
        ],
    }

    gate = run_dual_persona_simulation_gate(rewritten, eval_before, jd, "Incident Manager")
    parser_check = gate["parser_check"]
    assert parser_check["passed"] is True
    assert "Senior Analyst" in parser_check["extracted_entities"]["titles"]
    assert "01/2023 - Present" in parser_check["extracted_entities"]["dates"]
    assert "40%" in parser_check["extracted_entities"]["metrics"]

    hm = gate["hiring_manager_skim"]
    assert len(hm["top_3_takeaways"]) == 3
    assert hm["reordered_for_visibility"] is True
    # Core Skills should now have Technical Skills promoted above Soft Skills
    assert list(rewritten["core_skills"].keys())[0] == "Technical Skills"
    # High-signal ServiceNow/Python/40% bullet should now be promoted into the top bullet
    assert "ServiceNow (SNOW)" in rewritten["experience"][0]["bullets"][0]


def test_hallucination_guardrail_blocks_unverified_additions_until_confirmed():
    base_profile = load_base_profile(DEFAULT_BASE_PROFILE_PATH)
    hallucinated_output = {
        "name": "ROSHAN L",
        "headline": "Major Incident Manager | ServiceNow (SNOW)",
        "contact_line": "7338133357 | roshanlakshman1971@gmail.com | Bangalore",
        "summary": "Incident Manager with 7+ years of experience cutting MTTR by 65% using Snowflake and Datadog.",
        "core_skills": {
            "Technical Skills": ["ServiceNow", "Python", "Snowflake", "Kubernetes"],
        },
        "experience": [
            {
                "role": "Senior Administrator",
                "company": "Google Cloud",
                "dates": "4/2025 - present",
                "location": "Bangalore, India",
                "bullets": [
                    "Managed Kubernetes clusters on AWS, cutting downtime by 99.9%.",
                ],
            }
        ],
    }

    guardrail = run_hallucination_guardrail(hallucinated_output, base_profile, "Major Incident Manager")
    assert guardrail["passed"] is False
    assert guardrail["render_blocked"] is True
    assert guardrail["requires_confirmation"] is True
    assert any("Google" in pn or "AWS" in pn or "Datadog" in pn for pn in guardrail["new_proper_nouns"])
    assert any("Snowflake" in t or "Kubernetes" in t for t in guardrail["new_tools"])
    assert any("65%" in m or "99.9%" in m for m in guardrail["new_metrics"])

    # Attach blocked gate and confirm renderers refuse export until confirmed
    hallucinated_output["render_blocked"] = True
    hallucinated_output["hallucination_confirmed"] = False
    hallucinated_output["verification_gate"] = {"hallucination_guardrail": guardrail}

    blocked_md = False
    try:
        render_structured_resume_to_markdown(hallucinated_output)
    except PreRenderBlockedError:
        blocked_md = True
    assert blocked_md is True

    blocked_docx = False
    try:
        generate_ats_docx_bytes(hallucinated_output)
    except PreRenderBlockedError:
        blocked_docx = True
    assert blocked_docx is True

    # Once user explicitly confirms, rendering succeeds
    md = render_structured_resume_to_markdown(hallucinated_output, allow_unconfirmed=True)
    assert "# ROSHAN L" in md
    docx_bytes = generate_ats_docx_bytes(hallucinated_output, allow_unconfirmed=True)
    assert len(docx_bytes) > 500


def test_sample_roshan_resume_passes_hallucination_guardrail_and_exports_cleanly():
    sample_path = REPO_ROOT / "sample_roshan_resume.md"
    raw_text, meta = extract_text_from_file(str(sample_path), sample_path.name)
    parsed = parse_resume_structure(raw_text, meta)
    jd = (
        "Workday Req JR-99421: Major Incident Manager in Bangalore. "
        "Required: ServiceNow (SNOW), P1/P2 incident management, ITIL, Root Cause Analysis (RCA), "
        "SLA compliance, Azure Active Directory, SharePoint, Power BI, SQL, Python, Snowflake, Jira."
    )
    eval_before = evaluate_resume_against_jd(parsed, jd, "Major Incident Manager")
    rewritten = rewrite_resume_human_and_ats_optimized(
        parsed_resume=parsed,
        ats_eval=eval_before,
        jd_text=jd,
        target_role_title="Major Incident Manager",
        company_name="Global Enterprise",
        base_profile_path=DEFAULT_BASE_PROFILE_PATH,
    )

    gate = rewritten["verification_gate"]
    assert rewritten["base_profile_source"] == os.path.abspath(DEFAULT_BASE_PROFILE_PATH)
    assert gate["anti_ai_blocklist"]["passed"] is True
    assert gate["hallucination_guardrail"]["passed"] is True
    assert rewritten["render_blocked"] is False
    assert rewritten["render_status"] == "APPROVED"
    # Unverified JD skills like Snowflake and Jira must NOT be fabricated into core_skills
    all_output_skills = " ".join(
        s for items in rewritten["core_skills"].values() for s in items
    ).lower()
    assert "snowflake" not in all_output_skills
    assert "jira" not in all_output_skills
    # They should be reported transparently as suggested missing keywords
    assert any("Snowflake" in s or "Jira" in s for s in rewritten.get("suggested_missing_keywords", []))

    with tempfile.TemporaryDirectory() as tmpdir:
        paths = save_tailored_resume_files(rewritten, tmpdir, "Major Incident Manager", "Global Enterprise")
        assert os.path.exists(paths["docx"])
        assert os.path.exists(paths["markdown"])
        assert os.path.exists(paths["txt"])
