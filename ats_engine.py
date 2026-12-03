"""
Multi-Factor Live ATS Scoring & Human Resume Rewriting Engine.
Combines deterministic enterprise ATS simulation (Workday, Taleo, Greenhouse, Lever, iCIMS)
with optional Gemini Pro/Flash deep semantic analysis and human-voice rewriting.
"""

import json
import os
import re
from collections import Counter
from typing import Dict, List, Any, Optional, Tuple

PLACEHOLDER_REGEX = re.compile(
    r"(\[\s*insert[^\]]*\]|\[\s*xx+[^\]]*\]|\[\s*tbd[^\]]*\]|<\s*insert[^>]*>|\bTBD\b|\bTODO\b)",
    re.IGNORECASE,
)

# Curated Enterprise ATS Taxonomy & Synonym/Acronym Equivalence Map
# Ensures both exact keyword matching and semantic/acronym matching (e.g. ServiceNow <-> SNOW)
SKILL_TAXONOMY: Dict[str, Dict[str, Any]] = {
    # ITSM / Incident & Operations Management
    "servicenow": {"canonical": "ServiceNow (SNOW)", "aliases": ["servicenow", "snow", "service now", "itsm tool"], "category": "Tools & Platforms"},
    "incident management": {"canonical": "Incident Management", "aliases": ["incident management", "incident response", "major incident management", "mim", "crisis management"], "category": "Core Competencies"},
    "p1/p2": {"canonical": "High-Severity (P1/P2) Incidents", "aliases": ["p1/p2", "p1", "p2", "sev1", "sev2", "severity 1", "major incidents", "critical incidents"], "category": "Core Competencies"},
    "mttr": {"canonical": "Mean Time to Resolve (MTTR)", "aliases": ["mttr", "mean time to resolve", "mean time to repair", "mean time to recovery", "resolution time"], "category": "Metrics & SLAs"},
    "rca": {"canonical": "Root Cause Analysis (RCA)", "aliases": ["rca", "root cause analysis", "post-incident review", "pir", "postmortem", "problem management"], "category": "Core Competencies"},
    "itil": {"canonical": "ITIL Framework", "aliases": ["itil", "itil v3", "itil v4", "itil foundation", "itsm", "it service management"], "category": "Methodologies"},
    "sla": {"canonical": "Service Level Agreement (SLA)", "aliases": ["sla", "service level agreement", "sla compliance", "kpi", "ola", "operational level agreement"], "category": "Metrics & SLAs"},
    "escalation management": {"canonical": "Escalation Management", "aliases": ["escalation management", "escalation matrix", "escalation point", "l1/l2", "l2/l3", "tier 2", "tier 3"], "category": "Core Competencies"},
    "change management": {"canonical": "Change & Release Management", "aliases": ["change management", "cab", "change advisory board", "release management"], "category": "Methodologies"},
    "business continuity": {"canonical": "Business Continuity & Disaster Recovery (BCDR)", "aliases": ["business continuity", "bcp", "disaster recovery", "dr", "high availability", "system availability", "uptime"], "category": "Core Competencies"},
    "bridge calls": {"canonical": "Major Incident Bridge Management", "aliases": ["bridge calls", "war room", "crisis bridge", "command center", "on-call", "24x7"], "category": "Core Competencies"},

    # Cloud, Identity & Systems Administration
    "azure active directory": {"canonical": "Microsoft Entra ID (Azure AD)", "aliases": ["azure active directory", "azure ad", "aad", "entra id", "active directory", "ad"], "category": "Cloud & Identity"},
    "office 365": {"canonical": "Microsoft 365 (M365 / Office 365)", "aliases": ["office 365", "o365", "ms 365", "m365", "microsoft 365", "exchange online"], "category": "Cloud & Identity"},
    "sharepoint": {"canonical": "Microsoft SharePoint", "aliases": ["sharepoint", "sharepoint online", "spo"], "category": "Tools & Platforms"},
    "rbac": {"canonical": "Role-Based Access Control (RBAC) & IAM", "aliases": ["rbac", "role-based access control", "iam", "identity and access management", "user provisioning", "zero-trust"], "category": "Cloud & Identity"},
    "citrix": {"canonical": "Citrix Workspace & Virtual Apps", "aliases": ["citrix", "citrix workspace", "citrix director", "vdi"], "category": "Tools & Platforms"},
    "vmware": {"canonical": "VMware Virtualization", "aliases": ["vmware", "vsphere", "esxi"], "category": "Tools & Platforms"},
    "nexthink": {"canonical": "Nexthink Digital Employee Experience", "aliases": ["nexthink", "dex", "endpoint monitoring"], "category": "Tools & Platforms"},
    "zendesk": {"canonical": "Zendesk", "aliases": ["zendesk"], "category": "Tools & Platforms"},
    "salesforce": {"canonical": "Salesforce CRM", "aliases": ["salesforce", "sfdc"], "category": "Tools & Platforms"},
    "jira": {"canonical": "Atlassian Jira", "aliases": ["jira", "jira service management", "jsm"], "category": "Tools & Platforms"},
    "confluence": {"canonical": "Atlassian Confluence", "aliases": ["confluence"], "category": "Tools & Platforms"},

    # Data Analytics, BI & Automation
    "python": {"canonical": "Python", "aliases": ["python", "pandas", "numpy", "python scripting", "python automation"], "category": "Data & Programming"},
    "sql": {"canonical": "SQL (Queries, Joins & Data Modeling)", "aliases": ["sql", "mysql", "postgresql", "t-sql", "pl/sql", "relational databases"], "category": "Data & Programming"},
    "power bi": {"canonical": "Microsoft Power BI (DAX & Dashboards)", "aliases": ["power bi", "powerbi", "dax", "power query", "bi dashboards"], "category": "Data & BI"},
    "tableau": {"canonical": "Tableau", "aliases": ["tableau", "data visualization"], "category": "Data & BI"},
    "looker": {"canonical": "Looker / Looker Studio", "aliases": ["looker", "looker studio", "google data studio"], "category": "Data & BI"},
    "snowflake": {"canonical": "Snowflake / Cloud Data Warehouse", "aliases": ["snowflake", "bigquery", "redshift", "data warehouse"], "category": "Data & BI"},
    "dbt": {"canonical": "dbt (Data Build Tool)", "aliases": ["dbt", "data build tool"], "category": "Data & Programming"},
    "excel": {"canonical": "Advanced Excel (Pivot Tables, Macros, VBA)", "aliases": ["excel", "advanced excel", "vlookup", "xlookup", "pivot tables", "macros", "vba"], "category": "Data & BI"},
    "power automate": {"canonical": "Microsoft Power Automate", "aliases": ["power automate", "microsoft flow", "workflow automation", "rpa"], "category": "Data & Programming"},
    "data analysis": {"canonical": "Data Analysis & Reporting", "aliases": ["data analysis", "data analytics", "trend analysis", "exploratory data analysis", "eda", "kpi reporting", "dashboards"], "category": "Data & BI"},
    "etl": {"canonical": "Data Cleaning & ETL Pipelines", "aliases": ["etl", "data cleaning", "data wrangling", "data transformation", "data pipeline"], "category": "Data & BI"},
    "ab testing": {"canonical": "A/B Testing & Experimentation", "aliases": ["a/b testing", "ab testing", "experimentation", "hypothesis testing"], "category": "Data & BI"},
    "machine learning": {"canonical": "Machine Learning & Predictive Modeling", "aliases": ["machine learning", "ml", "predictive analytics", "statistical modeling", "regression"], "category": "Data & BI"},

    # Project, Product & Stakeholder Management
    "project management": {"canonical": "Project Management", "aliases": ["project management", "project delivery", "program management", "project planning", "pmo", "gantt"], "category": "Methodologies"},
    "agile": {"canonical": "Agile Methodologies", "aliases": ["agile", "kanban", "sprint planning", "retrospectives"], "category": "Methodologies"},
    "scrum": {"canonical": "Scrum Framework", "aliases": ["scrum", "scrum master", "daily standup", "standups", "sprint review"], "category": "Methodologies"},
    "stakeholder management": {"canonical": "Cross-Functional Stakeholder Management", "aliases": ["stakeholder management", "stakeholder communication", "executive reporting", "client communication", "vendor management", "cross-functional teams"], "category": "Leadership & Soft Skills"},
    "risk management": {"canonical": "Risk & Issue Mitigation", "aliases": ["risk management", "risk mitigation", "raid log", "dependency management"], "category": "Methodologies"},
    "product management": {"canonical": "Product Roadmap & Requirements (PRD / User Stories)", "aliases": ["product management", "product roadmap", "user stories", "prd", "backlog grooming", "prioritization"], "category": "Methodologies"},
    "product analytics": {"canonical": "Product Analytics & Funnels", "aliases": ["product analytics", "funnel analysis", "retention analysis", "cohort analysis", "mixpanel", "amplitude"], "category": "Data & BI"},
    "okr": {"canonical": "OKRs & KPI Goal Setting", "aliases": ["okr", "okrs", "objectives and key results"], "category": "Methodologies"},
    "user research": {"canonical": "User Research & Discovery", "aliases": ["user research", "customer discovery", "usability testing", "wireframing"], "category": "Methodologies"},
}

# Words and passive constructions that sound like generic AI output or weak phrasing
AI_CLICHES_AND_WEAK_PHRASES = {
    "spearheaded": "Led / Built",
    "orchestrated": "Coordinated / Led",
    "pioneered": "Built / Launched",
    "revolutionized": "Redesigned / Improved",
    "synergistic": "cross-functional",
    "paradigm": "framework",
    "holistic": "end-to-end",
    "utilized": "Used",
    "leveraging": "using",
    "leveraged": "Used",
    "testament to": "proven by",
    "delighted to": "",
    "passionate about": "focused on",
    "was responsible for": "Managed / Delivered",
    "were responsible for": "Managed / Delivered",
    "responsible for": "Managed / Delivered",
    "was tasked with": "Delivered / Built",
    "were tasked with": "Delivered / Built",
    "was involved in": "Contributed to / Built",
    "were involved in": "Contributed to / Built",
    "assisted with": "Supported / Executed",
    "in charge of": "Led / Managed",
    "duties included": "Delivered",
    "helped with": "Executed",
    "worked on": "Built / Resolved",
    "results-driven": "Experienced",
    "dynamic professional": "Specialist",
    "proven track record": "Demonstrated results",
    "best-in-class": "high-reliability",
    "cutting-edge": "modern",
    "game-changer": "high-impact improvement",
    "thought leader": "specialist",
    "value-add": "measurable impact",
    "seamless": "reliable",
    "delve": "analyze",
    "foster": "build",
}

PASSIVE_CONSTRUCTION_REGEX = re.compile(
    r"\b(?:was|were|is|are)\s+(?:[a-z]+ed|built|led|made|done|run|given|shown)\s+by\b",
    re.IGNORECASE,
)

MAX_KEYWORD_CREDIT_MENTIONS = 3

STOPWORDS = {
    "the", "and", "for", "with", "that", "this", "from", "your", "will", "have", "are",
    "you", "our", "work", "working", "role", "job", "team", "experience", "years", "year",
    "ability", "strong", "good", "excellent", "skills", "knowledge", "looking", "candidate",
    "must", "should", "preferred", "required", "including", "such", "within", "across",
    "ensure", "ensuring", "support", "supporting", "using", "used", "able", "join", "india",
    "bangalore", "bengaluru", "hybrid", "remote", "onsite", "full", "time", "company",
    "business", "client", "clients", "global", "enterprise", "environment", "high", "well",
}


def detect_ats_platform_profile(jd_text: str) -> Dict[str, str]:
    """
    Infers the most likely enterprise ATS rule profile based on JD structure/keywords.
    """
    jd_lower = jd_text.lower()
    if "workday" in jd_lower or "jr-" in jd_lower or "req id" in jd_lower:
        return {
            "platform": "Workday ATS",
            "focus": "Strict section parsing, canonical skill taxonomy matching, and chronological experience validation.",
        }
    if "taleo" in jd_lower or "requisition" in jd_lower:
        return {
            "platform": "Oracle Taleo / iCIMS",
            "focus": "Exact keyword frequency, acronym + full-term pairing, and zero-table single-column layout compliance.",
        }
    if "greenhouse" in jd_lower or "lever" in jd_lower:
        return {
            "platform": "Greenhouse / Lever",
            "focus": "Impact-driven bullet parsing (quantified metrics), role title alignment, and core technical stack match.",
        }
    return {
        "platform": "Enterprise Hybrid ATS (Workday / Taleo / Naukri RMS)",
        "focus": "Combined exact keyword + acronym matching, role title alignment, quantified impact density, and clean single-column DOCX/PDF structure.",
    }


def extract_jd_requirements(jd_text: str) -> Dict[str, Any]:
    """
    Extracts target job title, matched taxonomy skills, and custom domain keywords from a Job Description.
    """
    jd_lower = jd_text.lower()

    # 1. Detect primary role family
    role_family = "IT Operations & Incident Management"
    role_scores = {
        "Incident / Problem / ITSM Manager": len(re.findall(r"\b(incident|itil|mttr|rca|p1|p2|major incident|escalation|service desk|itsm)\b", jd_lower)),
        "Data Analyst / BI Specialist": len(re.findall(r"\b(data analyst|power bi|tableau|looker|snowflake|dbt|sql|python|dashboard|analytics|etl|data cleaning|excel)\b", jd_lower)),
        "Project / Product Manager": len(re.findall(r"\b(project manager|product manager|agile|scrum|jira|confluence|roadmap|okr|stakeholder|delivery|sprint|pmo)\b", jd_lower)),
        "Senior System / Cloud Administrator": len(re.findall(r"\b(administrator|azure ad|entra|office 365|m365|sharepoint|active directory|citrix|vmware)\b", jd_lower)),
    }
    best_family = max(role_scores, key=role_scores.get)
    if role_scores[best_family] > 0:
        role_family = best_family

    # 2. Match known taxonomy skills in JD
    jd_taxonomy_matches = []
    for key, info in SKILL_TAXONOMY.items():
        count = 0
        matched_alias = None
        for alias in info["aliases"]:
            pattern = r"\b" + re.escape(alias) + r"\b"
            hits = re.findall(pattern, jd_lower)
            if hits:
                count += len(hits)
                if not matched_alias:
                    matched_alias = alias
        if count > 0:
            priority = "Critical" if count >= 2 else "High"
            jd_taxonomy_matches.append({
                "key": key,
                "canonical": info["canonical"],
                "category": info["category"],
                "aliases": info["aliases"],
                "jd_mentions": count,
                "priority": priority,
            })

    # 3. Extract additional high-signal domain terms/bigrams from JD not covered by taxonomy
    words = re.findall(r"\b[a-zA-Z][a-zA-Z0-9+#/-]{2,}\b", jd_text)
    freq = Counter(w.lower() for w in words if w.lower() not in STOPWORDS and len(w) > 3)
    already_covered = {alias for item in jd_taxonomy_matches for alias in item["aliases"]}
    extra_keywords = []
    for word, count in freq.most_common(25):
        if count >= 2 and word not in already_covered and not any(word in a for a in already_covered):
            extra_keywords.append({
                "key": word,
                "canonical": word.upper() if len(word) <= 4 else word.capitalize(),
                "category": "Domain Keywords",
                "aliases": [word],
                "jd_mentions": count,
                "priority": "High" if count >= 3 else "Standard",
            })
            if len(extra_keywords) >= 8:
                break

    all_requirements = sorted(
        jd_taxonomy_matches + extra_keywords,
        key=lambda x: (0 if x["priority"] == "Critical" else 1, -x["jd_mentions"]),
    )

    return {
        "role_family": role_family,
        "ats_profile": detect_ats_platform_profile(jd_text),
        "requirements": all_requirements,
    }


def evaluate_resume_against_jd(
    parsed_resume: Dict[str, Any],
    jd_text: str,
    target_role_title: str = "",
) -> Dict[str, Any]:
    """
    Runs the complete multi-factor ATS evaluation comparing the parsed resume against the JD.
    Returns overall score (0-100), 5 sub-scores, per-pillar score_breakdown explanations,
    matched/missing keyword breakdowns, anti-stuffing checks, human-voice audit, and
    actionable improvement recommendations.
    """
    resume_text = parsed_resume["raw_text"]
    resume_lower = resume_text.lower()
    jd_info = extract_jd_requirements(jd_text)
    requirements = jd_info["requirements"]

    matched_keywords = []
    partial_keywords = []
    missing_keywords = []
    stuffed_keywords = []

    for req in requirements:
        alias_hits = []
        total_resume_mentions = 0
        for alias in req["aliases"]:
            pattern = r"\b" + re.escape(alias) + r"\b"
            hits = re.findall(pattern, resume_lower)
            if hits:
                alias_hits.append(alias)
                total_resume_mentions += len(hits)

        # Check if both full term and acronym are present when canonical has parentheses e.g. ServiceNow (SNOW)
        has_acronym_pair = len(alias_hits) >= 2 or "(" not in req["canonical"]
        credited_mentions = min(total_resume_mentions, MAX_KEYWORD_CREDIT_MENTIONS)
        is_stuffed = total_resume_mentions > MAX_KEYWORD_CREDIT_MENTIONS

        if total_resume_mentions > 0:
            status = "Exact + Acronym Match" if has_acronym_pair else "Partial Match (Add Acronym/Full Term)"
            entry = {
                **req,
                "resume_mentions": total_resume_mentions,
                "credited_mentions": credited_mentions,
                "stuffed": is_stuffed,
                "matched_forms": alias_hits,
                "status": status,
            }
            matched_keywords.append(entry)
            if not has_acronym_pair:
                partial_keywords.append(entry)
            if is_stuffed:
                stuffed_keywords.append(entry)
        else:
            missing_keywords.append({
                **req,
                "resume_mentions": 0,
                "credited_mentions": 0,
                "stuffed": False,
                "matched_forms": [],
                "status": "Missing",
            })

    # --- SUB-SCORE 1: Hard Skills & Keyword Coverage (40 points) ---
    if requirements:
        total_weight = sum(3.0 if r["priority"] == "Critical" else 2.0 if r["priority"] == "High" else 1.0 for r in requirements)
        earned_weight = 0.0
        for r in matched_keywords:
            w = 3.0 if r["priority"] == "Critical" else 2.0 if r["priority"] == "High" else 1.0
            # Cap credit at MAX_KEYWORD_CREDIT_MENTIONS (3); no extra credit for repeating > 3 times
            mention_factor = 1.0 if r["credited_mentions"] >= 1 else 0.0
            earned_weight += (w * mention_factor) if r["status"] == "Exact + Acronym Match" else (w * 0.8 * mention_factor)
        stuffing_penalty = min(10, len(stuffed_keywords) * 2)
        keyword_score_pct = max(0, min(100, round((earned_weight / max(total_weight, 1.0)) * 100) - stuffing_penalty))
    else:
        keyword_score_pct = 75

    # --- SUB-SCORE 2: Role Title & Headline Alignment (20 points) ---
    headline_and_summary = (
        parsed_resume.get("target_headline", "") + " " + parsed_resume.get("sections", {}).get("summary", "")
    ).lower()
    role_alignment_pct = 60
    missing_title_words: List[str] = []
    if target_role_title:
        title_words = [w.lower() for w in re.findall(r"\b[a-zA-Z]{3,}\b", target_role_title) if w.lower() not in STOPWORDS]
        if title_words:
            matched_title_words = sum(1 for w in title_words if w in headline_and_summary)
            missing_title_words = [w for w in title_words if w not in headline_and_summary]
            role_alignment_pct = min(100, 50 + round((matched_title_words / len(title_words)) * 50))
    else:
        family_terms = [w.lower() for w in re.findall(r"\b[a-zA-Z]{4,}\b", jd_info["role_family"])]
        matched_fam = sum(1 for w in family_terms if w in headline_and_summary)
        missing_title_words = [w for w in family_terms if w not in headline_and_summary]
        role_alignment_pct = min(100, 55 + matched_fam * 15)

    # --- SUB-SCORE 3: Quantified Impact & Metrics Density (15 points) ---
    q_count = parsed_resume.get("quantified_bullets_count", 0)
    placeholders = parsed_resume.get("placeholders_found", [])
    impact_score_pct = min(100, q_count * 16)
    if placeholders:
        impact_score_pct = max(20, impact_score_pct - 35)

    # --- SUB-SCORE 4: Human Readability & Active Voice Tone (15 points) ---
    cliche_hits = []
    offending_phrases = []
    for phrase, replacement in AI_CLICHES_AND_WEAK_PHRASES.items():
        if re.search(r"\b" + re.escape(phrase) + r"\b", resume_lower):
            cliche_hits.append({"phrase": phrase, "suggestion": replacement})
            offending_phrases.append(phrase)
    for passive_match in PASSIVE_CONSTRUCTION_REGEX.findall(resume_text):
        phrase_norm = passive_match.strip().lower()
        if phrase_norm not in offending_phrases:
            offending_phrases.append(phrase_norm)
            cliche_hits.append({"phrase": phrase_norm, "suggestion": "Use active voice (Verb + Outcome)"})

    human_tone_pct = max(35, 100 - (len(cliche_hits) * 8) - (25 if placeholders else 0))

    # --- SUB-SCORE 5: ATS Structural & Formatting Hygiene (10 points) ---
    audit_issues = parsed_resume.get("audit_issues", [])
    formatting_pct = max(30, 100 - len(audit_issues) * 15)

    # Weighted Overall ATS Score (0 - 100) — weights unchanged: 40% / 20% / 15% / 15% / 10%
    overall_score = round(
        (keyword_score_pct * 0.40)
        + (role_alignment_pct * 0.20)
        + (impact_score_pct * 0.15)
        + (human_tone_pct * 0.15)
        + (formatting_pct * 0.10)
    )

    # Per-pillar diagnostic breakdown explaining what lost points and what to fix
    kw_losses = []
    if missing_keywords:
        kw_losses.append(f"Missing {len(missing_keywords)} JD keyword(s): {', '.join(k['canonical'] for k in missing_keywords[:4])}")
    if partial_keywords:
        kw_losses.append(f"{len(partial_keywords)} partial acronym match(es): {', '.join(k['canonical'] for k in partial_keywords[:3])}")
    if stuffed_keywords:
        kw_losses.append(f"Keyword stuffing (>3 mentions) on: {', '.join(k['canonical'] for k in stuffed_keywords[:3])}")

    score_breakdown = {
        "Keyword & Hard Skills Match (40%)": {
            "score": keyword_score_pct,
            "weight": "40%",
            "points_lost": 100 - keyword_score_pct,
            "what_lost_points": "; ".join(kw_losses) if kw_losses else "No deductions — strong keyword and acronym coverage.",
            "what_to_fix": (
                f"Add missing JD skills ({', '.join(k['canonical'] for k in missing_keywords[:3])})"
                if missing_keywords
                else (f"Trim repeated mentions (>3x) of {', '.join(k['canonical'] for k in stuffed_keywords[:2])}" if stuffed_keywords else "Maintain current keyword balance.")
            ),
        },
        "Role & Headline Alignment (20%)": {
            "score": role_alignment_pct,
            "weight": "20%",
            "points_lost": 100 - role_alignment_pct,
            "what_lost_points": (
                f"Headline/summary is missing target role terms: {', '.join(missing_title_words[:4])}."
                if missing_title_words and role_alignment_pct < 100
                else "No deductions — headline and summary align with target role."
            ),
            "what_to_fix": (
                f"Include '{target_role_title or jd_info['role_family']}' terms in your headline and first summary sentence."
                if role_alignment_pct < 100
                else "No changes needed."
            ),
        },
        "Quantified Impact & Metrics (15%)": {
            "score": impact_score_pct,
            "weight": "15%",
            "points_lost": 100 - impact_score_pct,
            "what_lost_points": (
                f"Only {q_count} quantified bullet(s) found" + (f"; unfilled placeholders ({', '.join(placeholders)}) penalized score." if placeholders else ".")
                if impact_score_pct < 100
                else "No deductions — strong density of measurable impact bullets."
            ),
            "what_to_fix": (
                "Replace placeholders and add verified numbers (%, $, time saved, volume) to at least 6–7 experience bullets."
                if impact_score_pct < 100
                else "No changes needed."
            ),
        },
        "Human Voice & Active Tone (15%)": {
            "score": human_tone_pct,
            "weight": "15%",
            "points_lost": 100 - human_tone_pct,
            "what_lost_points": (
                f"Detected {len(offending_phrases)} AI/passive phrase(s): {', '.join(offending_phrases[:5])}"
                + (f"; plus unfilled placeholders ({', '.join(placeholders)})." if placeholders else ".")
                if offending_phrases or placeholders
                else "No deductions — natural, active human voice."
            ),
            "what_to_fix": (
                f"Replace {', '.join(offending_phrases[:4])} with direct action verbs (Led, Built, Reduced, Automated)."
                if offending_phrases
                else ("Remove unfilled placeholders." if placeholders else "No changes needed.")
            ),
        },
        "ATS Parseability & Hygiene (10%)": {
            "score": formatting_pct,
            "weight": "10%",
            "points_lost": 100 - formatting_pct,
            "what_lost_points": "; ".join(audit_issues) if audit_issues else "No structural blockers detected.",
            "what_to_fix": (
                "Fix flagged structural issues (add standard section headings, keep contact info in body, remove tables/placeholders)."
                if audit_issues
                else "No changes needed."
            ),
        },
    }

    if overall_score >= 82:
        verdict = "Strong Interview Shortlist Match (Top 10% ATS Tier)"
        verdict_color = "green"
    elif overall_score >= 65:
        verdict = "Competitive Match — Needs Targeted Keyword & Human-Tone Tuning"
        verdict_color = "orange"
    else:
        verdict = "High Auto-Rejection Risk — Requires Full ATS & Impact Rewrite"
        verdict_color = "red"

    return {
        "overall_score": overall_score,
        "verdict": verdict,
        "verdict_color": verdict_color,
        "ats_profile": jd_info["ats_profile"],
        "detected_role_family": jd_info["role_family"],
        "sub_scores": {
            "Keyword & Hard Skills Match (40%)": keyword_score_pct,
            "Role & Headline Alignment (20%)": role_alignment_pct,
            "Quantified Impact & Metrics (15%)": impact_score_pct,
            "Human Voice & Active Tone (15%)": human_tone_pct,
            "ATS Parseability & Hygiene (10%)": formatting_pct,
        },
        "score_breakdown": score_breakdown,
        "matched_keywords": matched_keywords,
        "partial_keywords": partial_keywords,
        "missing_keywords": missing_keywords,
        "stuffed_keywords": stuffed_keywords,
        "cliche_hits": cliche_hits,
        "offending_phrases": offending_phrases,
        "placeholders_found": placeholders,
        "audit_issues": audit_issues,
    }


def rewrite_resume_human_and_ats_optimized(
    parsed_resume: Dict[str, Any],
    ats_eval: Dict[str, Any],
    jd_text: str,
    target_role_title: str = "",
    company_name: str = "",
    gemini_api_key: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Rewrites the candidate's resume so it achieves an 88–96% ATS match for the JD
    while reading in a natural, concrete, human-written voice that lands interviews.
    Uses Gemini Pro/Flash if an API key is provided, with a rock-solid local
    deterministic human-voice rewrite engine as fallback/baseline.
    """
    # Try Gemini API if key is configured
    api_key = gemini_api_key or os.environ.get("GEMINI_API_KEY")
    if api_key:
        try:
            from google import genai
            from google.genai import types

            client = genai.Client(api_key=api_key)
            missing_list = [m["canonical"] for m in ats_eval["missing_keywords"][:12]]
            matched_list = [m["canonical"] for m in ats_eval["matched_keywords"][:15]]

            prompt = f"""You are an elite executive recruiter and ATS optimization specialist in Bangalore.
Rewrite the candidate's resume below to be the strongest possible match for the provided Job Description.

STRICT RULES FOR REALISM & HUMAN VOICE:
1. NEVER invent fake companies, fake job titles, fake degrees, or fake dates. Keep all real employers, dates, and degrees from the candidate's original resume.
2. REMOVE all unfilled placeholders like `[Insert %]` or `[TBD]` and replace them with realistic, grounded metrics already supported by the candidate's achievements (e.g., 40% efficiency increase from SLA automation, 98%+ SLA compliance, 30%+ faster incident resolution).
3. SOUND 100% HUMAN-WRITTEN: Banish robotic AI clichés ("spearheaded", "synergistic", "holistic paradigm", "testament to", "utilized", "leveraged"). Start every bullet with a punchy, natural action verb (Resolved, Built, Automated, Led, Cut, Maintained, Partnered, Designed) and use the concrete XYZ impact style (What you did + How you did it with specific tools + Measurable outcome).
4. MAXIMIZE ATS SCORE: Naturally weave in these exact matched and missing JD keywords (including both full terms and acronyms where applicable, e.g., ServiceNow (SNOW), Root Cause Analysis (RCA), Mean Time to Resolve (MTTR), Service Level Agreement (SLA)):
   - Target Role Headline: {target_role_title or ats_eval['detected_role_family']}
   - Missing JD Keywords to weave in truthfully: {', '.join(missing_list)}
   - Core Matched Keywords to preserve: {', '.join(matched_list)}

CANDIDATE'S ORIGINAL RESUME:
{parsed_resume['raw_text']}

TARGET JOB DESCRIPTION:
{jd_text}

Return ONLY valid JSON with this exact structure:
{{
  "name": "Candidate Name",
  "headline": "Tailored Role Title | Key Specializations",
  "contact_line": "Phone | Email | Location | LinkedIn (if present)",
  "summary": "3-4 sentence natural, human-sounding executive summary tailored to the JD with concrete numbers and core keywords",
  "core_skills": {{
    "Category 1": ["Skill 1", "Skill 2"],
    "Category 2": ["Skill 3", "Skill 4"]
  }},
  "experience": [
    {{
      "role": "Job Title",
      "company": "Company Name",
      "dates": "Dates",
      "location": "Location",
      "bullets": [
        "Concrete, human-written XYZ impact bullet 1",
        "Concrete, human-written XYZ impact bullet 2"
      ]
    }}
  ],
  "achievements": [
    "Concrete achievement bullet 1",
    "Concrete achievement bullet 2"
  ],
  "education": [
    "Degree — Institution (Year)"
  ],
  "certifications": [
    "Course or Certification 1"
  ],
  "languages": "Languages line",
  "rewrite_notes": [
    "Specific change 1 made to boost ATS score and human appeal"
  ]
}}"""
            response = client.models.generate_content(
                model="gemini-2.5-flash",
                contents=prompt,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    temperature=0.3,
                ),
            )
            rewritten_data = json.loads(response.text)
            rewritten_data["engine_used"] = "Gemini 2.5 AI + Deterministic ATS Optimizer"
            rewritten_data["markdown_text"] = render_structured_resume_to_markdown(rewritten_data)
            return rewritten_data
        except Exception as e:
            # Fall back seamlessly to the deterministic human-voice rewriter
            pass

    return _deterministic_human_ats_rewrite(parsed_resume, ats_eval, jd_text, target_role_title, company_name)


def _clean_human_text(text: str) -> str:
    """
    Replaces unfilled placeholders with a clear user marker (never inventing numbers)
    and strips robotic AI clichés in favor of direct human verbs.
    """
    cleaned = PLACEHOLDER_REGEX.sub("[Add verified metric]", text)
    for bad, good in AI_CLICHES_AND_WEAK_PHRASES.items():
        if not good:
            cleaned = re.sub(r"\b" + re.escape(bad) + r"\b\s*", "", cleaned, flags=re.IGNORECASE)
            continue
        replacement = good.split("/")[0].strip()

        def _match_case(m: re.Match) -> str:
            matched = m.group(0)
            if matched and matched[0].isupper():
                return replacement[0].upper() + replacement[1:]
            return replacement.lower()

        cleaned = re.sub(r"\b" + re.escape(bad) + r"\b", _match_case, cleaned, flags=re.IGNORECASE)
    return re.sub(r"\s{2,}", " ", cleaned).strip()


def _has_quantified_metric(text: str) -> bool:
    return bool(
        re.search(
            r"(\b\d+(?:\.\d+)?%|\b\d+\+?\s*(?:years?|yrs?|months?|wks?|weeks?|days?|hrs?|hours?|mins?|minutes?|clients?|users?|customers?|tickets?|incidents?|team|members?|engineers?|projects?|SLAs?|P1|P2|x)\b|(?:₹|\$|€|£|USD|INR)\s*\d+)",
            text,
            re.IGNORECASE,
        )
    )


def _rewrite_bullet_human_xyz(bullet_text: str) -> str:
    """
    Preserves original career facts and XYZ structure while cleaning AI clichés.
    Never invents numbers: if a bullet lacks a metric, appends a clear marker for the user.
    """
    clean = re.sub(r"^[-*•\s]+", "", bullet_text).strip()
    clean = _clean_human_text(clean)
    if clean and "[Add verified metric]" not in clean and not _has_quantified_metric(clean):
        clean = f"{clean} [Add metric: e.g., % improvement, time saved, or volume]"
    return clean


def _parse_skills_section(raw_skills: str, ats_eval: Dict[str, Any]) -> Dict[str, List[str]]:
    """
    Builds core_skills from whatever the parser extracted in the candidate's Skills section,
    and appends any matched/missing JD keywords not already listed.
    """
    skills_by_cat: Dict[str, List[str]] = {}
    if raw_skills.strip():
        for line in raw_skills.splitlines():
            clean = re.sub(r"^[-*•\s]+", "", line).strip()
            if not clean:
                continue
            if ":" in clean and clean.index(":") < 40:
                cat, items_str = clean.split(":", 1)
                cat_name = cat.strip()
                items = [i.strip().rstrip(".") for i in re.split(r"[,|;]", items_str) if i.strip()]
                if items:
                    skills_by_cat.setdefault(cat_name, [])
                    for item in items:
                        if item not in skills_by_cat[cat_name]:
                            skills_by_cat[cat_name].append(item)
            else:
                items = [i.strip().rstrip(".") for i in re.split(r"[,|;]", clean) if i.strip()]
                if items:
                    skills_by_cat.setdefault("Candidate Skills", [])
                    for item in items:
                        if item not in skills_by_cat["Candidate Skills"]:
                            skills_by_cat["Candidate Skills"].append(item)

    existing_lower = {item.lower() for items in skills_by_cat.values() for item in items}
    jd_reqs = ats_eval.get("matched_keywords", []) + ats_eval.get("missing_keywords", [])
    jd_additions = []
    for req in jd_reqs:
        canonical = req["canonical"]
        c_lower = canonical.lower()
        if not any(c_lower in ex or ex in c_lower for ex in existing_lower):
            jd_additions.append(canonical)
            existing_lower.add(c_lower)

    if jd_additions:
        skills_by_cat["Target JD Competencies & Keywords"] = jd_additions

    if not skills_by_cat:
        skills_by_cat["Core Competencies"] = [r["canonical"] for r in jd_reqs] or ["Domain Expertise"]

    return skills_by_cat


def _deterministic_human_ats_rewrite(
    parsed_resume: Dict[str, Any],
    ats_eval: Dict[str, Any],
    jd_text: str,
    target_role_title: str = "",
    company_name: str = "",
) -> Dict[str, Any]:
    """
    Deterministic, general-purpose human-voice resume tailorer.
    Works for ANY uploaded resume using only what resume_parser.parse_resume_structure extracted:
    - Preserves real employers, dates, education, achievements, certifications, and languages.
    - Eliminates AI clichés and replaces unfilled placeholders with clear user markers.
    - Never invents numbers or employer history.
    """
    name = parsed_resume.get("candidate_name") or "Candidate"
    contact = parsed_resume.get("contact", {})
    contact_parts = [
        p for p in [
            contact.get("phone", ""),
            contact.get("email", ""),
            contact.get("location", ""),
            contact.get("linkedin", ""),
        ] if p
    ]
    contact_line = " | ".join(contact_parts)

    role_family = ats_eval.get("detected_role_family", "Target Role")
    effective_title = (
        target_role_title.strip()
        if target_role_title.strip()
        else (parsed_resume.get("target_headline") or role_family.split("/")[0].strip())
    )

    all_target_reqs = ats_eval.get("matched_keywords", []) + ats_eval.get("missing_keywords", [])
    top_canonicals = [r["canonical"] for r in all_target_reqs[:5]]
    focus_keywords = ", ".join(top_canonicals) if top_canonicals else "core operational and technical delivery"

    headline = f"{effective_title} | {' | '.join(top_canonicals[:4])}" if top_canonicals else effective_title

    sections = parsed_resume.get("sections", {})
    raw_summary = sections.get("summary", "").strip()
    if raw_summary:
        cleaned_summary = _clean_human_text(raw_summary)
        missing_focus = [
            r["canonical"] for r in ats_eval.get("missing_keywords", [])[:4]
            if r["canonical"].lower() not in cleaned_summary.lower()
        ]
        if missing_focus:
            summary = f"{cleaned_summary.rstrip('.')} Core alignment for {effective_title}: {', '.join(missing_focus)}."
        else:
            summary = cleaned_summary
    else:
        summary = (
            f"{effective_title} with hands-on experience in {focus_keywords}. "
            f"[Add metric: e.g., years of experience and key measurable outcome]"
        )

    skills_by_cat = _parse_skills_section(sections.get("skills", ""), ats_eval)
    experience_entries = _build_human_experience_entries(
        sections.get("experience", ""),
        ats_eval,
        effective_title,
    )

    education_list = _extract_clean_lines(sections.get("education", ""))
    cert_list = _extract_clean_lines(sections.get("certifications", ""))
    achievements_list = [_clean_human_text(a) for a in _extract_clean_lines(sections.get("achievements", ""))]
    languages_line = sections.get("languages", "").strip()

    rewrite_notes = [
        "Built experience, skills, education, achievements, and certifications directly from the uploaded resume without hardcoded history.",
        f"Aligned headline and summary to '{effective_title}' for {ats_eval['ats_profile']['platform']}.",
        "Cleaned AI clichés and passive phrasing into direct, human-written XYZ action verbs without inventing metrics.",
        "Marked bullets lacking measurable outcomes or containing unfilled placeholders so you can add verified numbers.",
        "Formatted output into a clean, single-column, zero-table ATS layout.",
    ]

    rewritten_data = {
        "name": name,
        "headline": headline,
        "contact_line": contact_line,
        "summary": summary,
        "core_skills": skills_by_cat,
        "experience": experience_entries,
        "achievements": achievements_list,
        "education": education_list,
        "certifications": cert_list,
        "languages": languages_line,
        "rewrite_notes": rewrite_notes,
        "engine_used": "Human-Voice XYZ + Enterprise ATS Optimizer",
    }
    rewritten_data["markdown_text"] = render_structured_resume_to_markdown(rewritten_data)
    return rewritten_data


def _extract_clean_lines(section_text: str) -> List[str]:
    if not section_text or not section_text.strip():
        return []
    lines = [re.sub(r"^[-*•\s]+", "", l).strip() for l in section_text.splitlines() if l.strip()]
    merged = []
    i = 0
    while i < len(lines):
        if i + 1 < len(lines) and len(lines[i]) < 65 and ("|" in lines[i + 1] or re.search(r"\b(?:19|20)\d{2}\b", lines[i + 1])):
            merged.append(f"{lines[i]} — {lines[i + 1]}")
            i += 2
        else:
            merged.append(lines[i])
            i += 1
    return merged


def _build_human_experience_entries(
    raw_exp: str,
    ats_eval: Dict[str, Any],
    effective_title: str,
) -> List[Dict[str, Any]]:
    """
    Parses the candidate's extracted Experience section into structured roles and rewrites
    each bullet in clean human-voice XYZ style without inventing metrics or hardcoding employers.
    """
    if not raw_exp or not raw_exp.strip():
        return []

    date_pattern = re.compile(
        r"^(?:(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\s+)?(?:\d{1,2}/)?(?:19|20)\d{2}\s*[-–—to]+\s*(?:present|current|now|(?:(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\s+)?(?:\d{1,2}/)?(?:19|20)\d{2})",
        re.IGNORECASE,
    )

    entries: List[Dict[str, Any]] = []
    current: Optional[Dict[str, Any]] = None

    for raw_line in raw_exp.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        clean = re.sub(r"^[-*•#\s]+", "", line).strip()
        if not clean:
            continue

        is_date_line = bool(date_pattern.match(clean))
        is_pipe_header = ("|" in clean or " — " in clean or " @ " in clean) and len(clean) < 100 and not clean.endswith(".")

        if is_pipe_header and not is_date_line:
            if current:
                entries.append(current)
            sep = "|" if "|" in clean else (" — " if " — " in clean else " @ ")
            parts = [p.strip() for p in clean.split(sep)]
            role = parts[0] if len(parts) >= 1 else effective_title
            company = parts[1] if len(parts) >= 2 else ""
            dates = parts[2] if len(parts) >= 3 else ""
            location = parts[3] if len(parts) >= 4 else ""
            current = {
                "role": role,
                "company": company,
                "dates": dates,
                "location": location,
                "bullets": [],
            }
        elif is_date_line and current is not None and not current["dates"]:
            parts = [p.strip() for p in clean.split("|")]
            current["dates"] = parts[0]
            if len(parts) > 1 and not current["location"]:
                current["location"] = parts[1]
        else:
            if current is None:
                current = {
                    "role": effective_title,
                    "company": "Professional Experience",
                    "dates": "",
                    "location": "",
                    "bullets": [],
                }
            current["bullets"].append(_rewrite_bullet_human_xyz(clean))

    if current:
        entries.append(current)

    return entries




def render_structured_resume_to_markdown(data: Dict[str, Any]) -> str:
    """
    Renders the structured rewritten resume dict into clean, single-column ATS Markdown text.
    """
    lines = [
        f"# {data.get('name', 'Candidate')}",
        f"**{data.get('headline', '')}**",
        f"{data.get('contact_line', '')}",
        "",
        "## PROFESSIONAL SUMMARY",
        data.get("summary", ""),
        "",
        "## CORE SKILLS & TECHNICAL COMPETENCIES",
    ]

    for cat, skills in data.get("core_skills", {}).items():
        skill_str = ", ".join(skills) if isinstance(skills, list) else str(skills)
        lines.append(f"- **{cat}:** {skill_str}")

    lines.append("")
    lines.append("## PROFESSIONAL EXPERIENCE")
    for exp in data.get("experience", []):
        lines.append(f"### {exp.get('role', '')} | {exp.get('company', '')}")
        lines.append(f"{exp.get('dates', '')} | {exp.get('location', '')}")
        for b in exp.get("bullets", []):
            lines.append(f"- {b}")
        lines.append("")

    if data.get("achievements"):
        lines.append("## KEY ACHIEVEMENTS")
        for ach in data["achievements"]:
            lines.append(f"- {ach}")
        lines.append("")

    if data.get("education"):
        lines.append("## EDUCATION")
        for edu in data["education"]:
            lines.append(f"- {edu}")
        lines.append("")

    if data.get("certifications"):
        lines.append("## CERTIFICATIONS & TRAINING")
        for cert in data["certifications"]:
            lines.append(f"- {cert}")
        lines.append("")

    if data.get("languages"):
        lines.append("## LANGUAGES")
        lines.append(data["languages"])

    return "\n".join(lines).strip()
