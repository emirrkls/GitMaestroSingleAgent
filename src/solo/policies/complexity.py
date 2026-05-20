from __future__ import annotations


def classify_issue_complexity(issue_text: str, issue_ref: str = "") -> str:
    compact = issue_text.strip()
    if len(compact) < 12:
        return "ambiguous"
    lowered = issue_text.lower()
    if any(k in lowered for k in ("crash", "race", "security")):
        return "high"
    return "low"
