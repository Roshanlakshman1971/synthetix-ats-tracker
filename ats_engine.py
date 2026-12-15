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

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_BASE_PROFILE_PATH = os.environ.get(
    "BASE_PROFILE_PATH",
    os.path.join(BASE_DIR, "base_profile.json"),
)

MAX_BULLETS_PER_ROLE = 5
MIN_BULLETS_PER_ROLE = 3

# Exact Anti-AI Blocklist mandated by the Resume Tailoring Pipeline
ANTI_AI_BLOCKLIST: Tuple[str, ...] = (
    "spearheaded",
    "orchestrated",
    "leveraged",
    "delved",
    "testament to",
    "fostered",
    "pivotal",
    "synergy",
)

TAILORING_SYSTEM_PROMPT = """You are an expert ATS optimization and recruitment-ready resume rewriting engine. Your goal is to align the user's resume to a target job description while eliminating LLM patterns.

1. Triplet Enforcement (Hard Skills to Results)
Every hard skill from the job description must appear within the same bullet point alongside an action verb and a measurable metric (Skill + Action + Outcome).

2. Negative Constraint (Anti-AI Blocklist)
Do not use hyper-generic filler verbs. Blocked list: "spearheaded", "orchestrated", "leveraged", "delved", "testament to", "fostered", "pivotal", "synergy".

3. Structural & Lexical Diversity
Cap bullets at 3-5 per role. Vary sentence length (mix punchy 10-word bullets with 22-word contextual details).

4. Dual-Persona Simulation Gate (Pre-Render Verification)
Before finalizing output, run two validation passes:
- Parser Check: Extract raw JSON entities (titles, dates, tools, metrics). Flag any missing data.
- Hiring Manager Skim Test: Simulate extracting top 3 takeaways from the top half of Page 1. If core requirements are missing, re-order content for immediate visibility.

5. Hallucination Guardrail
Compare output against base profile JSON. Reject rendering and prompt confirmation if proper nouns, tools, or metrics were newly introduced to inflate match scores."""


class PreRenderBlockedError(ValueError):
    """Raised when rendering is rejected by the Hallucination Guardrail pending user confirmation."""

    def __init__(self, message: str, guardrail_report: Optional[Dict[str, Any]] = None):
        super().__init__(message)
        self.guardrail_report = guardrail_report or {}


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
    "synergy": "cross-functional alignment",
    "synergistic": "cross-functional",
    "paradigm": "framework",
    "holistic": "end-to-end",
    "utilized": "Used",
    "leveraging": "using",
    "leveraged": "Used",
    "testament to": "proven by",
    "delved": "Analyzed",
    "fostered": "Built",
    "pivotal": "key",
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

STRONG_ACTION_VERBS = {
    "accelerated", "administered", "analyzed", "architected", "audited", "authored",
    "automated", "built", "centralized", "collaborated", "consolidated", "configured",
    "coordinated", "created", "cut", "delivered", "deployed", "designed", "developed",
    "diagnosed", "directed", "documented", "drove", "eliminated", "engineered",
    "enhanced", "escalated", "established", "executed", "expanded", "forecasted",
    "governed", "guided", "handled", "identified", "implemented", "improved",
    "increased", "integrated", "launched", "led", "lowered", "maintained", "managed",
    "mapped", "migrated", "minimized", "modeled", "monitored", "optimized", "owned",
    "partnered", "planned", "prevented", "prioritized", "produced", "provided",
    "queried", "recognized", "rebuilt", "reduced", "remediated", "resolved", "restored",
    "reviewed", "scaled", "secured", "served", "simplified", "stabilized", "standardized",
    "streamlined", "structured", "supported", "tracked", "trained", "transformed",
    "triaged", "troubleshot", "unified", "upgraded", "used", "validated", "verified",
}

METRIC_EXTRACT_REGEX = re.compile(
    r"(\b\d+(?:\.\d+)?%|\b\d+\+?\s*(?:years?|yrs?|months?|wks?|weeks?|days?|hrs?|hours?|mins?|minutes?|clients?|users?|customers?|tickets?|incidents?|team|members?|engineers?|projects?|SLAs?|x)\b|\bP[1-4](?:/P[1-4])?\b|\bL[1-3](?:/L[1-3])?\b|\bSev[1-4]\b|(?:₹|\$|€|£|USD|INR)\s*\d+(?:[.,]\d+)?[KMBkmb]?)",
    re.IGNORECASE,
)

# Common non-proper-noun capitalized words & resume terms ignored by proper noun drift detection
COMMON_NON_PROPER_WORDS = {
    "a", "an", "and", "as", "at", "by", "for", "from", "in", "into", "of", "on", "or", "the", "to", "via", "with",
    "core", "technical", "support", "identity", "security", "management", "sla", "compliance", "escalation",
    "achievement", "workflow", "optimization", "process", "associate", "senior", "administrator", "analyst",
    "manager", "engineer", "lead", "specialist", "director", "architect", "consultant", "coordinator", "developer",
    "data", "analytics", "incident", "problem", "change", "release", "service", "desk", "level", "agreement",
    "root", "cause", "analysis", "mean", "time", "resolve", "business", "continuity", "role", "based", "access",
    "control", "major", "critical", "high", "priority", "operations", "operational", "global", "enterprise",
    "client", "clients", "remote", "desktop", "operating", "systems", "office", "suites", "environments",
    "professional", "summary", "experience", "skills", "education", "certifications", "courses", "languages",
    "key", "achievements", "competencies", "soft", "hard", "tools", "platforms", "methodologies", "metrics",
    "cloud", "programming", "leadership", "framework", "automation", "reporting", "dashboards", "pipelines",
    "state", "football", "player", "team", "production", "master", "using", "cleaning", "manipulating",
    "fluency", "exploring", "describing", "native", "advanced", "proficient", "intermediate", "present", "current",
    "jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec",
    "january", "february", "march", "april", "june", "july", "august", "september", "october", "november", "december",
    "add", "verified", "metric", "target", "jd", "alignment", "provided", "managed", "served", "streamlined",
    "collaborated", "used", "recognized", "designed", "increased", "developed", "led", "built", "created",
    "reduced", "cut", "improved", "delivered", "implemented", "resolved", "maintained", "automated", "coordinated",
    "experienced", "demonstrated", "results", "proven", "focused", "reliable", "modern", "effective", "direct",
    "natural", "strong", "hands", "detailed", "dedicated", "scalable", "cross", "functional", "end",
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


def load_base_profile(profile_path: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """
    Loads the mapped base profile JSON used as the source of truth by the Hallucination Guardrail.
    """
    path = profile_path or os.environ.get("BASE_PROFILE_PATH") or DEFAULT_BASE_PROFILE_PATH
    if not path or not os.path.exists(path):
        if profile_path:
            raise FileNotFoundError(f"Base profile JSON not found at: {profile_path}")
        return None
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, dict):
        raise ValueError(f"Base profile JSON at {path} must be a JSON object.")
    return data


def build_base_profile_from_parsed_resume(parsed_resume: Dict[str, Any]) -> Dict[str, Any]:
    """
    Constructs an in-memory base profile JSON from a parsed resume when no external
    base profile file is mapped for that candidate.
    """
    sections = parsed_resume.get("sections", {})
    raw_text = parsed_resume.get("raw_text", "")
    exp_entries = _build_raw_experience_entries(sections.get("experience", ""))
    skills_by_cat = _parse_skills_section(sections.get("skills", ""), ats_eval=None, include_matched_only=False)
    verified_metrics = sorted(set(m.strip() for m in METRIC_EXTRACT_REGEX.findall(raw_text) if m.strip()))
    verified_proper_nouns = sorted(_extract_proper_nouns_from_text(raw_text, extra_entities=[
        parsed_resume.get("candidate_name", ""),
        parsed_resume.get("contact", {}).get("location", ""),
        *[e.get("company", "") for e in exp_entries],
        *[e.get("location", "") for e in exp_entries],
    ]))

    return {
        "schema_version": "1.0",
        "source_resume": parsed_resume.get("file_meta", {}).get("filename", "uploaded_resume"),
        "name": parsed_resume.get("candidate_name", "Candidate"),
        "headline": parsed_resume.get("target_headline", ""),
        "contact": parsed_resume.get("contact", {}),
        "summary": sections.get("summary", ""),
        "experience": exp_entries,
        "skills": skills_by_cat,
        "achievements": _extract_clean_lines(sections.get("achievements", "")),
        "education": _extract_clean_lines(sections.get("education", "")),
        "certifications": _extract_clean_lines(sections.get("certifications", "")),
        "languages": sections.get("languages", "").strip(),
        "verified_proper_nouns": verified_proper_nouns,
        "verified_metrics": verified_metrics,
        "raw_text": raw_text,
    }


def resolve_base_profile(
    parsed_resume: Dict[str, Any],
    base_profile: Optional[Dict[str, Any]] = None,
    base_profile_path: Optional[str] = None,
) -> Tuple[Dict[str, Any], str]:
    """
    Resolves the base profile JSON to validate against:
      1. Explicitly passed `base_profile` dict
      2. Explicitly passed `base_profile_path` (or BASE_PROFILE_PATH env var)
      3. Mapped `base_profile.json` if its candidate matches the parsed resume
      4. Derived base profile JSON from the uploaded resume itself
    """
    if base_profile is not None:
        return base_profile, "provided_dict"

    explicit_path = base_profile_path or os.environ.get("BASE_PROFILE_PATH")
    if explicit_path:
        return load_base_profile(explicit_path), os.path.abspath(explicit_path)

    if os.path.exists(DEFAULT_BASE_PROFILE_PATH):
        loaded = load_base_profile(DEFAULT_BASE_PROFILE_PATH)
        if loaded:
            parsed_name = (parsed_resume.get("candidate_name") or "").strip().lower()
            profile_name = (loaded.get("name") or "").strip().lower()
            if not parsed_name or not profile_name or parsed_name == profile_name:
                return loaded, DEFAULT_BASE_PROFILE_PATH

    return build_base_profile_from_parsed_resume(parsed_resume), "derived_from_uploaded_resume"


def _flatten_resume_text(data: Dict[str, Any]) -> str:
    parts: List[str] = [
        str(data.get("name", "")),
        str(data.get("headline", "")),
        str(data.get("contact_line", "")),
        str(data.get("summary", "")),
    ]
    for cat, items in (data.get("core_skills") or data.get("skills") or {}).items():
        if isinstance(items, list):
            parts.append(f"{cat}: {', '.join(str(i) for i in items)}")
        else:
            parts.append(f"{cat}: {items}")
    for exp in data.get("experience") or []:
        parts.append(f"{exp.get('role', '')} | {exp.get('company', '')} | {exp.get('dates', '')} | {exp.get('location', '')}")
        for b in exp.get("bullets") or []:
            parts.append(str(b))
    for key in ("achievements", "education", "certifications"):
        for item in data.get(key) or []:
            parts.append(str(item))
    if data.get("languages"):
        parts.append(str(data["languages"]))
    if data.get("raw_text"):
        parts.append(str(data["raw_text"]))
    return "\n".join(p for p in parts if p)


def _strip_metric_marker(bullet: str) -> str:
    return re.sub(r"\s*\[Add (?:verified )?metric[^\]]*\]", "", bullet, flags=re.IGNORECASE).strip()


def _bullet_has_strong_action_verb(bullet: str) -> bool:
    clean = _strip_metric_marker(re.sub(r"^[-*•\s]+", "", bullet).strip())
    if not clean:
        return False
    # Handle optional bold/colon lead-in label like "Workflow Optimization: Streamlined..."
    if ":" in clean and clean.index(":") < 45:
        after_colon = clean.split(":", 1)[1].strip()
        if after_colon:
            clean = after_colon
    words = re.findall(r"\b[a-zA-Z]+\b", clean.lower())
    if not words:
        return False
    first_word = words[0]
    if first_word in ANTI_AI_BLOCKLIST:
        return False
    return first_word in STRONG_ACTION_VERBS


def _extract_metrics(text: str) -> List[str]:
    clean = _strip_metric_marker(text)
    seen = []
    seen_lower = set()
    for m in METRIC_EXTRACT_REGEX.findall(clean):
        norm = re.sub(r"\s+", " ", m.strip())
        if norm and norm.lower() not in seen_lower:
            seen.append(norm)
            seen_lower.add(norm.lower())
    return seen


def _extract_taxonomy_tools(text: str) -> List[Dict[str, Any]]:
    text_lower = text.lower()
    found = []
    for key, info in SKILL_TAXONOMY.items():
        for alias in info["aliases"]:
            if re.search(r"\b" + re.escape(alias) + r"\b", text_lower):
                found.append({"key": key, "canonical": info["canonical"], "matched_alias": alias})
                break
    return found


def _extract_proper_nouns_from_text(text: str, extra_entities: Optional[List[str]] = None) -> List[str]:
    """
    Extracts candidate proper nouns (named entities, companies, products, capitalized acronyms)
    from text while filtering out common English sentence-initial words and standard resume labels.
    """
    candidates: List[str] = []
    seen_lower = set()

    def _add(token: str) -> None:
        cleaned = token.strip(" ,.;:()[]{}|/\"'–—-")
        if not cleaned or len(cleaned) < 2:
            return
        low = cleaned.lower()
        if low in COMMON_NON_PROPER_WORDS:
            return
        if all(w.lower() in COMMON_NON_PROPER_WORDS for w in re.findall(r"[A-Za-z]+", cleaned)):
            return
        if re.fullmatch(r"\d+(?:[-/]\d+)*", cleaned):
            return
        if low not in seen_lower:
            seen_lower.add(low)
            candidates.append(cleaned)

    for entity in extra_entities or []:
        if entity and entity.strip():
            _add(entity.strip())

    # Scan sentences for mid-sentence capitalized proper nouns / multi-word names and acronyms
    for line in text.splitlines():
        clean_line = _strip_metric_marker(line)
        # Split on sentence boundaries
        sentences = re.split(r"(?<=[.!?])\s+", clean_line)
        for sent in sentences:
            # Remove optional lead-in label before colon (e.g. "Core Technical Support:")
            body = sent.split(":", 1)[1].strip() if (":" in sent and sent.index(":") < 45) else sent.strip()
            if not body:
                continue
            # Match capitalized multi-word entities or single capitalized tokens not at position 0
            for m in re.finditer(r"\b([A-Z][A-Za-z0-9+.#-]*(?:\s+[A-Z][A-Za-z0-9+.#-]*){0,3})\b", body):
                start = m.start()
                token = m.group(1)
                # Skip sentence-initial single Titlecase word unless it's an uppercase acronym (e.g. AWS, SQL)
                if start == 0 and " " not in token and not token.isupper():
                    continue
                # Skip single-word tokens right after punctuation delimiters like "(" or "/" unless uppercase acronym or multi-word
                if start > 0 and body[start - 1] in "(/—–-|" and " " not in token and not token.isupper():
                    if token.lower() in COMMON_NON_PROPER_WORDS:
                        continue
                _add(token)

    return candidates


def audit_anti_ai_blocklist(rewritten_data: Dict[str, Any]) -> Dict[str, Any]:
    """
    Rule 2: Negative Constraint (Anti-AI Blocklist).
    Verifies none of the blocked LLM filler words appear anywhere in the tailored resume.
    """
    full_text = _flatten_resume_text(rewritten_data)
    found = []
    for term in ANTI_AI_BLOCKLIST:
        if re.search(r"\b" + re.escape(term) + r"\b", full_text, re.IGNORECASE):
            found.append(term)
    return {
        "passed": len(found) == 0,
        "blocked_list": list(ANTI_AI_BLOCKLIST),
        "blocked_terms_found": found,
    }


def audit_triplet_enforcement(
    rewritten_data: Dict[str, Any],
    jd_requirements: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """
    Rule 1: Triplet Enforcement (Hard Skills to Results).
    Checks that JD hard skills appear inside experience bullets alongside both
    an active action verb AND a measurable metric (Skill + Action + Outcome).
    """
    bullet_findings = []
    skills_with_triplet = set()
    skills_mentioned_in_bullets = set()
    triplet_compliant_bullets = 0
    total_bullets = 0

    for exp in rewritten_data.get("experience") or []:
        role_label = f"{exp.get('role', '')} @ {exp.get('company', '')}".strip(" @")
        for bullet in exp.get("bullets") or []:
            total_bullets += 1
            b_clean = _strip_metric_marker(bullet)
            b_lower = b_clean.lower()
            matched_skills = []
            for req in jd_requirements:
                if any(re.search(r"\b" + re.escape(a) + r"\b", b_lower) for a in req.get("aliases", [req["key"]])):
                    matched_skills.append(req["canonical"])
                    skills_mentioned_in_bullets.add(req["canonical"])

            has_action = _bullet_has_strong_action_verb(b_clean)
            has_metric = bool(_extract_metrics(b_clean))
            is_triplet = bool(matched_skills) and has_action and has_metric
            if is_triplet:
                triplet_compliant_bullets += 1
                skills_with_triplet.update(matched_skills)

            bullet_findings.append({
                "role": role_label,
                "bullet": bullet,
                "skills": matched_skills,
                "has_action_verb": has_action,
                "has_metric": has_metric,
                "triplet_complete": is_triplet,
            })

    jd_hard_skills = [r["canonical"] for r in jd_requirements if r.get("category") != "Leadership & Soft Skills"]
    skills_missing_triplet = [s for s in jd_hard_skills if s not in skills_with_triplet]
    mentioned_without_triplet = [s for s in sorted(skills_mentioned_in_bullets) if s not in skills_with_triplet]

    return {
        "passed": len(mentioned_without_triplet) == 0 and triplet_compliant_bullets > 0,
        "total_bullets": total_bullets,
        "triplet_compliant_bullets": triplet_compliant_bullets,
        "jd_skills_with_triplet": sorted(skills_with_triplet),
        "jd_skills_mentioned_without_triplet": mentioned_without_triplet,
        "jd_skills_missing_triplet": skills_missing_triplet,
        "bullet_findings": bullet_findings,
    }


def _enforce_bullet_cap(
    experience_entries: List[Dict[str, Any]],
    jd_requirements: List[Dict[str, Any]],
) -> Tuple[List[Dict[str, Any]], int]:
    """
    Rule 3 helper: Caps bullets at MAX_BULLETS_PER_ROLE (5) per role, keeping the
    highest-signal bullets (JD hard skill match + quantified metric) in original order.
    """
    trimmed_count = 0
    aliases = [a for req in jd_requirements for a in req.get("aliases", [req["key"]])]
    for exp in experience_entries:
        bullets = exp.get("bullets") or []
        if len(bullets) <= MAX_BULLETS_PER_ROLE:
            continue
        scored = []
        for idx, b in enumerate(bullets):
            b_clean = _strip_metric_marker(b)
            b_lower = b_clean.lower()
            skill_hits = sum(1 for a in aliases if re.search(r"\b" + re.escape(a) + r"\b", b_lower))
            metric_hit = 1 if _extract_metrics(b_clean) else 0
            action_hit = 1 if _bullet_has_strong_action_verb(b_clean) else 0
            score = (skill_hits * 3) + (metric_hit * 4) + action_hit
            scored.append((score, idx, b))
        top_indices = {idx for _, idx, _ in sorted(scored, key=lambda x: (-x[0], x[1]))[:MAX_BULLETS_PER_ROLE]}
        trimmed_count += len(bullets) - len(top_indices)
        exp["bullets"] = [b for idx, b in enumerate(bullets) if idx in top_indices]
    return experience_entries, trimmed_count


def audit_structural_and_lexical_diversity(rewritten_data: Dict[str, Any]) -> Dict[str, Any]:
    """
    Rule 3: Structural & Lexical Diversity.
    Verifies 3-5 bullets per role and checks sentence-length variation (mix of punchy
    ~10-word bullets with ~22-word contextual details).
    """
    roles_bullet_counts = []
    word_counts = []
    issues = []

    for exp in rewritten_data.get("experience") or []:
        bullets = exp.get("bullets") or []
        count = len(bullets)
        within_range = MIN_BULLETS_PER_ROLE <= count <= MAX_BULLETS_PER_ROLE
        roles_bullet_counts.append({
            "role": exp.get("role", ""),
            "company": exp.get("company", ""),
            "bullet_count": count,
            "within_3_to_5": within_range,
        })
        if count > MAX_BULLETS_PER_ROLE:
            issues.append(f"{exp.get('role', 'Role')} @ {exp.get('company', '')} has {count} bullets (cap is {MAX_BULLETS_PER_ROLE}).")
        elif count < MIN_BULLETS_PER_ROLE:
            issues.append(f"{exp.get('role', 'Role')} @ {exp.get('company', '')} has {count} bullet(s) (recommended 3-5 per role).")

        for b in bullets:
            clean = _strip_metric_marker(b)
            wc = len(re.findall(r"\b\w+(?:[-'/]\w+)*\b", clean))
            word_counts.append(wc)

    min_w = min(word_counts) if word_counts else 0
    max_w = max(word_counts) if word_counts else 0
    spread = max_w - min_w if len(word_counts) >= 2 else 0
    has_punchy_short = any(wc <= 14 for wc in word_counts)
    has_contextual_detail = any(wc >= 18 for wc in word_counts)
    has_length_variation = (spread >= 6) and (has_punchy_short or has_contextual_detail)

    if len(word_counts) >= 2 and not has_length_variation:
        issues.append(
            f"Low bullet length variation (range {min_w}-{max_w} words). Mix punchy ~10-word bullets with ~22-word contextual details."
        )

    all_within_cap = all(r["bullet_count"] <= MAX_BULLETS_PER_ROLE for r in roles_bullet_counts)
    all_within_range = all(r["within_3_to_5"] for r in roles_bullet_counts)

    return {
        "passed": all_within_range and (has_length_variation or len(word_counts) < 2),
        "within_cap": all_within_cap,
        "roles_bullet_counts": roles_bullet_counts,
        "word_counts": word_counts,
        "min_words": min_w,
        "max_words": max_w,
        "word_spread": spread,
        "has_punchy_short": has_punchy_short,
        "has_contextual_detail": has_contextual_detail,
        "has_length_variation": has_length_variation,
        "issues": issues,
    }


def _build_top_half_page1_text(rewritten_data: Dict[str, Any]) -> str:
    """
    Simulates the top half of Page 1: headline + summary + top 2 skill categories
    + most recent role header and first 2 bullets.
    """
    parts = [
        str(rewritten_data.get("headline", "")),
        str(rewritten_data.get("summary", "")),
    ]
    core_skills = rewritten_data.get("core_skills") or {}
    for cat, items in list(core_skills.items())[:2]:
        skill_str = ", ".join(items) if isinstance(items, list) else str(items)
        parts.append(f"{cat}: {skill_str}")

    experience = rewritten_data.get("experience") or []
    if experience:
        top_role = experience[0]
        parts.append(f"{top_role.get('role', '')} | {top_role.get('company', '')}")
        for b in (top_role.get("bullets") or [])[:2]:
            parts.append(str(b))

    return "\n".join(p for p in parts if p)


def _extract_top_3_takeaways(rewritten_data: Dict[str, Any], top_half_text: str, core_reqs: List[Dict[str, Any]]) -> List[str]:
    top_lower = top_half_text.lower()
    matched_top_reqs = [
        req["canonical"]
        for req in core_reqs
        if any(re.search(r"\b" + re.escape(a) + r"\b", top_lower) for a in req.get("aliases", [req["key"]]))
    ]
    top_metrics = _extract_metrics(top_half_text)
    experience = rewritten_data.get("experience") or []
    lead_role = (
        f"{experience[0].get('role', '')} at {experience[0].get('company', '')}".strip()
        if experience
        else (rewritten_data.get("headline") or "Target role")
    )

    takeaway_1 = f"Role Positioning: {rewritten_data.get('headline') or lead_role}"
    takeaway_2 = (
        f"Above-the-Fold Core Skills: {', '.join(matched_top_reqs[:4])}"
        if matched_top_reqs
        else "Above-the-Fold Core Skills: Core JD keywords not yet prominent in Page 1 top half"
    )
    takeaway_3 = (
        f"Immediate Measurable Proof: {', '.join(top_metrics[:3])} (Recent role: {lead_role})"
        if top_metrics
        else f"Immediate Measurable Proof: No quantified metrics visible in Page 1 top half (Recent role: {lead_role})"
    )
    return [takeaway_1, takeaway_2, takeaway_3]


def run_dual_persona_simulation_gate(
    rewritten_data: Dict[str, Any],
    ats_eval: Dict[str, Any],
    jd_text: str,
    target_role_title: str = "",
) -> Dict[str, Any]:
    """
    Rule 4: Dual-Persona Simulation Gate (Pre-Render Verification).
      - Pass 1 (Parser Check): Extract raw JSON entities (titles, dates, tools, metrics) and flag missing data.
      - Pass 2 (Hiring Manager Skim Test): Simulate extracting top 3 takeaways from the top half of Page 1.
        If core grounded requirements are missing above the fold, automatically re-order skills and top-role
        bullets for immediate visibility without fabricating facts.
    """
    # --- PASS 1: PARSER CHECK ---
    experience = rewritten_data.get("experience") or []
    full_text = _flatten_resume_text(rewritten_data)

    titles = [e.get("role", "").strip() for e in experience if e.get("role", "").strip()]
    companies = [e.get("company", "").strip() for e in experience if e.get("company", "").strip()]
    dates = [e.get("dates", "").strip() for e in experience if e.get("dates", "").strip()]

    taxonomy_tools = [t["canonical"] for t in _extract_taxonomy_tools(full_text)]
    listed_skills = [
        str(s).strip()
        for items in (rewritten_data.get("core_skills") or {}).values()
        for s in (items if isinstance(items, list) else [items])
        if str(s).strip()
    ]
    tools = list(dict.fromkeys(taxonomy_tools + listed_skills))
    metrics = _extract_metrics(full_text)

    contact_line = str(rewritten_data.get("contact_line", ""))
    has_email = bool(re.search(r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}", contact_line))
    has_phone = bool(re.search(r"(?:\+?\d{1,3}[\s-]?)?(?:\d{10}|\d{3}[\s-]\d{3}[\s-]\d{4}|\d{5}[\s-]\d{5})", contact_line))

    missing_data_flags: List[str] = []
    if not (rewritten_data.get("name") or "").strip():
        missing_data_flags.append("Missing candidate name.")
    if not has_email:
        missing_data_flags.append("Missing email address in contact line.")
    if not has_phone:
        missing_data_flags.append("Missing phone number in contact line.")
    if not titles:
        missing_data_flags.append("No job titles extracted from Experience section.")
    for idx, exp in enumerate(experience, start=1):
        if not (exp.get("role") or "").strip():
            missing_data_flags.append(f"Experience entry #{idx} is missing a job title.")
        if not (exp.get("company") or "").strip():
            missing_data_flags.append(f"Experience entry #{idx} is missing a company name.")
        if not (exp.get("dates") or "").strip():
            missing_data_flags.append(f"Experience entry #{idx} ({exp.get('role', 'Untitled')}) is missing dates.")
    if not tools:
        missing_data_flags.append("No technical tools or skills extracted.")
    if not metrics:
        missing_data_flags.append("No measurable metrics extracted across experience/summary.")
    if PLACEHOLDER_REGEX.search(full_text):
        missing_data_flags.append("Unfilled placeholder token detected in parsed resume text.")

    parser_check = {
        "passed": len(missing_data_flags) == 0,
        "extracted_entities": {
            "titles": titles,
            "companies": companies,
            "dates": dates,
            "tools": tools,
            "metrics": metrics,
        },
        "missing_data_flags": missing_data_flags,
    }

    # --- PASS 2: HIRING MANAGER SKIM TEST (Top Half of Page 1) ---
    jd_reqs = (ats_eval.get("matched_keywords") or []) + (ats_eval.get("missing_keywords") or [])
    core_reqs = [r for r in jd_reqs if r.get("priority") in ("Critical", "High")][:6] or jd_reqs[:5]

    full_lower = full_text.lower()
    # Grounded core requirements = core JD requirements actually supported somewhere in this candidate's resume
    grounded_core_reqs = [
        r for r in core_reqs
        if any(re.search(r"\b" + re.escape(a) + r"\b", full_lower) for a in r.get("aliases", [r["key"]]))
    ]

    top_half_before = _build_top_half_page1_text(rewritten_data)
    top_before_lower = top_half_before.lower()
    missing_above_fold_before = [
        r for r in grounded_core_reqs
        if not any(re.search(r"\b" + re.escape(a) + r"\b", top_before_lower) for a in r.get("aliases", [r["key"]]))
    ]

    reordered_for_visibility = False
    reorder_actions: List[str] = []

    if missing_above_fold_before or (experience and len(experience[0].get("bullets") or []) >= 3):
        # 1. Re-order core_skills categories and skills inside categories so core JD requirements appear first
        core_skills = rewritten_data.get("core_skills") or {}
        if core_skills:
            core_aliases = [a for r in core_reqs for a in r.get("aliases", [r["key"]])]
            reordered_skills: Dict[str, List[str]] = {}
            scored_cats = []
            for idx, (cat, items) in enumerate(core_skills.items()):
                item_list = list(items) if isinstance(items, list) else [str(items)]
                sorted_items = sorted(
                    item_list,
                    key=lambda s: (
                        -sum(1 for a in core_aliases if re.search(r"\b" + re.escape(a) + r"\b", s.lower())),
                        item_list.index(s),
                    ),
                )
                cat_hits = sum(
                    1 for s in sorted_items
                    if any(re.search(r"\b" + re.escape(a) + r"\b", s.lower()) for a in core_aliases)
                )
                scored_cats.append((cat_hits, idx, cat, sorted_items))
            scored_cats_sorted = sorted(scored_cats, key=lambda x: (-x[0], x[1]))
            for _, _, cat, sorted_items in scored_cats_sorted:
                reordered_skills[cat] = sorted_items

            if list(reordered_skills.keys()) != list(core_skills.keys()) or any(
                reordered_skills[k] != (core_skills[k] if isinstance(core_skills[k], list) else [str(core_skills[k])])
                for k in reordered_skills
            ):
                rewritten_data["core_skills"] = reordered_skills
                reordered_for_visibility = True
                reorder_actions.append("Promoted JD-matched skill categories and tools to the top of Core Skills.")

        # 2. Re-order bullets within the most recent role so bullets covering core JD requirements + metrics appear in top 2
        if experience:
            top_bullets = experience[0].get("bullets") or []
            if len(top_bullets) >= 2:
                core_aliases = [a for r in core_reqs for a in r.get("aliases", [r["key"]])]

                def _bullet_visibility_score(item: Tuple[int, str]) -> Tuple[int, int, int]:
                    idx, b = item
                    b_clean = _strip_metric_marker(b)
                    b_low = b_clean.lower()
                    core_hits = sum(1 for a in core_aliases if re.search(r"\b" + re.escape(a) + r"\b", b_low))
                    has_m = 1 if _extract_metrics(b_clean) else 0
                    return (-(core_hits * 2 + has_m), -has_m, idx)

                reordered_bullets = [b for _, b in sorted(enumerate(top_bullets), key=_bullet_visibility_score)]
                if reordered_bullets != top_bullets:
                    experience[0]["bullets"] = reordered_bullets
                    reordered_for_visibility = True
                    reorder_actions.append(
                        f"Re-ordered bullets in most recent role ({experience[0].get('role', 'Recent Role')}) to surface core JD requirements and metrics above the fold."
                    )

    top_half_after = _build_top_half_page1_text(rewritten_data)
    top_after_lower = top_half_after.lower()
    visible_core_reqs = [
        r["canonical"] for r in core_reqs
        if any(re.search(r"\b" + re.escape(a) + r"\b", top_after_lower) for a in r.get("aliases", [r["key"]]))
    ]
    missing_core_reqs_after = [
        r["canonical"] for r in core_reqs
        if r["canonical"] not in visible_core_reqs
    ]
    grounded_missing_after = [
        r["canonical"] for r in grounded_core_reqs
        if r["canonical"] not in visible_core_reqs
    ]
    top_3_takeaways = _extract_top_3_takeaways(rewritten_data, top_half_after, core_reqs)

    hiring_manager_skim = {
        "passed": len(grounded_missing_after) == 0,
        "top_3_takeaways": top_3_takeaways,
        "visible_core_requirements": visible_core_reqs,
        "missing_core_requirements": missing_core_reqs_after,
        "reordered_for_visibility": reordered_for_visibility,
        "reorder_actions": reorder_actions,
    }

    return {
        "passed": parser_check["passed"] and hiring_manager_skim["passed"],
        "parser_check": parser_check,
        "hiring_manager_skim": hiring_manager_skim,
    }


def run_hallucination_guardrail(
    rewritten_data: Dict[str, Any],
    base_profile: Dict[str, Any],
    target_role_title: str = "",
) -> Dict[str, Any]:
    """
    Rule 5: Hallucination Guardrail.
    Compares rewritten resume output against base profile JSON.
    Flags and blocks rendering if any proper nouns, tools, or metrics were newly
    introduced to inflate match scores.
    """
    base_text = _flatten_resume_text(base_profile)
    base_extra = list(base_profile.get("verified_proper_nouns") or []) + list(base_profile.get("verified_metrics") or [])
    base_combined_lower = (base_text + "\n" + " ".join(str(x) for x in base_extra)).lower()

    # 1. Allowed taxonomy tools & listed skills from base profile
    base_taxonomy_keys = {t["key"] for t in _extract_taxonomy_tools(base_combined_lower)}
    base_skill_tokens = set()
    for items in (base_profile.get("skills") or base_profile.get("core_skills") or {}).values():
        for s in (items if isinstance(items, list) else [items]):
            base_skill_tokens.add(str(s).strip().lower())

    # 2. Allowed metrics from base profile
    base_metrics_raw = set(m.lower() for m in _extract_metrics(base_text))
    for vm in base_profile.get("verified_metrics") or []:
        base_metrics_raw.add(str(vm).strip().lower())
    # Also extract numeric values + units so e.g. "40%" matches "40%"
    base_numbers = set(re.findall(r"\b\d+(?:\.\d+)?%|\b\d+\+|\b\d+(?:\.\d+)?x\b", base_combined_lower))

    # 3. Allowed proper nouns from base profile
    base_proper_nouns_lower = set(p.lower() for p in _extract_proper_nouns_from_text(base_text))
    for vpn in base_profile.get("verified_proper_nouns") or []:
        base_proper_nouns_lower.add(str(vpn).strip().lower())
    for exp in base_profile.get("experience") or []:
        for fld in ("company", "location", "role"):
            if exp.get(fld):
                base_proper_nouns_lower.add(str(exp[fld]).strip().lower())

    # --- CHECK NEWLY INTRODUCED TOOLS ---
    output_full_text = _flatten_resume_text(rewritten_data)
    new_tools: List[str] = []
    seen_tools_lower = set()

    for tool in _extract_taxonomy_tools(output_full_text):
        if tool["key"] not in base_taxonomy_keys:
            # Double-check all aliases against base_combined_lower
            aliases = SKILL_TAXONOMY[tool["key"]]["aliases"]
            if not any(re.search(r"\b" + re.escape(a) + r"\b", base_combined_lower) for a in aliases):
                c_low = tool["canonical"].lower()
                if c_low not in seen_tools_lower:
                    seen_tools_lower.add(c_low)
                    new_tools.append(tool["canonical"])

    # Also check explicit entries in core_skills not present in base_profile
    for items in (rewritten_data.get("core_skills") or {}).values():
        for skill in (items if isinstance(items, list) else [items]):
            s_clean = str(skill).strip()
            s_low = s_clean.lower()
            if not s_clean or s_low in base_skill_tokens or s_low in base_combined_lower:
                continue
            # Check if it corresponds to an already-grounded taxonomy skill (e.g. canonical form of a matched alias)
            matched_grounded_tax = False
            for key in base_taxonomy_keys:
                info = SKILL_TAXONOMY[key]
                if s_low == info["canonical"].lower() or any(a in s_low for a in info["aliases"]):
                    matched_grounded_tax = True
                    break
            if not matched_grounded_tax and s_low not in seen_tools_lower:
                seen_tools_lower.add(s_low)
                new_tools.append(s_clean)

    # --- CHECK NEWLY INTRODUCED METRICS ---
    # Check summary, headline, experience bullets, and achievements
    metric_check_text = "\n".join([
        str(rewritten_data.get("headline", "")),
        str(rewritten_data.get("summary", "")),
        *[str(b) for exp in (rewritten_data.get("experience") or []) for b in (exp.get("bullets") or [])],
        *[str(a) for a in (rewritten_data.get("achievements") or [])],
    ])
    new_metrics: List[str] = []
    seen_metrics_lower = set()
    for metric in _extract_metrics(metric_check_text):
        m_low = metric.lower()
        if m_low in base_metrics_raw or m_low in base_combined_lower:
            continue
        # Check numeric core (e.g. "40%" inside "up to 40%")
        num_tokens = re.findall(r"\b\d+(?:\.\d+)?%|\b\d+\+|\b\d+(?:\.\d+)?x\b", m_low)
        if num_tokens and all(nt in base_numbers for nt in num_tokens):
            continue
        if m_low not in seen_metrics_lower:
            seen_metrics_lower.add(m_low)
            new_metrics.append(metric)

    # --- CHECK NEWLY INTRODUCED PROPER NOUNS ---
    # Build text excluding headline role-title alignment (target_role_title words are expected in headline)
    proper_noun_text = "\n".join([
        str(rewritten_data.get("summary", "")),
        *[
            f"{exp.get('company', '')} | {exp.get('location', '')}\n" + "\n".join(str(b) for b in (exp.get("bullets") or []))
            for exp in (rewritten_data.get("experience") or [])
        ],
        *[str(a) for a in (rewritten_data.get("achievements") or [])],
        *[str(e) for e in (rewritten_data.get("education") or [])],
        *[str(c) for c in (rewritten_data.get("certifications") or [])],
    ])
    extra_output_entities = [
        exp.get("company", "") for exp in (rewritten_data.get("experience") or [])
    ]
    target_role_words_lower = set(re.findall(r"[a-z]+", target_role_title.lower()))
    new_proper_nouns: List[str] = []
    seen_pn_lower = set()

    for pn in _extract_proper_nouns_from_text(proper_noun_text, extra_entities=extra_output_entities):
        pn_low = pn.lower()
        if pn_low in base_proper_nouns_lower:
            continue
        if re.search(r"\b" + re.escape(pn_low) + r"\b", base_combined_lower):
            continue
        # Ignore if all words belong to target_role_title + common words
        pn_words = re.findall(r"[a-z]+", pn_low)
        if pn_words and all(w in COMMON_NON_PROPER_WORDS or w in target_role_words_lower for w in pn_words):
            continue
        # Ignore if it's an alias/canonical of a grounded taxonomy skill already in base profile
        grounded_tax_alias = False
        for key in base_taxonomy_keys:
            info = SKILL_TAXONOMY[key]
            if pn_low in info["canonical"].lower() or any(pn_low == a or pn_low in a for a in info["aliases"]):
                grounded_tax_alias = True
                break
        if grounded_tax_alias:
            continue
        if pn_low not in seen_pn_lower:
            seen_pn_lower.add(pn_low)
            new_proper_nouns.append(pn)

    has_unverified = bool(new_proper_nouns or new_tools or new_metrics)
    reasons = []
    if new_proper_nouns:
        reasons.append(f"new proper noun(s): {', '.join(new_proper_nouns[:8])}")
    if new_tools:
        reasons.append(f"new tool(s)/skill(s): {', '.join(new_tools[:8])}")
    if new_metrics:
        reasons.append(f"new metric(s): {', '.join(new_metrics[:8])}")

    confirmation_prompt = (
        f"Rendering blocked by Hallucination Guardrail — unverified additions detected vs. base profile JSON ({'; '.join(reasons)}). "
        "Please confirm these additions are truthful before rendering."
        if has_unverified
        else ""
    )

    return {
        "passed": not has_unverified,
        "render_blocked": has_unverified,
        "requires_confirmation": has_unverified,
        "new_proper_nouns": new_proper_nouns,
        "new_tools": new_tools,
        "new_metrics": new_metrics,
        "confirmation_prompt": confirmation_prompt,
    }


def run_pre_render_verification_pipeline(
    rewritten_data: Dict[str, Any],
    ats_eval: Dict[str, Any],
    jd_text: str,
    base_profile: Dict[str, Any],
    target_role_title: str = "",
) -> Dict[str, Any]:
    """
    Runs all 5 verification passes of the Resume Tailoring Pipeline before rendering:
      1. Triplet Enforcement (Skill + Action + Outcome)
      2. Negative Constraint (Anti-AI Blocklist)
      3. Structural & Lexical Diversity (3-5 bullets/role + length variation)
      4. Dual-Persona Simulation Gate (Parser Check + Hiring Manager Skim Test with auto-reordering)
      5. Hallucination Guardrail (Base Profile JSON comparison)
    """
    jd_requirements = (ats_eval.get("matched_keywords") or []) + (ats_eval.get("missing_keywords") or [])

    # Enforce 3-5 bullet cap on experience entries
    if rewritten_data.get("experience"):
        _, trimmed = _enforce_bullet_cap(rewritten_data["experience"], jd_requirements)
        if trimmed > 0:
            rewritten_data.setdefault("rewrite_notes", []).append(
                f"Capped role bullets to at most {MAX_BULLETS_PER_ROLE} per role (trimmed {trimmed} lower-signal bullet(s))."
            )

    # Rule 4 runs before final checks so any visibility re-ordering is reflected in final output
    dual_persona_gate = run_dual_persona_simulation_gate(
        rewritten_data,
        ats_eval,
        jd_text,
        target_role_title=target_role_title,
    )
    if dual_persona_gate["hiring_manager_skim"]["reordered_for_visibility"]:
        rewritten_data.setdefault("rewrite_notes", []).extend(
            dual_persona_gate["hiring_manager_skim"]["reorder_actions"]
        )

    triplet_audit = audit_triplet_enforcement(rewritten_data, jd_requirements)
    anti_ai_audit = audit_anti_ai_blocklist(rewritten_data)
    diversity_audit = audit_structural_and_lexical_diversity(rewritten_data)
    hallucination_guardrail = run_hallucination_guardrail(
        rewritten_data,
        base_profile=base_profile,
        target_role_title=target_role_title,
    )

    return {
        "triplet_enforcement": triplet_audit,
        "anti_ai_blocklist": anti_ai_audit,
        "structural_lexical_diversity": diversity_audit,
        "dual_persona_gate": dual_persona_gate,
        "hallucination_guardrail": hallucination_guardrail,
        "render_blocked": hallucination_guardrail["render_blocked"],
        "requires_confirmation": hallucination_guardrail["requires_confirmation"],
        "confirmation_prompt": hallucination_guardrail["confirmation_prompt"],
    }


def rewrite_resume_human_and_ats_optimized(
    parsed_resume: Dict[str, Any],
    ats_eval: Dict[str, Any],
    jd_text: str,
    target_role_title: str = "",
    company_name: str = "",
    gemini_api_key: Optional[str] = None,
    base_profile: Optional[Dict[str, Any]] = None,
    base_profile_path: Optional[str] = None,
    confirm_unverified: bool = False,
) -> Dict[str, Any]:
    """
    Rewrites the candidate's resume using the 5-rule ATS Tailoring Pipeline:
      1. Triplet Enforcement (Skill + Action + Outcome)
      2. Anti-AI Blocklist enforcement
      3. Structural & Lexical Diversity (3-5 bullets per role, varied bullet lengths)
      4. Dual-Persona Simulation Gate (Parser Check + Hiring Manager Page-1 Skim & Auto-Reorder)
      5. Hallucination Guardrail against mapped Base Profile JSON (blocks rendering until confirmed)
    """
    resolved_profile, profile_source = resolve_base_profile(
        parsed_resume,
        base_profile=base_profile,
        base_profile_path=base_profile_path,
    )

    rewritten_data: Optional[Dict[str, Any]] = None

    # Try Gemini API if key is configured
    api_key = gemini_api_key or os.environ.get("GEMINI_API_KEY")
    if api_key:
        try:
            from google import genai
            from google.genai import types

            client = genai.Client(api_key=api_key)
            missing_list = [m["canonical"] for m in ats_eval["missing_keywords"][:12]]
            matched_list = [m["canonical"] for m in ats_eval["matched_keywords"][:15]]

            prompt = f"""Tailor the candidate's resume below to the Target Job Description while strictly obeying all 5 rules in your system instructions.

BASE PROFILE JSON (SOURCE OF TRUTH — DO NOT INTRODUCE UNVERIFIED PROPER NOUNS, TOOLS, OR METRICS):
{json.dumps(resolved_profile, indent=2)}

TARGET ROLE & ATS CONTEXT:
- Target Role Headline: {target_role_title or ats_eval['detected_role_family']}
- Target Company (context only — never list as past employer): {company_name or 'Not specified'}
- Core Matched JD Keywords to highlight in Skill + Action + Outcome triplets: {', '.join(matched_list)}
- Missing JD Keywords (ONLY include if factually supported by Base Profile JSON; otherwise omit so the Hallucination Guardrail is not triggered): {', '.join(missing_list)}

CANDIDATE'S ORIGINAL RESUME:
{parsed_resume['raw_text']}

TARGET JOB DESCRIPTION:
{jd_text}

Return ONLY valid JSON with this exact structure:
{{
  "name": "Candidate Name",
  "headline": "Tailored Role Title | Key Grounded Specializations",
  "contact_line": "Phone | Email | Location | LinkedIn (if present)",
  "summary": "3-4 sentence natural, human-sounding summary tailored to the JD using only verified facts from the Base Profile JSON",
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
        "Punchy 10-word Skill + Action + Outcome bullet",
        "22-word contextual Skill + Action + Outcome bullet with verified metric"
      ]
    }}
  ],
  "achievements": [
    "Concrete achievement bullet 1"
  ],
  "education": [
    "Degree — Institution (Year)"
  ],
  "certifications": [
    "Course or Certification 1"
  ],
  "languages": "Languages line",
  "rewrite_notes": [
    "Specific change made to boost ATS score and recruiter readability"
  ]
}}"""
            response = client.models.generate_content(
                model="gemini-2.5-flash",
                contents=prompt,
                config=types.GenerateContentConfig(
                    system_instruction=TAILORING_SYSTEM_PROMPT,
                    response_mime_type="application/json",
                    temperature=0.3,
                ),
            )
            rewritten_data = json.loads(response.text)
            rewritten_data["engine_used"] = "Gemini 2.5 AI + 5-Rule ATS Tailoring Pipeline"
        except Exception:
            rewritten_data = None

    if rewritten_data is None:
        rewritten_data = _deterministic_human_ats_rewrite(
            parsed_resume,
            ats_eval,
            jd_text,
            target_role_title,
            company_name,
        )

    # Run all 5 Pre-Render Verification Gates
    verification_gate = run_pre_render_verification_pipeline(
        rewritten_data=rewritten_data,
        ats_eval=ats_eval,
        jd_text=jd_text,
        base_profile=resolved_profile,
        target_role_title=target_role_title,
    )

    rewritten_data["base_profile_source"] = profile_source
    rewritten_data["verification_gate"] = verification_gate
    rewritten_data["hallucination_confirmed"] = bool(confirm_unverified)

    if verification_gate["render_blocked"] and not confirm_unverified:
        rewritten_data["render_blocked"] = True
        rewritten_data["requires_confirmation"] = True
        rewritten_data["render_status"] = "BLOCKED_PENDING_CONFIRMATION"
        rewritten_data["markdown_text"] = ""
    else:
        rewritten_data["render_blocked"] = False
        rewritten_data["requires_confirmation"] = False
        rewritten_data["render_status"] = (
            "APPROVED_WITH_USER_CONFIRMATION"
            if verification_gate["render_blocked"] and confirm_unverified
            else "APPROVED"
        )
        rewritten_data["markdown_text"] = render_structured_resume_to_markdown(
            rewritten_data,
            allow_unconfirmed=confirm_unverified,
        )

    return rewritten_data


def _clean_human_text(text: str) -> str:
    """
    Replaces unfilled placeholders with a clear user marker (never inventing numbers)
    and strips all Anti-AI blocklist terms and robotic clichés in favor of direct human verbs.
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
    return bool(METRIC_EXTRACT_REGEX.search(_strip_metric_marker(text)))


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


def _parse_skills_section(
    raw_skills: str,
    ats_eval: Optional[Dict[str, Any]] = None,
    include_matched_only: bool = True,
) -> Dict[str, List[str]]:
    """
    Builds core_skills strictly from the candidate's verified Skills section plus
    grounded matched JD keywords (never fabricating unverified missing skills).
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

    if ats_eval and include_matched_only:
        existing_lower = {item.lower() for items in skills_by_cat.values() for item in items}
        grounded_jd_reqs = ats_eval.get("matched_keywords", [])
        jd_additions = []
        for req in grounded_jd_reqs:
            canonical = req["canonical"]
            c_lower = canonical.lower()
            aliases = req.get("aliases", [req["key"]])
            if not any(c_lower in ex or ex in c_lower or any(a == ex for a in aliases) for ex in existing_lower):
                jd_additions.append(canonical)
                existing_lower.add(c_lower)

        if jd_additions:
            skills_by_cat["Verified JD Core Competencies"] = jd_additions

    if not skills_by_cat:
        matched = (ats_eval or {}).get("matched_keywords", [])
        skills_by_cat["Core Competencies"] = [r["canonical"] for r in matched] or ["Domain Expertise"]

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
    Works for ANY uploaded resume using only verified candidate facts:
    - Preserves real employers, dates, education, achievements, certifications, and languages.
    - Eliminates all Anti-AI blocklist terms and replaces unfilled placeholders with clear markers.
    - Caps bullets at 3-5 per role.
    - Never fabricates missing JD tools, proper nouns, or metrics (surfaces missing JD skills
      separately in `suggested_missing_keywords` so the Hallucination Guardrail is respected).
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

    # Only surface grounded/matched JD keywords in headline & summary (never fabricate unverified tools)
    matched_reqs = ats_eval.get("matched_keywords", [])
    missing_reqs = ats_eval.get("missing_keywords", [])
    top_grounded_canonicals = [r["canonical"] for r in matched_reqs[:4]]
    focus_keywords = ", ".join(top_grounded_canonicals) if top_grounded_canonicals else "core operational and technical delivery"

    headline = f"{effective_title} | {' | '.join(top_grounded_canonicals[:3])}" if top_grounded_canonicals else effective_title

    sections = parsed_resume.get("sections", {})
    raw_summary = sections.get("summary", "").strip()
    if raw_summary:
        summary = _clean_human_text(raw_summary)
    else:
        summary = (
            f"{effective_title} with hands-on experience in {focus_keywords}. "
            f"[Add metric: e.g., years of experience and key measurable outcome]"
        )

    skills_by_cat = _parse_skills_section(sections.get("skills", ""), ats_eval, include_matched_only=True)
    experience_entries = _build_human_experience_entries(
        sections.get("experience", ""),
        ats_eval,
        effective_title,
    )

    education_list = _extract_clean_lines(sections.get("education", ""))
    cert_list = _extract_clean_lines(sections.get("certifications", ""))
    achievements_list = [_clean_human_text(a) for a in _extract_clean_lines(sections.get("achievements", ""))]
    languages_line = sections.get("languages", "").strip()

    suggested_missing = [r["canonical"] for r in missing_reqs]
    rewrite_notes = [
        "Built experience, skills, education, achievements, and certifications strictly from verified candidate facts without fabricating employers, tools, or metrics.",
        f"Aligned headline and summary to '{effective_title}' for {ats_eval['ats_profile']['platform']}.",
        "Removed all Anti-AI blocklist terms and passive phrasing in favor of direct XYZ action verbs.",
        "Marked bullets lacking measurable outcomes or containing unfilled placeholders so you can insert verified numbers.",
        "Ran Dual-Persona Simulation Gate (Parser Check + Hiring Manager Page-1 Skim Test) and Hallucination Guardrail.",
    ]
    if suggested_missing:
        rewrite_notes.append(
            f"Unverified JD gaps NOT auto-injected (add manually only if truthful): {', '.join(suggested_missing[:6])}."
        )

    return {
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
        "suggested_missing_keywords": suggested_missing,
        "rewrite_notes": rewrite_notes,
        "engine_used": "5-Rule Human-Voice XYZ + Enterprise ATS Optimizer",
    }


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


def _build_raw_experience_entries(raw_exp: str, fallback_title: str = "") -> List[Dict[str, Any]]:
    """
    Parses the raw Experience section into structured roles without rewriting bullets.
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
            role = parts[0] if len(parts) >= 1 else fallback_title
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
                    "role": fallback_title,
                    "company": "Professional Experience",
                    "dates": "",
                    "location": "",
                    "bullets": [],
                }
            current["bullets"].append(clean)

    if current:
        entries.append(current)

    return entries


def _build_human_experience_entries(
    raw_exp: str,
    ats_eval: Dict[str, Any],
    effective_title: str,
) -> List[Dict[str, Any]]:
    """
    Parses the candidate's extracted Experience section into structured roles and rewrites
    each bullet in clean human-voice XYZ style without inventing metrics or hardcoding employers.
    """
    entries = _build_raw_experience_entries(raw_exp, fallback_title=effective_title)
    for entry in entries:
        entry["bullets"] = [_rewrite_bullet_human_xyz(b) for b in entry.get("bullets", [])]
    return entries


def render_structured_resume_to_markdown(
    data: Dict[str, Any],
    allow_unconfirmed: bool = False,
) -> str:
    """
    Renders the structured rewritten resume dict into clean, single-column ATS Markdown text.
    Refuses rendering if the Hallucination Guardrail blocked the output and the user has not
    explicitly confirmed the unverified additions.
    """
    if data.get("render_blocked") and not (allow_unconfirmed or data.get("hallucination_confirmed")):
        guardrail = (data.get("verification_gate") or {}).get("hallucination_guardrail") or {}
        prompt = guardrail.get("confirmation_prompt") or (
            "Rendering blocked by Hallucination Guardrail pending user confirmation."
        )
        raise PreRenderBlockedError(prompt, guardrail_report=guardrail)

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
