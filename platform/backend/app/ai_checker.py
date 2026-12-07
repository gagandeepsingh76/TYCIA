import json
import os
import re
from typing import Any, Dict, List, Optional

import httpx

from .models import Article, KnowledgeFact

TYCIA_CANONICAL_TERMS = [
    ("unnati", "Unnati"),
    ("1000 and you", "1000 and You"),
    ("digital mountains", "Digital Mountains"),
    ("pathshala", "Pathshala"),
    ("better life prison school", "Better Life Prison School"),
    ("project unlearn", "Project Unlearn"),
    ("kunji", "Kunji"),
    ("second chance fellowship", "Second Chance Fellowship"),
    ("india against corona", "India Against Corona"),
    ("tycia foundation", "TYCIA Foundation"),
]

COMMON_TYPOS = {
    "teh": "the",
    "recieve": "receive",
    "seperate": "separate",
    "occured": "occurred",
    "untill": "until",
    "definately": "definitely",
    "goverment": "government",
    "enviroment": "environment",
    "orginization": "organization",
    "childrens": "children",
    "literacy rate is": None,
}

SENSITIVE_CONTEXT_RE = re.compile(
    r"\b(inmate|prisoner|convict|undertrial|juvenile|minor|victim|survivor|girl student|child)\s+"
    r"(?:named|called)?\s*([A-Z][a-z]{2,}\s+[A-Z][a-z]{2,})\b"
)
PHONE_RE = re.compile(r"(?:\+91[\-\s]?)?[6-9]\d{9}\b")
EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
AADHAAR_RE = re.compile(r"\b\d{4}[\s-]?\d{4}[\s-]?\d{4}\b")
NUMBER_CLAIM_RE = re.compile(r"\b\d+(?:[.,]\d+)?\s*(?:%|percent|crore|lakh|lakhs|thousand|students|inmates|schools|villages|women|children|years?)\b", re.I)
URL_RE = re.compile(r"https?://[^\s\)]+")


def _word_count(text: str) -> int:
    return len(re.findall(r"\b\w+\b", text or ""))


def _score_formatting(article: Article) -> Dict[str, Any]:
    score = 20
    issues: List[str] = []
    passed_checks: List[str] = []
    body = article.body_markdown or ""
    words = _word_count(body)

    if len((article.title or "").strip()) < 15:
        score -= 4
        issues.append("Headline is too short (< 15 chars). Make it descriptive and clear.")
    else:
        passed_checks.append("Headline length is clear and descriptive.")

    headings = re.findall(r"^#{2,3}\s+.+$", body, re.M)
    if len(headings) < 2:
        score -= 5
        issues.append("Add at least 2 subheadings (##) to break the story into scannable sections.")
    else:
        passed_checks.append(f"Structured with {len(headings)} clear subheadings.")

    if words < 250:
        score -= 6
        issues.append(f"Article body is only {words} words. Aim for at least 350+ words for meaningful depth.")
    else:
        passed_checks.append(f"Substantive article length ({words} words).")

    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", body) if p.strip() and not p.strip().startswith("#")]
    long_paras = [p for p in paragraphs if _word_count(p) > 130]
    if long_paras:
        score -= 3
        issues.append(f"{len(long_paras)} paragraph(s) exceed 130 words. Split long blocks for mobile readability.")
    elif paragraphs:
        passed_checks.append("Paragraph lengths are concise and reader-friendly.")

    has_lists_or_table = bool(re.search(r"^\s*(?:[-*]|\d+\.)\s+", body, re.M)) or bool(article.impact_table_json)
    if not has_lists_or_table:
        score -= 3
        issues.append("Include at least one bulleted/numbered list or Impact Table for easy scanning.")
    else:
        passed_checks.append("Includes structured bullet points or impact table.")

    if (article.cover_image_url or "").strip() and not (article.cover_image_alt or "").strip():
        score -= 2
        issues.append("Cover image is missing descriptive alt/caption text.")
    elif (article.cover_image_url or "").strip():
        passed_checks.append("Cover image includes accessible caption/alt text.")

    return {
        "score": max(0, score),
        "maxScore": 20,
        "wordCount": words,
        "headingCount": len(headings),
        "issues": issues,
        "passedChecks": passed_checks,
    }


def _score_language(article: Article) -> Dict[str, Any]:
    score = 20
    issues: List[str] = []
    passed_checks: List[str] = []
    combined = f"{article.title or ''}\n{article.subtitle or ''}\n{article.direct_answer or ''}\n{article.body_markdown or ''}"

    found_typos = []
    for bad, good in COMMON_TYPOS.items():
        if good and re.search(rf"\b{re.escape(bad)}\b", combined, re.I):
            found_typos.append(f"'{bad}' -> '{good}'")
    if found_typos:
        score -= min(8, 3 * len(found_typos))
        issues.append("Possible spelling/typo issues: " + ", ".join(found_typos))
    else:
        passed_checks.append("No common spelling or typo errors detected.")

    if "  " in (article.body_markdown or ""):
        score -= 1
        issues.append("Minor formatting: extra double spaces found in text.")

    casing_warnings = []
    for lower_term, canonical in TYCIA_CANONICAL_TERMS:
        for match in re.finditer(re.escape(lower_term), combined, re.I):
            if match.group(0) != canonical:
                casing_warnings.append(f"'{match.group(0)}' should be '{canonical}'")
                break
    if casing_warnings:
        score -= min(6, 2 * len(casing_warnings))
        issues.append("TYCIA brand/program capitalization check: " + "; ".join(casing_warnings))
    else:
        passed_checks.append("TYCIA program names follow official capitalization standards.")

    sentences = [s.strip() for s in re.split(r"[.!?]+", article.body_markdown or "") if len(s.strip()) > 3]
    avg_len = round(sum(_word_count(s) for s in sentences) / max(1, len(sentences)), 1)
    if avg_len > 28:
        score -= 3
        issues.append(f"Average sentence length is {avg_len} words. Shorten complex sentences for clarity.")
    else:
        passed_checks.append(f"Readable average sentence length ({avg_len} words).")

    return {
        "score": max(0, score),
        "maxScore": 20,
        "avgSentenceWords": avg_len,
        "issues": issues,
        "passedChecks": passed_checks,
    }


def _score_fact_check(article: Article, vault_facts: List[KnowledgeFact]) -> Dict[str, Any]:
    score = 20
    issues: List[str] = []
    blockers: List[str] = []
    verified_claims: List[str] = []
    combined = f"{article.title or ''}\n{article.direct_answer or ''}\n{article.body_markdown or ''}"
    combined_lower = combined.lower()

    # Cross-check against TYCIA Verified Knowledge Vault
    matched_vault = []
    for fact in vault_facts:
        prog_lower = fact.program_name.lower()
        if prog_lower in combined_lower or fact.pillar.lower() == (article.pillar or "").lower():
            matched_vault.append(fact)
            # Flag specific founding year mismatch if "founded in YYYY" appears
            if fact.fact_key == "founding_year":
                year_matches = re.findall(r"(?:founded|established|started)\s+(?:in\s+)?(\d{4})", combined_lower)
                for yr in year_matches:
                    if yr != fact.verified_value.strip():
                        score -= 8
                        blockers.append(
                            f"Fact conflict with TYCIA Vault: Draft says founded in {yr}, "
                            f"but official record is {fact.verified_value}."
                        )
                    else:
                        verified_claims.append(f"Verified TYCIA founding year ({yr}) against Knowledge Vault.")

    if matched_vault and not blockers:
        verified_claims.append(
            f"Cross-referenced against {len(matched_vault)} verified record(s) in TYCIA Knowledge Vault."
        )

    # Check numeric / statistical claims vs provided sources
    numeric_claims = NUMBER_CLAIM_RE.findall(combined)
    sources = article.sources_json or []
    inline_urls = URL_RE.findall(article.body_markdown or "")
    total_sources = len(sources) + len(inline_urls)

    if numeric_claims and total_sources == 0:
        score -= 7
        blockers.append(
            f"Draft includes {len(numeric_claims)} statistical/numeric claim(s) (e.g., '{numeric_claims[0]}') "
            "but lists 0 reference links. Add at least 1 credible source link."
        )
    elif numeric_claims:
        verified_claims.append(
            f"{len(numeric_claims)} numeric/impact mention(s) backed by {total_sources} cited source(s)."
        )
    elif total_sources == 0:
        score -= 3
        issues.append("Consider adding at least 1 supporting reference link (program page or external report).")
    else:
        verified_claims.append(f"{total_sources} reference link(s) attached for reader & AI verification.")

    return {
        "score": max(0, score),
        "maxScore": 20,
        "numericClaimsCount": len(numeric_claims),
        "sourcesCount": total_sources,
        "verifiedClaims": verified_claims,
        "issues": issues,
        "blockers": blockers,
    }


def _score_privacy(article: Article) -> Dict[str, Any]:
    score = 20
    blockers: List[str] = []
    issues: List[str] = []
    passed_checks: List[str] = []
    combined = f"{article.title or ''}\n{article.subtitle or ''}\n{article.direct_answer or ''}\n{article.body_markdown or ''}"

    if not article.beneficiary_consent_confirmed:
        score -= 8
        blockers.append(
            "Beneficiary Consent & Anonymization Checkbox is not confirmed. "
            "Mandatory for TYCIA Education, Prison Reform & Youth stories."
        )
    else:
        passed_checks.append("Author confirmed beneficiary photo/story consent.")

    phones = PHONE_RE.findall(combined)
    if phones:
        score -= 8
        blockers.append(
            f"Privacy Blocker: Detected phone number ({phones[0]}) in article text. "
            "Remove personal phone numbers (use official TYCIA helpline only if intended)."
        )

    aadhaar_hits = AADHAAR_RE.findall(combined)
    if aadhaar_hits:
        score -= 10
        blockers.append("Privacy Blocker: Detected 12-digit ID/Aadhaar-like number. Remove immediately.")

    emails = [e for e in EMAIL_RE.findall(combined) if not e.lower().endswith("@tyciafoundation.org")]
    if emails:
        score -= 5
        issues.append(f"Personal email address detected ({emails[0]}). Verify consent or replace with official contact.")

    sensitive_names = SENSITIVE_CONTEXT_RE.findall(combined)
    if sensitive_names:
        sample = f"{sensitive_names[0][0]} {sensitive_names[0][1]}"
        score -= 6
        blockers.append(
            f"Beneficiary Safety Alert: Possible full name near sensitive context ('{sample}'). "
            "Use a pseudonym or first name + disclaimer (e.g., '*Name changed to protect privacy')."
        )

    if not blockers and not issues:
        passed_checks.append("No exposed phone numbers, personal IDs, or unmasked beneficiary names detected.")

    return {
        "score": max(0, score),
        "maxScore": 20,
        "blockers": blockers,
        "issues": issues,
        "passedChecks": passed_checks,
    }


def _score_aeo(article: Article) -> Dict[str, Any]:
    score = 20
    issues: List[str] = []
    passed_checks: List[str] = []

    da_words = _word_count(article.direct_answer or "")
    if da_words == 0:
        score -= 7
        issues.append("Missing 40–60 word Direct Answer summary (essential for ChatGPT/Perplexity/Google AI citations).")
    elif da_words < 30 or da_words > 80:
        score -= 3
        issues.append(f"Direct Answer is {da_words} words; ideal range for AI extraction is 40–60 words.")
    else:
        passed_checks.append(f"Optimal Direct Answer length ({da_words} words) for AI extraction.")

    faqs = article.faqs_json or []
    valid_faqs = [f for f in faqs if (f.get("question") or "").strip() and (f.get("answer") or "").strip()]
    if len(valid_faqs) < 2:
        score -= 6
        issues.append("Add at least 2–3 structured FAQ Q&A pairs so AI engines can extract direct answers.")
    else:
        passed_checks.append(f"Includes {len(valid_faqs)} structured FAQ Q&A pairs (auto-emits FAQPage JSON-LD).")

    headings = re.findall(r"^#{2,3}\s+(.+)$", article.body_markdown or "", re.M)
    question_headings = [h for h in headings if "?" in h or h.lower().startswith(("how ", "what ", "why ", "who ", "where "))]
    if not question_headings:
        score -= 4
        issues.append("Frame at least 1 subheading as a natural question (e.g., '## How Does Unnati Support Girls in STEM?').")
    else:
        passed_checks.append(f"{len(question_headings)} question-style subheading(s) aligned with conversational AI queries.")

    if not (article.tags_json or []):
        score -= 3
        issues.append("Add 2–4 topic tags for Entity & Program Graph linking.")
    else:
        passed_checks.append(f"Tagged with {len(article.tags_json)} entity/topic tags.")

    return {
        "score": max(0, score),
        "maxScore": 20,
        "directAnswerWords": da_words,
        "faqCount": len(valid_faqs),
        "issues": issues,
        "passedChecks": passed_checks,
    }


async def _run_gemini_enrichment(article: Article, vault_facts: List[KnowledgeFact]) -> Optional[Dict[str, Any]]:
    api_key = (os.getenv("GEMINI_API_KEY") or "").strip()
    if not api_key:
        return None
    model = (os.getenv("GEMINI_MODEL") or "gemini-2.5-flash").strip()
    vault_text = "\n".join(
        f"- {f.program_name} ({f.fact_key}): {f.verified_value}" for f in vault_facts[:20]
    )
    prompt = (
        "You are an editorial quality & fact-check reviewer for TYCIA Foundation (an Indian NGO working in "
        "Education, Criminal Justice & Prison Reform, Youth Livelihoods, and Disaster Relief).\n"
        "Inspect the draft below against TYCIA's Verified Knowledge Vault and return STRICT JSON with keys:\n"
        '{"tone_feedback": "...", "factual_flags": ["..."], "aeo_tip": "...", "suggested_headline_improvement": "..."}\n\n'
        f"VERIFIED KNOWLEDGE VAULT:\n{vault_text}\n\n"
        f"TITLE: {article.title}\n"
        f"PILLAR: {article.pillar}\n"
        f"DIRECT ANSWER: {article.direct_answer}\n"
        f"BODY (truncated 4000 chars):\n{(article.body_markdown or '')[:4000]}"
    )
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.2, "responseMimeType": "application/json"},
    }
    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await client.post(url, json=payload)
            if resp.status_code >= 400:
                return None
            data = resp.json()
            text = data["candidates"][0]["content"]["parts"][0]["text"]
            return json.loads(text)
    except Exception:
        return None


async def run_ai_check_gate(article: Article, vault_facts: List[KnowledgeFact]) -> Dict[str, Any]:
    formatting = _score_formatting(article)
    language = _score_language(article)
    fact_check = _score_fact_check(article, vault_facts)
    privacy = _score_privacy(article)
    aeo = _score_aeo(article)

    gemini_notes = await _run_gemini_enrichment(article, vault_facts)
    engine_used = "gemini+vault" if gemini_notes else "deterministic+vault"
    if gemini_notes:
        if gemini_notes.get("tone_feedback"):
            language["passedChecks"].append(f"Gemini Editorial Note: {gemini_notes['tone_feedback']}")
        for flag in gemini_notes.get("factual_flags") or []:
            if flag and str(flag).strip():
                fact_check["issues"].append(f"Gemini Fact Note: {flag}")
        if gemini_notes.get("aeo_tip"):
            aeo["issues"].append(f"Gemini AEO Tip: {gemini_notes['aeo_tip']}")

    overall_score = (
        formatting["score"]
        + language["score"]
        + fact_check["score"]
        + privacy["score"]
        + aeo["score"]
    )
    blockers = list(fact_check.get("blockers", [])) + list(privacy.get("blockers", []))
    warnings = (
        formatting["issues"]
        + language["issues"]
        + fact_check["issues"]
        + privacy["issues"]
        + aeo["issues"]
    )
    passed = overall_score >= 70 and len(blockers) == 0

    if passed:
        summary = (
            f"PASSED ({overall_score}/100): Formatting, language, fact-check, beneficiary privacy, "
            f"and AEO readiness meet TYCIA Foundation publishing standards. Ready for Content Team review."
        )
    else:
        summary = (
            f"ACTION NEEDED ({overall_score}/100): {len(blockers)} mandatory blocker(s) and "
            f"{len(warnings)} improvement suggestion(s) must be addressed before Content Team review."
        )

    return {
        "overallScore": overall_score,
        "passed": passed,
        "blockersCount": len(blockers),
        "warningsCount": len(warnings),
        "blockers": blockers,
        "engineUsed": engine_used,
        "formatting": formatting,
        "language": language,
        "factCheck": fact_check,
        "privacy": privacy,
        "aeo": aeo,
        "summary": summary,
    }
