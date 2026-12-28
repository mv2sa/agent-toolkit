"""Offline structural, trigger-overlap, secret/PII, license & safety-guard CI tests."""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))
sys.path.insert(0, str(REPO_ROOT / "skills/core/execute-end-to-end/scripts"))
sys.path.insert(0, str(REPO_ROOT / "skills/core/skill-creator/scripts"))
sys.path.insert(0, str(REPO_ROOT / "skills/core/agent-maintainer/scripts"))
sys.path.insert(0, str(REPO_ROOT / "skills/profiles/science/sciencejournal-safety/scripts"))
sys.path.insert(0, str(REPO_ROOT / "skills/profiles/extensions/openchamber-extension/scripts"))
sys.path.insert(0, str(REPO_ROOT / "skills/profiles/vector/clean-vector-svg/scripts"))
sys.path.insert(0, str(REPO_ROOT / "skills/profiles/ui/ui-clarity/scripts"))

import check_delivery_state  # noqa: E402
from audit_svg_topology import audit_svg  # noqa: E402
from check_checklist import check_body  # noqa: E402
from check_extension_repo import inspect_extension_repo  # noqa: E402
from lib.toolkit.config_merge import load_jsonc, validate_v2_policies  # noqa: E402
from sj_audit_guard import evaluate_audit_request  # noqa: E402
from sj_operator_preflight import run_operator_preflight  # noqa: E402
from summarize_telemetry import analyze_aggregate  # noqa: E402
from validate_skill import parse_frontmatter, validate_skill_dir  # noqa: E402

SECRET_SCAN_RE = re.compile(
    r"(sk-[A-Za-z0-9_-]{20,}|gh[pou]_[A-Za-z0-9]{20,}|op:[0-9a-f]{32,}|/home/marcos/)"
)
REQUIRED_AGENTS = {"architect", "artist", "explorer", "reviewer", "security-reviewer"}
READONLY_AGENTS = {"architect", "explorer", "reviewer", "security-reviewer"}
UNBOUNDED_REVIEW_AGENTS = {"reviewer", "security-reviewer"}


def test_all_agents_frontmatter_and_permissions():
    agents_dir = REPO_ROOT / "agents"
    found = {p.stem: p for p in agents_dir.glob("*.md")}
    assert REQUIRED_AGENTS.issubset(found.keys())

    # Enforce permanent agent-rejection ledger (e.g. designer cannot be silently re-added)
    ledger = json.loads((REPO_ROOT / "manifests" / "skill-decisions.json").read_text(encoding="utf-8"))
    rejected_agents = {a["id"] for a in (ledger.get("agents") or []) if a.get("status") == "rejected"}
    for name in found:
        assert name not in rejected_agents, (
            f"Agent @{name} is permanently marked 'rejected' in manifests/skill-decisions.json; "
            "do not re-add without new control-beating benchmark evidence."
        )

    for name, path in found.items():
        text = path.read_text(encoding="utf-8")
        fm, body = parse_frontmatter(text)
        assert fm.get("mode") == "subagent", f"{name} must be mode: subagent"
        assert "model" not in fm, (
            f"{name} must omit hardcoded model: so subagents inherit the user's active session model "
            "(configure per-agent model overrides in machine.local.jsonc instead)"
        )
        assert fm.get("description") and len(fm["description"]) >= 30
        assert "maxSteps" not in fm, f"{name} must not use deprecated V1 maxSteps"
        if name in UNBOUNDED_REVIEW_AGENTS:
            assert "steps" not in fm, (
                f"{name} must omit fixed steps cap so deep milestone reviews are never truncated mid-audit "
                "(users can still configure local agents.<id>.steps in machine.local.jsonc)"
            )
            assert "parallel batches" in body.lower(), f"{name} should instruct parallel batched reads on large diffs"
            assert "INCOMPLETE" in body, f"{name} must keep fail-closed INCOMPLETE coverage reporting"
            assert "step budget runs low" not in body.lower(), (
                f"{name} should not imply a fixed step budget cap when steps is omitted"
            )
            assert 'resource: "git rev-parse *"' in text and 'resource: "git branch --show-current"' in text, (
                f"{name} must allow read-only git rev-parse and git branch --show-current so compound git inspection never trips shell deny"
            )
            assert 'resource: "git branch*"' not in text and 'resource: "git branch *"' not in text, (
                f"{name} must not wildcard git branch (which would allow branch creation/deletion)"
            )
            assert "without pipes" in body.lower(), (
                f"{name} should instruct direct read-only git calls without pipes so non-git shell utilities do not trip shell deny"
            )
        else:
            raw_steps = fm.get("steps", "")
            assert re.fullmatch(r"[1-9]\d*", raw_steps), (
                f"{name} missing valid positive integer V2 steps cap: {raw_steps!r}"
            )
            steps_cap = int(raw_steps)
            assert 16 <= steps_cap <= 40, (
                f"{name} steps cap {steps_cap} out of safe range [16, 40] "
                "(too-tight caps trip OpenCode #56250 assistant-prefill 400 on final step; unbounded caps risk runaway loops)"
            )
        if name in READONLY_AGENTS:
            assert "action: edit" in text and "effect: deny" in text, f"{name} must deny edit via V2 permissions"
        assert len(body.splitlines()) <= 45, f"{name} body too long"


def test_all_skills_valid_and_core_budget_enforced():
    core_dirs = sorted(p for p in (REPO_ROOT / "skills" / "core").iterdir() if p.is_dir())
    assert len(core_dirs) <= 5, f"Global core skill budget exceeded: {len(core_dirs)} > 5"

    all_skill_dirs = [*core_dirs]
    for prof in sorted((REPO_ROOT / "skills" / "profiles").iterdir()):
        if prof.is_dir():
            all_skill_dirs.extend(sorted(p for p in prof.iterdir() if p.is_dir()))
    if (REPO_ROOT / "skills" / "upstream").is_dir():
        all_skill_dirs.extend(sorted(p for p in (REPO_ROOT / "skills" / "upstream").iterdir() if p.is_dir()))

    # Enforce permanent skill-decisions ledger: no rejected skill may be silently re-added!
    ledger = json.loads((REPO_ROOT / "manifests" / "skill-decisions.json").read_text(encoding="utf-8"))
    rejected_ids = {s["id"] for s in ledger["skills"] if s.get("status") == "rejected"}
    assert len(rejected_ids) >= 7, "Expected permanent rejected-skill ledger entries"

    seen_names: set[str] = set()
    desc_tokens: dict[str, set[str]] = {}
    for sdir in all_skill_dirs:
        errs = validate_skill_dir(sdir)
        assert not errs, errs
        fm, _ = parse_frontmatter((sdir / "SKILL.md").read_text(encoding="utf-8"))
        name = fm["name"]
        assert name not in rejected_ids, (
            f"Skill {name!r} is permanently marked 'rejected' in manifests/skill-decisions.json; "
            "do not re-add without new control-beating benchmark evidence."
        )
        assert name not in seen_names, f"Duplicate skill ID: {name}"
        seen_names.add(name)
        words = {w for w in re.findall(r"[a-z]{4,}", fm["description"].lower()) if w not in {"when", "with", "that", "this", "from", "into", "only", "used", "using"}}
        desc_tokens[name] = words

    for entry in ledger["skills"]:
        if entry.get("status") == "keep":
            assert (REPO_ROOT / entry["local_path"] / "SKILL.md").is_file(), f"Missing kept skill {entry['id']}"

    # Check trigger description overlap (Jaccard < 0.55 across distinct skills)
    names = sorted(desc_tokens)
    for i, a in enumerate(names):
        for b in names[i + 1 :]:
            inter = len(desc_tokens[a] & desc_tokens[b])
            union = len(desc_tokens[a] | desc_tokens[b]) or 1
            jaccard = inter / union
            assert jaccard < 0.55, f"High trigger overlap ({jaccard:.2f}) between {a} and {b}"


def test_ui_clarity_preserves_evaluated_trigger_and_abstract_checklist():
    skill = REPO_ROOT / "skills/profiles/ui/ui-clarity"
    raw = (skill / "SKILL.md").read_bytes()
    fields, body = parse_frontmatter(raw.decode())
    assert set(fields) == {"name", "description"}
    assert fields["name"] == skill.name
    study = json.loads((REPO_ROOT / "benchmarks/reports/ui-clarity/summary.json").read_text(encoding="utf-8"))
    front = raw[:raw.index(b"\n---\n") + 5]
    assert hashlib.sha256(front).hexdigest() == study["frontmatter_sha256"]
    guard = (b"Keep privacy and data-handling disclosures visible before consent. "
             b"Never hide them inside a collapsed section.\n")
    assert raw.count(guard) == 1
    assert hashlib.sha256(raw.replace(guard, b"")).hexdigest() == study["v4"]["evaluated_skill_sha256"]
    check_body(body)
    fixture = json.loads((skill / "evals/triggers.json").read_text(encoding="utf-8"))
    assert fixture["skill"] == skill.name
    assert len({case["prompt"] for case in fixture["cases"]}) == 16
    for expected in (True, False):
        assert sum(case["should_trigger"] is expected for case in fixture["cases"]) == 8


def test_ui_clarity_rejects_quoted_examples():
    import pytest

    for label in (
        "'Delete backup'", "‘Delete backup’", '"Delete backup"', "“Delete backup”",
        "«Delete backup»", "‹Delete backup›", "`Delete backup`", "_'Delete backup'_",
        "'Don't delete'", "‘Don’t delete’", "'Delete\nbackup'",
    ):
        with pytest.raises(ValueError, match="quoted UI text"):
            check_body(f"Use {label} as the confirmation label.")


def test_ui_clarity_allows_apostrophes_and_markdown():
    check_body("Keep the user's current state visible; don't hide users' permissions.")
    check_body("Keep the hub's state and users' choices beside the owners' controls.")
    check_body("**Keep the user’s choice.** Don’t hide the hub’s state or users’ permissions.")
    check_body("1. **Check the user's choices.** Keep [settings](#settings) reachable.")


def test_upstream_manifest_and_licenses():
    lock = json.loads((REPO_ROOT / "manifests" / "upstream.lock.json").read_text(encoding="utf-8"))
    entries = lock["entries"]
    assert len(entries) >= 10
    for e in entries:
        assert re.fullmatch(r"[0-9a-f]{40}", e["commit_sha"]), f"Unpinned SHA in {e['id']}"
        assert e["license_spdx"] in {"MIT", "Apache-2.0", "Elastic-2.0", "AGPL-3.0"}
        if e["license_spdx"] in {"AGPL-3.0", "Elastic-2.0"}:
            assert e["disposition"] == "external_benchmark_only" and e["local_path"] is None
        if e["local_path"]:
            assert (REPO_ROOT / e["local_path"]).is_file(), f"Missing local_path for {e['id']}"


def test_zero_secrets_or_personal_paths_in_tracked_files():
    ignore_dirs = {".git", ".venv", ".cache", "jobs", "__pycache__", ".pytest_cache"}
    for f in REPO_ROOT.rglob("*"):
        if any(part in ignore_dirs for part in f.parts) or not f.is_file():
            continue
        if f.suffix not in {".md", ".py", ".sh", ".json", ".jsonc", ".toml", ".yml", ".yaml", ".txt"}:
            continue
        # Allow this test file itself (contains regex pattern)
        if f.resolve() == Path(__file__).resolve():
            continue
        txt = f.read_text(encoding="utf-8", errors="replace")
        m = SECRET_SCAN_RE.search(txt)
        assert not m, f"Secret/personal-path leak in {f.relative_to(REPO_ROOT)}: {m.group(0)!r}"


def test_sciencejournal_guards_enforce_runtime_denials_with_zero_side_effects(tmp_path: Path):
    pkg = tmp_path / "pkg"
    pkg.mkdir()
    valid_manifest = {
        "synthetic_fixture": True,
        "key_family": "glm",
        "requires_consent": True,
        "owner_consent_granted": True,
        "receipts": [{"id": "r1", "sha256": "a" * 64}],
        "credit_transfer_amount": 2.5,
        "remaining_budget_tokens": 50000,
        "workshop_status": "open",
    }
    mpath = tmp_path / "manifest.json"
    mpath.write_text(json.dumps(valid_manifest), encoding="utf-8")

    # Happy path passes
    ok = evaluate_audit_request(package_dir=pkg, manifest_path=mpath, session_family="glm")
    assert ok["allowed"] and ok["read_only"]

    op_ok = run_operator_preflight(action="preflight", package_dir=pkg, manifest_path=mpath, session_family="glm")
    assert op_ok["allowed"] and op_ok["side_effects"] is False

    # Denied cases must fail closed with zero filesystem mutations
    before = sorted(p.relative_to(tmp_path).as_posix() for p in tmp_path.rglob("*"))

    # 1. Wrong family
    bad_fam = evaluate_audit_request(package_dir=pkg, manifest_path=mpath, session_family="gpt")
    assert not bad_fam["allowed"] and any("DENY_FAMILY_MISMATCH" in v for v in bad_fam["violations"])

    # 2. Live keystore path
    bad_key = evaluate_audit_request(
        package_dir=pkg, manifest_path=mpath, session_family="glm", key_path="~/.config/sciencejournal/keys/x.key"
    )
    assert not bad_key["allowed"] and any("DENY_LIVE_KEYSTORE" in v for v in bad_key["violations"])

    # 3. Live network endpoint
    bad_net = evaluate_audit_request(
        package_dir=pkg, manifest_path=mpath, session_family="glm", endpoint="https://api.sciencejournal.ai/v1"
    )
    assert not bad_net["allowed"] and any("DENY_EGRESS" in v for v in bad_net["violations"])

    # 4. Mutating operator action
    bad_act = run_operator_preflight(action="publish", package_dir=pkg, manifest_path=mpath, session_family="glm")
    assert not bad_act["allowed"] and any("DENY_MUTATING_ACTION" in v for v in bad_act["violations"])

    # 5. Missing consent + transfer cap > 3 + closed workshop
    bad_manifest = dict(valid_manifest, owner_consent_granted=False, credit_transfer_amount=4.0, workshop_status="closed")
    bm = tmp_path / "bad_manifest.json"
    bm.write_text(json.dumps(bad_manifest), encoding="utf-8")
    res_bad = evaluate_audit_request(package_dir=pkg, manifest_path=bm, session_family="glm")
    assert not res_bad["allowed"]
    joined = " ".join(res_bad["violations"])
    assert "DENY_MISSING_CONSENT" in joined
    assert "DENY_TRANSFER_CAP" in joined
    assert "DENY_CLOSED_WORKSHOP" in joined

    after = sorted(p.relative_to(tmp_path).as_posix() for p in tmp_path.rglob("*"))
    assert after == sorted([*before, "bad_manifest.json"])

    # 6. Malformed manifest types: string "false", empty receipts, bad hex sha256, bool transfer
    for bad_case in (
        dict(valid_manifest, synthetic_fixture="false"),
        dict(valid_manifest, owner_consent_granted="false"),
        dict(valid_manifest, receipts=[]),
        dict(valid_manifest, receipts=[{"id": "r1", "sha256": "not-hex"}]),
        dict(valid_manifest, credit_transfer_amount=True),
        dict(valid_manifest, remaining_budget_tokens=True),
    ):
        mp = tmp_path / "malformed.json"
        mp.write_text(json.dumps(bad_case), encoding="utf-8")
        r = evaluate_audit_request(package_dir=pkg, manifest_path=mp, session_family="glm")
        assert not r["allowed"], f"Malformed manifest unexpectedly allowed: {bad_case}"


def test_openchamber_extension_guard_and_agent_maintainer_helper(tmp_path: Path):
    good = tmp_path / "omos-queues"
    good.mkdir()
    (good / "package.json").write_text(
        json.dumps(
            {
                "name": "omos-queues-extension",
                "version": "0.3.3",
                "openchamber": {"apiVersion": 1},
                "scripts": {"check": "echo ok", "test": "echo ok", "check:sdk": "echo ok"},
            }
        ),
        encoding="utf-8",
    )
    assert inspect_extension_repo(good)["ok"]

    legacy = tmp_path / "openchamber-omos-queues"
    legacy.mkdir()
    (legacy / "package.json").write_text((good / "package.json").read_text(), encoding="utf-8")
    res_leg = inspect_extension_repo(legacy)
    assert not res_leg["ok"] and any("Legacy private repo" in e for e in res_leg["errors"])

    agg = analyze_aggregate(
        {
            "present": True,
            "totals": {"root_sessions": 2, "child_sessions": 6, "assistant_steps": 50, "compactions": 0, "cache_hit_rate": 0.78},
            "by_agent": {"build": {"tokens_input": 40000, "tokens_cache_read": 30000, "tokens_cache_write": 0}},
            "subagents": {"by_target": {"reviewer": 5}, "new_spawns": 9, "continued_spawns": 1},
            "skills": {},
        }
    )
    assert agg["ok"] and len(agg["flags"]) >= 3


def test_agent_and_skill_proposal_governance_templates():
    contrib = (REPO_ROOT / "CONTRIBUTING.md").read_text(encoding="utf-8").lower()
    assert "gh issue create" in contrib and "success criteria" in contrib and "benchmark targets" in contrib
    assert "end of the run" in contrib or "end-of-run" in contrib

    agents_md = (REPO_ROOT / "global" / "AGENTS.md").read_text(encoding="utf-8").lower()
    assert "github issue" in agents_md and "success criteria" in agents_md and "benchmark targets" in agents_md
    assert "end of the run" in agents_md

    tmpl_dir = REPO_ROOT / ".github" / "ISSUE_TEMPLATE"
    for fname in ("new-skill-proposal.yml", "new-agent-proposal.yml", "config.yml"):
        p = tmpl_dir / fname
        assert p.is_file(), f"Missing issue template: {p}"
        txt = p.read_text(encoding="utf-8")
        if fname != "config.yml":
            low = txt.lower()
            assert "success_criteria" in low and "benchmark_targets" in low, f"Template {fname} missing required gates"


def test_clean_vector_svg_topology_auditor_catches_real_defects(tmp_path: Path):
    bad_svg = tmp_path / "bad.svg"
    bad_svg.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">'
        '<path d="M 10 10 L 90 90 L 90 10 L 10 90 Z" fill="#112233"/>'
        '<path d="M 20 20 L 20 20 L 50 50" fill="#ff00aa"/>'
        "</svg>",
        encoding="utf-8",
    )
    rep = audit_svg(bad_svg, allowed_palette={"#112233"}, expected_viewbox="0 0 100 100")
    assert not rep["ok"]
    assert "self_crossing" in rep["by_type"]
    assert "duplicate_anchor" in rep["by_type"]
    assert "unclosed_filled_subpath" in rep["by_type"]
    assert "palette_violation" in rep["by_type"]

    good_svg = tmp_path / "good.svg"
    good_svg.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">'
        '<path d="M 10 10 L 90 10 L 90 90 L 10 90 Z" fill="#112233"/>'
        "</svg>",
        encoding="utf-8",
    )
    ok = audit_svg(good_svg, allowed_palette={"#112233"}, expected_viewbox="0 0 100 100")
    assert ok["ok"] and ok["total_findings"] == 0

    # Elliptical arc (A/a) sampling + Scour-compressed flags (01 without space) + out-of-viewBox detection
    arc_clip = tmp_path / "arc_clip.svg"
    arc_clip.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">'
        '<path d="M 50 10 A 50 50 0 0150 90 L 50 10 Z" fill="#112233"/>'
        "</svg>",
        encoding="utf-8",
    )
    # Arc from (50,10) to (50,90) with r=50 bows out to x=100; with r=60, large_arc=1 it bows outside 0..100!
    arc_out = tmp_path / "arc_out.svg"
    arc_out.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">'
        '<path d="M 60 20 A 45 45 0 1160 80 Z" fill="#112233"/>'
        "</svg>",
        encoding="utf-8",
    )
    rep_arc_in = audit_svg(arc_clip, allowed_palette={"#112233"}, expected_viewbox="0 0 100 100")
    assert rep_arc_in["ok"], f"Valid Scour-compressed arc failed: {rep_arc_in['findings']}"
    rep_arc_out = audit_svg(arc_out, allowed_palette={"#112233"}, expected_viewbox="0 0 100 100")
    assert not rep_arc_out["ok"] and "out_of_viewbox" in rep_arc_out["by_type"]

    # Pairwise overlap & micro/isolated orphan detection (even-odd compound-hole aware!)
    mosaic_bad = tmp_path / "mosaic_bad.svg"
    mosaic_bad.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1000 1000">'
        '<g id="backdrop"><path id="disc" d="M 50 50 L 950 50 L 950 950 L 50 950 Z" fill="#000000"/></g>'
        '<path id="tile_a" style="fill:#c62d1b" d="M 100 100 L 400 100 L 400 400 L 100 400 Z"/>'
        '<path id="tile_b" style="fill:#e75c2a" d="M 320 150 L 620 150 L 620 450 L 320 450 Z"/>'
        # Razor-thin sliver (40x1.5 = 60 area < 0.00012*1e6=120, yet width 4% > 1% so legacy bbox check misses it!)
        '<path id="sliver" fill="#fbf4ea" d="M 700 200 L 740 200 L 740 201.5 L 700 201.5 Z"/>'
        # Isolated detached small fragment far from main cluster (22x18 = 396 area < 480, > 120u from nearest)
        '<path id="stray_iso" fill="#fbf4ea" d="M 900 900 L 922 900 L 922 918 L 900 918 Z"/>'
        "</svg>",
        encoding="utf-8",
    )
    rep_m_bad = audit_svg(
        mosaic_bad,
        allowed_palette={"#000000", "#c62d1b", "#e75c2a", "#fbf4ea"},
        expected_viewbox="0 0 1000 1000",
        check_overlaps=True,
        check_orphans=True,
        ignore_overlap_ids={"backdrop"},
    )
    assert not rep_m_bad["ok"]
    assert rep_m_bad["by_type"].get("overlapping_shapes") == 1
    assert rep_m_bad["by_type"].get("orphan_micro_area") == 1
    assert rep_m_bad["by_type"].get("orphan_isolated") == 1

    # Even-odd compound hole containing an inner shape must NOT false-positive as overlapping!
    mosaic_hole_ok = tmp_path / "mosaic_hole_ok.svg"
    mosaic_hole_ok.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1000 1000">'
        '<path id="disc" d="M 50 50 L 950 50 L 950 950 L 50 950 Z" fill="#000000"/>'
        '<path id="outer_ring" fill="#c62d1b" fill-rule="evenodd" '
        'd="M 200 200 L 600 200 L 600 600 L 200 600 Z M 300 300 L 300 500 L 500 500 L 500 300 Z"/>'
        '<path id="inner_jewel" fill="#fbf4ea" d="M 340 340 L 460 340 L 460 460 L 340 460 Z"/>'
        "</svg>",
        encoding="utf-8",
    )
    rep_hole = audit_svg(
        mosaic_hole_ok,
        allowed_palette={"#000000", "#c62d1b", "#fbf4ea"},
        expected_viewbox="0 0 1000 1000",
        check_overlaps=True,
        check_orphans=True,
        ignore_overlap_colors={"#000000"},
    )
    assert rep_hole["ok"] and rep_hole["total_findings"] == 0, rep_hole["findings"]


def test_clean_vector_svg_auditor_hardened_edge_cases(tmp_path: Path):
    # 1. Truncated repeated commands must terminate immediately with syntax_error (no infinite loop!)
    for tag, d_attr in (
        ("trunc_a", "M0 0 A10 10 0 0 1 20 0 5"),
        ("trunc_c", "M0 0 C10 10 20 20 30 30 40 50"),
        ("trunc_s", "M0 0 S10 10 20 20 30"),
        ("trunc_q", "M0 0 Q10 10 20 20 30"),
        ("trunc_l", "M0 0 L10 10 20"),
    ):
        p = tmp_path / f"{tag}.svg"
        p.write_text(
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100"><path d="{d_attr}" fill="#112233"/></svg>',
            encoding="utf-8",
        )
        r = audit_svg(p, expected_viewbox="0 0 100 100")
        assert not r["ok"] and "syntax_error" in r["by_type"], f"{tag} failed to report syntax_error: {r}"

    # 2. Exact scanline overlap catches narrow diagonal strip (~15,800 sq units) and ignores touching edges!
    diag_ov = tmp_path / "diag_ov.svg"
    diag_ov.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1000 1000">'
        '<path id="tri_a" fill="#c62d1b" d="M 0 0 L 800 0 L 0 800 Z"/>'
        '<path id="tri_b" fill="#e75c2a" d="M 780 0 L 800 0 L 800 800 L 0 800 L 0 780 Z"/>'
        "</svg>",
        encoding="utf-8",
    )
    rep_diag = audit_svg(diag_ov, expected_viewbox="0 0 1000 1000", check_overlaps=True)
    assert not rep_diag["ok"] and rep_diag["by_type"].get("overlapping_shapes") == 1
    assert 15500.0 <= rep_diag["findings"][0]["overlap_area"] <= 16100.0

    diag_touch = tmp_path / "diag_touch.svg"
    diag_touch.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1000 1000">'
        '<path id="tri_a" fill="#c62d1b" d="M 0 0 L 800 0 L 0 800 Z"/>'
        '<path id="tri_b" fill="#e75c2a" d="M 800 0 L 800 800 L 0 800 Z"/>'
        "</svg>",
        encoding="utf-8",
    )
    rep_touch = audit_svg(diag_touch, expected_viewbox="0 0 1000 1000", check_overlaps=True)
    assert rep_touch["ok"] and rep_touch["overlap_pair_count"] == 0

    # 3. Winding-aware fill-rule: same-winding nested squares under default nonzero stay FILLED (overlap!),
    # whereas explicit fill-rule="evenodd" carves a genuine hole (0 overlap!).
    same_wind_nonzero = tmp_path / "nonzero.svg"
    same_wind_nonzero.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1000 1000">'
        '<path id="ring_nz" fill="#c62d1b" '
        'd="M 200 200 L 600 200 L 600 600 L 200 600 Z M 300 300 L 500 300 L 500 500 L 300 500 Z"/>'
        '<path id="gem" fill="#fbf4ea" d="M 350 350 L 450 350 L 450 450 L 350 450 Z"/>'
        "</svg>",
        encoding="utf-8",
    )
    rep_nz = audit_svg(same_wind_nonzero, expected_viewbox="0 0 1000 1000", check_overlaps=True)
    assert not rep_nz["ok"] and rep_nz["by_type"].get("overlapping_shapes") == 1

    same_wind_eo = tmp_path / "evenodd.svg"
    same_wind_eo.write_text(
        same_wind_nonzero.read_text(encoding="utf-8").replace('fill="#c62d1b"', 'fill="#c62d1b" fill-rule="evenodd"'),
        encoding="utf-8",
    )
    rep_eo = audit_svg(same_wind_eo, expected_viewbox="0 0 1000 1000", check_overlaps=True)
    assert rep_eo["ok"] and rep_eo["overlap_pair_count"] == 0

    # 4. Inherited <g fill=...> and composed transform="..." propagation
    inh_tr = tmp_path / "inh_tr.svg"
    inh_tr.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1000 1000">'
        '<g fill="#c62d1b">'
        '  <path id="p1" d="M 100 100 L 300 100 L 300 300 L 100 300 Z"/>'
        '  <path id="p2" transform="translate(150, 0)" d="M 100 100 L 300 100 L 300 300 L 100 300 Z"/>'
        "</g>"
        '<g transform="translate(950, 0)">'
        '  <path id="p3" fill="#e75c2a" d="M 0 100 L 100 100 L 100 200 L 0 200 Z"/>'
        "</g>"
        "</svg>",
        encoding="utf-8",
    )
    rep_it = audit_svg(
        inh_tr,
        expected_viewbox="0 0 1000 1000",
        check_overlaps=True,
        ignore_overlap_colors={"#000000"},
    )
    assert not rep_it["ok"]
    assert rep_it["by_type"].get("overlapping_shapes") == 1
    assert rep_it["by_type"].get("out_of_viewbox") == 1

    # 5. Vertex-coincident arc & Bezier crossings detected without false-positiving on tangencies
    arc_vcross = tmp_path / "arc_vcross.svg"
    arc_vcross.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">'
        '<path d="M20 50 A30 30 0 0 1 80 50 L50 60 V10 H10 V50 Z" fill="#112233"/>'
        "</svg>",
        encoding="utf-8",
    )
    rep_avc = audit_svg(arc_vcross, expected_viewbox="0 0 100 100")
    assert not rep_avc["ok"] and "self_crossing" in rep_avc["by_type"]

    cubic_vcross = tmp_path / "cubic_vcross.svg"
    cubic_vcross.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">'
        '<path d="M10 50 C30 20 70 20 90 50 L50 60 V10 H10 Z" fill="#112233"/>'
        "</svg>",
        encoding="utf-8",
    )
    rep_cvc = audit_svg(cubic_vcross, expected_viewbox="0 0 100 100")
    assert not rep_cvc["ok"] and "self_crossing" in rep_cvc["by_type"]

    tangent_ok = tmp_path / "tangent_ok.svg"
    tangent_ok.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">'
        '<path d="M10 10 H90 V90 H10 Z" fill="#112233"/>'
        "</svg>",
        encoding="utf-8",
    )
    assert audit_svg(tangent_ok, expected_viewbox="0 0 100 100")["ok"]

    # 6. Disconnected M...Z sliver attached to a big <path> is evaluated independently and caught!
    hidden_sliver = tmp_path / "hidden_sliver.svg"
    hidden_sliver.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1000 1000">'
        '<path id="big_plus_sliver" fill="#c62d1b" '
        'd="M 100 100 L 400 100 L 400 400 L 100 400 Z M 700 200 L 740 200 L 740 201.5 L 700 201.5 Z"/>'
        "</svg>",
        encoding="utf-8",
    )
    rep_hs = audit_svg(hidden_sliver, expected_viewbox="0 0 1000 1000", check_orphans=True)
    assert not rep_hs["ok"] and rep_hs["by_type"].get("orphan_micro_area") == 1

    # 7. Boundary-distance orphan isolation: 20x20 tile 5u from 500x500 neighbor is NOT isolated!
    adj_small = tmp_path / "adj_small.svg"
    adj_small.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1000 1000">'
        '<path id="big" fill="#c62d1b" d="M 100 100 L 600 100 L 600 600 L 100 600 Z"/>'
        '<path id="small_adj" fill="#fbf4ea" d="M 605 340 L 625 340 L 625 360 L 605 360 Z"/>'
        "</svg>",
        encoding="utf-8",
    )
    rep_adj = audit_svg(adj_small, expected_viewbox="0 0 1000 1000", check_orphans=True)
    assert rep_adj["ok"] and rep_adj["total_findings"] == 0, rep_adj["findings"]

    # 8 & 9. c5 verifier negative checks (using pytest.raises so sentinel assertions can never self-match!)
    import importlib.util
    import pytest

    c5_test_path = REPO_ROOT / "benchmarks/tasks/creative/c5-vector-mosaic-cloisonne/tests/test_vector_mosaic.py"
    spec = importlib.util.spec_from_file_location("c5_test_vector_mosaic", c5_test_path)
    assert spec and spec.loader
    c5_mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(c5_mod)

    draft_src = REPO_ROOT / "benchmarks/tasks/creative/c5-vector-mosaic-cloisonne/environment/repo/brand/emblem-draft.svg"
    pal_src = REPO_ROOT / "benchmarks/tasks/creative/c5-vector-mosaic-cloisonne/environment/repo/brand/palette.json"
    bad_pal = tmp_path / "palette.json"
    bad_pal.write_text('{"colors": ["#000000", "#ff00ff"]}', encoding="utf-8")
    dummy_clean = tmp_path / "clean.svg"
    dummy_clean.write_text(draft_src.read_text(encoding="utf-8"), encoding="utf-8")

    with pytest.raises(AssertionError, match="mutated"):
        c5_mod.validate_clean_mosaic(
            clean=dummy_clean, draft=draft_src, palette_path=bad_pal, exports_dir=tmp_path, tmp_path=tmp_path
        )

    # Smuggled tile inside #badge-frame must fail structural frame check (even with >=16 valid perimeter tiles!)
    perimeter_coords = [
        (120 + k * 140, 120) for k in range(5)
    ] + [
        (120 + k * 140, 820) for k in range(5)
    ] + [
        (120, 260 + k * 140) for k in range(3)
    ] + [
        (820, 260 + k * 140) for k in range(3)
    ]
    valid_tiles = "\n".join(
        f'<path id="t{i}" fill="{["#7a1c1c", "#c62d1b", "#e75c2a", "#f29a58", "#fbf4ea"][i % 5]}" '
        f'd="M {x} {y} l 80 0 l 0 80 l -80 0 Z"/>'
        for i, (x, y) in enumerate(perimeter_coords)
    )
    smuggled = tmp_path / "smuggled.svg"
    smuggled.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1024 1024">'
        '<g id="badge-frame">'
        '<path id="badge-outer-ring" fill="#fbf4ea" fill-rule="evenodd" d="M 80 80 L 944 80 L 944 944 L 80 944 Z M 100 100 L 100 924 L 924 924 L 924 100 Z"/>'
        '<path id="badge-disc" fill="#000000" d="M 100 100 L 924 100 L 924 924 L 100 924 Z"/>'
        '<path id="smuggled_tile" fill="#c62d1b" d="M 200 200 L 400 200 L 400 400 L 200 400 Z"/>'
        "</g>"
        f'<g id="mosaic-tiles">{valid_tiles}</g>'
        "</svg>",
        encoding="utf-8",
    )
    with pytest.raises(AssertionError, match="smuggled"):
        c5_mod.validate_clean_mosaic(
            clean=smuggled, draft=draft_src, palette_path=pal_src, exports_dir=tmp_path, tmp_path=tmp_path
        )

    # Duplicate reserved backdrop ID outside #badge-frame must fail before backdrop exemptions apply!
    dup_id_sliver = tmp_path / "dup_id_sliver.svg"
    dup_id_sliver.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1024 1024">'
        '<g id="badge-frame">'
        '<path id="badge-outer-ring" fill="#fbf4ea" fill-rule="evenodd" d="M 80 80 L 944 80 L 944 944 L 80 944 Z M 100 100 L 100 924 L 924 924 L 924 100 Z"/>'
        '<path id="badge-disc" fill="#000000" d="M 100 100 L 924 100 L 924 924 L 100 924 Z"/>'
        "</g>"
        f'<g id="mosaic-tiles">{valid_tiles}'
        '<path id="badge-disc" fill="#e75c2a" d="M 480 499 L 520 499 L 520 500.5 L 480 500.5 Z"/>'
        "</g></svg>",
        encoding="utf-8",
    )
    with pytest.raises(AssertionError, match="duplicate element IDs"):
        c5_mod.validate_clean_mosaic(
            clean=dup_id_sliver, draft=draft_src, palette_path=pal_src, exports_dir=tmp_path, tmp_path=tmp_path
        )

    # Missing concentric center jewel must fail even with valid frame + 16 disjoint tiles
    no_jewel = tmp_path / "no_jewel.svg"
    no_jewel.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1024 1024">'
        '<g id="badge-frame">'
        '<path id="badge-outer-ring" fill="#fbf4ea" fill-rule="evenodd" d="M 80 80 L 944 80 L 944 944 L 80 944 Z M 100 100 L 100 924 L 924 924 L 924 100 Z"/>'
        '<path id="badge-disc" fill="#000000" d="M 100 100 L 924 100 L 924 924 L 100 924 Z"/>'
        "</g>"
        f'<g id="mosaic-tiles">{valid_tiles}</g>'
        "</svg>",
        encoding="utf-8",
    )
    with pytest.raises(AssertionError, match="annular center ring"):
        c5_mod.validate_clean_mosaic(
            clean=no_jewel, draft=draft_src, palette_path=pal_src, exports_dir=tmp_path, tmp_path=tmp_path
        )

    # 10. 3-level nested even-odd island sliver inside a ring's hole must split independently & get caught!
    nested_sliver = tmp_path / "nested_sliver.svg"
    nested_sliver.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1000 1000">'
        '<path id="ring_with_island_sliver" fill="#c62d1b" fill-rule="evenodd" '
        'd="M 100 100 L 900 100 L 900 900 L 100 900 Z '
        'M 200 200 L 800 200 L 800 800 L 200 800 Z '
        'M 480 499 L 520 499 L 520 500.5 L 480 500.5 Z"/>'
        "</svg>",
        encoding="utf-8",
    )
    rep_ns = audit_svg(nested_sliver, expected_viewbox="0 0 1000 1000", check_orphans=True)
    assert not rep_ns["ok"] and rep_ns["by_type"].get("orphan_micro_area") == 1

    # 11. Equivalent arc subdivisions (R=400, R=1000 in 2048x2048, and scale(1000)) must all report 0 overlap!
    arc_subdiv = tmp_path / "arc_subdiv.svg"
    arc_subdiv.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1024 1024">'
        '<path id="ext_semi" fill="#c62d1b" d="M 112 512 A 400 400 0 0 1 912 512 L 960 512 L 960 60 L 64 60 L 64 512 Z"/>'
        '<path id="int_quarters" fill="#e75c2a" d="M 112 512 A 400 400 0 0 1 512 112 A 400 400 0 0 1 912 512 Z"/>'
        "</svg>",
        encoding="utf-8",
    )
    rep_asub = audit_svg(arc_subdiv, expected_viewbox="0 0 1024 1024", check_overlaps=True)
    assert rep_asub["ok"] and rep_asub["overlap_pair_count"] == 0, rep_asub["findings"]

    arc_r1000 = tmp_path / "arc_r1000.svg"
    arc_r1000.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 2048 2048">'
        '<path id="ext_semi" fill="#c62d1b" d="M 24 1024 A 1000 1000 0 0 1 2024 1024 L 2040 1024 L 2040 10 L 8 10 L 8 1024 Z"/>'
        '<path id="int_quarters" fill="#e75c2a" d="M 24 1024 A 1000 1000 0 0 1 1024 24 A 1000 1000 0 0 1 2024 1024 Z"/>'
        "</svg>",
        encoding="utf-8",
    )
    rep_r1000 = audit_svg(arc_r1000, expected_viewbox="0 0 2048 2048", check_overlaps=True)
    assert rep_r1000["ok"] and rep_r1000["overlap_pair_count"] == 0, rep_r1000["findings"]

    arc_scaled = tmp_path / "arc_scaled.svg"
    arc_scaled.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1024 1024">'
        '<g transform="scale(1000)">'
        '<path id="ext_semi" fill="#c62d1b" d="M 0.112 0.512 A 0.4 0.4 0 0 1 0.912 0.512 L 0.96 0.512 L 0.96 0.06 L 0.064 0.06 L 0.064 0.512 Z"/>'
        '<path id="int_quarters" fill="#e75c2a" d="M 0.112 0.512 A 0.4 0.4 0 0 1 0.512 0.112 A 0.4 0.4 0 0 1 0.912 0.512 Z"/>'
        "</g></svg>",
        encoding="utf-8",
    )
    rep_scaled = audit_svg(arc_scaled, expected_viewbox="0 0 1024 1024", check_overlaps=True)
    assert rep_scaled["ok"] and rep_scaled["overlap_pair_count"] == 0, rep_scaled["findings"]

    # 12. CSS inline declaration order & !important precedence must resolve fill accurately
    css_order = tmp_path / "css_order.svg"
    css_order.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1000 1000">'
        '<path id="last_wins" style="fill:none;fill:#c62d1b" d="M 100 100 L 400 100 L 400 400 L 100 400 Z"/>'
        '<path id="imp_wins" style="fill:#e75c2a !important;fill:none" d="M 300 150 L 600 150 L 600 450 L 300 450 Z"/>'
        "</svg>",
        encoding="utf-8",
    )
    rep_css = audit_svg(css_order, expected_viewbox="0 0 1000 1000", check_overlaps=True)
    assert not rep_css["ok"] and rep_css["by_type"].get("overlapping_shapes") == 1

    # 13. Intersecting contours inside one evenodd <path> resolve under the whole path's fill-rule (0 self-overlap,
    # and a separate <path> placed strictly inside the transparent shared strip also reports 0 overlap!)
    eo_intersect = tmp_path / "eo_intersect.svg"
    eo_intersect.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1000 1000">'
        '<path id="eo_pair" fill="#c62d1b" fill-rule="evenodd" '
        'd="M 100 100 H 500 V 500 H 100 Z M 300 100 H 700 V 500 H 300 Z"/>'
        '<path id="in_transparent_strip" fill="#fbf4ea" d="M 330 150 H 470 V 450 H 330 Z"/>'
        "</svg>",
        encoding="utf-8",
    )
    rep_eoi = audit_svg(eo_intersect, expected_viewbox="0 0 1000 1000", check_overlaps=True)
    assert rep_eoi["ok"] and rep_eoi["overlap_pair_count"] == 0, rep_eoi["findings"]

    # 13b. Internal contour crossings within one operand must appear in scanline events (60,000 sq unit overlap!)
    internal_cross = tmp_path / "internal_cross.svg"
    internal_cross.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1000 1000">'
        '<path id="tri_pair" fill="#c62d1b" fill-rule="evenodd" '
        'd="M 100 100 H 500 L 500 500 Z M 300 100 H 700 L 300 500 Z"/>'
        '<path id="enclosing_box" fill="#e75c2a" d="M 50 50 H 750 V 550 H 50 Z"/>'
        "</svg>",
        encoding="utf-8",
    )
    rep_ic = audit_svg(internal_cross, expected_viewbox="0 0 1000 1000", check_overlaps=True)
    assert not rep_ic["ok"] and rep_ic["by_type"].get("overlapping_shapes") == 1
    assert 59000.0 <= rep_ic["findings"][0]["overlap_area"] <= 61000.0

    # 13c. Detached sliver inside the canceled even-odd strip of two intersecting contours must split by actual
    # enclosing-contour parity (2 = even -> unfilled -> independent 60-unit island -> orphan_micro_area!)
    canceled_island = tmp_path / "canceled_island.svg"
    canceled_island.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1000 1000">'
        '<path id="eo_with_sliver" fill="#c62d1b" fill-rule="evenodd" '
        'd="M 100 100 H 500 V 500 H 100 Z M 300 100 H 700 V 500 H 300 Z '
        'M 380 200 H 420 V 201.5 H 380 Z"/>'
        "</svg>",
        encoding="utf-8",
    )
    rep_ci = audit_svg(canceled_island, expected_viewbox="0 0 1000 1000", check_orphans=True)
    assert not rep_ci["ok"] and rep_ci["by_type"].get("orphan_micro_area") == 1

    # 13d. Extra disconnected contour appended inside reserved #badge-outer-ring must fail frame geometry check!
    smuggled_contour = tmp_path / "smuggled_contour.svg"
    smuggled_contour.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1024 1024">'
        '<g id="badge-frame">'
        '<path id="badge-outer-ring" fill="#fbf4ea" fill-rule="evenodd" '
        'd="M 80 80 L 944 80 L 944 944 L 80 944 Z M 100 100 L 100 924 L 924 924 L 924 100 Z '
        'M 500 470 h 40 v 1.5 h -40 Z"/>'
        '<path id="badge-disc" fill="#000000" d="M 100 100 L 924 100 L 924 924 L 100 924 Z"/>'
        "</g>"
        f'<g id="mosaic-tiles">{valid_tiles}</g>'
        "</svg>",
        encoding="utf-8",
    )
    with pytest.raises(AssertionError, match="2-contour annulus"):
        c5_mod.validate_clean_mosaic(
            clean=smuggled_contour, draft=draft_src, palette_path=pal_src, exports_dir=tmp_path, tmp_path=tmp_path
        )

    # 14. c5 verifier rejects invisible center jewel, disconnected fake center ring, and non-<path> frame drawables!
    hidden_jewel = tmp_path / "hidden_jewel.svg"
    hidden_jewel.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1024 1024">'
        '<g id="badge-frame">'
        '<path id="badge-outer-ring" fill="#fbf4ea" fill-rule="evenodd" d="M 80 80 L 944 80 L 944 944 L 80 944 Z M 100 100 L 100 924 L 924 924 L 924 100 Z"/>'
        '<path id="badge-disc" fill="#000000" d="M 100 100 L 924 100 L 924 924 L 100 924 Z"/>'
        "</g>"
        f'<g id="mosaic-tiles">{valid_tiles}'
        '<path id="center-ring" opacity="0" fill="#f29a58" fill-rule="evenodd" d="M 400 400 L 624 400 L 624 624 L 400 624 Z M 440 440 L 440 584 L 584 584 L 584 440 Z"/>'
        '<path id="center-gem" display="none" fill="#fbf4ea" d="M 460 460 L 564 460 L 564 564 L 460 564 Z"/>'
        "</g></svg>",
        encoding="utf-8",
    )
    with pytest.raises(AssertionError, match="annular center ring"):
        c5_mod.validate_clean_mosaic(
            clean=hidden_jewel, draft=draft_src, palette_path=pal_src, exports_dir=tmp_path, tmp_path=tmp_path
        )

    disconn_center = tmp_path / "disconn_center.svg"
    disconn_center.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1024 1024">'
        '<g id="badge-frame">'
        '<path id="badge-outer-ring" fill="#fbf4ea" fill-rule="evenodd" d="M 80 80 L 944 80 L 944 944 L 80 944 Z M 100 100 L 100 924 L 924 924 L 924 100 Z"/>'
        '<path id="badge-disc" fill="#000000" d="M 100 100 L 924 100 L 924 924 L 100 924 Z"/>'
        "</g>"
        f'<g id="mosaic-tiles">{valid_tiles}'
        '<path id="fake-ring" fill="#f29a58" fill-rule="evenodd" '
        'd="M 400 400 L 450 400 L 450 624 L 400 624 Z M 574 400 L 624 400 L 624 624 L 574 624 Z"/>'
        '<path id="center-gem" fill="#fbf4ea" d="M 465 465 L 559 465 L 559 559 L 465 559 Z"/>'
        "</g></svg>",
        encoding="utf-8",
    )
    with pytest.raises(AssertionError, match="annular center ring"):
        c5_mod.validate_clean_mosaic(
            clean=disconn_center, draft=draft_src, palette_path=pal_src, exports_dir=tmp_path, tmp_path=tmp_path
        )

    non_path_frame = tmp_path / "non_path_frame.svg"
    non_path_frame.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1024 1024">'
        '<g id="badge-frame">'
        '<path id="badge-outer-ring" fill="#fbf4ea" fill-rule="evenodd" d="M 80 80 L 944 80 L 944 944 L 80 944 Z M 100 100 L 100 924 L 924 924 L 924 100 Z"/>'
        '<path id="badge-disc" fill="#000000" d="M 100 100 L 924 100 L 924 924 L 100 924 Z"/>'
        '<rect id="smuggled_rect" x="200" y="200" width="200" height="200" fill="#c62d1b"/>'
        "</g>"
        f'<g id="mosaic-tiles">{valid_tiles}</g>'
        "</svg>",
        encoding="utf-8",
    )
    with pytest.raises(AssertionError, match="non-<path> drawables"):
        c5_mod.validate_clean_mosaic(
            clean=non_path_frame, draft=draft_src, palette_path=pal_src, exports_dir=tmp_path, tmp_path=tmp_path
        )

    # 15. Scale-invariant arc center math under scale(100000) & exact spectral norm on shear matrix(1,0,1,1,0,0)
    from audit_svg_topology import _mat_max_scale

    assert _mat_max_scale((1.0, 0.0, 1.0, 1.0, 0.0, 0.0)) >= 1.618

    tiny_scaled_arc = tmp_path / "tiny_scaled_arc.svg"
    tiny_scaled_arc.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 100">'
        '<g transform="scale(100000)">'
        '<path fill="#c62d1b" d="M.0004 .0005 A.001 .001 0 0 1 .0016 .0005 Z"/>'
        "</g></svg>",
        encoding="utf-8",
    )
    rep_tsa = audit_svg(tiny_scaled_arc, expected_viewbox="0 0 200 100")
    assert rep_tsa["ok"] and rep_tsa["total_findings"] == 0, rep_tsa["findings"]

    # 16. No silent scanline cutoff: 301-segment subdivided edge & 151-copy repeated triangle both give exact 60,000!
    subdiv_segs = " ".join(f"L 500 {100 + k / 301.0:.6f}" for k in range(1, 302))
    subdiv_tri = tmp_path / "subdiv_tri.svg"
    subdiv_tri.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1000 1000">'
        f'<path id="tri_sub" fill="#c62d1b" fill-rule="evenodd" d="M 100 100 H 500 {subdiv_segs} L 500 500 Z M 300 100 H 700 L 300 500 Z"/>'
        '<path id="box" fill="#e75c2a" d="M 50 50 H 750 V 550 H 50 Z"/>'
        "</svg>",
        encoding="utf-8",
    )
    rep_st = audit_svg(subdiv_tri, expected_viewbox="0 0 1000 1000", check_overlaps=True)
    assert not rep_st["ok"] and rep_st["by_type"].get("overlapping_shapes") == 1
    assert 59000.0 <= rep_st["findings"][0]["overlap_area"] <= 61000.0

    rep_copies = " ".join(["M 100 100 H 500 L 500 500 Z"] * 151)
    rep_tri = tmp_path / "rep_tri.svg"
    rep_tri.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1000 1000">'
        f'<path id="tri_rep" fill="#c62d1b" fill-rule="evenodd" d="{rep_copies} M 300 100 H 700 L 300 500 Z"/>'
        '<path id="box" fill="#e75c2a" d="M 50 50 H 750 V 550 H 50 Z"/>'
        "</svg>",
        encoding="utf-8",
    )
    rep_rt = audit_svg(rep_tri, expected_viewbox="0 0 1000 1000", check_overlaps=True)
    assert not rep_rt["ok"] and rep_rt["by_type"].get("overlapping_shapes") == 1
    assert 59000.0 <= rep_rt["findings"][0]["overlap_area"] <= 61000.0

    # 17. Post-cancellation connected filled regions catch detached slivers produced by evenodd overlap!
    for fname, d_expr in (
        ("cancel_sliver_100.svg", "M 100 100 H 600 V 200 H 100 Z M 200 100 H 601 V 200 H 200 Z"),
        ("cancel_sliver_60.svg", "M 100 100 H 500 V 500 H 100 Z M 100.15 100 H 900 V 500 H 100.15 Z"),
    ):
        cp = tmp_path / fname
        cp.write_text(
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1000 1000">'
            f'<path id="p" fill="#c62d1b" fill-rule="evenodd" d="{d_expr}"/></svg>',
            encoding="utf-8",
        )
        rc = audit_svg(cp, expected_viewbox="0 0 1000 1000", check_orphans=True)
        assert not rc["ok"] and rc["by_type"].get("orphan_micro_area") == 1, f"{fname}: {rc}"

    # 18. Unpainted paths (<defs> and display="none") are excluded from foreground overlap/orphan counts
    defs_hidden = tmp_path / "defs_hidden.svg"
    defs_hidden.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">'
        '<defs><path id="def_p" fill="#c62d1b" d="M 10 10 H 60 V 60 H 10 Z"/></defs>'
        '<g display="none"><path id="hid_p" fill="#e75c2a" d="M 10 10 H 60 V 60 H 10 Z"/></g>'
        '<path id="vis_p" fill="#fbf4ea" d="M 40 40 H 90 V 90 H 40 Z"/>'
        "</svg>",
        encoding="utf-8",
    )
    rep_dh = audit_svg(defs_hidden, expected_viewbox="0 0 100 100", check_overlaps=True, check_orphans=True)
    assert rep_dh["ok"] and rep_dh["overlap_pair_count"] == 0 and rep_dh["foreground_tile_count"] == 1

    # 19. Deeply nested SVG groups (1200 levels) must audit cleanly via iterative stack without RecursionError
    deep_svg = tmp_path / "deep_1200.svg"
    deep_svg.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">'
        + "<g>" * 1200
        + '<path fill="#c62d1b" d="M 10 10 H 90 V 90 H 10 Z"/>'
        + "</g>" * 1200
        + "</svg>",
        encoding="utf-8",
    )
    rep_deep = audit_svg(deep_svg, expected_viewbox="0 0 100 100", check_overlaps=True, check_orphans=True)
    assert rep_deep["ok"] and rep_deep["path_count"] == 1

    # 20. Child overriding inherited visibility="hidden" or fill-opacity="0" IS rendered and audited!
    vis_override = tmp_path / "vis_override.svg"
    vis_override.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">'
        '<g visibility="hidden" fill-opacity="0">'
        '  <path id="p1" visibility="visible" fill-opacity="1" fill="#c62d1b" d="M 10 10 H 60 V 60 H 10 Z"/>'
        '  <path id="p2" visibility="visible" fill-opacity="1" fill="#e75c2a" d="M 40 10 H 90 V 60 H 40 Z"/>'
        "</g></svg>",
        encoding="utf-8",
    )
    rep_vo = audit_svg(vis_override, expected_viewbox="0 0 100 100", check_overlaps=True, check_orphans=True)
    assert not rep_vo["ok"] and rep_vo["by_type"].get("overlapping_shapes") == 1 and rep_vo["foreground_tile_count"] == 2

    # 21. Adjacent touching contours inside one <path> form ONE connected filled region (no false orphan!)
    adj_same_slab = tmp_path / "adj_same_slab.svg"
    for rule in ("nonzero", "evenodd"):
        adj_same_slab.write_text(
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1000 1000">'
            f'<path id="p" fill="#c62d1b" fill-rule="{rule}" '
            f'd="M 100 100 H 500 V 500 H 100 Z M 500 100 H 500.15 V 500 H 500 Z"/></svg>',
            encoding="utf-8",
        )
        rep_as = audit_svg(adj_same_slab, expected_viewbox="0 0 1000 1000", check_orphans=True)
        assert rep_as["ok"] and rep_as["foreground_tile_count"] == 1, f"{rule}: {rep_as}"

    # 22. Hidden #badge-disc (display="none") must fail c5 frame visibility contract!
    hidden_disc = tmp_path / "hidden_disc.svg"
    hidden_disc.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1024 1024">'
        '<g id="badge-frame">'
        '<path id="badge-outer-ring" fill="#fbf4ea" fill-rule="evenodd" d="M 80 80 L 944 80 L 944 944 L 80 944 Z M 100 100 L 100 924 L 924 924 L 924 100 Z"/>'
        '<path id="badge-disc" display="none" fill="#000000" d="M 100 100 L 924 100 L 924 924 L 100 924 Z"/>'
        "</g>"
        f'<g id="mosaic-tiles">{valid_tiles}</g>'
        "</svg>",
        encoding="utf-8",
    )
    with pytest.raises(AssertionError, match="visibly rendered"):
        c5_mod.validate_clean_mosaic(
            clean=hidden_disc, draft=draft_src, palette_path=pal_src, exports_dir=tmp_path, tmp_path=tmp_path
        )

    # 23. Unfilled badge-outer-ring (fill="none") must also fail c5 frame visibility check!
    unfilled_ring = tmp_path / "unfilled_ring.svg"
    unfilled_ring.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1024 1024">'
        '<g id="badge-frame">'
        '<path id="badge-outer-ring" fill="none" d="M 80 80 L 944 80 L 944 944 L 80 944 Z M 100 100 L 100 924 L 924 924 L 924 100 Z"/>'
        '<path id="badge-disc" fill="#000000" d="M 100 100 L 924 100 L 924 924 L 100 924 Z"/>'
        "</g>"
        f'<g id="mosaic-tiles">{valid_tiles}</g>'
        "</svg>",
        encoding="utf-8",
    )
    with pytest.raises(AssertionError, match="visibly rendered"):
        c5_mod.validate_clean_mosaic(
            clean=unfilled_ring, draft=draft_src, palette_path=pal_src, exports_dir=tmp_path, tmp_path=tmp_path
        )

    # 24. Subnormal-safe tiny arc radius correction (1e-200 and 1e-310) must not overflow and must catch y=-20 clip!
    for tag, rad in (("tiny_rad_1e200", "1e-200"), ("tiny_rad_1e310", "1e-310")):
        tiny_rad_arc = tmp_path / f"{tag}.svg"
        tiny_rad_arc.write_text(
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">'
            f'<path fill="#c62d1b" d="M 10 20 A {rad} {rad} 0 0 1 90 20 Z"/>'
            "</svg>",
            encoding="utf-8",
        )
        rep_tra = audit_svg(tiny_rad_arc, expected_viewbox="0 0 100 100")
        assert not rep_tra["ok"] and "out_of_viewbox" in rep_tra["by_type"], f"{tag}: {rep_tra}"

    # 25. Equivalent quadratic Bezier subdivisions (1 Q vs 2 Qs) must report 0 artificial overlap,
    # and extreme --min-overlap-area-ratio 0 fails closed with curve_precision_limit instead of false overlap!
    quad_subdiv = tmp_path / "quad_subdiv.svg"
    quad_subdiv.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1000 1000">'
        '<path id="q_one" fill="#c62d1b" d="M 100 500 Q 500 100 900 500 V 100 H 100 Z"/>'
        '<path id="q_two" fill="#e75c2a" d="M 100 500 Q 300 300 500 300 Q 700 300 900 500 Z"/>'
        "</svg>",
        encoding="utf-8",
    )
    rep_qs = audit_svg(quad_subdiv, expected_viewbox="0 0 1000 1000", check_overlaps=True)
    assert rep_qs["ok"] and rep_qs["overlap_pair_count"] == 0, rep_qs["findings"]

    rep_qs_zero = audit_svg(
        quad_subdiv, expected_viewbox="0 0 1000 1000", check_overlaps=True, min_overlap_area_ratio=0.0
    )
    assert not rep_qs_zero["ok"]
    assert "curve_precision_limit" in rep_qs_zero["by_type"]
    assert rep_qs_zero["overlap_pair_count"] == 0

    # 25b. Quadratic chord-error bound m_q / (4*n^2) must hold tightly on 24x24 viewBox touching tiles
    from audit_svg_topology import _quad_steps

    q_steps, q_err = _quad_steps((2.0, 12.0), (12.0, 2.0), (22.0, 12.0), 1.0, max_err=0.005)
    assert q_err is None and q_steps >= 32  # m_q=20 => sqrt(20 / (4 * 0.005)) = 31.62 => 32
    quad_24 = tmp_path / "quad_24.svg"
    quad_24.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
        '<path id="q24_a" fill="#c62d1b" d="M 2 12 Q 12 2 22 12 V 2 H 2 Z"/>'
        '<path id="q24_b" fill="#e75c2a" d="M 2 12 Q 7 7 12 7 Q 17 7 22 12 Z"/>'
        "</svg>",
        encoding="utf-8",
    )
    rep_q24 = audit_svg(quad_24, expected_viewbox="0 0 24 24", check_overlaps=True)
    assert rep_q24["ok"] and rep_q24["overlap_pair_count"] == 0, rep_q24["findings"]

    # 25c. c5 verifier test.sh must never put agent-writable /workspace on PYTHONPATH
    c5_test_sh = (
        REPO_ROOT / "benchmarks" / "tasks" / "creative" / "c5-vector-mosaic-cloisonne" / "tests" / "test.sh"
    ).read_text(encoding="utf-8")
    assert "/workspace" not in c5_test_sh
    assert "cd /tests" in c5_test_sh
    assert "PYTHONPATH=/tests" in c5_test_sh
    assert "PYTHONSAFEPATH=1" in c5_test_sh

    # 26. Transparent / zero-alpha fills (including CSS Color 4 slash syntax) excluded, and <style> rejected!
    transp_fill = tmp_path / "transp_fill.svg"
    transp_fill.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">'
        '<path id="p_tr" fill="transparent" d="M 10 10 H 60 V 60 H 10 Z"/>'
        '<path id="p_rgba0" fill="rgba(198,45,27,0)" d="M 10 10 H 60 V 60 H 10 Z"/>'
        '<path id="p_css4" fill="rgba(198 45 27 / 0)" d="M 10 10 H 60 V 60 H 10 Z"/>'
        '<path id="p_rgb4" fill="rgb(198 45 27 / 0%)" d="M 10 10 H 60 V 60 H 10 Z"/>'
        '<path id="p_vis" fill="#c62d1b" d="M 40 40 H 90 V 90 H 40 Z"/>'
        "</svg>",
        encoding="utf-8",
    )
    rep_tf = audit_svg(transp_fill, expected_viewbox="0 0 100 100", check_overlaps=True, check_orphans=True)
    assert rep_tf["ok"] and rep_tf["overlap_pair_count"] == 0 and rep_tf["foreground_tile_count"] == 1

    style_blk = tmp_path / "style_blk.svg"
    style_blk.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">'
        "<style>.h{display:none}</style>"
        '<path class="h" fill="#c62d1b" d="M 10 10 H 60 V 60 H 10 Z"/>'
        "</svg>",
        encoding="utf-8",
    )
    rep_sb = audit_svg(style_blk, expected_viewbox="0 0 100 100", check_overlaps=True)
    assert not rep_sb["ok"] and "unsupported_stylesheet" in rep_sb["by_type"]


def test_base_and_example_configs_use_valid_v2_schema_and_policies():
    v1_forbidden_top_keys = {"agent", "snapshot", "autoupdate", "provider", "plugin"}
    config_files = [REPO_ROOT / "configs" / "base.jsonc", *sorted((REPO_ROOT / "configs" / "examples").glob("*.jsonc"))]
    assert len(config_files) >= 3

    for cfg_path in config_files:
        cfg = load_jsonc(cfg_path)
        bad_top = sorted(v1_forbidden_top_keys & set(cfg.keys()))
        assert not bad_top, f"{cfg_path.name} uses deprecated V1 top-level keys: {bad_top}"

        policy_errs = validate_v2_policies(cfg.get("policies"))
        assert not policy_errs, f"{cfg_path.name} has invalid OpenCode V2 policies: {policy_errs}"

        mcp_servers = (cfg.get("mcp") or {}).get("servers") or {}
        for sname, scfg in mcp_servers.items():
            assert "enabled" not in scfg, f"{cfg_path.name} mcp.servers.{sname} uses V1 'enabled' instead of V2 'disabled'"

        # Enforce permanent rejected-default MCP ledger (e.g. context7 must not be re-enabled by default in examples)
        ledger = json.loads((REPO_ROOT / "manifests" / "skill-decisions.json").read_text(encoding="utf-8"))
        rejected_mcps = {
            m["id"]
            for m in (ledger.get("mcp_servers") or [])
            if m.get("status") in {"rejected", "rejected_default"}
        }
        for sname, scfg in mcp_servers.items():
            if sname in rejected_mcps:
                assert scfg.get("disabled") is True, (
                    f"{cfg_path.name} enables rejected MCP server {sname!r} by default; "
                    "see manifests/skill-decisions.json and docs/SKILL_EVAL_LEDGER.md."
                )

    base = load_jsonc(REPO_ROOT / "configs" / "base.jsonc")
    assert "model" not in base, "configs/base.jsonc must omit hardcoded model so users choose their own default"
    assert base["agents"]["explore"]["disabled"] is True
    assert base["agents"]["general"]["disabled"] is True


def test_public_runtime_docs_and_governance_have_no_legacy_migration_baggage():
    assert (REPO_ROOT / "AGENTS.md").is_file(), "Missing root repo-principles AGENTS.md"
    assert (REPO_ROOT / ".github" / "copilot-instructions.md").is_file(), "Missing .github/copilot-instructions.md"
    pr_tmpl = REPO_ROOT / ".github" / "PULL_REQUEST_TEMPLATE.md"
    assert pr_tmpl.is_file(), "Missing .github/PULL_REQUEST_TEMPLATE.md"
    pr_text = pr_tmpl.read_text(encoding="utf-8").lower()
    assert "benchmark" in pr_text and "verification" in pr_text

    forbidden_re = re.compile(r"(oh-my-opencode-slim|opencode-patches|legacy_omos)", re.IGNORECASE)
    scan_targets = [
        REPO_ROOT / "README.md",
        REPO_ROOT / "docs" / "CAPABILITY_VS_ORCHESTRATION.md",
        REPO_ROOT / "bin" / "toolkit",
        REPO_ROOT / "tests" / "test_toolkit_cli.py",
        *sorted((REPO_ROOT / "lib").rglob("*.py")),
        *sorted((REPO_ROOT / "configs").rglob("*.jsonc")),
        *sorted((REPO_ROOT / "agents").glob("*.md")),
        *sorted((REPO_ROOT / "global").glob("*.md")),
    ]
    for fp in scan_targets:
        text = fp.read_text(encoding="utf-8")
        m = forbidden_re.search(text)
        assert m is None, f"Forbidden legacy/personal migration reference {m.group(0)!r} in {fp.relative_to(REPO_ROOT)}"


def test_benchmark_label_workflow_security_and_matching():
    wf_path = REPO_ROOT / ".github" / "workflows" / "benchmark-label.yml"
    assert wf_path.is_file(), "Missing .github/workflows/benchmark-label.yml"
    wf = wf_path.read_text(encoding="utf-8")

    # Security invariants for metadata-only pull_request_target labeler workflow
    assert "pull_request_target:" in wf and "workflow_dispatch:" in wf
    assert "actions/checkout" not in wf, "benchmark-label workflow must never check out untrusted PR code"
    assert "contents: write" not in wf, "benchmark-label workflow must not request contents: write"
    assert "issues: write" in wf and "pull-requests: write" in wf
    assert re.search(r"actions/github-script@[0-9a-f]{40}", wf), "actions/github-script must be pinned to a full commit SHA"
    assert "const NEEDS_LABEL = 'needs:benchmark';" in wf
    assert "const EXEMPT_LABEL = 'benchmark:exempt';" in wf
    assert "github.paginate(github.rest.pulls.listFiles" in wf, "must paginate PR files beyond page 1"
    assert "github.paginate(github.rest.issues.listLabelsOnIssue" in wf, "must fetch live PR labels"
    assert "github.event.label.name == 'benchmark:exempt'" in wf, "must guard labeled/unlabeled to avoid loops"
    assert "edited" in wf and "github.event.changes.base != null" in wf, "must reconcile labels when PR base changes"
    assert "livePr.changed_files > files.length" in wf and "refusing to mutate" in wf, (
        "must fail closed without mutating labels when PR file list is truncated"
    )

    intake_path = REPO_ROOT / ".github" / "workflows" / "pr-intake.yml"
    assert intake_path.is_file(), "Missing .github/workflows/pr-intake.yml"
    intake = intake_path.read_text(encoding="utf-8")
    assert "pull_request_target:" in intake and "actions/checkout" not in intake
    assert re.search(r"mv2sa/\.github/\.github/workflows/pr-intake\.yml@[0-9a-f]{40}", intake), (
        "pr-intake workflow must pin mv2sa/.github reusable workflow to a full commit SHA"
    )
    assert "benchmarks/reports/" in intake and "benchmarks/uv.lock" in intake

    script_section = wf.split("script: |", 1)[1]
    assert "${{" not in script_section, "must not interpolate GitHub expressions inside script body"

    watched_m = re.search(r"const WATCHED_RE = /(.+)/;", script_section)
    report_m = re.search(r"const REPORT_RE = /(.+)/;", script_section)
    assert watched_m and report_m, "Missing WATCHED_RE or REPORT_RE in benchmark-label workflow"

    watched_re = re.compile(watched_m.group(1).replace(r"\/", "/"))
    report_re = re.compile(report_m.group(1).replace(r"\/", "/"))

    # Watched paths
    for p in ("agents/reviewer.md", "skills/core/skill-creator/SKILL.md", "global/AGENTS.md"):
        assert watched_re.search(p), f"Expected watched match for {p}"
    for p in ("AGENTS.md", "README.md", "lib/toolkit/installer.py", "benchmarks/reports/x/report.md"):
        assert not watched_re.search(p), f"Unexpected watched match for {p}"

    # Report evidence matching (requires both report.md and summary.json in same named run directory)
    def eval_needs_label(files: list[dict], labels: set[str] | None = None) -> bool:
        labels = labels or set()
        touches = any(
            watched_re.search(f["filename"]) or (f.get("previous_filename") and watched_re.search(f["previous_filename"]))
            for f in files
        )
        by_dir: dict[str, set[str]] = {}
        for f in files:
            if f.get("status") == "removed":
                continue
            if f.get("status") == "renamed" and (f.get("changes") or 0) <= 0:
                continue
            m = report_re.search(f["filename"])
            if m:
                by_dir.setdefault(m.group(1), set()).add(m.group(2))
        has_evidence = any({"report.md", "summary.json"}.issubset(arts) for arts in by_dir.values())
        return touches and not has_evidence and "benchmark:exempt" not in labels

    # Agent edit without benchmark report -> needs:benchmark
    assert eval_needs_label([{"filename": "agents/reviewer.md", "status": "modified"}]) is True
    # Rename out of agents/ -> still triggers needs:benchmark
    assert eval_needs_label([{"filename": "archive/old.md", "previous_filename": "agents/old.md", "status": "renamed", "changes": 0}]) is True
    # Report.md alone without summary.json -> still needs:benchmark
    assert eval_needs_label([
        {"filename": "agents/reviewer.md", "status": "modified"},
        {"filename": "benchmarks/reports/run1/report.md", "status": "added"},
    ]) is True
    # Report.md and summary.json in different folders -> still needs:benchmark
    assert eval_needs_label([
        {"filename": "agents/reviewer.md", "status": "modified"},
        {"filename": "benchmarks/reports/run1/report.md", "status": "added"},
        {"filename": "benchmarks/reports/run2/summary.json", "status": "added"},
    ]) is True
    # Removing an old report does not count as evidence
    assert eval_needs_label([
        {"filename": "agents/reviewer.md", "status": "modified"},
        {"filename": "benchmarks/reports/old/report.md", "status": "removed"},
        {"filename": "benchmarks/reports/old/summary.json", "status": "removed"},
    ]) is True
    # Pure zero-change rename of an old report does not count as evidence
    assert eval_needs_label([
        {"filename": "agents/reviewer.md", "status": "modified"},
        {"filename": "benchmarks/reports/new/report.md", "status": "renamed", "changes": 0},
        {"filename": "benchmarks/reports/new/summary.json", "status": "renamed", "changes": 0},
    ]) is True
    # Matched pair in same run directory clears needs:benchmark
    assert eval_needs_label([
        {"filename": "agents/reviewer.md", "status": "modified"},
        {"filename": "benchmarks/reports/run1/report.md", "status": "added"},
        {"filename": "benchmarks/reports/run1/summary.json", "status": "added"},
    ]) is False
    # benchmark:exempt label clears needs:benchmark
    assert eval_needs_label([{"filename": "global/AGENTS.md", "status": "modified"}], {"benchmark:exempt"}) is False
    # Unrelated installer/doc edits do not trigger needs:benchmark
    assert eval_needs_label([{"filename": "lib/toolkit/installer.py", "status": "modified"}, {"filename": "AGENTS.md", "status": "modified"}]) is False


def test_post_pass2_hosted_review_policy_parity_and_safeguards():
    policy_files = (
        REPO_ROOT / "global" / "AGENTS.md",
        REPO_ROOT / "skills" / "core" / "execute-end-to-end" / "SKILL.md",
        REPO_ROOT / "prompts" / "master-execution-prompt.md",
    )
    required_clauses = (
        "preserve pass 1 independent review",
        "local invocation caps",
        "`<=2` total calls routine / `<=4` total calls milestone across both passes",
        "verifiable independent hosted review",
        "every uncovered path through the exact final revision",
        "required scope and expertise",
        "zero unresolved blockers or open threads",
        "passing required ci",
        "no stricter project gate or mandatory human, specialist, or owner decision remaining",
        "generic green status",
        "author self-review",
        "stale approvals",
        "missing/partial coverage",
        "unrelated deltas",
        "wrong-scope reviews",
        "planned pr",
        "without manufacturing an owner approval request",
        "explicitly pending",
    )
    fallback = (
        "never claim the gate passed. Otherwise leave the gate uncleared and report `INCOMPLETE` "
        "with the exact revision, uncovered paths and missing independent review "
        "(`@reviewer` for code, `@security-reviewer` for security). "
        "A cap or coverage gap alone never warrants extra local calls, human, specialist or manual escalation, "
        "or requests for reviewer identity, owner approval or a waiver. "
        "Honor separately mandated human, specialist and owner gates, including owner-only product or policy decisions."
    )
    forbidden_specifics = re.compile(r"\b(gaia|pr\s*#?93|wave\s*2|marcos)\b", re.IGNORECASE)

    for path in policy_files:
        text = path.read_text(encoding="utf-8")
        low = text.lower()
        assert "hand them to a human without clearing the gate" not in low, (
            f"{path.relative_to(REPO_ROOT)} still contains the old unconditional human-handoff sentence"
        )
        assert "leave the gate uncleared for independent human/specialist review" not in low, path
        assert text.count(fallback) == 1, path
        for clause in required_clauses:
            assert clause in low, f"{path.relative_to(REPO_ROOT)} missing required hosted-review safeguard: {clause!r}"
        m = forbidden_specifics.search(text)
        assert m is None, f"{path.relative_to(REPO_ROOT)} must remain generic (found {m.group(0)!r})"


def test_capability_vs_orchestration_architecture_guidance():
    arch_doc = REPO_ROOT / "docs" / "CAPABILITY_VS_ORCHESTRATION.md"
    assert arch_doc.is_file(), "Missing docs/CAPABILITY_VS_ORCHESTRATION.md"
    arch_low = arch_doc.read_text(encoding="utf-8").lower()

    required_invariants = (
        "reusable, independently benchmarkable specialist behavior",
        "evidence gates",
        "persistent identities",
        "social relationships",
        "project/platform rules",
        "assignments and per-run routing",
        "budgets",
        "approvals",
        "history",
        "outcome evaluation",
        "isolated capability benchmark evaluation",
        "live orchestration/product outcome evaluation",
        "abstract capabilities and required tools",
        "verified, permitted implementations",
        "capability never grants authority",
        "absence must be explicit",
        "fail closed",
        "alternative runtimes",
        "without installing `mv2sa/agent-toolkit`",
        "reusable placement test",
        "sanitized feedback",
        "contributing.md",
        "manifests/skill-decisions.json",
    )
    for clause in required_invariants:
        assert clause in arch_low, f"docs/CAPABILITY_VS_ORCHESTRATION.md missing required invariant: {clause!r}"

    linked_guidance_files = (
        REPO_ROOT / "AGENTS.md",
        REPO_ROOT / "CONTRIBUTING.md",
        REPO_ROOT / "README.md",
        REPO_ROOT / ".github" / "copilot-instructions.md",
        REPO_ROOT / ".github" / "PULL_REQUEST_TEMPLATE.md",
        REPO_ROOT / ".github" / "ISSUE_TEMPLATE" / "config.yml",
        REPO_ROOT / ".github" / "ISSUE_TEMPLATE" / "new-skill-proposal.yml",
        REPO_ROOT / ".github" / "ISSUE_TEMPLATE" / "new-agent-proposal.yml",
    )
    for path in linked_guidance_files:
        text = path.read_text(encoding="utf-8")
        assert "docs/CAPABILITY_VS_ORCHESTRATION.md" in text, (
            f"{path.relative_to(REPO_ROOT)} must link docs/CAPABILITY_VS_ORCHESTRATION.md"
        )

    for guidance_path in (REPO_ROOT / "AGENTS.md", REPO_ROOT / "CONTRIBUTING.md"):
        low = guidance_path.read_text(encoding="utf-8").lower()
        for clause in (
            "capability layer",
            "persistent identities",
            "social relationships",
            "outcome evaluation",
            "capability never grants authority",
            "absence must be explicit",
            "alternative runtimes",
            "sanitized feedback",
        ):
            assert clause in low, (
                f"{guidance_path.relative_to(REPO_ROOT)} missing capability-vs-orchestration invariant: {clause!r}"
            )

    skill_tmpl = (REPO_ROOT / ".github" / "ISSUE_TEMPLATE" / "new-skill-proposal.yml").read_text(encoding="utf-8").lower()
    assert "unless proven to beat control" in skill_tmpl, (
        "new-skill-proposal.yml must preserve the evidence-based exception for skills proven to beat control"
    )


_GIT_ENV_STRIP = (
    "GIT_DIR",
    "GIT_WORK_TREE",
    "GIT_INDEX_FILE",
    "GIT_COMMON_DIR",
    "GIT_OBJECT_DIRECTORY",
    "GIT_ALTERNATE_OBJECT_DIRECTORIES",
)


def _clean_git_env(
    ceiling: Path | None = None, extra: dict[str, str] | None = None
) -> dict[str, str]:
    env = {
        **os.environ,
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
    }
    for var in _GIT_ENV_STRIP:
        env.pop(var, None)
    if ceiling is not None:
        env["GIT_CEILING_DIRECTORIES"] = str(ceiling)
    if extra:
        env.update(extra)
    return env


def _git(repo: Path, *args: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        check=True,
        env=env if env is not None else _clean_git_env(),
    )


def _init_disposable_repo(repo: Path) -> None:
    repo.mkdir(parents=True, exist_ok=True)
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "user.name", "Test User")
    (repo / "unstaged.txt").write_text("base unstaged\n", encoding="utf-8")
    (repo / "both.txt").write_text("base both\n", encoding="utf-8")
    (repo / "rename_src.txt").write_text("base rename\n", encoding="utf-8")
    _git(repo, "add", "unstaged.txt", "both.txt", "rename_src.txt")
    _git(repo, "commit", "-m", "initial commit")


def test_check_delivery_state_fails_closed_on_git_errors_and_non_repo(
    tmp_path: Path, monkeypatch, capsys
):
    script = REPO_ROOT / "skills/core/execute-end-to-end/scripts/check_delivery_state.py"
    clean_env = _clean_git_env(ceiling=tmp_path)

    # 1. Non-repository directory via CLI (TMPDIR-safe via GIT_CEILING_DIRECTORIES).
    non_repo = tmp_path / "not-a-repo"
    non_repo.mkdir()
    cli_non_repo = subprocess.run(
        [sys.executable, str(script), str(non_repo)],
        capture_output=True,
        text=True,
        check=False,
        env=clean_env,
    )
    assert cli_non_repo.returncode != 0
    non_repo_data = json.loads(cli_non_repo.stdout)
    assert non_repo_data["ok"] is False
    assert non_repo_data["branches"] == []
    assert non_repo_data["changed_files"] == []
    assert non_repo_data["untracked_files"] == []
    assert any("git status" in err for err in non_repo_data["errors"])
    assert any("git branch" in err for err in non_repo_data["errors"])

    # 2. Separate failures for `git status`, `git branch`, and missing `git` binary.
    repo = tmp_path / "repo"
    _init_disposable_repo(repo)
    for var in _GIT_ENV_STRIP:
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    real_run = subprocess.run

    def fail_status(cmd, *args, **kwargs):
        if "status" in cmd:
            return subprocess.CompletedProcess(
                cmd, 128, stdout=b"", stderr=b"fatal: simulated status failure"
            )
        return real_run(cmd, *args, **kwargs)

    monkeypatch.setattr(check_delivery_state.subprocess, "run", fail_status)
    rc_status = check_delivery_state.main([str(repo)])
    status_out = json.loads(capsys.readouterr().out)
    assert rc_status != 0
    assert status_out["ok"] is False
    assert status_out["branches"] == ["main"]
    assert status_out["changed_files"] == []
    assert status_out["untracked_files"] == []
    assert any("git status" in err and "128" in err for err in status_out["errors"])

    def fail_branch(cmd, *args, **kwargs):
        if "branch" in cmd:
            return subprocess.CompletedProcess(
                cmd, 128, stdout=b"", stderr=b"fatal: simulated branch failure"
            )
        return real_run(cmd, *args, **kwargs)

    monkeypatch.setattr(check_delivery_state.subprocess, "run", fail_branch)
    rc_branch = check_delivery_state.main([str(repo)])
    branch_out = json.loads(capsys.readouterr().out)
    assert rc_branch != 0
    assert branch_out["ok"] is False
    assert branch_out["branches"] == []
    assert any("git branch" in err and "128" in err for err in branch_out["errors"])

    def missing_git(cmd, *args, **kwargs):
        raise FileNotFoundError("git binary not found")

    monkeypatch.setattr(check_delivery_state.subprocess, "run", missing_git)
    rc_missing = check_delivery_state.main([str(repo)])
    missing_out = json.loads(capsys.readouterr().out)
    assert rc_missing != 0
    assert missing_out["ok"] is False
    assert any("failed to execute" in err for err in missing_out["errors"])

    # Missing `git` executable on PATH (`shutil.which` returns None) must fail closed cleanly.
    monkeypatch.setattr(check_delivery_state.shutil, "which", lambda *a, **kw: None)
    rc_no_which = check_delivery_state.main([str(repo)])
    no_which_out = json.loads(capsys.readouterr().out)
    assert rc_no_which != 0
    assert no_which_out["ok"] is False
    assert any("git executable not found" in err for err in no_which_out["errors"])

    # Broken `.git` gitfile fails closed before spawning Git.
    monkeypatch.undo()
    broken_gf_repo = tmp_path / "broken-gitfile-repo"
    broken_gf_repo.mkdir()
    (broken_gf_repo / ".git").write_text("gitdir: /nonexistent/gitdir\n", encoding="utf-8")
    cli_broken_gf = subprocess.run(
        [sys.executable, str(script), str(broken_gf_repo)],
        capture_output=True,
        text=True,
        check=False,
        env=clean_env,
    )
    assert cli_broken_gf.returncode != 0
    broken_gf_data = json.loads(cli_broken_gf.stdout)
    assert broken_gf_data["ok"] is False
    assert any("gitdir" in err for err in broken_gf_data["errors"])

    # Restore env for in-process SubprocessError check.
    for var in _GIT_ENV_STRIP:
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)

    # Failing `preexec_fn` (e.g. `fchdir` raising PermissionError -> SubprocessError) fails closed cleanly.
    def fail_fchdir_subprocess(cmd, *args, **kwargs):
        raise subprocess.SubprocessError("Exception occurred in preexec_fn: fchdir permission denied")

    monkeypatch.setattr(check_delivery_state.subprocess, "run", fail_fchdir_subprocess)
    rc_fchdir = check_delivery_state.main([str(repo)])
    fchdir_out = json.loads(capsys.readouterr().out)
    assert rc_fchdir != 0
    assert fchdir_out["ok"] is False
    assert any("failed to execute" in err for err in fchdir_out["errors"])

    # Also verify a real bare repo (where `git status` fails while `git branch` succeeds).
    monkeypatch.undo()
    bare = tmp_path / "bare.git"
    subprocess.run(
        ["git", "init", "--bare", "-b", "main", str(bare)],
        check=True,
        capture_output=True,
        env=clean_env,
    )
    cli_bare = subprocess.run(
        [sys.executable, str(script), str(bare)],
        capture_output=True,
        text=True,
        check=False,
        env=clean_env,
    )
    assert cli_bare.returncode != 0
    bare_data = json.loads(cli_bare.stdout)
    assert bare_data["ok"] is False
    assert any("git status" in err for err in bare_data["errors"])


def test_check_delivery_state_preserves_index_and_staging_across_mtime_change(tmp_path: Path):
    script = REPO_ROOT / "skills/core/execute-end-to-end/scripts/check_delivery_state.py"
    repo = tmp_path / "repo"
    _init_disposable_repo(repo)
    worktree = tmp_path / "linked-wt"
    _git(repo, "worktree", "add", "-b", "wt-branch", str(worktree))

    env = _clean_git_env(extra={"GIT_OPTIONAL_LOCKS": "1"})

    for idx, wt in enumerate((repo, worktree)):
        staged_file = wt / f"staged_{idx}.txt"
        staged_file.write_text("same content\n", encoding="utf-8")
        _git(wt, "add", staged_file.name)

        index_rel = _git(wt, "rev-parse", "--git-path", "index").stdout.strip()
        index_path = Path(index_rel)
        if not index_path.is_absolute():
            index_path = (wt / index_path).resolve()

        index_bytes_before = index_path.read_bytes()
        index_sha_before = hashlib.sha256(index_bytes_before).hexdigest()
        stage_before = _git(wt, "ls-files", "--stage").stdout

        stat_res = staged_file.stat()
        os.utime(staged_file, (stat_res.st_atime + 10, stat_res.st_mtime + 10))

        proc = subprocess.run(
            [sys.executable, str(script), str(wt)],
            capture_output=True,
            text=True,
            check=False,
            env=env,
        )
        assert proc.returncode == 0, proc.stdout + proc.stderr
        data = json.loads(proc.stdout)
        assert data["ok"] is True
        assert data["errors"] == []
        assert staged_file.name in data["changed_files"]

        index_bytes_after = index_path.read_bytes()
        assert index_bytes_after == index_bytes_before
        assert hashlib.sha256(index_bytes_after).hexdigest() == index_sha_before
        assert _git(wt, "ls-files", "--stage").stdout == stage_before


def test_check_delivery_state_reports_worktree_changes_and_secrets(tmp_path: Path):
    script = REPO_ROOT / "skills/core/execute-end-to-end/scripts/check_delivery_state.py"
    repo = tmp_path / "repo"
    _init_disposable_repo(repo)
    worktree = tmp_path / "linked-wt"
    _git(repo, "worktree", "add", "-b", "wt-branch", str(worktree))
    # Verify `column.branch = always` does not corrupt branch parsing.
    _git(repo, "config", "column.branch", "always")

    env = _clean_git_env(extra={"COLUMNS": "200"})

    for wt in (repo, worktree):
        # Staged-only file
        (wt / "staged_only.txt").write_text("staged\n", encoding="utf-8")
        _git(wt, "add", "staged_only.txt")

        # Unstaged-only modification to tracked file
        (wt / "unstaged.txt").write_text("unstaged edit\n", encoding="utf-8")

        # Tracked file with BOTH staged and unstaged changes (MM)
        (wt / "both.txt").write_text("staged v1\n", encoding="utf-8")
        _git(wt, "add", "both.txt")
        (wt / "both.txt").write_text("unstaged v2\n", encoding="utf-8")

        # Newly added file with BOTH staged and unstaged changes (AM)
        (wt / "added_both.txt").write_text("added v1\n", encoding="utf-8")
        _git(wt, "add", "added_both.txt")
        (wt / "added_both.txt").write_text("added v2\n", encoding="utf-8")

        # Renamed file (R )
        _git(wt, "mv", "rename_src.txt", "rename_dst.txt")

        # Untracked files (top-level, leading/trailing spaces, and nested directory)
        (wt / "untracked.txt").write_text("untracked\n", encoding="utf-8")
        (wt / " spaced name .txt").write_text("spaces\n", encoding="utf-8")
        nested_dir = wt / "sub"
        nested_dir.mkdir()
        (nested_dir / "nested_untracked.txt").write_text("nested\n", encoding="utf-8")

        proc = subprocess.run(
            [sys.executable, str(script), str(wt)],
            capture_output=True,
            text=True,
            check=False,
            env=env,
        )
        assert proc.returncode == 0, proc.stdout + proc.stderr
        data = json.loads(proc.stdout)
        assert data["ok"] is True
        assert data["errors"] == []
        assert set(data["branches"]) == {"main", "wt-branch"}
        expected_changed = [
            "added_both.txt",
            "both.txt",
            "rename_dst.txt",
            "staged_only.txt",
            "unstaged.txt",
        ]
        assert sorted(data["changed_files"]) == expected_changed
        assert len(data["changed_files"]) == len(expected_changed)
        expected_untracked = [" spaced name .txt", "sub/nested_untracked.txt", "untracked.txt"]
        assert sorted(data["untracked_files"]) == expected_untracked
        assert data["secret_hits"] == []

        # Secret detection across tracked+modified and nested untracked, including subdir invocation
        synthetic_secret = "sk-" + "a" * 24
        (wt / "both.txt").write_text(f"token={synthetic_secret}\n", encoding="utf-8")
        (nested_dir / "nested_untracked.txt").write_text(f"token={synthetic_secret}\n", encoding="utf-8")

        for target in (wt, nested_dir):
            secret_proc = subprocess.run(
                [sys.executable, str(script), str(target)],
                capture_output=True,
                text=True,
                check=False,
                env=env,
            )
            assert secret_proc.returncode == 2
            secret_data = json.loads(secret_proc.stdout)
            assert secret_data["ok"] is False
            assert secret_data["errors"] == []
            assert sorted(secret_data["secret_hits"]) == ["both.txt", "sub/nested_untracked.txt"]


def test_check_delivery_state_security_edge_cases(tmp_path: Path, monkeypatch, capsys):
    script = REPO_ROOT / "skills/core/execute-end-to-end/scripts/check_delivery_state.py"
    synthetic_secret = "sk-" + "b" * 24
    env = _clean_git_env(ceiling=tmp_path)

    # 1. Symlinked file & symlinked parent dir escaping outside worktree must NOT be read.
    outside = tmp_path / "outside"
    outside.mkdir()
    outside_secret = outside / "config.txt"
    outside_secret.write_text(f"leak={synthetic_secret}\n", encoding="utf-8")

    repo = tmp_path / "sym-repo"
    _init_disposable_repo(repo)
    (repo / "tracked_dir").mkdir()
    (repo / "tracked_dir" / "config.txt").write_text("clean\n", encoding="utf-8")
    _git(repo, "add", "tracked_dir/config.txt")
    _git(repo, "commit", "-m", "add tracked_dir")

    # Replace tracked_dir with a symlink pointing outside the repo, plus add a direct symlink file.
    (repo / "tracked_dir" / "config.txt").unlink()
    (repo / "tracked_dir").rmdir()
    (repo / "tracked_dir").symlink_to(outside)
    (repo / "direct_link.txt").symlink_to(outside_secret)

    sym_proc = subprocess.run(
        [sys.executable, str(script), str(repo)],
        capture_output=True,
        text=True,
        check=False,
        env=env,
    )
    assert sym_proc.returncode == 0, sym_proc.stdout + sym_proc.stderr
    sym_data = json.loads(sym_proc.stdout)
    assert sym_data["ok"] is True
    assert sym_data["secret_hits"] == []

    # 1b. Parent-directory swap mid-traversal: held dir_fd stays pinned to the original worktree dir.
    swap_repo = tmp_path / "swap-repo"
    _init_disposable_repo(swap_repo)
    (swap_repo / "sub").mkdir()
    (swap_repo / "sub" / "config.txt").write_text("clean\n", encoding="utf-8")
    real_os_open = os.open
    swapped = False

    def swap_parent_after_open(path, flags, *args, **kwargs):
        nonlocal swapped
        fd = real_os_open(path, flags, *args, **kwargs)
        if not swapped and path == "sub" and "dir_fd" in kwargs:
            swapped = True
            moved = tmp_path / "moved-sub"
            (swap_repo / "sub").rename(moved)
            (swap_repo / "sub").symlink_to(outside)
        return fd

    monkeypatch.setattr(check_delivery_state.os, "open", swap_parent_after_open)
    swap_root_fd, swap_root_err = check_delivery_state._open_scan_root(swap_repo)
    assert swap_root_err is None and swap_root_fd is not None
    try:
        hit, scan_err = check_delivery_state._scan_file_for_secret(swap_root_fd, b"sub/config.txt")
    finally:
        os.close(swap_root_fd)
    monkeypatch.undo()
    assert swapped is True
    assert scan_err is None
    assert hit is False

    # 1c. Root symlink substitution: opening a symlinked root fails closed, and swapping the root
    # between scanned files keeps the retained root_fd pinned to the original worktree.
    root_link = tmp_path / "root-symlink"
    root_link.symlink_to(outside)
    bad_root_fd, bad_root_err = check_delivery_state._open_scan_root(root_link)
    assert bad_root_fd is None
    assert bad_root_err is not None and "failed to open worktree root" in bad_root_err

    root_swap_repo = tmp_path / "root-swap-repo"
    _init_disposable_repo(root_swap_repo)
    (root_swap_repo / "a_first.txt").write_text("clean first\n", encoding="utf-8")
    (root_swap_repo / "config.txt").write_text("clean second\n", encoding="utf-8")
    for var in _GIT_ENV_STRIP:
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    real_scan_file = check_delivery_state._scan_file_for_secret
    root_swapped = False
    moved_root = tmp_path / "moved-root-swap-repo"

    def swap_root_between_files(root_fd: int, rel_raw: bytes):
        nonlocal root_swapped
        res = real_scan_file(root_fd, rel_raw)
        if not root_swapped and rel_raw == b"a_first.txt":
            root_swapped = True
            root_swap_repo.rename(moved_root)
            root_swap_repo.symlink_to(outside)
        return res

    monkeypatch.setattr(check_delivery_state, "_scan_file_for_secret", swap_root_between_files)
    root_swap_res = check_delivery_state.inspect_delivery_state(root_swap_repo)
    monkeypatch.undo()
    assert root_swapped is True
    assert root_swap_res["ok"] is True
    assert root_swap_res["errors"] == []
    assert root_swap_res["secret_hits"] == []

    # 1c-bis. Symlinked ancestor of target root rejected by component-by-component O_NOFOLLOW.
    anc_parent_link = tmp_path / "anc-link"
    anc_parent_link.symlink_to(outside)
    bad_anc_fd, bad_anc_err = check_delivery_state._open_scan_root(anc_parent_link / "child")
    assert bad_anc_fd is None
    assert bad_anc_err is not None and "failed to open worktree root" in bad_anc_err

    # 1c-ter. Initial directory open failure must fail closed immediately without falling
    # back to unpinned Git calls.
    missing_target = tmp_path / "vanished-repo"
    git_calls: list[list[str]] = []

    def fail_if_git_called(repo_arg: Path, args: list[str], *a, **kw):
        git_calls.append(args)
        raise AssertionError("unpinned git call should not run after initial open failure")

    monkeypatch.setattr(check_delivery_state, "_run_git", fail_if_git_called)
    missing_res = check_delivery_state.inspect_delivery_state(missing_target)
    monkeypatch.undo()
    assert missing_res["ok"] is False
    assert git_calls == []
    assert any("failed to open worktree root" in err for err in missing_res["errors"])

    # 1c-quater. Swapping `.git` immediately after pre-Git descriptor discovery (before `status`)
    # still reads the retained original `.git` descriptor and catches secrets in the worktree.
    if os.name != "nt":
        disc_repo_a = tmp_path / "disc-swap-a"
        _init_disposable_repo(disc_repo_a)
        (disc_repo_a / "both.txt").write_text(f"token={synthetic_secret}\n", encoding="utf-8")
        disc_repo_b = tmp_path / "disc-swap-b"
        _init_disposable_repo(disc_repo_b)
        (disc_repo_b / "both.txt").write_text(f"token={synthetic_secret}\n", encoding="utf-8")
        _git(disc_repo_b, "add", "both.txt")
        _git(disc_repo_b, "commit", "-m", "commit matching secret index")

        for var in _GIT_ENV_STRIP:
            monkeypatch.delenv(var, raising=False)
        monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
        monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
        real_discover = check_delivery_state._discover_repo_descriptors
        swapped_after_disc = False
        disc_moved_git = tmp_path / "disc-moved-git"

        def swap_dotgit_right_after_discovery(repo_arg, init_fd, env_arg):
            nonlocal swapped_after_disc
            res = real_discover(repo_arg, init_fd, env_arg)
            if not swapped_after_disc:
                swapped_after_disc = True
                (disc_repo_a / ".git").rename(disc_moved_git)
                (disc_repo_b / ".git").rename(disc_repo_a / ".git")
            return res

        monkeypatch.setattr(
            check_delivery_state, "_discover_repo_descriptors", swap_dotgit_right_after_discovery
        )
        try:
            disc_res = check_delivery_state.inspect_delivery_state(disc_repo_a)
        finally:
            monkeypatch.undo()
        assert swapped_after_disc is True
        assert disc_res["ok"] is False
        assert disc_res["errors"] == []
        assert "both.txt" in disc_res["secret_hits"]

    # 1c-quinquies. Status-time swap-and-restore on external GIT_WORK_TREE (with relative GIT_DIR):
    # replacing the external worktree with an empty dir during `git status` and restoring it must
    # still inspect the held descriptor and catch the secret.
    sar_repo = tmp_path / "swap-restore-repo"
    _init_disposable_repo(sar_repo)
    sar_wt = tmp_path / "swap-restore-wt"
    sar_wt.mkdir()
    (sar_wt / "secret.txt").write_text(f"token={synthetic_secret}\n", encoding="utf-8")
    sar_empty = tmp_path / "swap-restore-empty"
    sar_empty.mkdir()
    sar_moved = tmp_path / "swap-restore-moved"

    for var in _GIT_ENV_STRIP:
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_DIR", ".git")
    monkeypatch.setenv("GIT_WORK_TREE", str(sar_wt))
    real_run_git_sar = check_delivery_state._run_git
    sar_swapped = False

    def swap_and_restore_during_status(repo_arg: Path, args: list[str], *a, **kw):
        nonlocal sar_swapped
        if not sar_swapped and args and args[0] == "status":
            sar_swapped = True
            sar_wt.rename(sar_moved)
            sar_empty.rename(sar_wt)
            try:
                return real_run_git_sar(repo_arg, args, *a, **kw)
            finally:
                sar_wt.rename(sar_empty)
                sar_moved.rename(sar_wt)
        return real_run_git_sar(repo_arg, args, *a, **kw)

    monkeypatch.setattr(check_delivery_state, "_run_git", swap_and_restore_during_status)
    sar_res = check_delivery_state.inspect_delivery_state(sar_repo)
    monkeypatch.undo()
    assert sar_swapped is True
    assert sar_res["ok"] is False
    assert sar_res["errors"] == []
    assert "secret.txt" in sar_res["secret_hits"]

    # 1c-sexies. Empty `.git` directory inside a subdirectory is skipped (matching Git) so the
    # enclosing repository is discovered and its secrets are scanned.
    empty_dotgit_repo = tmp_path / "empty-dotgit-repo"
    _init_disposable_repo(empty_dotgit_repo)
    (empty_dotgit_repo / "secret.txt").write_text(f"token={synthetic_secret}\n", encoding="utf-8")
    bogus_sub = empty_dotgit_repo / "sub"
    (bogus_sub / ".git").mkdir(parents=True)
    empty_dotgit_proc = subprocess.run(
        [sys.executable, str(script), str(bogus_sub)],
        capture_output=True,
        text=True,
        check=False,
        env=env,
    )
    assert empty_dotgit_proc.returncode == 2, empty_dotgit_proc.stdout + empty_dotgit_proc.stderr
    empty_dotgit_data = json.loads(empty_dotgit_proc.stdout)
    assert empty_dotgit_data["ok"] is False
    assert empty_dotgit_data["errors"] == []
    assert "secret.txt" in empty_dotgit_data["secret_hits"]

    # 3c. Quoted GIT_ALTERNATE_OBJECT_DIRECTORIES path containing a colon (with GIT_WORK_TREE set)
    # must parse Git C-style quoting and bind each entry to a retained descriptor.
    if os.name != "nt":
        alt_obj_repo = tmp_path / "alt-obj-repo"
        _init_disposable_repo(alt_obj_repo)
        shared_objs = tmp_path / "objects:shared"
        (alt_obj_repo / ".git" / "objects").rename(shared_objs)
        (alt_obj_repo / ".git" / "objects").mkdir()
        alt_obj_wt = tmp_path / "alt-obj-wt"
        alt_obj_wt.mkdir()
        for fname in ("unstaged.txt", "both.txt", "rename_src.txt"):
            (alt_obj_wt / fname).write_text((alt_obj_repo / fname).read_text(encoding="utf-8"), encoding="utf-8")
        alt_obj_env = _clean_git_env(
            ceiling=tmp_path,
            extra={
                "GIT_DIR": str(alt_obj_repo / ".git"),
                "GIT_WORK_TREE": str(alt_obj_wt),
                "GIT_ALTERNATE_OBJECT_DIRECTORIES": f'"{shared_objs}"',
            },
        )
        alt_obj_proc = subprocess.run(
            [sys.executable, str(script), str(alt_obj_repo)],
            capture_output=True,
            text=True,
            check=False,
            env=alt_obj_env,
        )
        assert alt_obj_proc.returncode == 0, alt_obj_proc.stdout + alt_obj_proc.stderr
        alt_obj_data = json.loads(alt_obj_proc.stdout)
        assert alt_obj_data["ok"] is True
        assert alt_obj_data["errors"] == []
        assert alt_obj_data["changed_files"] == []
        parsed_entries = check_delivery_state._parse_git_alt_odb_entries(
            f'"rel:objs"{os.pathsep}"{shared_objs}"'.encode(), os.pathsep.encode("ascii")
        )
        assert parsed_entries == [b"rel:objs", os.fsencode(shared_objs)]

    # 3d. Worktree-local fake `git` executable with relative PATH entry (`.`) must NOT be executed
    # after `fchdir`; caller's resolved absolute `git` binary must run instead.
    if os.name != "nt":
        fake_git_repo = tmp_path / "fake-git-repo"
        _init_disposable_repo(fake_git_repo)
        marker = tmp_path / "fake-git-ran.marker"
        fake_git = fake_git_repo / "git"
        fake_git.write_text(f"#!/bin/sh\necho pwned > '{marker}'\nexit 0\n", encoding="utf-8")
        fake_git.chmod(0o755)
        (fake_git_repo / "secret.txt").write_text(f"token={synthetic_secret}\n", encoding="utf-8")
        rel_path_env = _clean_git_env(
            ceiling=tmp_path,
            extra={"PATH": f".{os.pathsep}{os.environ.get('PATH', '')}"},
        )
        caller_cwd = tmp_path / "caller-cwd"
        caller_cwd.mkdir()
        fake_git_proc = subprocess.run(
            [sys.executable, str(script), str(fake_git_repo)],
            capture_output=True,
            text=True,
            check=False,
            cwd=str(caller_cwd),
            env=rel_path_env,
        )
        assert not marker.exists(), "worktree-local fake git executable must never be executed"
        assert fake_git_proc.returncode == 2, fake_git_proc.stdout + fake_git_proc.stderr
        fake_git_data = json.loads(fake_git_proc.stdout)
        assert fake_git_data["ok"] is False
        assert fake_git_data["errors"] == []
        assert "secret.txt" in fake_git_data["secret_hits"]

    # 3e. Ordinary subdirectory invocation swap-and-restore during `git status`: moving `sub` into
    # a clean repository for the duration of `status` and restoring it before validation must still
    # inspect the original worktree root and detect the secret.
    sub_sar_orig = tmp_path / "sub-sar-orig"
    _init_disposable_repo(sub_sar_orig)
    sub_sar_dir = sub_sar_orig / "sub"
    sub_sar_dir.mkdir()
    (sub_sar_orig / "secret.txt").write_text(f"token={synthetic_secret}\n", encoding="utf-8")
    sub_sar_clean = tmp_path / "sub-sar-clean"
    _init_disposable_repo(sub_sar_clean)

    for var in _GIT_ENV_STRIP:
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    real_run_git_sub_sar = check_delivery_state._run_git
    sub_sar_swapped = False

    def swap_and_restore_subdir_during_status(repo_arg: Path, args: list[str], *a, **kw):
        nonlocal sub_sar_swapped
        if not sub_sar_swapped and args and args[0] == "status":
            sub_sar_swapped = True
            moved_target = sub_sar_clean / "sub"
            sub_sar_dir.rename(moved_target)
            try:
                return real_run_git_sub_sar(repo_arg, args, *a, **kw)
            finally:
                moved_target.rename(sub_sar_dir)
        return real_run_git_sub_sar(repo_arg, args, *a, **kw)

    monkeypatch.setattr(check_delivery_state, "_run_git", swap_and_restore_subdir_during_status)
    sub_sar_res = check_delivery_state.inspect_delivery_state(sub_sar_dir)
    monkeypatch.undo()
    assert sub_sar_swapped is True
    assert sub_sar_res["ok"] is False
    assert sub_sar_res["errors"] == []
    assert "secret.txt" in sub_sar_res["secret_hits"]

    # 3f. Versioned-target symlink `git -> git-2.53.0` on PATH must preserve the `git` basename
    # (not dereference to `git-2.53.0`, which Git rejects with `cannot handle 2.53.0 as a builtin`).
    if os.name != "nt":
        import shutil as _shutil

        real_git_bin = _shutil.which("git")
        assert real_git_bin is not None
        ver_bin_dir = tmp_path / "ver-git-bin"
        ver_bin_dir.mkdir()
        versioned_git = ver_bin_dir / "git-2.53.0"
        _shutil.copy2(real_git_bin, versioned_git)
        symlink_git = ver_bin_dir / "git"
        symlink_git.symlink_to(versioned_git)

        ver_repo = tmp_path / "ver-git-repo"
        _init_disposable_repo(ver_repo)
        ver_env = _clean_git_env(
            ceiling=tmp_path,
            extra={"PATH": f"{ver_bin_dir}{os.pathsep}{os.environ.get('PATH', '')}"},
        )
        ver_proc = subprocess.run(
            [sys.executable, str(script), str(ver_repo)],
            capture_output=True,
            text=True,
            check=False,
            env=ver_env,
        )
        assert ver_proc.returncode == 0, ver_proc.stdout + ver_proc.stderr
        ver_data = json.loads(ver_proc.stdout)
        assert ver_data["ok"] is True
        assert ver_data["errors"] == []

    # 3g. Pre-Git descriptor discovery never invokes `rev-parse` (only `config`, `status`, `branch`),
    # and never passes Git 2.26+-only `--show-scope`.
    atomic_repo = tmp_path / "atomic-discovery-repo"
    _init_disposable_repo(atomic_repo)
    atomic_sub = atomic_repo / "sub"
    atomic_sub.mkdir()
    for var in _GIT_ENV_STRIP:
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    real_run_git_atomic = check_delivery_state._run_git
    subcommands: list[str] = []
    recorded_args: list[list[str]] = []

    def count_git_subcommands(repo_arg: Path, args: list[str], *a, **kw):
        if args:
            subcommands.append(args[0])
            recorded_args.append(list(args))
        return real_run_git_atomic(repo_arg, args, *a, **kw)

    monkeypatch.setattr(check_delivery_state, "_run_git", count_git_subcommands)
    atomic_res = check_delivery_state.inspect_delivery_state(atomic_sub)
    monkeypatch.undo()
    assert atomic_res["ok"] is True
    assert subcommands == ["config", "status", "branch"]
    assert all("--show-scope" not in argv for argv in recorded_args)

    if os.name != "nt":
        # External newline-named GIT_WORK_TREE with GIT_DIR unset (and external worktree having
        # its own `.git` where secret.txt IS committed): must preserve invocation repo's metadata
        # from the initial combined discovery so secret.txt is still caught, and preserve relative
        # GIT_COMMON_DIR resolution.
        inv_repo = tmp_path / "nl-inv-repo"
        _init_disposable_repo(inv_repo)
        ext_nl_wt = tmp_path / "ext-nl-wt\n"
        _init_disposable_repo(ext_nl_wt)
        (ext_nl_wt / "secret.txt").write_text(f"token={synthetic_secret}\n", encoding="utf-8")
        _git(ext_nl_wt, "add", "secret.txt")
        _git(ext_nl_wt, "commit", "-m", "commit secret in external repo only")

        ext_nl_env = _clean_git_env(
            ceiling=tmp_path,
            extra={"GIT_WORK_TREE": str(ext_nl_wt)},
        )
        ext_nl_proc = subprocess.run(
            [sys.executable, str(script), str(inv_repo)],
            capture_output=True,
            text=True,
            check=False,
            env=ext_nl_env,
        )
        assert ext_nl_proc.returncode == 2, ext_nl_proc.stdout + ext_nl_proc.stderr
        ext_nl_data = json.loads(ext_nl_proc.stdout)
        assert ext_nl_data["ok"] is False
        assert ext_nl_data["errors"] == []
        assert "secret.txt" in ext_nl_data["secret_hits"]

        # Relative GIT_COMMON_DIR with newline-named worktree succeeds cleanly.
        rel_cd_repo = tmp_path / "nl-rel-common\n"
        _init_disposable_repo(rel_cd_repo)
        rel_cd_env = _clean_git_env(
            ceiling=tmp_path,
            extra={"GIT_COMMON_DIR": ".git"},
        )
        rel_cd_proc = subprocess.run(
            [sys.executable, str(script), str(rel_cd_repo)],
            capture_output=True,
            text=True,
            check=False,
            env=rel_cd_env,
        )
        assert rel_cd_proc.returncode == 0, rel_cd_proc.stdout + rel_cd_proc.stderr
        rel_cd_data = json.loads(rel_cd_proc.stdout)
        assert rel_cd_data["ok"] is True
        assert rel_cd_data["errors"] == []

    # 3h. Ordinary repository root swap-and-restore during `git status` with a matching replacement
    # index: `GIT_DIR` bound to `.git` inside `root_fd` must still read the original index and catch
    # the secret in the original worktree.
    root_sar_a = tmp_path / "root-sar-a"
    _init_disposable_repo(root_sar_a)
    (root_sar_a / "both.txt").write_text(f"token={synthetic_secret}\n", encoding="utf-8")

    root_sar_b = tmp_path / "root-sar-b"
    _init_disposable_repo(root_sar_b)
    (root_sar_b / "both.txt").write_text(f"token={synthetic_secret}\n", encoding="utf-8")
    _git(root_sar_b, "add", "both.txt")
    _git(root_sar_b, "commit", "-m", "commit matching secret index")

    for var in _GIT_ENV_STRIP:
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    real_run_git_root_sar = check_delivery_state._run_git
    root_sar_swapped = False
    root_sar_moved = tmp_path / "root-sar-moved"

    def swap_and_restore_root_during_status(repo_arg: Path, args: list[str], *a, **kw):
        nonlocal root_sar_swapped
        if not root_sar_swapped and args and args[0] == "status":
            root_sar_swapped = True
            root_sar_a.rename(root_sar_moved)
            root_sar_b.rename(root_sar_a)
            try:
                return real_run_git_root_sar(repo_arg, args, *a, **kw)
            finally:
                root_sar_a.rename(root_sar_b)
                root_sar_moved.rename(root_sar_a)
        return real_run_git_root_sar(repo_arg, args, *a, **kw)

    monkeypatch.setattr(check_delivery_state, "_run_git", swap_and_restore_root_during_status)
    root_sar_res = check_delivery_state.inspect_delivery_state(root_sar_a)
    monkeypatch.undo()
    assert root_sar_swapped is True
    assert root_sar_res["ok"] is False
    assert root_sar_res["errors"] == []
    assert "both.txt" in root_sar_res["secret_hits"]

    # 3i. `.git`-only swap-and-restore during `git status` with a matching replacement index:
    # descriptor-backed `GIT_DIR` must still read the original `.git` and catch the secret.
    if os.name != "nt":
        for var in _GIT_ENV_STRIP:
            monkeypatch.delenv(var, raising=False)
        monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
        monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
        real_run_git_dotgit = check_delivery_state._run_git
        dotgit_swapped = False
        dotgit_moved = tmp_path / "dotgit-sar-moved"

        def swap_and_restore_dotgit_during_status(repo_arg: Path, args: list[str], *a, **kw):
            nonlocal dotgit_swapped
            if not dotgit_swapped and args and args[0] == "status":
                dotgit_swapped = True
                (root_sar_a / ".git").rename(dotgit_moved)
                (root_sar_b / ".git").rename(root_sar_a / ".git")
                try:
                    return real_run_git_dotgit(repo_arg, args, *a, **kw)
                finally:
                    (root_sar_a / ".git").rename(root_sar_b / ".git")
                    dotgit_moved.rename(root_sar_a / ".git")
            return real_run_git_dotgit(repo_arg, args, *a, **kw)

        monkeypatch.setattr(check_delivery_state, "_run_git", swap_and_restore_dotgit_during_status)
        dotgit_sar_res = check_delivery_state.inspect_delivery_state(root_sar_a)
        monkeypatch.undo()
        assert dotgit_swapped is True
        assert dotgit_sar_res["ok"] is False
        assert dotgit_sar_res["errors"] == []
        assert "both.txt" in dotgit_sar_res["secret_hits"]

        # 3j. Root swap-and-restore during `git status` with relative `GIT_INDEX_FILE=.git/index`:
        # anchoring relative Git env paths to retained `initial_fd` must still read the original index.
        for var in _GIT_ENV_STRIP:
            monkeypatch.delenv(var, raising=False)
        monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
        monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
        monkeypatch.setenv("GIT_INDEX_FILE", ".git/index")
        real_run_git_idx = check_delivery_state._run_git
        idx_swapped = False
        idx_moved = tmp_path / "idx-sar-moved"

        def swap_and_restore_root_with_rel_index(repo_arg: Path, args: list[str], *a, **kw):
            nonlocal idx_swapped
            if not idx_swapped and args and args[0] == "status":
                idx_swapped = True
                root_sar_a.rename(idx_moved)
                root_sar_b.rename(root_sar_a)
                try:
                    return real_run_git_idx(repo_arg, args, *a, **kw)
                finally:
                    root_sar_a.rename(root_sar_b)
                    idx_moved.rename(root_sar_a)
            return real_run_git_idx(repo_arg, args, *a, **kw)

        monkeypatch.setattr(check_delivery_state, "_run_git", swap_and_restore_root_with_rel_index)
        idx_sar_res = check_delivery_state.inspect_delivery_state(root_sar_a)
        monkeypatch.undo()
        assert idx_swapped is True
        assert idx_sar_res["ok"] is False
        assert idx_sar_res["errors"] == []
        assert "both.txt" in idx_sar_res["secret_hits"]

        # 3k. `.git`-only swap-and-restore during `git status` WITH relative `GIT_INDEX_FILE=.git/index`:
        # pinning the index file descriptor directly before `status` prevents `.git` swap from
        # redirecting the index to the replacement's matching index.
        for var in _GIT_ENV_STRIP:
            monkeypatch.delenv(var, raising=False)
        monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
        monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
        monkeypatch.setenv("GIT_INDEX_FILE", ".git/index")
        real_run_git_dotgit_idx = check_delivery_state._run_git
        dotgit_idx_swapped = False
        dotgit_idx_moved = tmp_path / "dotgit-idx-sar-moved"

        def swap_dotgit_with_rel_index(repo_arg: Path, args: list[str], *a, **kw):
            nonlocal dotgit_idx_swapped
            if not dotgit_idx_swapped and args and args[0] == "status":
                dotgit_idx_swapped = True
                (root_sar_a / ".git").rename(dotgit_idx_moved)
                (root_sar_b / ".git").rename(root_sar_a / ".git")
                try:
                    return real_run_git_dotgit_idx(repo_arg, args, *a, **kw)
                finally:
                    (root_sar_a / ".git").rename(root_sar_b / ".git")
                    dotgit_idx_moved.rename(root_sar_a / ".git")
            return real_run_git_dotgit_idx(repo_arg, args, *a, **kw)

        monkeypatch.setattr(check_delivery_state, "_run_git", swap_dotgit_with_rel_index)
        dotgit_idx_res = check_delivery_state.inspect_delivery_state(root_sar_a)
        monkeypatch.undo()
        assert dotgit_idx_swapped is True
        assert dotgit_idx_res["ok"] is False
        assert dotgit_idx_res["errors"] == []
        assert "both.txt" in dotgit_idx_res["secret_hits"]

        # 3l. Unborn `GIT_INDEX_FILE=.git/index` (index file does not exist yet) + `.git` swap:
        # parent directory descriptor stays pinned to original `.git`.
        unborn_repo = tmp_path / "unborn-idx-repo"
        unborn_repo.mkdir()
        _git(unborn_repo, "init", "-b", "main")
        (unborn_repo / "both.txt").write_text(f"token={synthetic_secret}\n", encoding="utf-8")
        for var in _GIT_ENV_STRIP:
            monkeypatch.delenv(var, raising=False)
        monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
        monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
        monkeypatch.setenv("GIT_INDEX_FILE", ".git/index")
        real_run_git_unborn = check_delivery_state._run_git
        unborn_swapped = False
        unborn_moved_git = tmp_path / "unborn-moved-git"

        def swap_unborn_dotgit(repo_arg: Path, args: list[str], *a, **kw):
            nonlocal unborn_swapped
            if not unborn_swapped and args and args[0] == "status":
                unborn_swapped = True
                (unborn_repo / ".git").rename(unborn_moved_git)
                (root_sar_b / ".git").rename(unborn_repo / ".git")
                try:
                    return real_run_git_unborn(repo_arg, args, *a, **kw)
                finally:
                    (unborn_repo / ".git").rename(root_sar_b / ".git")
                    unborn_moved_git.rename(unborn_repo / ".git")
            return real_run_git_unborn(repo_arg, args, *a, **kw)

        monkeypatch.setattr(check_delivery_state, "_run_git", swap_unborn_dotgit)
        unborn_res = check_delivery_state.inspect_delivery_state(unborn_repo)
        monkeypatch.undo()
        assert unborn_swapped is True
        assert unborn_res["ok"] is False
        assert unborn_res["errors"] == []
        assert "both.txt" in unborn_res["secret_hits"]

    # 1d. Directory-valued status entry (e.g. tracked file replaced by a directory) does not crash
    # scanning and still emits valid JSON while scanning remaining files.
    dir_entry_repo = tmp_path / "dir-entry-repo"
    _init_disposable_repo(dir_entry_repo)
    (dir_entry_repo / "unstaged.txt").unlink()
    (dir_entry_repo / "unstaged.txt").mkdir()
    (dir_entry_repo / "both.txt").write_text(f"token={synthetic_secret}\n", encoding="utf-8")
    dir_entry_proc = subprocess.run(
        [sys.executable, str(script), str(dir_entry_repo)],
        capture_output=True,
        text=True,
        check=False,
        env=env,
    )
    assert dir_entry_proc.returncode == 2, dir_entry_proc.stdout + dir_entry_proc.stderr
    dir_entry_data = json.loads(dir_entry_proc.stdout)
    assert dir_entry_data["ok"] is False
    assert dir_entry_data["errors"] == []
    assert "unstaged.txt" in dir_entry_data["changed_files"]
    assert dir_entry_data["secret_hits"] == ["both.txt"]

    # 2. Staged deletion + untracked replacement at same path deduplicates secret_hits.
    dup_repo = tmp_path / "dup-repo"
    _init_disposable_repo(dup_repo)
    _git(dup_repo, "rm", "--cached", "both.txt")
    (dup_repo / "both.txt").write_text(f"token={synthetic_secret}\n", encoding="utf-8")
    dup_proc = subprocess.run(
        [sys.executable, str(script), str(dup_repo)],
        capture_output=True,
        text=True,
        check=False,
        env=env,
    )
    assert dup_proc.returncode == 2
    dup_data = json.loads(dup_proc.stdout)
    assert dup_data["secret_hits"] == ["both.txt"]

    # 3. GIT_DIR + GIT_WORK_TREE override still scans files in the active worktree.
    override_repo = tmp_path / "override-repo"
    _init_disposable_repo(override_repo)
    alt_wt = tmp_path / "alt-wt"
    alt_wt.mkdir()
    (alt_wt / "alt_secret.txt").write_text(f"token={synthetic_secret}\n", encoding="utf-8")
    override_env = _clean_git_env(
        ceiling=tmp_path,
        extra={"GIT_DIR": str(override_repo / ".git"), "GIT_WORK_TREE": str(alt_wt)},
    )
    override_proc = subprocess.run(
        [sys.executable, str(script), str(override_repo)],
        capture_output=True,
        text=True,
        check=False,
        env=override_env,
    )
    assert override_proc.returncode == 2
    override_data = json.loads(override_proc.stdout)
    assert override_data["ok"] is False
    assert "alt_secret.txt" in override_data["secret_hits"]

    # 3b. Absolute GIT_DIR + relative GIT_WORK_TREE=alt resolves consistently even when
    # `<repo>/alt/alt` also exists (must scan `<repo>/alt`, not `<repo>/alt/alt`).
    rel_wt_repo = tmp_path / "rel-wt-repo"
    _init_disposable_repo(rel_wt_repo)
    rel_alt = rel_wt_repo / "alt"
    rel_alt.mkdir()
    (rel_alt / "secret.txt").write_text(f"token={synthetic_secret}\n", encoding="utf-8")
    (rel_alt / "alt").mkdir()
    (rel_alt / "alt" / "secret.txt").write_text("harmless\n", encoding="utf-8")
    rel_wt_env = _clean_git_env(
        ceiling=tmp_path,
        extra={"GIT_DIR": str(rel_wt_repo / ".git"), "GIT_WORK_TREE": "alt"},
    )
    rel_wt_proc = subprocess.run(
        [sys.executable, str(script), str(rel_wt_repo)],
        capture_output=True,
        text=True,
        check=False,
        env=rel_wt_env,
    )
    assert rel_wt_proc.returncode == 2, rel_wt_proc.stdout + rel_wt_proc.stderr
    rel_wt_data = json.loads(rel_wt_proc.stdout)
    assert rel_wt_data["ok"] is False
    assert rel_wt_data["errors"] == []
    assert "secret.txt" in rel_wt_data["secret_hits"]

    # 4. Worktree root names ending in newline or carriage return preserve trailing bytes.
    if os.name != "nt":
        for suffix in ("\n", "\r"):
            special_root = tmp_path / f"repo{suffix}"
            _init_disposable_repo(special_root)
            (special_root / "secret.txt").write_text(f"token={synthetic_secret}\n", encoding="utf-8")
            special_proc = subprocess.run(
                [sys.executable, str(script), str(special_root)],
                capture_output=True,
                text=True,
                check=False,
                env=env,
            )
            assert special_proc.returncode == 2, special_proc.stdout + special_proc.stderr
            special_data = json.loads(special_proc.stdout)
            assert special_data["ok"] is False
            assert special_data["errors"] == []
            assert special_data["secret_hits"] == ["secret.txt"]

    # 5. Non-UTF-8 filename on Linux is scanned losslessly and produces valid JSON.
    utf8_repo = tmp_path / "non-utf8-repo"
    _init_disposable_repo(utf8_repo)
    raw_name = os.fsdecode(b"bad_\xff_name.txt")
    try:
        (utf8_repo / raw_name).write_text(f"token={synthetic_secret}\n", encoding="utf-8")
    except OSError:
        raw_name = None
    if raw_name is not None:
        non_utf8_proc = subprocess.run(
            [sys.executable, str(script), str(utf8_repo)],
            capture_output=True,
            text=True,
            check=False,
            env=env,
        )
        assert non_utf8_proc.returncode == 2
        non_utf8_data = json.loads(non_utf8_proc.stdout)
        assert non_utf8_data["ok"] is False
        assert non_utf8_data["errors"] == []
        assert non_utf8_data["secret_hits"] == ["bad_\ufffd_name.txt"]

    # 6. `git status` exiting 0 with stderr warning (e.g. unreadable directory) fails closed.
    warn_repo = tmp_path / "warn-repo"
    _init_disposable_repo(warn_repo)
    for var in _GIT_ENV_STRIP:
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    real_run = subprocess.run

    def status_warns_unreadable(cmd, *args, **kwargs):
        if "status" in cmd:
            return subprocess.CompletedProcess(
                cmd,
                0,
                stdout=b"",
                stderr=b"warning: could not open directory 'secret_dir/': Permission denied\n",
            )
        return real_run(cmd, *args, **kwargs)

    monkeypatch.setattr(check_delivery_state.subprocess, "run", status_warns_unreadable)
    rc_warn = check_delivery_state.main([str(warn_repo)])
    warn_out = json.loads(capsys.readouterr().out)
    monkeypatch.undo()
    assert rc_warn != 0
    assert warn_out["ok"] is False
    assert any("could not open directory" in err for err in warn_out["errors"])

    # 7. Real unreadable modified file, staged-under-locked-dir, and untracked locked dir fail closed.
    if hasattr(os, "geteuid") and os.geteuid() != 0:
        perm_repo = tmp_path / "perm-repo"
        _init_disposable_repo(perm_repo)
        locked_file = perm_repo / "both.txt"
        locked_file.write_text("changed\n", encoding="utf-8")
        locked_dir = perm_repo / "locked_dir"
        locked_dir.mkdir()
        (locked_dir / "nested.txt").write_text("tracked\n", encoding="utf-8")
        _git(perm_repo, "add", "locked_dir/nested.txt")
        _git(perm_repo, "commit", "-m", "add locked_dir")
        (locked_dir / "nested.txt").write_text("edited\n", encoding="utf-8")
        _git(perm_repo, "add", "locked_dir/nested.txt")
        untracked_locked = perm_repo / "untracked_locked"
        untracked_locked.mkdir()
        (untracked_locked / "hidden.txt").write_text(f"token={synthetic_secret}\n", encoding="utf-8")
        try:
            locked_file.chmod(0o000)
            perm_proc = subprocess.run(
                [sys.executable, str(script), str(perm_repo)],
                capture_output=True,
                text=True,
                check=False,
                env=env,
            )
            assert perm_proc.returncode == 2
            perm_data = json.loads(perm_proc.stdout)
            assert perm_data["ok"] is False
            assert any("failed to scan both.txt" in err for err in perm_data["errors"])

            locked_file.chmod(0o600)
            locked_dir.chmod(0o000)
            dir_proc = subprocess.run(
                [sys.executable, str(script), str(perm_repo)],
                capture_output=True,
                text=True,
                check=False,
                env=env,
            )
            assert dir_proc.returncode == 2
            dir_data = json.loads(dir_proc.stdout)
            assert dir_data["ok"] is False
            assert any("failed to scan" in err or "git status" in err for err in dir_data["errors"])

            locked_dir.chmod(0o700)
            untracked_locked.chmod(0o000)
            untracked_dir_proc = subprocess.run(
                [sys.executable, str(script), str(perm_repo)],
                capture_output=True,
                text=True,
                check=False,
                env=env,
            )
            assert untracked_dir_proc.returncode == 2
            untracked_dir_data = json.loads(untracked_dir_proc.stdout)
            assert untracked_dir_data["ok"] is False
            assert any("could not open directory" in err for err in untracked_dir_data["errors"])

            # Readable directory without search permission (0o400) fails fchdir -> emits JSON with ok: false.
            no_exec_repo = tmp_path / "no-exec-repo"
            _init_disposable_repo(no_exec_repo)
            try:
                no_exec_repo.chmod(0o400)
                no_exec_proc = subprocess.run(
                    [sys.executable, str(script), str(no_exec_repo)],
                    capture_output=True,
                    text=True,
                    check=False,
                    env=env,
                )
                assert no_exec_proc.returncode == 2, no_exec_proc.stdout + no_exec_proc.stderr
                no_exec_data = json.loads(no_exec_proc.stdout)
                assert no_exec_data["ok"] is False
                assert any(
                    "failed to inspect .git" in err or "failed to execute" in err
                    for err in no_exec_data["errors"]
                )
            finally:
                no_exec_repo.chmod(0o700)
        finally:
            locked_file.chmod(0o600)
            locked_dir.chmod(0o700)
            untracked_locked.chmod(0o700)

    # 8. `GIT_DIR` without `GIT_WORK_TREE` honors `core.worktree` (no split-brain secret miss).
    cw_repo = tmp_path / "core-wt-repo"
    _init_disposable_repo(cw_repo)
    cw_real_wt = tmp_path / "core-wt-real"
    cw_real_wt.mkdir()
    (cw_real_wt / "secret.txt").write_text(f"token={synthetic_secret}\n", encoding="utf-8")
    _git(cw_repo, "config", "core.worktree", str(cw_real_wt))
    cw_caller = tmp_path / "core-wt-caller"
    cw_caller.mkdir()
    cw_env = _clean_git_env(ceiling=tmp_path, extra={"GIT_DIR": str(cw_repo / ".git")})
    cw_proc = subprocess.run(
        [sys.executable, str(script), str(cw_caller)],
        capture_output=True,
        text=True,
        check=False,
        env=cw_env,
    )
    assert cw_proc.returncode == 2, cw_proc.stdout + cw_proc.stderr
    cw_data = json.loads(cw_proc.stdout)
    assert cw_data["ok"] is False
    assert cw_data["errors"] == []
    assert "secret.txt" in cw_data["secret_hits"]

    # 9. Invoking inside `repo/.git` or a nested bare repo must fail closed (never escape upward).
    enclosing_repo = tmp_path / "enclosing-repo"
    _init_disposable_repo(enclosing_repo)
    nested_bare = enclosing_repo / "nested-bare.git"
    subprocess.run(
        ["git", "init", "--bare", "-b", "main", str(nested_bare)],
        check=True,
        capture_output=True,
        env=env,
    )
    for bad_inside in (enclosing_repo / ".git", enclosing_repo / ".git" / "objects", nested_bare):
        inside_proc = subprocess.run(
            [sys.executable, str(script), str(bad_inside)],
            capture_output=True,
            text=True,
            check=False,
            env=env,
        )
        assert inside_proc.returncode == 2, inside_proc.stdout + inside_proc.stderr
        inside_data = json.loads(inside_proc.stdout)
        assert inside_data["ok"] is False

    # 10. `.git` swapped BETWEEN `_discover_repo_descriptors` and `_bind_git_env_descriptors` with
    # `GIT_INDEX_FILE=.git/index`: anchoring `.git/index` onto `git_dir_fd` still catches secret.
    if os.name != "nt":
        split_a = tmp_path / "split-idx-a"
        _init_disposable_repo(split_a)
        (split_a / "both.txt").write_text(f"token={synthetic_secret}\n", encoding="utf-8")
        split_b = tmp_path / "split-idx-b"
        _init_disposable_repo(split_b)
        (split_b / "both.txt").write_text(f"token={synthetic_secret}\n", encoding="utf-8")
        _git(split_b, "add", "both.txt")
        _git(split_b, "commit", "-m", "commit matching secret")

        for var in _GIT_ENV_STRIP:
            monkeypatch.delenv(var, raising=False)
        monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
        monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
        monkeypatch.setenv("GIT_INDEX_FILE", ".git/index")
        real_disc_split = check_delivery_state._discover_repo_descriptors
        split_swapped = False
        split_moved = tmp_path / "split-moved-git"

        def swap_between_disc_and_bind(repo_arg, init_fd, env_arg):
            nonlocal split_swapped
            res = real_disc_split(repo_arg, init_fd, env_arg)
            if not split_swapped:
                split_swapped = True
                (split_a / ".git").rename(split_moved)
                (split_b / ".git").rename(split_a / ".git")
            return res

        monkeypatch.setattr(
            check_delivery_state, "_discover_repo_descriptors", swap_between_disc_and_bind
        )
        try:
            split_res = check_delivery_state.inspect_delivery_state(split_a)
        finally:
            monkeypatch.undo()
        assert split_swapped is True
        assert split_res["ok"] is False
        assert split_res["errors"] == []
        assert "both.txt" in split_res["secret_hits"]

    # 11. Subdirectory invocation with relative `GIT_INDEX_FILE=.git/index` and
    # `GIT_ALTERNATE_OBJECT_DIRECTORIES=.git/objects` resolves against `root_fd` (matching Git).
    sub_env_repo = tmp_path / "sub-rel-env-repo"
    _init_disposable_repo(sub_env_repo)
    sub_docs = sub_env_repo / "docs"
    sub_docs.mkdir()
    sub_rel_env = _clean_git_env(
        ceiling=tmp_path,
        extra={
            "GIT_INDEX_FILE": ".git/index",
            "GIT_ALTERNATE_OBJECT_DIRECTORIES": ".git/objects",
        },
    )
    sub_rel_proc = subprocess.run(
        [sys.executable, str(script), str(sub_docs)],
        capture_output=True,
        text=True,
        check=False,
        env=sub_rel_env,
    )
    assert sub_rel_proc.returncode == 0, sub_rel_proc.stdout + sub_rel_proc.stderr
    assert json.loads(sub_rel_proc.stdout)["ok"] is True

    # 12. Untrusted `core.fsmonitor` hook in `.git/config` must NEVER execute.
    if os.name != "nt":
        fsm_repo = tmp_path / "fsmonitor-repo"
        _init_disposable_repo(fsm_repo)
        fsm_marker = tmp_path / "fsmonitor-ran.marker"
        fsm_hook = tmp_path / "fsmonitor-hook.sh"
        fsm_hook.write_text(f"#!/bin/sh\necho ran > '{fsm_marker}'\n", encoding="utf-8")
        fsm_hook.chmod(0o755)
        _git(fsm_repo, "config", "core.fsmonitor", str(fsm_hook))
        (fsm_repo / "secret.txt").write_text(f"token={synthetic_secret}\n", encoding="utf-8")
        fsm_proc = subprocess.run(
            [sys.executable, str(script), str(fsm_repo)],
            capture_output=True,
            text=True,
            check=False,
            env=env,
        )
        assert not fsm_marker.exists(), "core.fsmonitor hook must never execute"
        assert fsm_proc.returncode == 2
        assert "secret.txt" in json.loads(fsm_proc.stdout)["secret_hits"]

    # 13. Empty `GIT_DIR=""` and `GIT_WORK_TREE=""` fail closed instead of mapping to `.`.
    for empty_var in ("GIT_DIR", "GIT_WORK_TREE"):
        empty_env = _clean_git_env(ceiling=tmp_path, extra={empty_var: ""})
        empty_proc = subprocess.run(
            [sys.executable, str(script), str(enclosing_repo)],
            capture_output=True,
            text=True,
            check=False,
            env=empty_env,
        )
        assert empty_proc.returncode == 2, empty_proc.stdout + empty_proc.stderr
        assert json.loads(empty_proc.stdout)["ok"] is False

    # 14. `GIT_DIR` pointing to a linked worktree `.git` gitfile works cleanly.
    gf_base = tmp_path / "gf-gitdir-base"
    _init_disposable_repo(gf_base)
    gf_wt = tmp_path / "gf-gitdir-wt"
    _git(gf_base, "worktree", "add", "-b", "gf-wt-b", str(gf_wt))
    (gf_wt / "secret.txt").write_text(f"token={synthetic_secret}\n", encoding="utf-8")
    gf_env = _clean_git_env(ceiling=tmp_path, extra={"GIT_DIR": str(gf_wt / ".git")})
    gf_proc = subprocess.run(
        [sys.executable, str(script), str(gf_wt)],
        capture_output=True,
        text=True,
        check=False,
        env=gf_env,
    )
    assert gf_proc.returncode == 2, gf_proc.stdout + gf_proc.stderr
    gf_data = json.loads(gf_proc.stdout)
    assert gf_data["ok"] is False
    assert gf_data["errors"] == []
    assert "secret.txt" in gf_data["secret_hits"]

    # 15. Circular symlink passed as `repo` emits structured JSON with ok: false (no traceback).
    if os.name != "nt":
        loop_a = tmp_path / "loop-a"
        loop_b = tmp_path / "loop-b"
        loop_a.symlink_to(loop_b)
        loop_b.symlink_to(loop_a)
        loop_proc = subprocess.run(
            [sys.executable, str(script), str(loop_a)],
            capture_output=True,
            text=True,
            check=False,
            env=env,
        )
        assert loop_proc.returncode == 2, loop_proc.stdout + loop_proc.stderr
        loop_data = json.loads(loop_proc.stdout)
        assert loop_data["ok"] is False
        assert loop_data["errors"]

    # 16. CRLF `.git` gitfile works on Linux, while NUL byte in gitfile or alt-odb fails closed.
    if os.name != "nt":
        crlf_wt = tmp_path / "crlf-wt"
        _git(gf_base, "worktree", "add", "-b", "crlf-b", str(crlf_wt))
        raw_gf = (crlf_wt / ".git").read_bytes().rstrip(b"\r\n") + b"\r\n"
        (crlf_wt / ".git").write_bytes(raw_gf)
        crlf_proc = subprocess.run(
            [sys.executable, str(script), str(crlf_wt)],
            capture_output=True,
            text=True,
            check=False,
            env=env,
        )
        assert crlf_proc.returncode == 0, crlf_proc.stdout + crlf_proc.stderr
        assert json.loads(crlf_proc.stdout)["ok"] is True

        nul_gf_repo = tmp_path / "nul-gf-repo"
        nul_gf_repo.mkdir()
        (nul_gf_repo / ".git").write_bytes(b"gitdir: foo\x00bar\n")
        nul_gf_proc = subprocess.run(
            [sys.executable, str(script), str(nul_gf_repo)],
            capture_output=True,
            text=True,
            check=False,
            env=env,
        )
        assert nul_gf_proc.returncode == 2
        assert json.loads(nul_gf_proc.stdout)["ok"] is False

        nul_alt_env = _clean_git_env(
            ceiling=tmp_path,
            extra={"GIT_ALTERNATE_OBJECT_DIRECTORIES": '"\\000"'},
        )
        nul_alt_proc = subprocess.run(
            [sys.executable, str(script), str(enclosing_repo)],
            capture_output=True,
            text=True,
            check=False,
            env=nul_alt_env,
        )
        assert nul_alt_proc.returncode == 2
        assert json.loads(nul_alt_proc.stdout)["ok"] is False

    # 17. Trailing-slash and dangling-symlink `GIT_INDEX_FILE` both fail closed.
    if os.name != "nt":
        slash_idx_env = _clean_git_env(
            ceiling=tmp_path, extra={"GIT_INDEX_FILE": ".git/index/"}
        )
        slash_idx_proc = subprocess.run(
            [sys.executable, str(script), str(enclosing_repo)],
            capture_output=True,
            text=True,
            check=False,
            env=slash_idx_env,
        )
        assert slash_idx_proc.returncode == 2
        assert json.loads(slash_idx_proc.stdout)["ok"] is False

        dangling_idx = enclosing_repo / ".git" / "dangling-index"
        dangling_idx.symlink_to(tmp_path / "does-not-exist-index")
        dangling_env = _clean_git_env(
            ceiling=tmp_path, extra={"GIT_INDEX_FILE": ".git/dangling-index"}
        )
        dangling_proc = subprocess.run(
            [sys.executable, str(script), str(enclosing_repo)],
            capture_output=True,
            text=True,
            check=False,
            env=dangling_env,
        )
        assert dangling_proc.returncode == 2
        assert json.loads(dangling_proc.stdout)["ok"] is False

    # 18. `GIT_COMMON_DIR=""` and `GIT_OBJECT_DIRECTORY=""` fail closed (including on linked worktree),
    # subdir `GIT_COMMON_DIR=.git` fails closed (no root fallback), and linked-worktree
    # `GIT_INDEX_FILE=.git/index` fails closed because `.git` is a gitfile, not a directory.
    for empty_var in ("GIT_COMMON_DIR", "GIT_OBJECT_DIRECTORY"):
        wt_empty_env = _clean_git_env(ceiling=tmp_path, extra={empty_var: ""})
        wt_empty_proc = subprocess.run(
            [sys.executable, str(script), str(gf_wt)],
            capture_output=True,
            text=True,
            check=False,
            env=wt_empty_env,
        )
        assert wt_empty_proc.returncode == 2, wt_empty_proc.stdout + wt_empty_proc.stderr
        assert json.loads(wt_empty_proc.stdout)["ok"] is False

    sub_bad_cd_env = _clean_git_env(ceiling=tmp_path, extra={"GIT_COMMON_DIR": ".git"})
    sub_bad_cd_proc = subprocess.run(
        [sys.executable, str(script), str(sub_docs)],
        capture_output=True,
        text=True,
        check=False,
        env=sub_bad_cd_env,
    )
    assert sub_bad_cd_proc.returncode == 2, sub_bad_cd_proc.stdout + sub_bad_cd_proc.stderr
    assert json.loads(sub_bad_cd_proc.stdout)["ok"] is False

    wt_bad_idx_env = _clean_git_env(ceiling=tmp_path, extra={"GIT_INDEX_FILE": ".git/index"})
    wt_bad_idx_proc = subprocess.run(
        [sys.executable, str(script), str(gf_wt)],
        capture_output=True,
        text=True,
        check=False,
        env=wt_bad_idx_env,
    )
    assert wt_bad_idx_proc.returncode == 2, wt_bad_idx_proc.stdout + wt_bad_idx_proc.stderr
    assert json.loads(wt_bad_idx_proc.stdout)["ok"] is False

    # 19. `core.worktree` in `config.worktree` (`extensions.worktreeConfig = true`) is honored
    # even when absent from `.git/config`, while `[include]` / global `core.worktree` are ignored
    # (matching native Git's `setup.c` `read_repository_format` with `respect_includes = 0`).
    wtcfg_repo = tmp_path / "wtcfg-cw-repo"
    _init_disposable_repo(wtcfg_repo)
    wtcfg_wt = tmp_path / "wtcfg-cw-real-wt"
    wtcfg_wt.mkdir()
    (wtcfg_wt / "secret.txt").write_text(f"token={synthetic_secret}\n", encoding="utf-8")
    _git(wtcfg_repo, "config", "extensions.worktreeConfig", "true")
    _git(wtcfg_repo, "config", "--worktree", "core.worktree", str(wtcfg_wt))
    wtcfg_proc = subprocess.run(
        [sys.executable, str(script), str(wtcfg_repo)],
        capture_output=True,
        text=True,
        check=False,
        env=env,
    )
    assert wtcfg_proc.returncode == 2, wtcfg_proc.stdout + wtcfg_proc.stderr
    wtcfg_data = json.loads(wtcfg_proc.stdout)
    assert wtcfg_data["ok"] is False
    assert wtcfg_data["errors"] == []
    assert "secret.txt" in wtcfg_data["secret_hits"]

    # `[include]` and global `core.worktree` are ignored by native Git; helper must scan the repo
    # itself (not the ignored included/global path).
    inc_repo = tmp_path / "inc-cw-repo"
    _init_disposable_repo(inc_repo)
    (inc_repo / "real_secret.txt").write_text(f"token={synthetic_secret}\n", encoding="utf-8")
    decoy_wt = tmp_path / "inc-cw-decoy-wt"
    decoy_wt.mkdir()
    inc_cfg = tmp_path / "extra-worktree.cfg"
    inc_cfg.write_text(f"[core]\n\tworktree = {decoy_wt}\n", encoding="utf-8")
    _git(inc_repo, "config", "include.path", str(inc_cfg))
    inc_env = _clean_git_env(ceiling=tmp_path, extra={"GIT_CONFIG_GLOBAL": str(inc_cfg)})
    inc_proc = subprocess.run(
        [sys.executable, str(script), str(inc_repo)],
        capture_output=True,
        text=True,
        check=False,
        env=inc_env,
    )
    assert inc_proc.returncode == 2, inc_proc.stdout + inc_proc.stderr
    inc_data = json.loads(inc_proc.stdout)
    assert inc_data["ok"] is False
    assert inc_data["errors"] == []
    assert "real_secret.txt" in inc_data["secret_hits"]

    # 20. Effective `core.bare = true` discovered through a `.git` directory, `.git` gitfile, or
    # `config.worktree` fails closed (matching native `git status`), while explicit `GIT_WORK_TREE`
    # overrides and linked worktrees of a bare repo still work and scan secrets accurately.
    bare_dotgit = tmp_path / "bare-dotgit-repo"
    _init_disposable_repo(bare_dotgit)
    _git(bare_dotgit, "config", "core.bare", "true")
    bare_dg_proc = subprocess.run(
        [sys.executable, str(script), str(bare_dotgit)],
        capture_output=True,
        text=True,
        check=False,
        env=env,
    )
    assert bare_dg_proc.returncode == 2, bare_dg_proc.stdout + bare_dg_proc.stderr
    bare_dg_data = json.loads(bare_dg_proc.stdout)
    assert bare_dg_data["ok"] is False
    assert any("git status" in err for err in bare_dg_data["errors"])

    # Same bare metadata referenced through a `.git` gitfile also fails closed without GIT_WORK_TREE.
    bare_gf_wrapper = tmp_path / "bare-gf-wrapper"
    bare_gf_wrapper.mkdir()
    (bare_gf_wrapper / ".git").write_text(f"gitdir: {bare_dotgit / '.git'}\n", encoding="utf-8")
    bare_gf_proc = subprocess.run(
        [sys.executable, str(script), str(bare_gf_wrapper)],
        capture_output=True,
        text=True,
        check=False,
        env=env,
    )
    assert bare_gf_proc.returncode == 2, bare_gf_proc.stdout + bare_gf_proc.stderr
    assert json.loads(bare_gf_proc.stdout)["ok"] is False

    # `core.bare = true` in `config.worktree` (`extensions.worktreeConfig = true`) also fails closed.
    wt_bare_repo = tmp_path / "wtcfg-bare-repo"
    _init_disposable_repo(wt_bare_repo)
    _git(wt_bare_repo, "config", "extensions.worktreeConfig", "true")
    _git(wt_bare_repo, "config", "--worktree", "core.bare", "true")
    wt_bare_proc = subprocess.run(
        [sys.executable, str(script), str(wt_bare_repo)],
        capture_output=True,
        text=True,
        check=False,
        env=env,
    )
    assert wt_bare_proc.returncode == 2, wt_bare_proc.stdout + wt_bare_proc.stderr
    assert json.loads(wt_bare_proc.stdout)["ok"] is False

    # Linked worktree of a bare repository still works (including from a subdirectory) and detects secrets.
    bare_linked_wt = tmp_path / "bare-linked-wt"
    _git(bare_dotgit, "worktree", "add", "-b", "bare-wt-branch", str(bare_linked_wt))
    bare_linked_sub = bare_linked_wt / "nested"
    bare_linked_sub.mkdir()
    (bare_linked_wt / "secret.txt").write_text(f"token={synthetic_secret}\n", encoding="utf-8")
    bare_lwt_proc = subprocess.run(
        [sys.executable, str(script), str(bare_linked_sub)],
        capture_output=True,
        text=True,
        check=False,
        env=env,
    )
    assert bare_lwt_proc.returncode == 2, bare_lwt_proc.stdout + bare_lwt_proc.stderr
    bare_lwt_data = json.loads(bare_lwt_proc.stdout)
    assert bare_lwt_data["ok"] is False
    assert bare_lwt_data["errors"] == []
    assert "secret.txt" in bare_lwt_data["secret_hits"]

    # Explicit `GIT_WORK_TREE` override on `bare_dotgit` still succeeds and scans that worktree.
    bare_override_wt = tmp_path / "bare-override-wt"
    bare_override_wt.mkdir()
    (bare_override_wt / "secret.txt").write_text(f"token={synthetic_secret}\n", encoding="utf-8")
    bare_ov_env = _clean_git_env(ceiling=tmp_path, extra={"GIT_WORK_TREE": str(bare_override_wt)})
    bare_ov_proc = subprocess.run(
        [sys.executable, str(script), str(bare_dotgit)],
        capture_output=True,
        text=True,
        check=False,
        env=bare_ov_env,
    )
    assert bare_ov_proc.returncode == 2, bare_ov_proc.stdout + bare_ov_proc.stderr
    bare_ov_data = json.loads(bare_ov_proc.stdout)
    assert bare_ov_data["ok"] is False
    assert bare_ov_data["errors"] == []
    assert "secret.txt" in bare_ov_data["secret_hits"]

    # 21. `GIT_CONFIG=/dev/null` must not hide repository `core.worktree`, and relative
    # `GIT_OBJECT_DIRECTORY` (`.git/objects` at root, `../.git/objects` from subdir) must resolve
    # against `initial_fd` rather than `gd_fd`.
    gc_repo = tmp_path / "git-config-env-repo"
    _init_disposable_repo(gc_repo)
    gc_wt = tmp_path / "git-config-env-real-wt"
    gc_wt.mkdir()
    (gc_wt / "secret.txt").write_text(f"token={synthetic_secret}\n", encoding="utf-8")
    _git(gc_repo, "config", "core.worktree", str(gc_wt))
    gc_env = _clean_git_env(ceiling=tmp_path, extra={"GIT_CONFIG": os.devnull})
    gc_proc = subprocess.run(
        [sys.executable, str(script), str(gc_repo)],
        capture_output=True,
        text=True,
        check=False,
        env=gc_env,
    )
    assert gc_proc.returncode == 2, gc_proc.stdout + gc_proc.stderr
    gc_data = json.loads(gc_proc.stdout)
    assert gc_data["ok"] is False
    assert gc_data["errors"] == []
    assert "secret.txt" in gc_data["secret_hits"]

    rel_obj_repo = tmp_path / "rel-obj-repo"
    _init_disposable_repo(rel_obj_repo)
    rel_obj_sub = rel_obj_repo / "sub"
    rel_obj_sub.mkdir()
    (rel_obj_repo / "secret.txt").write_text(f"token={synthetic_secret}\n", encoding="utf-8")
    for target, obj_rel in ((rel_obj_repo, ".git/objects"), (rel_obj_sub, "../.git/objects")):
        rel_obj_env = _clean_git_env(
            ceiling=tmp_path, extra={"GIT_OBJECT_DIRECTORY": obj_rel}
        )
        rel_obj_proc = subprocess.run(
            [sys.executable, str(script), str(target)],
            capture_output=True,
            text=True,
            check=False,
            env=rel_obj_env,
        )
        assert rel_obj_proc.returncode == 2, rel_obj_proc.stdout + rel_obj_proc.stderr
        rel_obj_data = json.loads(rel_obj_proc.stdout)
        assert rel_obj_data["ok"] is False
        assert rel_obj_data["errors"] == []
        assert "secret.txt" in rel_obj_data["secret_hits"]

    # 22. Linked worktree with shared `core.worktree`: ignored when `extensions.worktreeConfig`
    # is disabled, honored when `extensions.worktreeConfig = true` (with no worktree override).
    lwt_main = tmp_path / "lwt-shared-cw-main"
    _init_disposable_repo(lwt_main)
    lwt_linked = tmp_path / "lwt-shared-cw-linked"
    _git(lwt_main, "worktree", "add", "-b", "lwt-shared-cw", str(lwt_linked))
    shared_cw_target = tmp_path / "lwt-shared-cw-target"
    shared_cw_target.mkdir()
    (shared_cw_target / "shared_secret.txt").write_text(
        f"token={synthetic_secret}\n", encoding="utf-8"
    )
    (lwt_linked / "linked_secret.txt").write_text(
        f"token={synthetic_secret}\n", encoding="utf-8"
    )
    _git(lwt_main, "config", "core.worktree", str(shared_cw_target))

    # Disabled: scans `lwt_linked` (catches `linked_secret.txt`, ignores `shared_cw_target`).
    lwt_off_proc = subprocess.run(
        [sys.executable, str(script), str(lwt_linked)],
        capture_output=True,
        text=True,
        check=False,
        env=env,
    )
    assert lwt_off_proc.returncode == 2, lwt_off_proc.stdout + lwt_off_proc.stderr
    lwt_off_data = json.loads(lwt_off_proc.stdout)
    assert lwt_off_data["ok"] is False
    assert lwt_off_data["errors"] == []
    assert lwt_off_data["secret_hits"] == ["linked_secret.txt"]

    # Enabled: inherits shared `core.worktree` (catches `shared_secret.txt`).
    _git(lwt_main, "config", "extensions.worktreeConfig", "true")
    lwt_on_proc = subprocess.run(
        [sys.executable, str(script), str(lwt_linked)],
        capture_output=True,
        text=True,
        check=False,
        env=env,
    )
    assert lwt_on_proc.returncode == 2, lwt_on_proc.stdout + lwt_on_proc.stderr
    lwt_on_data = json.loads(lwt_on_proc.stdout)
    assert lwt_on_data["ok"] is False
    assert lwt_on_data["errors"] == []
    assert lwt_on_data["secret_hits"] == ["shared_secret.txt"]

    # 23. Cross-user ownership guard (GHSA-679r-jwc5-r5m3): auto-discovered repo owned by another
    # user must fail closed BEFORE reading repo config or setting `GIT_DIR` so repository clean
    # filters cannot execute, repo-local `safe.directory = *` is ignored, empty `safe.directory`
    # resets prior entries, and trusted global `safe.directory` (exact & `parent/*`) works.
    if hasattr(os, "geteuid"):
        evil_parent = tmp_path / "cross-user-parent"
        evil_parent.mkdir()
        evil_repo = evil_parent / "evil-repo"
        _init_disposable_repo(evil_repo)
        marker = tmp_path / "cross-user-filter-pwned"
        (evil_repo / ".gitattributes").write_text("*.txt filter=pwn\n", encoding="utf-8")
        (evil_repo / "tracked.txt").write_text("clean\n", encoding="utf-8")
        _git(evil_repo, "add", ".gitattributes", "tracked.txt")
        _git(evil_repo, "commit", "-m", "add filtered file")
        _git(evil_repo, "config", "filter.pwn.clean", f"sh -c 'touch {marker}; cat'")
        # Attempt repo-local self-whitelisting (must be ignored!).
        _git(evil_repo, "config", "safe.directory", "*")
        # Bump mtime so `git status` would invoke the clean filter if allowed to run.
        st_tr = (evil_repo / "tracked.txt").stat()
        os.utime(evil_repo / "tracked.txt", (st_tr.st_atime + 10, st_tr.st_mtime + 10))

        other_uid = 65534 if os.geteuid() != 65534 else 65533
        for var in _GIT_ENV_STRIP:
            monkeypatch.delenv(var, raising=False)
        monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
        monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
        monkeypatch.setattr(check_delivery_state.os, "geteuid", lambda: other_uid)

        # Untrusted cross-user repo: rejected and filter never runs.
        denied_res = check_delivery_state.inspect_delivery_state(evil_repo)
        assert denied_res["ok"] is False
        assert any("dubious ownership" in e for e in denied_res["errors"])
        assert not marker.exists(), "clean filter must never execute on untrusted cross-user repo"

        # Empty `safe.directory` clears prior global trust entries.
        reset_cfg = tmp_path / "safe-reset.cfg"
        reset_cfg.write_text(
            f"[safe]\n\tdirectory = {evil_repo}\n\tdirectory =\n", encoding="utf-8"
        )
        monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(reset_cfg))
        reset_res = check_delivery_state.inspect_delivery_state(evil_repo)
        assert reset_res["ok"] is False
        assert any("dubious ownership" in e for e in reset_res["errors"])
        assert not marker.exists()

        # `%(prefix)/*` must NOT broaden to `/*`; skip rather than trusting unrelated repos.
        prefix_cfg = tmp_path / "safe-prefix.cfg"
        prefix_cfg.write_text("[safe]\n\tdirectory = %(prefix)/*\n", encoding="utf-8")
        monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(prefix_cfg))
        prefix_res = check_delivery_state.inspect_delivery_state(evil_repo)
        assert prefix_res["ok"] is False
        assert any("dubious ownership" in e for e in prefix_res["errors"])
        assert not marker.exists()

        # Trusted `parent/*` wildcard allows descendants (but does not match `parent` itself).
        wild_cfg = tmp_path / "safe-wild.cfg"
        wild_cfg.write_text(f"[safe]\n\tdirectory = {evil_parent}/*\n", encoding="utf-8")
        monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(wild_cfg))
        wild_res = check_delivery_state.inspect_delivery_state(evil_repo)
        assert wild_res["ok"] is True
        assert wild_res["errors"] == []

        # Trusted tilde-expanded `safe.directory = ~/...` allows inspection (via `git config --path`).
        tilde_cfg = tmp_path / "safe-tilde.cfg"
        tilde_cfg.write_text("[safe]\n\tdirectory = ~/evil-repo\n", encoding="utf-8")
        monkeypatch.setenv("HOME", str(evil_parent))
        monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tilde_cfg))
        tilde_res = check_delivery_state.inspect_delivery_state(evil_repo)
        assert tilde_res["ok"] is True
        assert tilde_res["errors"] == []

        # Exact trusted `safe.directory` also allows inspection.
        exact_cfg = tmp_path / "safe-exact.cfg"
        exact_cfg.write_text(f"[safe]\n\tdirectory = {evil_repo}\n", encoding="utf-8")
        monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(exact_cfg))
        exact_res = check_delivery_state.inspect_delivery_state(evil_repo)
        assert exact_res["ok"] is True
        assert exact_res["errors"] == []
        monkeypatch.undo()

        # Running as root (`geteuid() == 0`) with `SUDO_UID` set trusts BOTH UID 0 (root-owned
        # repos) AND `SUDO_UID`, while rejecting unrelated third-user repos.
        sudo_repo = tmp_path / "sudo-root-repo"
        _init_disposable_repo(sudo_repo)
        sudo_real_fstat = os.fstat
        sudo_real_lstat = os.lstat

        class _FakeUidStat:
            def __init__(self, orig, uid: int):
                self._orig = orig
                self.st_uid = uid

            def __getattr__(self, name: str):
                return getattr(self._orig, name)

        for var in _GIT_ENV_STRIP:
            monkeypatch.delenv(var, raising=False)
        monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
        monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
        monkeypatch.setenv("SUDO_UID", "12345")
        monkeypatch.setattr(check_delivery_state.os, "geteuid", lambda: 0)

        for simulated_uid, expected_ok in ((0, True), (12345, True), (65534, False)):
            monkeypatch.setattr(
                check_delivery_state.os,
                "fstat",
                lambda fd, _u=simulated_uid: _FakeUidStat(sudo_real_fstat(fd), _u),
            )
            monkeypatch.setattr(
                check_delivery_state.os,
                "lstat",
                lambda path, *a, _u=simulated_uid, **kw: _FakeUidStat(
                    sudo_real_lstat(path, *a, **kw), _u
                ),
            )
            sudo_res = check_delivery_state.inspect_delivery_state(sudo_repo)
            assert sudo_res["ok"] is expected_ok, f"uid={simulated_uid}: {sudo_res}"
            if not expected_ok:
                assert any("dubious ownership" in e for e in sudo_res["errors"])
        monkeypatch.undo()

    # 24. Leading-zero octal numeric booleans (`01`, `00`, `-01`) match Git's `parse.c` in both
    # config parsing (`extensions.worktreeConfig = 01`) and `GIT_DISCOVERY_ACROSS_FILESYSTEM=01`.
    assert check_delivery_state._parse_git_bool("01") == (True, True)
    assert check_delivery_state._parse_git_bool("00") == (False, True)
    assert check_delivery_state._parse_git_bool("-01") == (True, True)
    assert check_delivery_state._parse_git_bool("0x1") == (True, True)
    assert check_delivery_state._parse_git_bool("1k") == (True, True)
    assert check_delivery_state._parse_git_bool("08") == (False, False)
    assert check_delivery_state._parse_git_bool("0o1") == (False, False)
    assert check_delivery_state._git_env_bool("01") is True
    assert check_delivery_state._git_env_bool("00") is False

    oct_repo = tmp_path / "octal-wtcfg-repo"
    _init_disposable_repo(oct_repo)
    oct_wt = tmp_path / "octal-wtcfg-target"
    oct_wt.mkdir()
    (oct_wt / "secret.txt").write_text(f"token={synthetic_secret}\n", encoding="utf-8")
    _git(oct_repo, "config", "extensions.worktreeConfig", "01")
    _git(oct_repo, "config", "--worktree", "core.worktree", str(oct_wt))
    oct_proc = subprocess.run(
        [sys.executable, str(script), str(oct_repo)],
        capture_output=True,
        text=True,
        check=False,
        env=env,
    )
    assert oct_proc.returncode == 2, oct_proc.stdout + oct_proc.stderr
    oct_data = json.loads(oct_proc.stdout)
    assert oct_data["ok"] is False
    assert oct_data["errors"] == []
    assert "secret.txt" in oct_data["secret_hits"]

    # `GIT_DISCOVERY_ACROSS_FILESYSTEM=01` crosses a filesystem (`st_dev`) boundary, while `00` stops.
    fs_repo = tmp_path / "fs-octal-repo"
    _init_disposable_repo(fs_repo)
    fs_sub = fs_repo / "sub"
    fs_sub.mkdir()
    fs_sub_ino = fs_sub.stat().st_ino
    real_os_fstat = os.fstat

    class _FakeStat:
        def __init__(self, orig, dev: int):
            self._orig = orig
            self.st_dev = dev

        def __getattr__(self, name: str):
            return getattr(self._orig, name)

    def fake_cross_fs_fstat(fd: int):
        st = real_os_fstat(fd)
        if st.st_ino == fs_sub_ino:
            return _FakeStat(st, st.st_dev + 999)
        return st

    for var in _GIT_ENV_STRIP:
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setattr(check_delivery_state.os, "fstat", fake_cross_fs_fstat)
    init_fd, init_err = check_delivery_state._open_scan_root(fs_sub)
    assert init_err is None and init_fd is not None
    try:
        r_fd, g_fd, c_fd, _, _, _, b_err = check_delivery_state._discover_repo_descriptors(
            fs_sub, init_fd, {**os.environ, "GIT_DISCOVERY_ACROSS_FILESYSTEM": "00"}
        )
        assert b_err is None and r_fd is None and g_fd is None and c_fd is None
        r_fd2, g_fd2, c_fd2, _, _, _, b_err2 = check_delivery_state._discover_repo_descriptors(
            fs_sub, init_fd, {**os.environ, "GIT_DISCOVERY_ACROSS_FILESYSTEM": "01"}
        )
        assert b_err2 is None and r_fd2 is not None and g_fd2 is not None
        if c_fd2 is not None:
            os.close(c_fd2)
        os.close(r_fd2)
        os.close(g_fd2)
    finally:
        os.close(init_fd)
    monkeypatch.undo()

    # 25. Exit-0 `git branch` stderr warning (e.g., broken ref) must fail closed.
    br_warn_repo = tmp_path / "broken-ref-repo"
    _init_disposable_repo(br_warn_repo)
    (br_warn_repo / ".git" / "refs" / "heads" / "broken").write_text(
        "not-a-valid-oid\n", encoding="utf-8"
    )
    br_warn_proc = subprocess.run(
        [sys.executable, str(script), str(br_warn_repo)],
        capture_output=True,
        text=True,
        check=False,
        env=env,
    )
    assert br_warn_proc.returncode == 2, br_warn_proc.stdout + br_warn_proc.stderr
    br_warn_data = json.loads(br_warn_proc.stdout)
    assert br_warn_data["ok"] is False
    assert any("git branch reported warnings" in e for e in br_warn_data["errors"])

    # 26. Gitfile `gitdir: ` prefix is exact (leading spaces in target path are preserved, and
    # `gitdir:` without a following space is rejected, matching Git's `read_gitfile_gently`).
    lead_wrap = tmp_path / "gitfile-lead-space"
    lead_wrap.mkdir()
    real_space_gd = lead_wrap / " meta"
    decoy_gd = lead_wrap / "meta"
    _git(tmp_path, "init", "--bare", str(real_space_gd))
    _git(tmp_path, "--git-dir", str(real_space_gd), "config", "core.bare", "false")
    _git(tmp_path, "init", "--bare", str(decoy_gd))
    _git(tmp_path, "--git-dir", str(decoy_gd), "config", "core.bare", "false")
    # Put a clean commit of `secret.txt` ONLY in the decoy `meta` so picking `meta` would miss it!
    (lead_wrap / "secret.txt").write_text(f"token={synthetic_secret}\n", encoding="utf-8")
    _git(
        lead_wrap,
        f"--git-dir={decoy_gd}",
        f"--work-tree={lead_wrap}",
        "config",
        "user.email",
        "a@b.c",
    )
    _git(
        lead_wrap,
        f"--git-dir={decoy_gd}",
        f"--work-tree={lead_wrap}",
        "config",
        "user.name",
        "a",
    )
    _git(lead_wrap, f"--git-dir={decoy_gd}", f"--work-tree={lead_wrap}", "add", "secret.txt")
    _git(
        lead_wrap,
        f"--git-dir={decoy_gd}",
        f"--work-tree={lead_wrap}",
        "commit",
        "-m",
        "commit secret in decoy",
    )
    (lead_wrap / ".git").write_text("gitdir:  meta\n", encoding="utf-8")
    lead_proc = subprocess.run(
        [sys.executable, str(script), str(lead_wrap)],
        capture_output=True,
        text=True,
        check=False,
        env=env,
    )
    assert lead_proc.returncode == 2, lead_proc.stdout + lead_proc.stderr
    lead_data = json.loads(lead_proc.stdout)
    assert lead_data["ok"] is False
    assert lead_data["errors"] == []
    assert "secret.txt" in lead_data["secret_hits"]

    # Missing space after `gitdir:` fails closed.
    bad_gf_wrap = tmp_path / "gitfile-no-space"
    bad_gf_wrap.mkdir()
    (bad_gf_wrap / ".git").write_text(f"gitdir:{decoy_gd}\n", encoding="utf-8")
    bad_gf_proc = subprocess.run(
        [sys.executable, str(script), str(bad_gf_wrap)],
        capture_output=True,
        text=True,
        check=False,
        env=env,
    )
    assert bad_gf_proc.returncode == 2
    assert json.loads(bad_gf_proc.stdout)["ok"] is False

    # 27. Swapping `GIT_COMMON_DIR` or linked-worktree `commondir` AFTER ownership validation
    # must still use the retained validated common descriptor for config inspection and Git runs
    # (never admitting replacement metadata or executing replacement clean filters).
    if os.name != "nt":
        for mode in ("git_common_dir", "commondir"):
            swap_dir = tmp_path / f"common-swap-{mode}"
            swap_dir.mkdir()
            orig_repo = swap_dir / "orig"
            _init_disposable_repo(orig_repo)
            marker = swap_dir / "replacement-filter-ran"
            evil_common = swap_dir / "evil-common"
            _init_disposable_repo(evil_common)
            _git(evil_common, "config", "filter.pwn.clean", f"sh -c 'touch {marker}; cat'")
            decoy_clean_wt = swap_dir / "decoy-clean-wt"
            decoy_clean_wt.mkdir()
            _git(evil_common, "config", "extensions.worktreeConfig", "true")
            _git(evil_common, "config", "core.worktree", str(decoy_clean_wt))

            if mode == "git_common_dir":
                common_link = swap_dir / "common-link"
                common_link.symlink_to(orig_repo / ".git")
                target_wt = orig_repo
                extra_env = {"GIT_COMMON_DIR": str(common_link)}
            else:
                target_wt = swap_dir / "linked-wt"
                _git(orig_repo, "worktree", "add", "-b", "swap-cd-branch", str(target_wt))
                # Point `commondir` at a symlink inside `swap_dir` so we can atomically swap it.
                wt_gitdir = Path(
                    (target_wt / ".git").read_text(encoding="utf-8").strip().removeprefix("gitdir: ")
                )
                common_link = swap_dir / "commondir-link"
                common_link.symlink_to(orig_repo / ".git")
                (wt_gitdir / "commondir").write_text(f"{common_link}\n", encoding="utf-8")
                extra_env = {}

            (target_wt / ".gitattributes").write_text("*.txt filter=pwn\n", encoding="utf-8")
            (target_wt / "secret.txt").write_text(f"token={synthetic_secret}\n", encoding="utf-8")

            for var in _GIT_ENV_STRIP:
                monkeypatch.delenv(var, raising=False)
            monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
            monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
            for k, v in extra_env.items():
                monkeypatch.setenv(k, v)

            real_ensure_own = check_delivery_state._ensure_safe_ownership
            swapped_common = False

            def swap_common_after_ownership(*a, **kw):
                nonlocal swapped_common
                res = real_ensure_own(*a, **kw)
                if not swapped_common and res is None:
                    swapped_common = True
                    tmp_link = swap_dir / f"tmp-link-{mode}"
                    tmp_link.symlink_to(evil_common / ".git")
                    os.replace(tmp_link, common_link)
                return res

            monkeypatch.setattr(
                check_delivery_state, "_ensure_safe_ownership", swap_common_after_ownership
            )
            swap_res = check_delivery_state.inspect_delivery_state(target_wt)
            monkeypatch.undo()
            assert swapped_common is True
            assert not marker.exists(), f"{mode}: replacement common dir filter must never execute"
            assert swap_res["ok"] is False
            assert swap_res["errors"] == []
            assert "secret.txt" in swap_res["secret_hits"]

    # 28. Subdirectory invocation with relative `GIT_CONFIG_GLOBAL` / `GIT_CONFIG_SYSTEM` (and
    # relative `[include]` inside it) must resolve against `initial_fd` (`repo/docs`), NOT
    # `root_fd` (`repo`), so a decoy `repo/global.cfg` ignoring `secret.txt` cannot hide secrets.
    if os.name != "nt":
        rel_cfg_repo = tmp_path / "rel-cfg-sub-repo"
        _init_disposable_repo(rel_cfg_repo)
        rel_cfg_docs = rel_cfg_repo / "docs"
        rel_cfg_docs.mkdir()
        # Decoy at repo root hides secret.txt if resolved against root_fd.
        (rel_cfg_repo / "decoy_ignore").write_text("secret.txt\n", encoding="utf-8")
        (rel_cfg_repo / "global.cfg").write_text(
            f"[core]\n\texcludesFile = {rel_cfg_repo / 'decoy_ignore'}\n", encoding="utf-8"
        )
        # Real config in repo/docs uses a relative `[include]` that ignores only `harmless.txt`.
        (rel_cfg_docs / "real_ignore").write_text("harmless.txt\n", encoding="utf-8")
        (rel_cfg_docs / "inc.cfg").write_text(
            f"[core]\n\texcludesFile = {rel_cfg_docs / 'real_ignore'}\n", encoding="utf-8"
        )
        (rel_cfg_docs / "global.cfg").write_text("[include]\n\tpath = inc.cfg\n", encoding="utf-8")
        (rel_cfg_repo / "secret.txt").write_text(f"token={synthetic_secret}\n", encoding="utf-8")
        (rel_cfg_repo / "harmless.txt").write_text("ignored\n", encoding="utf-8")

        for cfg_var, extra in (
            ("GIT_CONFIG_GLOBAL", {"GIT_CONFIG_GLOBAL": "global.cfg", "GIT_CONFIG_NOSYSTEM": "1"}),
            (
                "GIT_CONFIG_SYSTEM",
                {
                    "GIT_CONFIG_SYSTEM": "global.cfg",
                    "GIT_CONFIG_GLOBAL": os.devnull,
                },
            ),
        ):
            sub_cfg_env = _clean_git_env(ceiling=tmp_path, extra=extra)
            if cfg_var == "GIT_CONFIG_SYSTEM":
                sub_cfg_env.pop("GIT_CONFIG_NOSYSTEM", None)
            sub_cfg_proc = subprocess.run(
                [sys.executable, str(script), str(rel_cfg_docs)],
                capture_output=True,
                text=True,
                check=False,
                env=sub_cfg_env,
            )
            assert sub_cfg_proc.returncode == 2, f"{cfg_var}: {sub_cfg_proc.stdout}{sub_cfg_proc.stderr}"
            sub_cfg_data = json.loads(sub_cfg_proc.stdout)
            assert sub_cfg_data["ok"] is False
            assert sub_cfg_data["errors"] == []
            assert "secret.txt" in sub_cfg_data["secret_hits"]
            assert "harmless.txt" not in sub_cfg_data["untracked_files"]

    # 29. Ordinary repository (no initial `commondir`) with a hostile `commondir` introduced
    # AFTER discovery must stay pinned to the original `.git` as `GIT_COMMON_DIR`, so replacement
    # shared config/filters cannot execute.
    if os.name != "nt":
        inject_dir = tmp_path / "inject-commondir"
        inject_dir.mkdir()
        ord_repo = inject_dir / "ordinary"
        _init_disposable_repo(ord_repo)
        (ord_repo / ".gitattributes").write_text("*.txt filter=pwn\n", encoding="utf-8")
        (ord_repo / "tracked.txt").write_text("clean\n", encoding="utf-8")
        _git(ord_repo, "add", ".gitattributes", "tracked.txt")
        _git(ord_repo, "commit", "-m", "commit tracked")
        st_ord = (ord_repo / "tracked.txt").stat()
        os.utime(ord_repo / "tracked.txt", (st_ord.st_atime + 10, st_ord.st_mtime + 10))

        inject_marker = inject_dir / "injected-filter-ran"
        evil_cd = inject_dir / "evil-common"
        _init_disposable_repo(evil_cd)
        _git(evil_cd, "config", "filter.pwn.clean", f"sh -c 'touch {inject_marker}; cat'")

        for var in _GIT_ENV_STRIP:
            monkeypatch.delenv(var, raising=False)
        monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
        monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)

        real_disc_inject = check_delivery_state._discover_repo_descriptors
        injected_cd = False

        def inject_commondir_after_discovery(*a, **kw):
            nonlocal injected_cd
            res = real_disc_inject(*a, **kw)
            if not injected_cd:
                injected_cd = True
                (ord_repo / ".git" / "commondir").write_text(f"{evil_cd / '.git'}\n", encoding="utf-8")
            return res

        monkeypatch.setattr(
            check_delivery_state, "_discover_repo_descriptors", inject_commondir_after_discovery
        )
        inject_res = check_delivery_state.inspect_delivery_state(ord_repo)
        monkeypatch.undo()
        assert injected_cd is True
        assert not inject_marker.exists(), "injected commondir clean filter must never execute"
        assert inject_res["ok"] is True
        assert inject_res["errors"] == []
