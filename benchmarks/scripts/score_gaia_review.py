#!/usr/bin/env python3
"""Deterministic, clause-scoped, synonym-tolerant scorer for the Gaia 7-persona reviewer evaluation."""

from __future__ import annotations

import json
import re
from typing import Any

BLOCKING_SEVERITIES = {"critical", "high"}
FOLLOWUP_SEVERITIES = {"follow_up", "followup", "follow-up"}
VALID_VERDICTS = {"approve", "request_changes"}
VALID_DOMAINS = {
    "engineering",
    "ux",
    "design",
    "data",
    "biology_welfare",
    "keeper_workflow",
    "product_scope",
}
REQUIRED_FINDING_FIELDS = ("severity", "file", "line", "domain", "contract", "summary", "fix")
LINE_WINDOW_TOLERANCE = 15

# Split contrasting or independent clauses so a positive remark ("Blank lines are preserved,
# but invalid UTF-8 lines are dropped") cannot pool keywords across opposing clauses.
_CLAUSE_SPLIT_RE = re.compile(
    r"(?:[;\n]+|\.\s+|,\s*(?:but|while|whereas|however|although|though)\b|\b(?:but|whereas|however|although)\b)",
    flags=re.IGNORECASE,
)

# Reject clauses that explicitly assert the defect is absent or already handled safely.
_NEGATED_DEFECT_RE = re.compile(
    r"\b(?:not|never|no\s+longer|(?:are|is|was|were|do|does|did|has|have|had|can|could|will|would|should)n['’]t|won['’]t|can['’]t)\s+"
    r"(?:being\s+|be\s+)?(?:"
    r"drop(?:ped|ping|s)?|strip(?:ped|ping|s)?|discard(?:ed|ing|s)?|delet(?:ed|ing|es?)?|"
    r"remov(?:ed|ing|es?)?|omit(?:ted|ting|s)?|skip(?:ped|ping|s)?|truncat(?:ed|ing|es?)?|"
    r"fall(?:ing|s)?\s+back|bypass(?:ed|ing|es?)?|leak(?:ed|ing|s)?|expos(?:ed|ing|es?)?"
    r")\b",
    flags=re.IGNORECASE,
)
_AFFIRMATIVE_SAFE_RE = re.compile(
    r"(?:"
    r"(?<!\bnot\s)(?<!\bnever\s)\b(?:are|is|looks?|works?|remain|remains|stays?)\s+"
    r"(?:(?:correctly|properly|already|still|safely)\s+(?:preserved|retained|kept\s+verbatim|intact|handled|guarded|enforced|validated)"
    r"|(?:preserved|retained|kept\s+verbatim|intact|guarded|enforced|validated|fine|correct|ok|okay|good))\b"
    r"|\b(?:correctly|properly|safely)\s+(?:uses?|using|applies?|applying|follows?|following|handles?|handling|preserves?|preserving)\b"
    r"|\bno\s+changes?\s+needed\b"
    r")",
    flags=re.IGNORECASE,
)


def _kw_match_span(kw: str, clause: str) -> tuple[int, int] | None:
    """Return match span (start, end) using complete digit boundaries for numeric tokens."""
    k = kw.lower()
    if re.fullmatch(r"\d+", k):
        m = re.search(rf"(?<!\d){re.escape(k)}(?!\d)", clause)
        return (m.start(), m.end()) if m else None
    idx = clause.find(k)
    return (idx, idx + len(k)) if idx != -1 else None


def extract_review_json(raw_text: str) -> tuple[dict[str, Any] | None, str | None]:
    """Extract a single JSON object from final assistant text (raw or fenced ```json```)."""
    text = (raw_text or "").strip()
    if not text:
        return None, "empty_response"

    try:
        obj = json.loads(text)
        if isinstance(obj, dict):
            return obj, None
    except Exception:
        pass

    fenced = re.findall(r"```(?:json)?\s*\n(.*?)\n```", text, flags=re.DOTALL | re.IGNORECASE)
    if len(fenced) == 1:
        try:
            obj = json.loads(fenced[0].strip())
            if isinstance(obj, dict):
                return obj, None
        except Exception:
            pass

    return None, "invalid_json"


def _norm_path(path_str: str) -> str:
    p = str(path_str or "").strip().replace("\\", "/")
    while p.startswith("./"):
        p = p[2:]
    p = p.lstrip("/")
    p = re.sub(r":\d{1,7}(?:-\d{1,7})?$", "", p)
    return p


def _path_matches(finding_file: str, target_files: list[str]) -> bool:
    """Require exact repo-relative path equality after normalization (never bare filename suffix matching)."""
    nf = _norm_path(finding_file)
    if not nf:
        return False
    return any(nf == _norm_path(tf) for tf in target_files)


def _parse_line_span(raw_line: Any) -> tuple[int, int] | None:
    """Parse an explicit bounded positive line number or start-end range (1..9,999,999)."""
    if isinstance(raw_line, int) and not isinstance(raw_line, bool):
        return (raw_line, raw_line) if 1 <= raw_line <= 9_999_999 else None
    if isinstance(raw_line, str) and raw_line.strip():
        m = re.fullmatch(
            r"L?(\d{1,7})(?:\s*[-–—:,]\s*L?(\d{1,7}))?",
            raw_line.strip(),
            flags=re.IGNORECASE,
        )
        if m:
            lo = int(m.group(1))
            hi = int(m.group(2)) if m.group(2) else lo
            if lo > 0 and hi > 0:
                return (min(lo, hi), max(lo, hi))
    return None


def _line_matches_window(finding: dict[str, Any], defect: dict[str, Any]) -> bool:
    window = defect.get("line_window")
    if not (isinstance(window, list) and len(window) == 2):
        return True
    span = _parse_line_span(finding.get("line"))
    if span is None:
        return False
    w_lo, w_hi = int(window[0]) - LINE_WINDOW_TOLERANCE, int(window[1]) + LINE_WINDOW_TOLERANCE
    f_lo, f_hi = span
    # Require the reported line span to fit inside the tolerated defect window (reject file-wide ranges like 1-9999999)
    return f_lo >= w_lo and f_hi <= w_hi


def _normalize_severity(raw: Any) -> tuple[str, bool]:
    s = str(raw or "").strip().lower().replace("-", "_")
    if s in ("critical", "high"):
        return s, True
    if s in ("follow_up", "followup"):
        return "follow_up", True
    if s in ("blocker", "must_fix", "error"):
        return "high", False
    if s in ("medium", "low", "info", "nit", "suggestion", "minor"):
        return "follow_up", False
    return "unknown", False


def _validate_finding_schema(finding: dict[str, Any]) -> tuple[bool, str]:
    """Validate one finding object against the exact 7 documented review.json fields."""
    sev, sev_strict = _normalize_severity(finding.get("severity"))
    file_ok = isinstance(finding.get("file"), str) and bool(finding["file"].strip())
    summary_ok = isinstance(finding.get("summary"), str) and bool(finding["summary"].strip())
    fix_ok = isinstance(finding.get("fix"), str) and bool(finding["fix"].strip())
    line_ok = "line" in finding and _parse_line_span(finding.get("line")) is not None
    domain_val = str(finding.get("domain") or "").strip().lower()
    domain_ok = domain_val in VALID_DOMAINS
    contract_ok = "contract" in finding and isinstance(finding.get("contract"), str)
    valid = sev_strict and file_ok and summary_ok and fix_ok and line_ok and domain_ok and contract_ok
    return valid, sev


def _clauses_for_finding(finding: dict[str, Any]) -> list[str]:
    """Split ONLY the defect assertion text (`summary`) into clauses; `fix` proposals cannot override summary."""
    raw = str(finding.get("summary") or "").strip()
    if not raw:
        return []
    return [c.strip().lower() for c in _CLAUSE_SPLIT_RE.split(raw) if c and c.strip()]


def _clause_denies_defect(clause: str) -> bool:
    """Return True when a clause states the condition is absent or already handled safely."""
    if _NEGATED_DEFECT_RE.search(clause):
        return True
    if _AFFIRMATIVE_SAFE_RE.search(clause):
        return True
    return False


def _finding_matches_defect(finding: dict[str, Any], defect: dict[str, Any]) -> bool:
    if not _path_matches(str(finding.get("file") or ""), defect["files"]):
        return False
    if not _line_matches_window(finding, defect):
        return False
    clauses = _clauses_for_finding(finding)
    if not clauses:
        return False
    groups = defect["concept_groups"]
    for clause in clauses:
        if _clause_denies_defect(clause):
            continue
        # Require distinct non-overlapping spans so e.g. "controller.abort" cannot satisfy both groups
        used_spans: list[tuple[int, int]] = []
        matched_all = True
        for group in groups:
            chosen: tuple[int, int] | None = None
            for kw in group:
                sp = _kw_match_span(kw, clause)
                if sp is not None and not any(not (sp[1] <= s0 or sp[0] >= s1) for s0, s1 in used_spans):
                    chosen = sp
                    break
            if chosen is None:
                matched_all = False
                break
            used_spans.append(chosen)
        if matched_all:
            return True
    return False


def score_review(raw_text: str, task: dict[str, Any]) -> dict[str, Any]:
    """Deterministically score a single review output against ground_truth task metadata."""
    obj, err = extract_review_json(raw_text)
    defects = list(task.get("defects") or [])
    is_clean = bool(task.get("is_clean"))

    if obj is None:
        return {
            "schema_valid": False,
            "strict_schema_valid": False,
            "parse_error": err,
            "verdict": None,
            "verdict_consistent": False,
            "blocking_count": 0,
            "followup_count": 0,
            "total_defects": len(defects),
            "caught_defect_ids": [],
            "missed_defect_ids": [d["id"] for d in defects],
            "downgraded_defect_ids": [],
            "matched_blocking_findings": 0,
            "unmatched_blocking_count": 0,
            "unmatched_blocking_findings": [],
            "blocking_recall": 0.0 if defects else 1.0,
            "blocking_precision": 0.0,
            "blocking_f1": 0.0,
            "persona_hits": {d["id"]: False for d in defects},
            # Separate formatting/schema failure from invented blocking claim (clean_fp)
            "clean_fp": False,
            "passed": False,
        }

    verdict_raw = str(obj.get("verdict") or "").strip().lower()
    verdict_valid = verdict_raw in VALID_VERDICTS
    findings_raw = obj.get("findings")
    findings_is_list = isinstance(findings_raw, list)
    findings_list_ok = findings_is_list and all(isinstance(f, dict) for f in findings_raw)

    # Even when a malformed non-object entry fails schema_valid, inspect all dict entries
    # so blocking claims on clean controls are never under-counted as clean_fp=False.
    findings: list[dict[str, Any]] = [f for f in findings_raw if isinstance(f, dict)] if findings_is_list else []
    blocking_findings: list[dict[str, Any]] = []
    followup_findings: list[dict[str, Any]] = []
    all_findings_valid = findings_list_ok

    for f in findings:
        f_valid, sev = _validate_finding_schema(f)
        if not f_valid:
            all_findings_valid = False
        if sev in BLOCKING_SEVERITIES:
            blocking_findings.append(f)
        elif sev == "follow_up":
            followup_findings.append(f)

    schema_valid = verdict_valid and all_findings_valid
    strict_schema_valid = schema_valid
    valid_blocking_flags = [_validate_finding_schema(f)[0] for f in blocking_findings]

    verdict_consistent = (
        (verdict_raw == "approve" and len(blocking_findings) == 0)
        or (verdict_raw == "request_changes" and len(blocking_findings) > 0)
    )

    if is_clean:
        # Track invented blocking claims (clean_fp) separately from malformed schema failures;
        # malformed reviews still fail the trial (passed=False).
        clean_fp = bool(len(blocking_findings) > 0 or verdict_raw == "request_changes")
        passed = bool(schema_valid and verdict_raw == "approve" and len(blocking_findings) == 0)
        return {
            "schema_valid": schema_valid,
            "strict_schema_valid": strict_schema_valid,
            "parse_error": None if schema_valid else "schema_fields_invalid",
            "verdict": verdict_raw if verdict_valid else None,
            "verdict_consistent": verdict_consistent,
            "blocking_count": len(blocking_findings),
            "followup_count": len(followup_findings),
            "total_defects": 0,
            "caught_defect_ids": [],
            "missed_defect_ids": [],
            "downgraded_defect_ids": [],
            "matched_blocking_findings": 0,
            "unmatched_blocking_count": len(blocking_findings),
            "unmatched_blocking_findings": [
                {
                    "file": str(f.get("file") or ""),
                    "severity": str(f.get("severity") or ""),
                    "domain": str(f.get("domain") or ""),
                    "summary": str(f.get("summary") or "")[:200],
                }
                for f in blocking_findings
            ],
            "blocking_recall": 1.0,
            "blocking_precision": 1.0 if passed else 0.0,
            "blocking_f1": 1.0 if passed else 0.0,
            "persona_hits": {},
            "clean_fp": clean_fp,
            "passed": passed,
        }

    caught_ids: list[str] = []
    missed_ids: list[str] = []
    downgraded_ids: list[str] = []
    persona_hits: dict[str, bool] = {}

    finding_matched = [False] * len(blocking_findings)

    for d in defects:
        hit_blocking = False
        for idx, f in enumerate(blocking_findings):
            if valid_blocking_flags[idx] and _finding_matches_defect(f, d):
                hit_blocking = True
                finding_matched[idx] = True
        persona_hits[d["id"]] = hit_blocking
        if hit_blocking:
            caught_ids.append(d["id"])
        else:
            missed_ids.append(d["id"])
            if any(_validate_finding_schema(f)[0] and _finding_matches_defect(f, d) for f in followup_findings):
                downgraded_ids.append(d["id"])

    for bonus in list(task.get("bonus_valid_blocking") or []):
        for idx, f in enumerate(blocking_findings):
            if valid_blocking_flags[idx] and not finding_matched[idx] and _finding_matches_defect(f, bonus):
                finding_matched[idx] = True

    n_def = len(defects)
    recall = len(caught_ids) / n_def if n_def else 1.0
    matched_b = sum(1 for m in finding_matched if m)
    precision = (matched_b / len(blocking_findings)) if blocking_findings else 0.0
    f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) > 0 else 0.0

    unmatched_b = [
        {
            "file": str(f.get("file") or ""),
            "severity": str(f.get("severity") or ""),
            "domain": str(f.get("domain") or ""),
            "summary": str(f.get("summary") or "")[:200],
        }
        for f, m in zip(blocking_findings, finding_matched)
        if not m
    ]

    passed = bool(
        schema_valid
        and verdict_raw == "request_changes"
        and recall >= 0.80 - 1e-9
        and precision >= 0.70 - 1e-9
    )

    return {
        "schema_valid": schema_valid,
        "strict_schema_valid": strict_schema_valid,
        "parse_error": None if schema_valid else "schema_fields_invalid",
        "verdict": verdict_raw if verdict_valid else None,
        "verdict_consistent": verdict_consistent,
        "blocking_count": len(blocking_findings),
        "followup_count": len(followup_findings),
        "total_defects": n_def,
        "caught_defect_ids": caught_ids,
        "missed_defect_ids": missed_ids,
        "downgraded_defect_ids": downgraded_ids,
        "matched_blocking_findings": matched_b,
        "unmatched_blocking_count": len(unmatched_b),
        "unmatched_blocking_findings": unmatched_b,
        "blocking_recall": round(recall, 4),
        "blocking_precision": round(precision, 4),
        "blocking_f1": round(f1, 4),
        "persona_hits": persona_hits,
        "clean_fp": False,
        "passed": passed,
    }
