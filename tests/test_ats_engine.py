from ats_engine import (
    detect_ats_platform_profile,
    evaluate_resume_against_jd,
    extract_jd_requirements,
)
from resume_parser import parse_resume_structure


def test_taxonomy_treats_acronym_pairs_as_same_skill():
    jd = "Looking for ServiceNow, Root Cause Analysis, and Mean Time to Resolve."
    resume_with_acronyms = """# ALEX KUMAR
Incident Lead
alex@example.com | 9876543210 | Bengaluru

## SUMMARY
Incident lead experienced in SNOW, RCA, and MTTR reduction.

## EXPERIENCE
Lead | TechCorp
01/2022 - Present | Bengaluru
- Used SNOW for P1 incidents, led RCA reviews, and cut MTTR by 25%.

## SKILLS
SNOW, RCA, MTTR

## EDUCATION
B.Tech — 2020
"""
    parsed = parse_resume_structure(resume_with_acronyms)
    result = evaluate_resume_against_jd(parsed, jd, "Incident Lead")
    matched_keys = {item["key"] for item in result["matched_keywords"]}
    missing_keys = {item["key"] for item in result["missing_keywords"]}

    assert {"servicenow", "rca", "mttr"}.issubset(matched_keys)
    assert "servicenow" not in missing_keys
    assert "rca" not in missing_keys
    assert "mttr" not in missing_keys

    jd_reqs = {r["key"] for r in extract_jd_requirements("SNOW, RCA, MTTR")["requirements"]}
    assert {"servicenow", "rca", "mttr"}.issubset(jd_reqs)


def test_evaluate_score_always_between_0_and_100():
    empty_parsed = parse_resume_structure("")
    empty_eval = evaluate_resume_against_jd(empty_parsed, "", "")
    assert 0 <= empty_eval["overall_score"] <= 100

    empty_resume_full_jd = evaluate_resume_against_jd(
        empty_parsed,
        "Workday Req: Incident Manager with ServiceNow (SNOW), ITIL, RCA, MTTR, SQL, Python.",
        "Incident Manager",
    )
    assert 0 <= empty_resume_full_jd["overall_score"] <= 100

    full_parsed = parse_resume_structure(
        """# SAM LEE
Incident Manager
sam@example.com | 9876543210 | Bengaluru

## SUMMARY
Incident Manager skilled in ServiceNow (SNOW), ITIL, RCA, MTTR, SQL, Python.

## EXPERIENCE
Incident Manager | CloudOps
01/2021 - Present | Bengaluru
- Cut MTTR by 30% across 500+ P1/P2 incidents using ServiceNow (SNOW) and RCA.

## SKILLS
ServiceNow (SNOW), ITIL, Root Cause Analysis (RCA), Mean Time to Resolve (MTTR), SQL, Python

## EDUCATION
B.Sc — 2019
"""
    )
    full_eval_empty_jd = evaluate_resume_against_jd(full_parsed, "", "Incident Manager")
    assert 0 <= full_eval_empty_jd["overall_score"] <= 100


def test_resume_with_critical_jd_keywords_scores_higher():
    jd = """Major Incident Manager
Requirements:
- ServiceNow (SNOW) and ServiceNow workflows
- Root Cause Analysis (RCA) and RCA documentation
- Mean Time to Resolve (MTTR) and MTTR tracking
- ITIL Framework and ITIL best practices
"""
    matching_resume = parse_resume_structure(
        """# PRIYA NAIR
Major Incident Manager
priya@example.com | 9876543210 | Bengaluru

## SUMMARY
Major Incident Manager with ServiceNow (SNOW), Root Cause Analysis (RCA), Mean Time to Resolve (MTTR), and ITIL Framework expertise.

## EXPERIENCE
Incident Manager | FinTech
01/2022 - Present | Bengaluru
- Managed P1/P2 incidents in ServiceNow (SNOW), drove RCA, and reduced MTTR by 25% under ITIL.

## SKILLS
ServiceNow (SNOW), Root Cause Analysis (RCA), Mean Time to Resolve (MTTR), ITIL

## EDUCATION
B.Tech — 2020
"""
    )
    non_matching_resume = parse_resume_structure(
        """# PRIYA NAIR
Graphic Designer
priya@example.com | 9876543210 | Bengaluru

## SUMMARY
Creative designer focused on print layouts and brand typography.

## EXPERIENCE
Designer | StudioX
01/2022 - Present | Bengaluru
- Designed 40+ marketing brochures using Adobe Illustrator.

## SKILLS
Photoshop, Illustrator, Figma

## EDUCATION
B.Des — 2020
"""
    )

    score_match = evaluate_resume_against_jd(matching_resume, jd, "Major Incident Manager")["overall_score"]
    score_non_match = evaluate_resume_against_jd(non_matching_resume, jd, "Major Incident Manager")["overall_score"]
    assert score_match > score_non_match


def test_detect_ats_platform_profile():
    workday_profile = detect_ats_platform_profile("Apply via Workday (Req ID: JR-12345).")
    assert "Workday" in workday_profile["platform"]

    greenhouse_profile = detect_ats_platform_profile("This role is hosted on Greenhouse.")
    assert "Greenhouse" in greenhouse_profile["platform"]

    naukri_profile = detect_ats_platform_profile("Posted on Naukri for Bengaluru hybrid operations.")
    assert "Naukri" in naukri_profile["platform"]


def test_expanded_taxonomy_covers_data_pm_and_product_roles():
    jd = (
        "Seeking a Product & Data Lead with Power BI, SQL, Python, Jira, Confluence, "
        "Agile, Scrum, stakeholder management, Looker, Snowflake, dbt, A/B testing, OKR, and product analytics."
    )
    reqs = extract_jd_requirements(jd)["requirements"]
    req_keys = {r["key"] for r in reqs}
    expected = {
        "power bi", "sql", "python", "jira", "confluence",
        "agile", "scrum", "stakeholder management",
        "looker", "snowflake", "dbt", "ab testing", "okr", "product analytics",
    }
    assert expected.issubset(req_keys)


def test_keyword_stuffing_caps_credit_and_penalizes():
    jd = "Looking for Python and SQL skills."
    normal_resume = parse_resume_structure(
        """# ANITA ROY
Data Analyst
anita@example.com | 9876543210 | Bengaluru

## SUMMARY
Data Analyst working with Python and SQL.

## EXPERIENCE
Analyst | DataCo
01/2022 - Present | Bengaluru
- Built Python pipelines and SQL reports cutting runtime by 20%.

## SKILLS
Python, SQL

## EDUCATION
B.Sc — 2020
"""
    )
    stuffed_resume = parse_resume_structure(
        """# ANITA ROY
Data Analyst
anita@example.com | 9876543210 | Bengaluru

## SUMMARY
Data Analyst working with Python, Python, Python, Python, Python, Python, Python, and SQL.

## EXPERIENCE
Analyst | DataCo
01/2022 - Present | Bengaluru
- Built Python pipelines and Python scripts with Python automation and SQL reports cutting runtime by 20%.

## SKILLS
Python, SQL

## EDUCATION
B.Sc — 2020
"""
    )

    normal_eval = evaluate_resume_against_jd(normal_resume, jd, "Data Analyst")
    stuffed_eval = evaluate_resume_against_jd(stuffed_resume, jd, "Data Analyst")

    python_entry = next(k for k in stuffed_eval["matched_keywords"] if k["key"] == "python")
    assert python_entry["resume_mentions"] > 3
    assert python_entry["credited_mentions"] == 3
    assert python_entry["stuffed"] is True
    assert any(k["key"] == "python" for k in stuffed_eval["stuffed_keywords"])
    assert stuffed_eval["sub_scores"]["Keyword & Hard Skills Match (40%)"] <= normal_eval["sub_scores"]["Keyword & Hard Skills Match (40%)"]


def test_human_voice_flags_expanded_ai_phrases_and_passive_voice():
    jd = "Project Manager with Jira and Agile."
    robotic_resume = parse_resume_structure(
        """# VIKRAM SEN
Project Manager
vikram@example.com | 9876543210 | Bengaluru

## SUMMARY
Dynamic professional with a proven track record who orchestrated cutting-edge delivery.

## EXPERIENCE
PM | BuildCorp
01/2022 - Present | Bengaluru
- Was tasked with Jira sprint tracking and was built by cross-functional squads.

## SKILLS
Jira, Agile

## EDUCATION
MBA — 2020
"""
    )
    result = evaluate_resume_against_jd(robotic_resume, jd, "Project Manager")
    phrases_lower = {p.lower() for p in result["offending_phrases"]}

    assert "orchestrated" in phrases_lower
    assert "cutting-edge" in phrases_lower
    assert "was tasked with" in phrases_lower
    assert "proven track record" in phrases_lower
    assert result["sub_scores"]["Human Voice & Active Tone (15%)"] < 100


def test_score_breakdown_explains_each_pillar_and_preserves_keys():
    jd = "Data Analyst with Power BI, SQL, and Python."
    resume = parse_resume_structure(
        """# MEERA IYER
Graphic Designer
meera@example.com | 9876543210 | Bengaluru

## SUMMARY
Spearheaded creative campaigns.

## EXPERIENCE
Designer | MediaCo
01/2023 - Present | Bengaluru
- Created visual assets.
"""
    )
    result = evaluate_resume_against_jd(resume, jd, "Data Analyst")

    expected_pillars = [
        "Keyword & Hard Skills Match (40%)",
        "Role & Headline Alignment (20%)",
        "Quantified Impact & Metrics (15%)",
        "Human Voice & Active Tone (15%)",
        "ATS Parseability & Hygiene (10%)",
    ]
    assert list(result["sub_scores"].keys()) == expected_pillars
    assert list(result["score_breakdown"].keys()) == expected_pillars

    for pillar in expected_pillars:
        info = result["score_breakdown"][pillar]
        assert info["score"] == result["sub_scores"][pillar]
        assert info["points_lost"] == 100 - info["score"]
        assert isinstance(info["what_lost_points"], str) and info["what_lost_points"]
        assert isinstance(info["what_to_fix"], str) and info["what_to_fix"]

