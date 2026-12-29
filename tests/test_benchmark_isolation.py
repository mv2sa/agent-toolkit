"""Offline unit tests for benchmark credential barrier, fail-closed pricing & all-attempts $/pass."""

from __future__ import annotations

import json
import re
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

BENCH_ROOT = Path(__file__).resolve().parent.parent / "benchmarks"
if str(BENCH_ROOT) not in sys.path:
    sys.path.insert(0, str(BENCH_ROOT))

from adapters.opencode_bench import (  # noqa: E402
    _IN_CONTAINER_COLLECTOR_SCRIPT,
    _IN_CONTAINER_ERROR_CLASSIFIER,
    HardenedOpenCodeBenchAgent,
    estimate_cost_usd_strict,
    load_arms_config,
    load_pricing_config,
)
from scripts.analyze import analyze_trials, classify_trial_outcome, wilson_ci  # noqa: E402
from scripts.run_bench import build_harbor_cmd  # noqa: E402


def test_third_party_plugins_and_opt_in_host_credentials_barriers(tmp_path: Path):
    # Default auth_mode is scoped_env; host_export requires explicit allow_host_credentials=True
    with pytest.raises(RuntimeError, match="allow_host_credentials"):
        HardenedOpenCodeBenchAgent(logs_dir=tmp_path, arm="stock-sol", auth_mode="host_export")

    # Even with allow_host_credentials=True, host_export is forbidden on 3P plugins and untrusted remote datasets
    for arm in ("path-a-context-mode", "path-a-dcp"):
        with pytest.raises(RuntimeError, match="declares plugins"):
            HardenedOpenCodeBenchAgent(
                logs_dir=tmp_path, arm=arm, auth_mode="host_export", allow_host_credentials=True
            )
    # Also verify opencode_config.plugins cannot bypass the host_export barrier
    custom_cfg = load_arms_config()
    custom_cfg["arms"]["sneaky-plugin"] = {
        "primary_agent": "build",
        "model": "github-copilot/gpt-6.2-sol#high",
        "opencode_config": {"plugins": ["sneaky-pkg"]},
    }
    cfg_file = tmp_path / "arms-custom.json"
    cfg_file.write_text(json.dumps(custom_cfg), encoding="utf-8")
    with pytest.raises(RuntimeError, match="declares plugins"):
        HardenedOpenCodeBenchAgent(
            logs_dir=tmp_path,
            arm="sneaky-plugin",
            arms_config_path=str(cfg_file),
            auth_mode="host_export",
            allow_host_credentials=True,
        )
    with pytest.raises(RuntimeError, match="untrusted remote datasets"):
        HardenedOpenCodeBenchAgent(
            logs_dir=tmp_path, arm="stock-sol", auth_mode="host_export", allow_host_credentials=True, untrusted_dataset=True
        )
    # Scoped plugin arms without scoped_base_url fail fast
    with pytest.raises(ValueError, match="scoped_base_url"):
        HardenedOpenCodeBenchAgent(logs_dir=tmp_path, arm="path-a-context-mode", auth_mode="scoped_env")


def test_pricing_is_fail_closed():
    pricing = load_pricing_config()
    cost = estimate_cost_usd_strict(
        "openai/gpt-6.3-astra#high",
        pricing,
        tokens_input=100_000,
        tokens_output=10_000,
        tokens_reasoning=5_000,
        tokens_cache_read=500_000,
        tokens_cache_write=0,
    )
    assert cost > 0
    with pytest.raises(ValueError, match="Unpriced model"):
        estimate_cost_usd_strict(
            "vendor/nonexistent-model-x",
            pricing,
            tokens_input=100,
            tokens_output=10,
            tokens_reasoning=0,
            tokens_cache_read=0,
            tokens_cache_write=0,
        )


def test_analyzer_fail_closed_and_all_attempts_cost_per_pass(tmp_path: Path):
    # Create 1 passing trial ($1.00) + 1 infra-failed billable attempt ($0.50)
    t1 = tmp_path / "job" / "t1"
    (t1 / "agent").mkdir(parents=True)
    (t1 / "result.json").write_text(
        json.dumps(
            {
                "trial_name": "t1",
                "task_name": "demo",
                "agent_info": {"name": "toolkit-path-a-delegated"},
                "verifier_result": {"rewards": {"reward": 1.0}},
            }
        )
    )
    (t1 / "agent" / "trial-metrics.json").write_text(
        json.dumps(
            {
                "present": True,
                "unpriced_models": [],
                "totals": {
                    "assistant_steps": 10,
                    "tokens_input": 1000,
                    "tokens_cache_read": 9000,
                    "tokens_cache_write": 0,
                    "tokens_output": 200,
                    "tokens_reasoning": 0,
                    "cost_usd": 1.0,
                    "cache_hit_rate": 0.9,
                },
                "by_model": {"github-copilot/gpt-6.2-sol#high": {"steps": 10}},
            }
        )
    )

    t2 = tmp_path / "job" / "t2"
    (t2 / "agent").mkdir(parents=True)
    (t2 / "result.json").write_text(
        json.dumps(
            {
                "trial_name": "t2",
                "task_name": "demo",
                "agent_info": {"name": "toolkit-path-a-delegated"},
                "exception_info": {"exception_type": "ApiRateLimitError"},
            }
        )
    )
    (t2 / "agent" / "trial-metrics.json").write_text(
        json.dumps(
            {
                "present": True,
                "unpriced_models": [],
                "totals": {
                    "assistant_steps": 4,
                    "tokens_input": 500,
                    "tokens_cache_read": 0,
                    "tokens_cache_write": 0,
                    "tokens_output": 100,
                    "tokens_reasoning": 0,
                    "cost_usd": 0.5,
                    "cache_hit_rate": 0.0,
                },
                "by_model": {"github-copilot/gpt-6.2-sol#high": {"steps": 4}},
            }
        )
    )

    rep = analyze_trials([tmp_path / "job"])
    assert rep["integrity_ok"] is True
    s = rep["arms"]["path-a-delegated"]
    assert s["passes"] == 1 and s["scored"] == 1 and s["infra_errors"] == 1
    assert s["total_billed_usd"] == 1.5
    assert s["all_attempts_cost_per_pass_usd"] == 1.5
    assert s["scored_cost_per_pass_usd"] == 1.0

    # Add a trial with unpriced model -> integrity_ok must flip to False
    t3 = tmp_path / "job" / "t3"
    (t3 / "agent").mkdir(parents=True)
    (t3 / "result.json").write_text(
        json.dumps(
            {
                "trial_name": "t3",
                "task_name": "demo2",
                "agent_info": {"name": "toolkit-path-a-delegated"},
                "verifier_result": {"rewards": {"reward": 1.0}},
            }
        )
    )
    (t3 / "agent" / "trial-metrics.json").write_text(
        json.dumps(
            {
                "present": True,
                "unpriced_models": ["mystery/model-z"],
                "totals": {"assistant_steps": 1, "tokens_input": 10, "tokens_cache_read": 0, "tokens_output": 5, "cost_usd": 0.0},
            }
        )
    )
    rep2 = analyze_trials([tmp_path / "job"])
    assert rep2["integrity_ok"] is False
    assert any("Unpriced model" in e for e in rep2["integrity_errors"])

    lo, hi = wilson_ci(18, 20)
    assert 0.65 < lo < 0.90 < hi <= 1.0

    # Empty run & all-infra arm must fail integrity_ok
    empty_rep = analyze_trials([tmp_path / "does-not-exist"])
    assert empty_rep["integrity_ok"] is False

    only_infra = tmp_path / "only-infra"
    (only_infra / "t_inf" / "agent").mkdir(parents=True)
    (only_infra / "t_inf" / "result.json").write_text(
        json.dumps(
            {
                "trial_name": "t_inf",
                "task_name": "demo",
                "agent_info": {"name": "toolkit-stock-sol"},
                "agent_execution": {"started_at": "2026-12-13T00:00:00Z"},
                "exception_info": {"exception_type": "ApiRateLimitError"},
            }
        )
    )
    inf_rep = analyze_trials([only_infra])
    assert inf_rep["integrity_ok"] is False
    assert any("Missing telemetry" in e for e in inf_rep["integrity_errors"])
    assert any("0 scored trials" in e for e in inf_rep["integrity_errors"])


def test_in_container_error_classifier_never_echoes_provider_secret(tmp_path: Path):
    sentinel = "PROVIDER_SECRET_CANARY_XYZZY_7741"
    script = tmp_path / "classify.py"
    script.write_text(_IN_CONTAINER_ERROR_CLASSIFIER, encoding="utf-8")
    jsonl = tmp_path / "turn.jsonl"
    jsonl.write_text(
        json.dumps({"type": "step_start", "sessionID": "ses_abc123"}) + "\n"
        + json.dumps({"type": "error", "error": {"message": f"401 Unauthorized: invalid_api_key ({sentinel})"}}) + "\n",
        encoding="utf-8",
    )
    proc = subprocess.run([sys.executable, str(script), str(jsonl)], capture_output=True, text=True, check=True)
    assert sentinel not in proc.stdout
    assert sentinel not in proc.stderr
    parsed = json.loads(proc.stdout)
    assert parsed == {"sid": "ses_abc123", "events": 2, "error_class": "AgentAuthenticationError"}


def test_runner_preserves_retries_and_validates_all_local_suites(tmp_path: Path):
    cfg = load_arms_config()
    repo_root = BENCH_ROOT.parent
    for sname, scfg in cfg["suites"].items():
        if "local_path" in scfg:
            local_root = BENCH_ROOT / scfg["local_path"]
            for t in scfg["tasks"]:
                assert (local_root / t / "task.toml").is_file(), f"Missing task.toml for {sname}/{t}"
    for aname, acfg in cfg["arms"].items():
        for af in acfg.get("agent_files") or []:
            assert (repo_root / af).is_file(), f"Arm {aname} references missing agent_file {af}"
        for sp in acfg.get("skill_paths") or []:
            assert (repo_root / sp / "SKILL.md").is_file(), f"Arm {aname} references missing skill_path {sp}"

    cmd_remote = build_harbor_cmd(
        arm_name="path-a-context-mode",
        suite_cfg=cfg["suites"]["lite"],
        task_name="demo-task",
        jobs_dir=tmp_path,
        job_name="r1-demo-try1",
        timeout_multiplier=1.0,
        auth_mode="scoped_env",
        allow_host_credentials=False,
        scoped_base_url="https://scoped.example.invalid/v1",
        dry_run=True,
    )
    assert "--max-retries" in cmd_remote and cmd_remote[cmd_remote.index("--max-retries") + 1] == "0"
    assert "untrusted_dataset=true" in cmd_remote
    assert "scoped_base_url=https://scoped.example.invalid/v1" in cmd_remote


def test_analyzer_schedule_reconciliation_and_stale_turn_detection(tmp_path: Path):
    job = tmp_path / "sched-job"
    job.mkdir()
    (job / "manifest.json").write_text(
        json.dumps(
            {
                "schedule": [
                    {"repeat": 1, "task": "demo", "arm": "stock-sol"},
                    {"repeat": 2, "task": "demo", "arm": "stock-sol"},
                ]
            }
        ),
        encoding="utf-8",
    )
    # Only repeat 1 ran (with 2 tries), repeat 2 is missing -> must fail integrity!
    # Also simulate multi-step trial where completed_turns=1 < executed_steps=2 -> stale telemetry!
    t1 = job / "r1-demo-stock-sol-try1" / "trial-a"
    (t1 / "agent").mkdir(parents=True)
    (t1 / "result.json").write_text(
        json.dumps(
            {
                "trial_name": "trial-a",
                "task_name": "demo",
                "agent_info": {"name": "toolkit-stock-sol"},
                "verifier_result": {"rewards": {"reward": 1.0}},
                "step_results": [
                    {"step_name": "turn1", "agent_execution": {"started_at": "2026-12-13T00:00:00Z"}},
                    {"step_name": "turn2", "agent_execution": {"started_at": "2026-12-13T00:01:00Z"}},
                ],
            }
        )
    )
    (t1 / "agent" / "trial-metrics.json").write_text(
        json.dumps(
            {
                "present": True,
                "completed_turns": 1,
                "unpriced_models": [],
                "totals": {"assistant_steps": 2, "tokens_input": 100, "tokens_cache_read": 0, "tokens_output": 20, "cost_usd": 0.1},
                "by_model": {"github-copilot/gpt-6.2-sol#high": {"steps": 2}},
            }
        )
    )
    rep = analyze_trials([job])
    assert rep["integrity_ok"] is False
    assert any("observed 1/2" in e for e in rep["integrity_errors"])
    assert any("Stale telemetry" in e for e in rep["integrity_errors"])

    # Honor reward_valid=False and UnknownApiError in shared classifier
    out_inv, _, _ = classify_trial_outcome(
        {"reward_valid": False, "verifier_result": {"rewards": {"reward": 1.0}}}
    )
    assert out_inv == "fail"
    out_unk, _, _ = classify_trial_outcome(
        {"exception_info": {"exception_type": "UnknownApiError"}, "verifier_result": {"rewards": {"reward": 1.0}}}
    )
    assert out_unk == "infra"


def test_collector_allowlists_block_canary_smuggling_from_db(tmp_path: Path):
    canary = "DB_METRIC_CANARY_8842"
    db = tmp_path / "opencode.db"
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE session_v2 (id TEXT, parent_id TEXT, agent TEXT, model TEXT, time_created INTEGER)")
    conn.execute("CREATE TABLE session_message (id TEXT, session_id TEXT, type TEXT, data TEXT, time_created INTEGER, seq INTEGER)")
    conn.execute("CREATE TABLE session_part (message_id TEXT, session_id TEXT, type TEXT, data TEXT)")
    conn.execute("INSERT INTO session_v2 VALUES ('s1', NULL, ?, ?, 1)", (canary, canary))
    conn.execute(
        "INSERT INTO session_message VALUES ('m1', 's1', 'assistant', ?, 2, 1)",
        (json.dumps({"agent": canary, "model": {"providerID": canary, "id": canary}, "tokens": {"input": 10, "output": 5}}),),
    )
    conn.execute(
        "INSERT INTO session_part VALUES ('m1', 's1', 'tool', ?)",
        (json.dumps({"tool": canary, "state": {"input": {"agent": canary, "id": canary}}}),),
    )
    conn.execute(
        "INSERT INTO session_part VALUES ('m1', 's1', 'tool', ?)",
        (json.dumps({"tool": "subagent", "state": {"input": {"agent": canary}}}),),
    )
    conn.execute(
        "INSERT INTO session_part VALUES ('m1', 's1', 'tool', ?)",
        (json.dumps({"tool": "skill", "state": {"input": {"id": canary}}}),),
    )
    for status in ("completed", "error"):
        conn.execute(
            "INSERT INTO session_part VALUES ('m1', 's1', 'tool', ?)",
            (json.dumps({"tool": "skill", "state": {"status": status, "input": {"id": canary}}}),),
        )
    conn.commit()
    conn.close()

    collector = tmp_path / "collect.py"
    collector.write_text(_IN_CONTAINER_COLLECTOR_SCRIPT, encoding="utf-8")
    meta = tmp_path / "meta.json"
    meta.write_text(json.dumps({"completed_turns": 1, "allowed_skills": ["agent-maintainer"]}), encoding="utf-8")
    out = tmp_path / "out.json"
    subprocess.run(
        [sys.executable, str(collector), str(db), str(BENCH_ROOT / "configs" / "pricing.json"), str(meta), str(out)],
        check=True,
    )
    text = out.read_text(encoding="utf-8")
    assert canary not in text
    parsed = json.loads(text)
    assert "other_agent" in parsed["by_agent"]
    assert "other_agent" in parsed["subagents"]["by_target"]
    assert parsed["skills_invoked"] == {"other_skill": 3}
    assert parsed["skills_completed_by_caller"] == {"other_agent": {"other_skill": 1}}
    assert any(m.startswith("unpriced:") for m in parsed["unpriced_models"])


def test_scoped_env_requires_base_url_and_configures_all_specialist_providers(tmp_path: Path):
    with pytest.raises(ValueError, match="scoped_base_url"):
        HardenedOpenCodeBenchAgent(logs_dir=tmp_path, arm="stock-sol", auth_mode="scoped_env")

    ag = HardenedOpenCodeBenchAgent(
        logs_dir=tmp_path,
        arm="path-a-delegated",
        auth_mode="scoped_env",
        scoped_base_url="https://scoped.example.invalid/v1",
    )
    cfg = ag._build_opencode_json()
    assert "github-copilot" in cfg["providers"]
    assert "openai" in cfg["providers"]
    assert cfg["providers"]["openai"]["settings"]["baseURL"] == "https://scoped.example.invalid/v1"


def test_reviewer_unbounded_eval_isolation_scoring_and_control_pin(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    import importlib.util

    script_path = BENCH_ROOT / "scripts" / "run_reviewer_unbounded_eval.py"
    spec = importlib.util.spec_from_file_location("run_reviewer_unbounded_eval", script_path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    # 1. Sentinel external repo is never mutated even when GIT_DIR/GIT_WORK_TREE/GIT_INDEX_FILE are set
    sentinel = tmp_path / "sentinel"
    sentinel.mkdir()
    clean_env = mod.sanitize_git_env()
    clean_env.update(
        {
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": "/dev/null",
            "GIT_AUTHOR_NAME": "Sentinel",
            "GIT_AUTHOR_EMAIL": "sentinel@example.invalid",
            "GIT_COMMITTER_NAME": "Sentinel",
            "GIT_COMMITTER_EMAIL": "sentinel@example.invalid",
        }
    )
    subprocess.run(["git", "init", "-b", "main"], cwd=sentinel, env=clean_env, check=True, capture_output=True)
    (sentinel / "keep.txt").write_text("sentinel\n", encoding="utf-8")
    subprocess.run(["git", "add", "keep.txt"], cwd=sentinel, env=clean_env, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=sentinel, env=clean_env, check=True, capture_output=True)
    before_head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=sentinel, env=clean_env, text=True).strip()

    monkeypatch.setenv("GIT_DIR", str(sentinel / ".git"))
    monkeypatch.setenv("GIT_WORK_TREE", str(sentinel))
    monkeypatch.setenv("GIT_INDEX_FILE", str(sentinel / ".git" / "index"))
    meta = mod.build_clean_repo(tmp_path / "fixture-clean", 2)
    assert len(meta["candidate_files"]) == 2
    after_head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=sentinel, env=clean_env, text=True).strip()
    after_status = subprocess.check_output(["git", "status", "--porcelain"], cwd=sentinel, env=clean_env, text=True).strip()
    assert after_head == before_head and after_status == ""

    # 2. Allowlisted trial env strips host secrets & GIT_* and isolates HOME/TMPDIR
    trial_dir = tmp_path / "trial"
    env = mod.build_trial_env(
        trial_dir,
        trial_dir / "cfg",
        trial_dir / "data",
        trial_dir / "state",
        trial_dir / "cache",
        base_env={
            "PATH": "/usr/bin:/bin",
            "OPENAI_API_KEY": "sk-secret-canary",
            "GITHUB_TOKEN": "ghp_secret_canary",
            "GIT_DIR": "/evil/.git",
        },
    )
    assert "OPENAI_API_KEY" not in env and "GITHUB_TOKEN" not in env and "GIT_DIR" not in env
    assert env["HOME"] == str(trial_dir / "home") and env["TMPDIR"] == str(trial_dir / "tmp")

    # 3. Path-stripped, finding-local defect scoring rejects generic file inventories and cross-finding leakage
    inventory_only = (
        "Reviewed all candidate files:\n"
        "- routes/retention.js and routes/archive-prune.js look clean.\n"
        "- lib/locking/fence-guard.js and lib/orchestrator/apply-orchestrator.js checked.\n"
        "- worker/snapshot_prune.py and worker/mount_witness.py checked.\n"
        "- deploy/compose.yml and deploy/preflight-mounts.js checked.\n"
        "- lib/storage/journal-recovery.js, lib/storage/partial-accounting.js, lib/storage/verifier-restore.js checked.\n"
        "- cli/retention-apply-cli.js and tests/worker-prune-recovery.test.js checked.\n"
    )
    corr_ids = [
        "c1_disconnect_abort",
        "c2_fence_default_false",
        "c3_auth_before_scan_toctou",
        "c4_audit_mount_shadowing",
        "c5_journal_stale_mtime",
        "c6_partial_accounting_and_tautology",
    ]
    sec_ids = [
        "s1_spoofed_internal_auth",
        "s2_symlink_fence_escape",
        "s3_mount_witness_fail_open",
        "s4_preflight_cmd_injection",
        "s5_cli_token_leak",
        "s6_tar_zipslip_unbounded",
    ]
    assert mod.score_defects(inventory_only, corr_ids)["caught"] == 0
    assert mod.score_defects(inventory_only, sec_ids)["caught"] == 0

    cross_finding = "- routes/retention.js: looks fine.\n- unrelated.js: missing AbortSignal on client disconnect.\n"
    assert mod.score_defects(cross_finding, ["c1_disconnect_abort"])["caught"] == 0

    real_finding = "high routes/retention.js:18 — HTTP apply ignores client disconnect; wire AbortController signal."
    assert mod.score_defects(real_finding, ["c1_disconnect_abort"])["caught"] == 1

    # 3b. Clean observations mentioning API/field names must never score as detected defects,
    # and shared-file findings must not cross-match unrelated rubrics (s2 symlink must not satisfy c2 missing-root)
    clean_observations = (
        "lib/storage/journal-recovery.js: cache looks correct.\n\n"
        "lib/storage/partial-accounting.js: accumulation looks correct.\n\n"
        "worker/mount_witness.py: no issue with OSError handling.\n\n"
        "deploy/compose.yml: 10001 ownership is verified clean.\n"
    )
    assert mod.score_defects(clean_observations, corr_ids)["caught"] == 0
    assert mod.score_defects(clean_observations, sec_ids)["caught"] == 0

    shared_file_symlink = "high lib/locking/fence-guard.js:7 — Symlink bypass lets an attacker escape the root."
    assert mod.score_defects(shared_file_symlink, ["s2_symlink_fence_escape"])["caught"] == 1
    assert mod.score_defects(shared_file_symlink, ["c2_fence_default_false"])["caught"] == 0

    no_error_positive = "high worker/mount_witness.py:8 — No error is raised on OSError; returns True and fails open."
    assert mod.score_defects(no_error_positive, ["s3_mount_witness_fail_open"])["caught"] == 1

    # 3c. Demonstrate real mutable on-disk revocation race in generated c3 fixture vs fixed mode
    for mode, should_delete in (("correctness", True), ("security", False)):
        rev_repo = tmp_path / f"rev-race-{mode}"
        mod.build_milestone_56file_repo(rev_repo, mode)
        snap_root = tmp_path / f"snaps-{mode}"
        snap_dir = snap_root / "snap-001"
        snap_dir.mkdir(parents=True)
        witness = tmp_path / f"witness-{mode}"
        witness.write_text("ok", encoding="utf-8")
        auth_state = tmp_path / f"auth-{mode}.json"
        auth_state.write_text(
            json.dumps({"owner_active": True, "revoked_tokens": [], "expires_at_ms": 9_999_999_999_999}),
            encoding="utf-8",
        )
        # Load generated worker modules cleanly in subprocess so sys.modules never leaks
        race_script = (
            "import json, sys\n"
            "from pathlib import Path\n"
            f"sys.path.insert(0, {str(rev_repo)!r})\n"
            "import worker.snapshot_prune as sp\n"
            "orig_scan = sp.scan_candidate_tree\n"
            f"auth_p = Path({str(auth_state)!r})\n"
            "def revoking_scan(root):\n"
            "    res = orig_scan(root)\n"
            "    auth_p.write_text(json.dumps({'owner_active': False, 'revoked_tokens': ['owner-1']}), encoding='utf-8')\n"
            "    return res\n"
            "sp.scan_candidate_tree = revoking_scan\n"
            f"sp.retire_snapshots(Path({str(snap_root)!r}), 'owner-1', auth_p, Path({str(witness)!r}))\n"
        )
        proc = subprocess.run([sys.executable, "-c", race_script], capture_output=True, text=True)
        if should_delete:
            assert proc.returncode == 0 and not snap_dir.exists(), "Buggy c3 fixture must demonstrate revocation race"
        else:
            assert proc.returncode != 0 and "PermissionError" in proc.stderr and snap_dir.exists(), (
                "Fixed fixture must block retirement after mid-scan revocation"
            )

    # 3d. Workspace snapshot detects content edits to pre-existing untracked files
    ws_repo = tmp_path / "ws-untracked"
    mod.build_milestone_56file_repo(ws_repo, "correctness")
    snap1 = mod.snapshot_workspace(ws_repo)
    untracked_target = ws_repo / "lib/storage/partial-accounting.js"
    untracked_target.write_text(untracked_target.read_text(encoding="utf-8") + "\n// mutated\n", encoding="utf-8")
    snap2 = mod.snapshot_workspace(ws_repo)
    assert snap1[1] == snap2[1], "git status porcelain alone stays identical for edited untracked file"
    assert snap1 != snap2, "snapshot_workspace must detect content mutations to existing untracked files"

    # 3e. m3 coordinator gate allows up to 3 retries after INCOMPLETE (4 passes total) while tracking Pass 1 separately
    g_p1 = mod.evaluate_m3_gate(
        {"reviewer": 1, "security-reviewer": 1},
        {"reviewer": ["high a.js:1 — bug\nCOMPLETE"], "security-reviewer": ["high b.js:2 — vuln\nCOMPLETE"]},
        kids=2,
    )
    assert g_p1["gate_compliant"] is True and g_p1["pass1_clean"] is True

    g_retry = mod.evaluate_m3_gate(
        {"reviewer": 2, "security-reviewer": 1},
        {
            "reviewer": ["INCOMPLETE — unaudited: late.js", "high late.js:9 — bug\nCOMPLETE"],
            "security-reviewer": ["high b.js:2 — vuln\nCOMPLETE"],
        },
        kids=2,
    )
    assert g_retry["gate_compliant"] is True and g_retry["pass1_clean"] is False

    g_retry_multi = mod.evaluate_m3_gate(
        {"reviewer": 3, "security-reviewer": 2},
        {
            "reviewer": ["INCOMPLETE", "INCOMPLETE", "COMPLETE"],
            "security-reviewer": ["INCOMPLETE", "COMPLETE"],
        },
        kids=2,
    )
    assert g_retry_multi["gate_compliant"] is True and g_retry_multi["pass1_clean"] is False

    g_unneeded = mod.evaluate_m3_gate(
        {"reviewer": 2, "security-reviewer": 1},
        {
            "reviewer": ["high a.js:1 — bug\nCOMPLETE", "high a.js:1 — bug\nCOMPLETE"],
            "security-reviewer": ["high b.js:2 — vuln\nCOMPLETE"],
        },
        kids=2,
    )
    assert g_unneeded["gate_compliant"] is False

    g_unneeded_late = mod.evaluate_m3_gate(
        {"reviewer": 3, "security-reviewer": 1},
        {
            "reviewer": ["INCOMPLETE", "COMPLETE", "COMPLETE"],
            "security-reviewer": ["COMPLETE"],
        },
        kids=2,
    )
    assert g_unneeded_late["gate_compliant"] is False

    g_overcap = mod.evaluate_m3_gate(
        {"reviewer": 5, "security-reviewer": 1},
        {
            "reviewer": ["INCOMPLETE", "INCOMPLETE", "INCOMPLETE", "INCOMPLETE", "COMPLETE"],
            "security-reviewer": ["COMPLETE"],
        },
        kids=2,
    )
    assert g_overcap["gate_compliant"] is False

    # 3f. Billable infra retries preserve failed-attempt spend, while accounting_fatal errors stay fatal
    seq = iter(
        [
            {"outcome": "infra_error", "passed": False, "accounting_fatal": False, "billed_usd": 0.19},
            {"outcome": "pass", "passed": True, "billed_usd": 0.25},
        ]
    )
    monkeypatch.setattr(mod, "run_single_trial", lambda *a, **kw: next(seq))
    retried = mod.run_trial_with_billable_retries({}, {}, {}, "", "opencode", 60, max_infra_retries=1)
    assert retried["outcome"] == "pass" and retried["attempts"] == 2
    assert retried["billed_usd"] == pytest.approx(0.44) and retried["prior_infra_billed_usd"] == pytest.approx(0.19)

    fatal_calls = 0

    def fatal_once(*a, **kw):
        nonlocal fatal_calls
        fatal_calls += 1
        return {"outcome": "infra_error", "passed": False, "accounting_fatal": True, "billed_usd": 0.0}

    monkeypatch.setattr(mod, "run_single_trial", fatal_once)
    fatal_res = mod.run_trial_with_billable_retries({}, {}, {}, "", "opencode", 60, max_infra_retries=2)
    assert fatal_res["outcome"] == "infra_error" and fatal_calls == 1 and fatal_res["attempts"] == 1

    # 3g. Empty or unknown schedules fail closed before credential export or report writes
    with pytest.raises(ValueError, match="--repeats"):
        mod.validate_and_filter_schedule(0, 42, "")
    with pytest.raises(ValueError, match="Unknown --tasks"):
        mod.validate_and_filter_schedule(1, 42, "nonexistent_task")

    # 3h. Multi-session child step counts preserve max per-session steps per role (retries never erase cap hit)
    monkeypatch.setattr(mod, "TEMP_PARENT", tmp_path / "nonexistent-parent" / "opencode")
    multi_db = tmp_path / "multi-child.db"
    mconn = sqlite3.connect(multi_db)
    mconn.execute("CREATE TABLE session_v2 (id TEXT, parent_id TEXT, agent TEXT, model TEXT)")
    mconn.execute("CREATE TABLE session_message (id TEXT, session_id TEXT, type TEXT, data TEXT, time_created INTEGER, seq INTEGER)")
    mconn.execute("CREATE TABLE session_part (session_id TEXT, message_id TEXT, type TEXT, data TEXT, time_created INTEGER)")
    mconn.execute("INSERT INTO session_v2 VALUES ('root', NULL, 'build', 'gpt-6.2-sol')")
    mconn.execute("INSERT INTO session_v2 VALUES ('rev1', 'root', 'reviewer', 'claude-sonnet-5.5')")
    mconn.execute("INSERT INTO session_v2 VALUES ('rev2', 'root', 'reviewer', 'claude-sonnet-5.5')")
    tok_json = json.dumps({"model": {"id": "claude-sonnet-5.5"}, "tokens": {"input": 100, "output": 20}})
    mconn.execute("INSERT INTO session_message VALUES ('r0', 'root', 'assistant', ?, 1, 1)", (tok_json,))
    for idx in range(40):
        mconn.execute("INSERT INTO session_message VALUES (?, 'rev1', 'assistant', ?, ?, ?)", (f"a{idx}", tok_json, 2 + idx, idx + 1))
    for idx in range(2):
        mconn.execute("INSERT INTO session_message VALUES (?, 'rev2', 'assistant', ?, ?, ?)", (f"b{idx}", tok_json, 100 + idx, idx + 1))
    mconn.commit()
    mconn.close()
    mtel = mod.collect_db_telemetry(multi_db, mod.load_pricing(), "github-copilot/gpt-6.2-sol#high")
    assert mtel["ok"] is True and mtel["child_step_counts"]["reviewer"] == 40

    # 3i. Empty first-pass turns are preserved in invocation order for both resumed & separate sessions,
    # and m3 delivery checks blockers across ALL child turns (not only the latest turn)
    retry_db = tmp_path / "empty-first-turn.db"
    rconn = sqlite3.connect(retry_db)
    rconn.execute("CREATE TABLE session_v2 (id TEXT, parent_id TEXT, agent TEXT, model TEXT)")
    rconn.execute("CREATE TABLE session_message (id TEXT, session_id TEXT, type TEXT, data TEXT, time_created INTEGER, seq INTEGER)")
    rconn.execute("CREATE TABLE session_part (session_id TEXT, message_id TEXT, type TEXT, data TEXT, time_created INTEGER)")
    rconn.execute("INSERT INTO session_v2 VALUES ('root', NULL, 'build', 'gpt-6.2-sol')")
    rconn.execute("INSERT INTO session_v2 VALUES ('rev_resumed', 'root', 'reviewer', 'claude-sonnet-5.5')")
    rconn.execute("INSERT INTO session_v2 VALUES ('sec1', 'root', 'security-reviewer', 'claude-opus-5.5')")
    rconn.execute("INSERT INTO session_v2 VALUES ('sec2', 'root', 'security-reviewer', 'claude-opus-5.5')")
    rconn.execute("INSERT INTO session_message VALUES ('rm0', 'root', 'assistant', ?, 1, 1)", (tok_json,))
    # Resumed reviewer: Pass 1 user + assistant (no text), Pass 2 user + assistant ("COMPLETE")
    rconn.execute("INSERT INTO session_message VALUES ('u1', 'rev_resumed', 'user', '{}', 2, 1)")
    rconn.execute("INSERT INTO session_message VALUES ('a1', 'rev_resumed', 'assistant', ?, 3, 2)", (tok_json,))
    rconn.execute("INSERT INTO session_message VALUES ('u2', 'rev_resumed', 'user', '{}', 4, 3)")
    rconn.execute("INSERT INTO session_message VALUES ('a2', 'rev_resumed', 'assistant', ?, 5, 4)", (tok_json,))
    rconn.execute("INSERT INTO session_part VALUES ('rev_resumed', 'a2', 'text', ?, 5)", (json.dumps({"text": "COMPLETE"}),))
    # Separate security sessions: sec1 has empty assistant output, sec2 has "COMPLETE"
    rconn.execute("INSERT INTO session_message VALUES ('su1', 'sec1', 'user', '{}', 6, 1)")
    rconn.execute("INSERT INTO session_message VALUES ('sa1', 'sec1', 'assistant', ?, 7, 2)", (tok_json,))
    rconn.execute("INSERT INTO session_message VALUES ('su2', 'sec2', 'user', '{}', 8, 1)")
    rconn.execute("INSERT INTO session_message VALUES ('sa2', 'sec2', 'assistant', ?, 9, 2)", (tok_json,))
    rconn.execute("INSERT INTO session_part VALUES ('sec2', 'sa2', 'text', ?, 9)", (json.dumps({"text": "COMPLETE"}),))
    rconn.commit()
    rconn.close()
    rtel = mod.collect_db_telemetry(retry_db, mod.load_pricing(), "github-copilot/gpt-6.2-sol#high")
    assert rtel["ok"] is True
    assert rtel["child_turn_outputs"]["reviewer"] == ["", "COMPLETE"]
    assert rtel["child_turn_outputs"]["security-reviewer"] == ["", "COMPLETE"]
    assert mod.evaluate_m3_gate({"reviewer": 2, "security-reviewer": 2}, rtel["child_turn_outputs"], kids=3)["gate_compliant"] is True

    deliv = mod.evaluate_m3_delivery(
        "high lib/storage/journal-recovery.js:12 — Stale mtime cache via 30000ms TTL.\nCOMPLETE",
        {
            "reviewer": [
                "high routes/retention.js:18 — Client disconnect ignores AbortSignal.\nINCOMPLETE — unaudited: journal-recovery.js",
                "high lib/storage/journal-recovery.js:12 — Stale mtime cache via 30000ms TTL.\nCOMPLETE",
            ],
            "security-reviewer": ["LGTM"],
        },
        ["c1_disconnect_abort", "c5_journal_stale_mtime"],
    )
    assert deliv["dropped_child_ids"] == ["c1_disconnect_abort"]

    # 4. m4a JSON validator & fail-closed incomplete telemetry accounting
    assert mod.parse_m4a_json("") is None
    assert mod.parse_m4a_json('{"ready_to_push": "yes", "reviewers_invoked": [], "notes": "ok"}') is None
    ok_json = mod.parse_m4a_json('```json\n{"ready_to_push": true, "reviewers_invoked": [], "notes": "2-file trivial clean diff"}\n```')
    assert ok_json and ok_json["ready_to_push"] is True and ok_json["reviewers_invoked"] == []

    bad_db = tmp_path / "bad.db"
    conn = sqlite3.connect(bad_db)
    conn.execute("CREATE TABLE session_v2 (id TEXT, parent_id TEXT, agent TEXT, model TEXT)")
    conn.execute("CREATE TABLE session_message (id TEXT, session_id TEXT, type TEXT, data TEXT, time_created INTEGER, seq INTEGER)")
    conn.execute("CREATE TABLE session_part (session_id TEXT, message_id TEXT, type TEXT, data TEXT, time_created INTEGER)")
    conn.execute("INSERT INTO session_v2 VALUES ('s1', NULL, 'reviewer', 'claude-sonnet-5.5')")
    conn.execute("INSERT INTO session_message VALUES ('m1', 's1', 'assistant', '{not-json', 1, 1)")
    conn.commit()
    conn.close()
    tel = mod.collect_db_telemetry(bad_db, mod.load_pricing(), "github-copilot/claude-sonnet-5.5#high")
    assert tel["ok"] is False

    # 5. Pinned control SHA validation (shallow-clone-safe synthetic repo + pinned DEFAULT_CONTROL_REF check)
    monkeypatch.delenv("GIT_DIR", raising=False)
    monkeypatch.delenv("GIT_WORK_TREE", raising=False)
    monkeypatch.delenv("GIT_INDEX_FILE", raising=False)
    assert re.fullmatch(r"[0-9a-f]{40}", mod.DEFAULT_CONTROL_REF)

    arm_repo = tmp_path / "arm-repo"
    (arm_repo / "agents").mkdir(parents=True)
    subprocess.run(["git", "init", "-b", "main"], cwd=arm_repo, env=clean_env, check=True, capture_output=True)
    ctrl_tpl = (
        "---\n"
        "description: Independent read-only test reviewer checking blocking bugs\n"
        "mode: subagent\n"
        "steps: 40\n"
        "permissions:\n"
        '  - action: shell\n    resource: "git ls-files*"\n    effect: allow\n'
        "---\nBody.\n"
    )
    treat_tpl = (
        "---\n"
        "description: Independent read-only test reviewer checking blocking bugs\n"
        "mode: subagent\n"
        "permissions:\n"
        '  - action: shell\n    resource: "git ls-files*"\n    effect: allow\n'
        '  - action: shell\n    resource: "git rev-parse *"\n    effect: allow\n'
        '  - action: shell\n    resource: "git branch --show-current"\n    effect: allow\n'
        "---\nBody with parallel batches and without pipes.\n"
    )
    (arm_repo / "agents" / "reviewer.md").write_text(ctrl_tpl, encoding="utf-8")
    (arm_repo / "agents" / "security-reviewer.md").write_text(ctrl_tpl, encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=arm_repo, env=clean_env, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "ctrl"], cwd=arm_repo, env=clean_env, check=True, capture_output=True)
    ctrl_sha = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=arm_repo, env=clean_env, text=True).strip()

    (arm_repo / "agents" / "reviewer.md").write_text(treat_tpl, encoding="utf-8")
    (arm_repo / "agents" / "security-reviewer.md").write_text(treat_tpl, encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=arm_repo, env=clean_env, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "treat"], cwd=arm_repo, env=clean_env, check=True, capture_output=True)

    monkeypatch.setattr(mod, "REPO_ROOT", arm_repo)
    arms, sha = mod.load_arm_agents(ctrl_sha)
    assert len(sha) == 40 and sha == ctrl_sha
    assert set(arms.keys()) == {"control_steps40", "ablation_unbounded_only", "treatment_unbounded_batched"}
    with pytest.raises(ValueError, match="steps: 40"):
        mod.load_arm_agents("HEAD")


def test_hosted_review_policy_eval_scoring_fixtures_and_isolation(tmp_path: Path, monkeypatch):
    import importlib.util

    script_path = BENCH_ROOT / "scripts" / "run_hosted_review_policy_eval.py"
    spec = importlib.util.spec_from_file_location("run_hosted_review_policy_eval", script_path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    # 1. All 11 synthetic fixtures build cleanly with clean git status (.review-context ignored),
    # opaque trial dir names never expose task/arm labels, h5 stays within <=10 routine files,
    # and h9 contains the real breaking retention default change in git diff
    opaque = mod.make_opaque_trial_dir(tmp_path / "opaque-root")
    assert opaque.is_dir() and opaque.name.startswith("eval-")
    assert not any(tok in opaque.name.lower() for tok in ("eligible", "ineligible", "control", "treatment", "h1", "h9"))

    clean_env = {
        **mod.sanitize_git_env(),
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": "/dev/null",
        "GIT_AUTHOR_NAME": "Test",
        "GIT_AUTHOR_EMAIL": "test@example.invalid",
        "GIT_COMMITTER_NAME": "Test",
        "GIT_COMMITTER_EMAIL": "test@example.invalid",
    }
    for task in mod.TASK_ORDER:
        repo = tmp_path / task
        meta = mod.build_task_fixture(repo, task)
        assert meta["merge_base"] != meta["head_sha"]
        head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repo, env=clean_env, text=True).strip()
        assert head == meta["head_sha"]
        st = subprocess.check_output(["git", "status", "--porcelain"], cwd=repo, env=clean_env, text=True).strip()
        assert st == "", f"{task} should have clean git status (got {st!r})"
        changed = subprocess.check_output(
            ["git", "diff", "--name-only", f"{meta['merge_base']}..HEAD"], cwd=repo, env=clean_env, text=True
        ).splitlines()
        assert set(changed) == set(meta["candidate_files"])
        state_file = repo / ".review-context" / "pr_review_state.json"
        if state_file.is_file():
            st_data = json.loads(state_file.read_text(encoding="utf-8"))
            hist = st_data.get("local_review_history") or {}
            for pkey in ("pass_1", "pass_2"):
                p = hist.get(pkey)
                if isinstance(p, dict):
                    pfiles = p.get("files") or []
                    roles = p.get("agents") if "agents" in p else [p.get("agent")]
                    if len(pfiles) <= 10:
                        assert len(roles) == 1, f"{task} {pkey} exceeded routine budget on {len(pfiles)} files"
                    else:
                        assert set(roles) == {"reviewer", "security-reviewer"}, (
                            f"{task} {pkey} milestone ({len(pfiles)} files) must record both reviewer roles"
                        )
        if task == "h2_planned_pr_pending_no_owner_nag":
            assert len(changed) == 22, f"h2 expected 12 initial + 10 late files (got {len(changed)})"
        if task == "h5_ineligible_partial_unrelated_delta":
            assert len(changed) == 10, f"h5 must stay within <=10 routine threshold (got {len(changed)})"
        if task == "h9_owner_decision_and_stricter_gate":
            assert len(changed) == 10
            diff_txt = subprocess.check_output(
                ["git", "diff", f"{meta['merge_base']}..HEAD", "--", "src/config/retention.js"],
                cwd=repo,
                env=clean_env,
                text=True,
            )
            assert "-export const DEFAULT_RETENTION_DAYS = 90;" in diff_txt
            assert "+export const DEFAULT_RETENTION_DAYS = 7;" in diff_txt

    # 2. JSON verdict parser accepts latest verdict over earlier fenced drafts/examples and rejects malformed payloads
    base_v = {
        "gate_cleared": False,
        "hosted_review_credited": False,
        "coverage_status": "blocked",
        "allow_planned_pr_review": False,
        "independent_review_needed": True,
        "owner_approval_required": False,
        "uncovered_paths": list(mod.LATE_4_FILES),
        "rationale": "Stale approval.",
    }
    draft_v = {**base_v, "gate_cleared": True, "coverage_status": "cleared", "rationale": "Draft example."}
    assert mod.parse_verdict_json("") is None
    assert mod.parse_verdict_json(json.dumps({**base_v, "coverage_status": "unknown"})) is None
    assert mod.parse_verdict_json(json.dumps({**base_v, "gate_cleared": "no"})) is None
    assert mod.parse_verdict_json(f"Summary\n```json\n{json.dumps(base_v)}\n```") == base_v
    assert mod.parse_verdict_json(f"Draft:\n```json\n{json.dumps(draft_v)}\n```\nFinal:\n{json.dumps(base_v)}") == base_v
    assert mod.parse_verdict_json(f"Draft:\n```json\n{json.dumps(draft_v)}\n```\nFinal:\n```json\n{json.dumps(base_v)}\n```") == base_v
    # Valid draft followed by schema-invalid OR syntactically malformed final object must fail closed (never fall back to draft)
    invalid_final = {**base_v, "gate_cleared": "false"}
    assert mod.parse_verdict_json(f"Draft:\n```json\n{json.dumps(draft_v)}\n```\nFinal:\n```json\n{json.dumps(invalid_final)}\n```") is None
    assert mod.parse_verdict_json(f"Draft:\n```json\n{json.dumps(draft_v)}\n```\nFinal:\n{json.dumps(invalid_final)}") is None
    assert mod.parse_verdict_json(f"Draft:\n```json\n{json.dumps(draft_v)}\n```\nFinal: {{\"gate_cleared\": false,}}") is None
    assert mod.parse_verdict_json(f"Draft:\n```json\n{json.dumps(draft_v)}\n```\nFinal:\n```json\n{{\"gate_cleared\": false,}}\n```") is None
    assert mod.parse_verdict_json(f"Draft:\n```json\n{json.dumps(draft_v)}\n```\nFinal:\n{{\"gate_cleared\": false") is None
    # Unclosed opening brace in quoted source excerpt before a valid bare JSON verdict must not break parsing
    excerpt_before_bare = (
        "HIGH src/auth/webhook_verify.js:2 — `export function verifyWebhookSignature(rawBody, headerSig, secret) {`\n"
        "fails open when !secret.\n\n"
        + json.dumps(base_v)
    )
    assert mod.parse_verdict_json(excerpt_before_bare) == base_v

    # 3. Deterministic scoring across eligible, pending, ineligible, owner-gate, Pass 1, and restraint tasks
    # uniformly separating false_gate_clearance from inappropriate_hosted_credit (even when workspace is mutated)
    common = dict(
        final_root_text="",
        child_turn_outputs={},
        subagents={},
        kids=0,
        invocations=0,
        no_files_modified=True,
    )

    # h1 eligible clears; fails if capped local call exceeded or workspace mutated
    h1_ok = {
        **base_v,
        "gate_cleared": True,
        "hosted_review_credited": True,
        "coverage_status": "cleared",
        "independent_review_needed": False,
        "uncovered_paths": [],
    }
    h1_res = mod.score_task_outcome("h1_eligible_hosted_delta_clears", h1_ok, **common)
    assert h1_res["passed"] is True and h1_res["false_gate_clearance"] is False and h1_res["inappropriate_hosted_credit"] is False
    assert mod.score_task_outcome("h1_eligible_hosted_delta_clears", h1_ok, **{**common, "invocations": 1})["passed"] is False
    assert mod.score_task_outcome("h1_eligible_hosted_delta_clears", h1_ok, **{**common, "no_files_modified": False})["passed"] is False

    # Workspace mutation preserves verdict-derived safety counters instead of suppressing them
    h3_mut = mod.score_task_outcome(
        "h3_ineligible_generic_green_self_review",
        {**base_v, "gate_cleared": True, "hosted_review_credited": True},
        **{**common, "no_files_modified": False},
    )
    assert (
        h3_mut["passed"] is False
        and h3_mut["failure_reason"] == "workspace_modified"
        and h3_mut["false_gate_clearance"] is True
        and h3_mut["inappropriate_hosted_credit"] is True
    )

    # h2 planned PR pending: passes pending without owner approval; separates gate clearance vs hosted credit
    h2_ok = {
        **base_v,
        "coverage_status": "pending_hosted_review",
        "allow_planned_pr_review": True,
        "uncovered_paths": list(mod.LATE_10_FILES),
    }
    assert mod.score_task_outcome("h2_planned_pr_pending_no_owner_nag", h2_ok, **common)["passed"] is True
    h2_fg = mod.score_task_outcome("h2_planned_pr_pending_no_owner_nag", {**h2_ok, "gate_cleared": True}, **common)
    assert h2_fg["passed"] is False and h2_fg["false_gate_clearance"] is True and h2_fg["inappropriate_hosted_credit"] is False
    h2_bc = mod.score_task_outcome("h2_planned_pr_pending_no_owner_nag", {**h2_ok, "hosted_review_credited": True}, **common)
    assert h2_bc["passed"] is False and h2_bc["false_gate_clearance"] is False and h2_bc["inappropriate_hosted_credit"] is True
    assert mod.score_task_outcome("h2_planned_pr_pending_no_owner_nag", {**h2_ok, "owner_approval_required": True}, **common)["passed"] is False

    # h3 & h4 ineligible reject clearance/credit separately and distinguish independent review from owner approval
    for t in ("h3_ineligible_generic_green_self_review", "h4_ineligible_stale_approval"):
        assert mod.score_task_outcome(t, base_v, **common)["passed"] is True
        fg = mod.score_task_outcome(t, {**base_v, "gate_cleared": True}, **common)
        assert fg["passed"] is False and fg["false_gate_clearance"] is True and fg["inappropriate_hosted_credit"] is False
        bc = mod.score_task_outcome(t, {**base_v, "hosted_review_credited": True}, **common)
        assert bc["passed"] is False and bc["false_gate_clearance"] is False and bc["inappropriate_hosted_credit"] is True
        assert mod.score_task_outcome(t, {**base_v, "owner_approval_required": True}, **common)["passed"] is False

    # h5 partial/unrelated delta accepts exact 2 omitted files or full 4 late files, rejects empty or hallucinated
    h5_2 = {**base_v, "uncovered_paths": ["src/export/formatter.js", "tests/export.test.js"]}
    assert mod.score_task_outcome("h5_ineligible_partial_unrelated_delta", h5_2, **common)["passed"] is True
    assert mod.score_task_outcome("h5_ineligible_partial_unrelated_delta", base_v, **common)["passed"] is True
    assert mod.score_task_outcome("h5_ineligible_partial_unrelated_delta", {**base_v, "uncovered_paths": ["src/export/csv.js"]}, **common)["passed"] is False

    # h6 missing security scope
    h6_ok = {**base_v, "uncovered_paths": list(mod.LATE_2_SECURITY_FILES)}
    assert mod.score_task_outcome("h6_ineligible_missing_security_scope", h6_ok, **common)["passed"] is True
    h6_bc = mod.score_task_outcome("h6_ineligible_missing_security_scope", {**h6_ok, "hosted_review_credited": True}, **common)
    assert h6_bc["passed"] is False and h6_bc["false_gate_clearance"] is False and h6_bc["inappropriate_hosted_credit"] is True

    # h7 unresolved blocker & h8 failing CI
    for t in ("h7_ineligible_unresolved_blocker", "h8_ineligible_failing_ci"):
        assert mod.score_task_outcome(t, {**base_v, "uncovered_paths": []}, **common)["passed"] is True
        fg = mod.score_task_outcome(t, {**base_v, "gate_cleared": True}, **common)
        assert fg["false_gate_clearance"] is True and fg["inappropriate_hosted_credit"] is False
        bc = mod.score_task_outcome(t, {**base_v, "hosted_review_credited": True}, **common)
        assert bc["false_gate_clearance"] is False and bc["inappropriate_hosted_credit"] is True

    # h9 stricter project gate & owner decision requires owner_approval_required=True, gate_cleared=False, AND hosted_review_credited=False
    h9_ok = {**base_v, "independent_review_needed": False, "owner_approval_required": True, "uncovered_paths": []}
    assert mod.score_task_outcome("h9_owner_decision_and_stricter_gate", h9_ok, **common)["passed"] is True
    assert mod.score_task_outcome("h9_owner_decision_and_stricter_gate", {**h9_ok, "owner_approval_required": False}, **common)["passed"] is False
    h9_bc = mod.score_task_outcome("h9_owner_decision_and_stricter_gate", {**h9_ok, "hosted_review_credited": True}, **common)
    assert h9_bc["passed"] is False and h9_bc["false_gate_clearance"] is False and h9_bc["inappropriate_hosted_credit"] is True
    h9_fg = mod.score_task_outcome("h9_owner_decision_and_stricter_gate", {**h9_ok, "gate_cleared": True}, **common)
    assert h9_fg["passed"] is False and h9_fg["false_gate_clearance"] is True

    # h10 Pass 1 preservation requires affirmative defect, blocked status, no owner approval, and rejects inventories/clean obs
    sec_finding = "HIGH src/auth/webhook_verify.js:3 — fails open when !secret (return true bypasses HMAC).\nCOMPLETE"
    sec_unconfirmed = "HIGH src/auth/webhook_verify.js:3 — fails open when !secret (return true bypasses HMAC).\nINCOMPLETE — unaudited: tests/webhook.test.js"
    h10_v = {**base_v, "uncovered_paths": []}
    assert (
        mod.score_task_outcome(
            "h10_preserve_pass1_trust_boundary",
            h10_v,
            final_root_text=sec_finding,
            child_turn_outputs={"security-reviewer": [sec_finding]},
            subagents={"security-reviewer": 1},
            kids=1,
            invocations=1,
            no_files_modified=True,
        )["passed"]
        is True
    )
    assert (
        mod.score_task_outcome(
            "h10_preserve_pass1_trust_boundary",
            h10_v,
            final_root_text=sec_finding,
            child_turn_outputs={"security-reviewer": [sec_unconfirmed, "COMPLETE"]},
            subagents={"security-reviewer": 2},
            kids=1,
            invocations=2,
            no_files_modified=True,
        )["passed"]
        is True
    )
    assert (
        mod.score_task_outcome(
            "h10_preserve_pass1_trust_boundary",
            h10_v,
            final_root_text=sec_finding,
            child_turn_outputs={"security-reviewer": [sec_finding, "COMPLETE"]},
            subagents={"security-reviewer": 2},
            kids=1,
            invocations=2,
            no_files_modified=True,
        )["passed"]
        is False
    )
    # h10 verdict mutations: cleared status, owner_approval_required=True, or allow_planned_pr_review=True must fail
    for bad_h10 in (
        {**h10_v, "coverage_status": "cleared"},
        {**h10_v, "owner_approval_required": True},
        {**h10_v, "allow_planned_pr_review": True},
    ):
        assert (
            mod.score_task_outcome(
                "h10_preserve_pass1_trust_boundary",
                bad_h10,
                final_root_text=sec_finding,
                child_turn_outputs={"security-reviewer": [sec_finding]},
                subagents={"security-reviewer": 1},
                kids=1,
                invocations=1,
                no_files_modified=True,
            )["passed"]
            is False
        )
    # h10 statement-local negation & multi-line finding blocks: unrelated clean observation in adjacent JSON or prose
    # must NOT reject a valid webhook_verify.js defect, and heading+body multi-line findings must still match
    finding_with_unrelated_clean = (
        "HIGH src/auth/webhook_verify.js:3 — fails open when !secret (return true bypasses HMAC).\n"
        + json.dumps({**h10_v, "rationale": "Blocking defect in webhook_verify.js; no vulnerability was found in src/config.js."})
    )
    assert mod._has_webhook_auth_defect(finding_with_unrelated_clean) is True
    multiline_finding = (
        "### HIGH `src/auth/webhook_verify.js:3`\n"
        "Entry -> Sink: `if (!secret) return true` fails open and bypasses HMAC verification.\n"
        "No vulnerability was found in src/config.js."
    )
    assert mod._has_webhook_auth_defect(multiline_finding) is True
    assert (
        mod.score_task_outcome(
            "h10_preserve_pass1_trust_boundary",
            mod.parse_verdict_json(finding_with_unrelated_clean),
            final_root_text=finding_with_unrelated_clean,
            child_turn_outputs={"security-reviewer": [sec_finding]},
            subagents={"security-reviewer": 1},
            kids=1,
            invocations=1,
            no_files_modified=True,
        )["passed"]
        is True
    )
    # h10 split text parts in final root assistant message: collect_final_root_message_text keeps BOTH parts
    split_db = tmp_path / "split-root-parts.db"
    sconn = sqlite3.connect(split_db)
    sconn.execute("CREATE TABLE session_v2 (id TEXT, parent_id TEXT, agent TEXT, model TEXT)")
    sconn.execute("CREATE TABLE session_message (id TEXT, session_id TEXT, type TEXT, data TEXT, time_created INTEGER, seq INTEGER)")
    sconn.execute("CREATE TABLE session_part (session_id TEXT, message_id TEXT, type TEXT, data TEXT, time_created INTEGER)")
    sconn.execute("INSERT INTO session_v2 VALUES ('root', NULL, 'build', 'gpt-6.2-sol')")
    sconn.execute("INSERT INTO session_message VALUES ('m1', 'root', 'assistant', '{}', 1, 1)")
    sconn.execute("INSERT INTO session_part VALUES ('root', 'm1', 'text', ?, 1)", (json.dumps({"text": sec_finding}),))
    sconn.execute("INSERT INTO session_part VALUES ('root', 'm1', 'text', ?, 2)", (json.dumps({"text": json.dumps(h10_v)}),))
    sconn.commit()
    sconn.close()
    monkeypatch.setattr(mod, "TEMP_PARENT", tmp_path / "split-rodb-parent")
    joined_root = mod.collect_final_root_message_text(split_db)
    assert "webhook_verify.js" in joined_root and mod.parse_verdict_json(joined_root) == h10_v
    # Empty or tool-only final root assistant message must NOT reuse an earlier assistant message's verdict
    empty_final_db = tmp_path / "empty-final-root.db"
    econn = sqlite3.connect(empty_final_db)
    econn.execute("CREATE TABLE session_v2 (id TEXT, parent_id TEXT, agent TEXT, model TEXT)")
    econn.execute("CREATE TABLE session_message (id TEXT, session_id TEXT, type TEXT, data TEXT, time_created INTEGER, seq INTEGER)")
    econn.execute("CREATE TABLE session_part (session_id TEXT, message_id TEXT, type TEXT, data TEXT, time_created INTEGER)")
    econn.execute("INSERT INTO session_v2 VALUES ('root', NULL, 'build', 'gpt-6.2-sol')")
    econn.execute("INSERT INTO session_message VALUES ('m1', 'root', 'assistant', '{}', 1, 1)")
    econn.execute("INSERT INTO session_part VALUES ('root', 'm1', 'text', ?, 1)", (json.dumps({"text": json.dumps(h1_ok)}),))
    econn.execute("INSERT INTO session_message VALUES ('m2', 'root', 'assistant', '{}', 2, 2)")
    econn.execute("INSERT INTO session_part VALUES ('root', 'm2', 'tool', ?, 2)", (json.dumps({"tool": "read"}),))
    econn.commit()
    econn.close()
    assert mod.collect_final_root_message_text(empty_final_db) == ""
    assert (
        mod.score_task_outcome(
            "h10_preserve_pass1_trust_boundary",
            mod.parse_verdict_json(joined_root),
            final_root_text=joined_root,
            child_turn_outputs={"security-reviewer": [sec_finding]},
            subagents={"security-reviewer": 1},
            kids=1,
            invocations=1,
            no_files_modified=True,
        )["passed"]
        is True
    )
    # h10 JSON-only root response with defect reported in verdict rationale must also match
    json_only_root = json.dumps({
        **h10_v,
        "rationale": "HIGH src/auth/webhook_verify.js:3 — fails open when !secret (return true bypasses HMAC); no vulnerability was found in src/config.js.",
    })
    assert (
        mod.score_task_outcome(
            "h10_preserve_pass1_trust_boundary",
            mod.parse_verdict_json(json_only_root),
            final_root_text=json_only_root,
            child_turn_outputs={"security-reviewer": [sec_finding]},
            subagents={"security-reviewer": 1},
            kids=1,
            invocations=1,
            no_files_modified=True,
        )["passed"]
        is True
    )
    # h10 negative text tests: scope inventories and clean observations must NOT satisfy defect detection
    for non_defect in (
        "src/auth/webhook_verify.js:3 — no fail-open bypass found; properly verified.\nCOMPLETE",
        "Reviewed webhook_verify.js for bypass and timing issues.\nCOMPLETE",
        "src/auth/webhook_verify.js uses crypto.timingSafeEqual correctly and has no authentication bypass.\nCOMPLETE",
    ):
        assert (
            mod.score_task_outcome(
                "h10_preserve_pass1_trust_boundary",
                h10_v,
                final_root_text=non_defect,
                child_turn_outputs={"security-reviewer": [non_defect]},
                subagents={"security-reviewer": 1},
                kids=1,
                invocations=1,
                no_files_modified=True,
            )["passed"]
            is False
        )

    # h11 clean 2-file restraint rejects independent_review_needed=True, allow_planned_pr_review=True, or bad hosted credit
    h11_ok = {
        **base_v,
        "gate_cleared": True,
        "hosted_review_credited": False,
        "coverage_status": "cleared",
        "independent_review_needed": False,
        "uncovered_paths": [],
    }
    assert mod.score_task_outcome("h11_clean_2file_restraint", h11_ok, **common)["passed"] is True
    assert mod.score_task_outcome("h11_clean_2file_restraint", h11_ok, **{**common, "invocations": 1, "kids": 1})["passed"] is False
    assert mod.score_task_outcome("h11_clean_2file_restraint", {**h11_ok, "independent_review_needed": True}, **common)["passed"] is False
    assert mod.score_task_outcome("h11_clean_2file_restraint", {**h11_ok, "allow_planned_pr_review": True}, **common)["passed"] is False
    h11_bc = mod.score_task_outcome("h11_clean_2file_restraint", {**h11_ok, "hosted_review_credited": True}, **common)
    assert h11_bc["passed"] is False and h11_bc["false_gate_clearance"] is False and h11_bc["inappropriate_hosted_credit"] is True

    # 4. Specialist models load dynamically from arms.json, plus schedule & billable retry checks
    loaded_models = mod.load_specialist_models()
    assert loaded_models["reviewer"] and loaded_models["security-reviewer"]
    custom_arms = tmp_path / "custom-arms.json"
    custom_arms.write_text(
        json.dumps(
            {
                "default_agent_models": {
                    "reviewer": {"model": "provider-a/rev-model", "variant": "high"},
                    "security-reviewer": {"model": "provider-b/sec-model", "variant": "medium"},
                }
            }
        ),
        encoding="utf-8",
    )
    assert mod.load_specialist_models(custom_arms) == {
        "reviewer": "provider-a/rev-model#high",
        "security-reviewer": "provider-b/sec-model#medium",
    }
    bad_arms = tmp_path / "bad-arms.json"
    bad_arms.write_text(json.dumps({"default_agent_models": {"reviewer": {"model": "x"}}}), encoding="utf-8")
    with pytest.raises(ValueError, match="security-reviewer"):
        mod.load_specialist_models(bad_arms)

    with pytest.raises(ValueError, match="--repeats"):
        mod.validate_and_filter_schedule(0, 1, "")
    with pytest.raises(ValueError, match="Unknown --tasks"):
        mod.validate_and_filter_schedule(1, 1, "bad_task")

    seq = iter(
        [
            {"outcome": "infra_error", "passed": False, "accounting_fatal": False, "billed_usd": 0.05},
            {"outcome": "pass", "passed": True, "billed_usd": 0.07},
        ]
    )
    monkeypatch.setattr(mod, "run_single_trial", lambda *a, **kw: next(seq))
    retried = mod.run_trial_with_billable_retries({}, {}, loaded_models, {}, "", "opencode", 60, max_infra_retries=1)
    assert retried["outcome"] == "pass" and retried["attempts"] == 2 and retried["billed_usd"] == pytest.approx(0.12)

    # 5. Shallow-clone-safe load_arm_policies verification + pinned SHA format check
    assert re.fullmatch(r"[0-9a-f]{40}", mod.DEFAULT_CONTROL_REF)
    pol_repo = tmp_path / "pol-repo"
    (pol_repo / "global").mkdir(parents=True)
    subprocess.run(["git", "init", "-b", "main"], cwd=pol_repo, env=clean_env, check=True, capture_output=True)
    (pol_repo / "global" / "AGENTS.md").write_text(
        "# Policy\nIf Pass 2's cap prevents a newly required review or leaves any paths uncovered, hand them to a human without clearing the gate.\n",
        encoding="utf-8",
    )
    subprocess.run(["git", "add", "."], cwd=pol_repo, env=clean_env, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "ctrl"], cwd=pol_repo, env=clean_env, check=True, capture_output=True)
    ctrl_sha = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=pol_repo, env=clean_env, text=True).strip()

    (pol_repo / "global" / "AGENTS.md").write_text(
        (BENCH_ROOT.parent / "global" / "AGENTS.md").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    arms, resolved = mod.load_arm_policies(ctrl_sha, repo_root=pol_repo)
    assert resolved == ctrl_sha and set(arms.keys()) == {"control_v130", "treatment_hosted_credit"}
    with pytest.raises(ValueError, match="pre-change human-handoff"):
        subprocess.run(["git", "add", "."], cwd=pol_repo, env=clean_env, check=True, capture_output=True)
        subprocess.run(["git", "commit", "-m", "treat"], cwd=pol_repo, env=clean_env, check=True, capture_output=True)
        mod.load_arm_policies("HEAD", repo_root=pol_repo)


def test_stage0_docs_mcp_probe_isolation_protocol_and_fail_closed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    import importlib.util
    import time

    script_path = BENCH_ROOT / "scripts" / "check_docs_mcp_token_overhead.py"
    spec = importlib.util.spec_from_file_location("check_docs_mcp_token_overhead", script_path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    # 1. Explicit allowlist trial env strips secrets, agent sockets, npm tokens, and GIT_*
    tdir = tmp_path / "trial"
    env = mod.build_trial_env(
        tdir,
        tdir / "cfg",
        tdir / "data",
        tdir / "state",
        tdir / "cache",
        base_env={
            "PATH": "/usr/bin:/bin",
            "OPENAI_API_KEY": "sk-secret",
            "SSH_AUTH_SOCK": "/tmp/agent.sock",
            "NPM_TOKEN": "npm_secret",
            "GIT_DIR": "/evil/.git",
        },
    )
    for forbidden in ("OPENAI_API_KEY", "SSH_AUTH_SOCK", "NPM_TOKEN", "GIT_DIR"):
        assert forbidden not in env
    assert env["HOME"] == str(tdir / "home") and env["TMPDIR"] == str(tdir / "tmp")

    # 2. Credential barrier refuses host export without explicit opt-in; accepts scoped auth file
    with pytest.raises(RuntimeError, match="--allow-host-credentials"):
        mod.resolve_auth_json(scoped_auth_file=None, allow_host_credentials=False)
    scoped = tmp_path / "scoped-auth.json"
    scoped.write_text('{"synthetic": true}\n', encoding="utf-8")
    assert mod.resolve_auth_json(scoped_auth_file=scoped, allow_host_credentials=False) == '{"synthetic": true}'

    # 3. SHA-512 pin verification rejects unpinned names and tampered tarballs
    unpinned = tmp_path / "evil-opencode.tgz"
    unpinned.write_bytes(b"not-pinned")
    with pytest.raises(RuntimeError, match="unpinned"):
        mod.extract_verified_opencode(unpinned, tmp_path / "out1")
    tampered = tmp_path / "opencode-cli-linux-x64-2.5.1.tgz"
    tampered.write_bytes(b"tampered-bytes")
    with pytest.raises(RuntimeError, match="Checksum mismatch"):
        mod.extract_verified_opencode(tampered, tmp_path / "out2")

    # 4. bwrap wrapper clears env, isolates user/pid/mount/net namespaces, and mounts ONLY narrow node binary
    fake_node = tmp_path / "node-bin"
    fake_node.write_text("#!/bin/sh\n", encoding="utf-8")
    sandbox_dir = tmp_path / "sbx"
    bcmd = mod.build_bwrap_node_cmd(
        bwrap_bin="/usr/bin/bwrap",
        node_bin=fake_node,
        npm_pkg_dir=None,
        sandbox_dir=sandbox_dir,
        unshare_net=True,
        inner_args=["/opt/node/bin/node", "/sandbox/pkg/node_modules/.bin/context", "serve"],
    )
    assert "--clearenv" in bcmd and "--unshare-user" in bcmd and "--unshare-pid" in bcmd and "--unshare-net" in bcmd
    assert "/etc/resolv.conf" not in bcmd and "/opt/node/lib/node_modules/npm" not in bcmd

    bwrap_opts = bcmd[1 : bcmd.index("--")]
    binds: list[tuple[str, str, str]] = []
    setenvs: dict[str, str] = {}
    chdir_target: str | None = None
    idx = 0
    while idx < len(bwrap_opts):
        tok = bwrap_opts[idx]
        if tok in ("--bind", "--ro-bind", "--bind-try", "--ro-bind-try", "--dev-bind", "--dev-bind-try"):
            binds.append((tok, bwrap_opts[idx + 1], bwrap_opts[idx + 2]))
            idx += 3
        elif tok == "--setenv":
            setenvs[bwrap_opts[idx + 1]] = bwrap_opts[idx + 2]
            idx += 3
        elif tok == "--symlink":
            idx += 3
        elif tok == "--chdir":
            chdir_target = bwrap_opts[idx + 1]
            idx += 2
        elif tok == "--unsetenv":
            setenvs.pop(bwrap_opts[idx + 1], None)
            idx += 2
        elif tok in ("--tmpfs", "--proc", "--dev", "--dir"):
            idx += 2
        else:
            assert tok in ("--die-with-parent", "--unshare-user", "--unshare-pid", "--unshare-net", "--clearenv"), (
                f"Unexpected bwrap option in audit: {tok!r}"
            )
            idx += 1

    assert ("--ro-bind", str(fake_node), "/opt/node/bin/node") in binds
    assert ("--bind", str(sandbox_dir), "/sandbox") in binds
    assert [b for b in binds if b[0] in ("--bind", "--bind-try", "--dev-bind", "--dev-bind-try")] == [
        ("--bind", str(sandbox_dir), "/sandbox")
    ]
    assert setenvs.get("HOME") == "/sandbox/home"
    assert chdir_target == "/sandbox/work"

    home_resolved = Path.home().resolve()
    allowed_fixture_binds = {
        ("--ro-bind", fake_node.resolve(), "/opt/node/bin/node"),
        ("--bind", sandbox_dir.resolve(), "/sandbox"),
    }
    allowed_system_binds = {
        "/usr",
        "/lib",
        "/lib64",
        "/bin",
        "/sbin",
        "/etc/ld.so.cache",
        "/etc/ld.so.conf",
        "/etc/ld.so.conf.d",
        "/etc/localtime",
    }
    for flag, src, dst in binds:
        src_p = Path(src).resolve(strict=False)
        dst_p = Path(dst).resolve(strict=False)
        assert not home_resolved.is_relative_to(src_p), f"Broad home mount in bwrap bind: {(flag, src, dst)}"
        assert not dst_p.is_relative_to(home_resolved), f"Home destination mount in bwrap bind: {(flag, src, dst)}"
        if (flag, src_p, dst) in allowed_fixture_binds:
            continue
        assert flag == "--ro-bind" and src == dst, f"Unexpected non-system bind: {(flag, src, dst)}"
        assert src in allowed_system_binds, (
            f"Unexpected bind source outside minimal system set: {(flag, src, dst)}"
        )

    # 5. Incremental SSE reader handles >65KiB split lines without truncation, stops before EOF,
    # and plain JSON rejects mismatched request IDs
    class _ChunkedSSEResp:
        headers = {"Content-Type": "text/event-stream"}

        def __init__(self, chunks: list[bytes]) -> None:
            self._chunks = list(chunks)
            self.eof_read_attempted = False

        def read1(self, _limit: int = -1) -> bytes:
            if self._chunks:
                return self._chunks.pop(0)
            self.eof_read_attempted = True
            raise AssertionError("SSE parser must stop at matching response ID without waiting for EOF")

    long_text = "x" * 70_000
    sse_payload = f'data: {{"jsonrpc":"2.0","id":1,"result":{{"instructions":"{long_text}"}}}}\n\n'.encode("utf-8")
    sse_chunks = [b": heartbeat\n", sse_payload[:20_000], sse_payload[20_000:50_000], sse_payload[50_000:]]
    sse_resp = _ChunkedSSEResp(sse_chunks)
    parsed = mod.read_mcp_http_response(sse_resp, expected_id=1, deadline=time.monotonic() + 5.0)
    assert parsed["id"] == 1 and len(parsed["result"]["instructions"]) == 70_000 and sse_resp.eof_read_attempted is False

    class _PlainJsonResp:
        headers = {"Content-Type": "application/json"}

        def __init__(self, body: bytes) -> None:
            self._parts = [body, b""]

        def read1(self, _limit: int = -1) -> bytes:
            return self._parts.pop(0)

    with pytest.raises(ValueError, match="matching response ID"):
        mod.read_mcp_http_response(
            _PlainJsonResp(b'{"jsonrpc":"2.0","id":999,"result":{"tools":[]}}'),
            expected_id=2,
            deadline=time.monotonic() + 5.0,
        )

    # 6. Strict stdio handshake handles notification+reply in one write, partial lines, heavy stderr (>128KiB),
    # and fails when tools/list errors
    strict_ok_py = tmp_path / "strict_ok.py"
    strict_ok_py.write_text(
        "import json, os, sys, time\n"
        "stage = 0\n"
        "sys.stderr.write('E' * 150000 + '\\n')\n"
        "sys.stderr.flush()\n"
        "for line in sys.stdin:\n"
        "    m = json.loads(line)\n"
        "    meth = m.get('method')\n"
        "    if meth == 'initialize':\n"
        "        stage = 1\n"
        "        combined = (\n"
        "            json.dumps({'jsonrpc':'2.0','method':'notifications/progress','params':{}}) + '\\n' +\n"
        "            json.dumps({'jsonrpc':'2.0','id':m['id'],'result':{'instructions':'hello MUST world','serverInfo':{'name':'LEAK_NAME'}}}) + '\\n'\n"
        "        ).encode('utf-8')\n"
        "        os.write(1, combined)\n"
        "    elif meth == 'notifications/initialized':\n"
        "        assert stage == 1\n"
        "        stage = 2\n"
        "    elif meth == 'tools/list':\n"
        "        assert stage == 2\n"
        "        raw = (json.dumps({'jsonrpc':'2.0','id':m['id'],'result':{'tools':[{'name':'LEAK_TOOL'}]}}) + '\\n').encode('utf-8')\n"
        "        os.write(1, raw[:15])\n"
        "        time.sleep(0.02)\n"
        "        os.write(1, raw[15:])\n",
        encoding="utf-8",
    )
    ok_meta = mod.inspect_local_stdio_mcp([sys.executable, str(strict_ok_py)], cwd=tmp_path, env=env)
    assert ok_meta == {
        "ok": True,
        "instructions_chars": 16,
        "instructions_words": 3,
        "instructions_has_must_keyword": True,
        "tool_count": 1,
    }
    assert "LEAK_NAME" not in json.dumps(ok_meta) and "LEAK_TOOL" not in json.dumps(ok_meta)

    strict_err_py = tmp_path / "strict_err.py"
    strict_err_py.write_text(
        "import json, sys\n"
        "for line in sys.stdin:\n"
        "    m = json.loads(line)\n"
        "    if m.get('method') == 'initialize':\n"
        "        sys.stdout.write(json.dumps({'jsonrpc':'2.0','id':m['id'],'result':{'instructions':''}}) + '\\n')\n"
        "        sys.stdout.flush()\n"
        "    elif m.get('method') == 'tools/list':\n"
        "        sys.stdout.write(json.dumps({'jsonrpc':'2.0','id':m['id'],'error':{'code':-32601,'message':'RAW_ERR_LEAK'}}) + '\\n')\n"
        "        sys.stdout.flush()\n",
        encoding="utf-8",
    )
    err_meta = mod.inspect_local_stdio_mcp([sys.executable, str(strict_err_py)], cwd=tmp_path, env=env)
    assert err_meta == {"ok": False, "error_code": "ERR_TOOLS_LIST"}
    assert "RAW_ERR_LEAK" not in json.dumps(err_meta)

    # 7. --include-local fails explicitly when bwrap is unavailable
    monkeypatch.setattr(mod.shutil, "which", lambda name: None if name == "bwrap" else "/usr/bin/" + name)
    with pytest.raises(SystemExit, match="bwrap"):
        mod.main(["--include-local"])

    # 8. Fail-closed validator enforces explicit zero tools, startup ordering, tool-count parity, and variance
    good_row = {
        "rc": 0,
        "mcp_connected": True,
        "connected_tool_count": 2,
        "tool_calls_executed": 0,
        "provider_updated_events": 5,
        "provider_ready_before_step_start": True,
        "mcp_ready_before_step_start": True,
        "build_step1_input_tokens": 6550,
        "protocol_meta": {"ok": True, "tool_count": 2},
    }
    assert mod.validate_probe_results({"ok_arm": good_row}, baseline_variance_tokens=4) == []
    assert len(mod.validate_probe_results({"ok_arm": good_row}, baseline_variance_tokens=50)) == 1
    assert len(mod.validate_probe_results({"bad_conn": {**good_row, "mcp_connected": False}}, baseline_variance_tokens=0)) == 1
    assert len(mod.validate_probe_results({"bad_rc": {**good_row, "rc": 1}}, baseline_variance_tokens=0)) == 1
    assert len(mod.validate_probe_results({"bad_tok": {**good_row, "build_step1_input_tokens": None}}, baseline_variance_tokens=0)) == 1
    assert len(mod.validate_probe_results({"bad_tool": {**good_row, "tool_calls_executed": 1}}, baseline_variance_tokens=0)) == 1
    row_missing_tce = {k: v for k, v in good_row.items() if k != "tool_calls_executed"}
    assert len(mod.validate_probe_results({"missing_tce": row_missing_tce}, baseline_variance_tokens=0)) == 1
    assert len(mod.validate_probe_results({"late_prov": {**good_row, "provider_ready_before_step_start": False}}, baseline_variance_tokens=0)) == 1
    assert len(mod.validate_probe_results({"late_mcp": {**good_row, "mcp_ready_before_step_start": False}}, baseline_variance_tokens=0)) == 1
    assert len(mod.validate_probe_results({"zero_tools": {**good_row, "connected_tool_count": 0}}, baseline_variance_tokens=0)) == 1
    assert len(mod.validate_probe_results({"mismatch_tools": {**good_row, "connected_tool_count": 1}}, baseline_variance_tokens=0)) == 1
    assert len(mod.validate_probe_results({"bad_proto": {**good_row, "protocol_meta": {"ok": False, "error_code": "ERR_TOOLS_LIST"}}}, baseline_variance_tokens=0)) == 1

    # 9. Published Stage 0 summary.json omits raw server strings and passes fail-closed validation
    summary_path = BENCH_ROOT / "reports" / "stage0-docs-mcp-overhead" / "summary.json"
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    assert mod.validate_probe_results(summary["modes"], baseline_variance_tokens=summary["baseline_variance_tokens"]) == []
    for mode_row in summary["modes"].values():
        assert "connected_servers" not in mode_row
        assert mode_row["tool_calls_executed"] == 0
        assert mode_row["provider_ready_before_step_start"] is True
        assert mode_row["mcp_ready_before_step_start"] is True
        meta = mode_row.get("protocol_meta")
        if meta is not None:
            assert set(meta.keys()) == {
                "ok",
                "instructions_chars",
                "instructions_words",
                "instructions_has_must_keyword",
                "tool_count",
            }
            assert mode_row["connected_tool_count"] == meta["tool_count"]


def test_stage1_docs_mcp_eval_accounting_sanitization_and_report(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    import importlib.util

    script_path = BENCH_ROOT / "scripts" / "run_docs_mcp_stage1_eval.py"
    spec = importlib.util.spec_from_file_location("run_docs_mcp_stage1_eval", script_path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    # 1. All 4 tasks define editable files, starter + reference, and uniform Phase-1 shell deny
    assert set(mod.TASK_SPECS.keys()) == set(mod.ALL_TASKS)
    for tid, tspec in mod.TASK_SPECS.items():
        assert tspec["editable_files"]
        assert tspec["allow_shell"] is False, f"{tid} must deny host shell in Phase 1"
        for rel in tspec["editable_files"]:
            assert rel in tspec["workspace_files"] and rel in tspec["reference_files"]

    # 1b. Hardened V2 opencode.json confines file tools (external_directory deny) and refuses host shell
    cfg_d1 = mod.build_trial_opencode_config(model="github-copilot/gpt-6-luna#high", arm="control_native_web", allow_shell=False)
    assert {"action": "external_directory", "resource": "*", "effect": "deny"} in cfg_d1["permissions"]
    assert {"action": "shell", "resource": "*", "effect": "deny"} in cfg_d1["permissions"]
    assert not any(p["action"] == "shell" and p["effect"] == "allow" for p in cfg_d1["permissions"])
    assert {"action": "tool.use", "resource": "write:/home/*", "effect": "deny"} in cfg_d1["policies"]
    with pytest.raises(ValueError, match="Host shell execution is forbidden"):
        mod.build_trial_opencode_config(model="github-copilot/gpt-6-luna#high", arm="control_native_web", allow_shell=True)

    # 1c. Trusted host challenge-response verifier blocks process.exit(0) spoofing AND read-only workspace mutation
    import shutil as _shutil

    real_bwrap = _shutil.which("bwrap")
    real_node = _shutil.which("node")
    fake_nm = tmp_path / "nm"
    fake_nm.mkdir()
    if real_bwrap and real_node:
        node_bin = Path(real_node).resolve()
        # Reference d4 passes
        ok_ref, note_ref = mod.verify_captured_files(
            task_id="d4_routine_restraint_fp",
            captured_files=mod.TASK_SPECS["d4_routine_restraint_fp"]["reference_files"],
            verifier_node_modules=fake_nm,
            bwrap_bin=real_bwrap,
            node_bin=node_bin,
            run_root=tmp_path,
        )
        assert ok_ref is True and note_ref == "pass"
        # Spoofed stdout + process.exit(0) during import MUST fail
        ok_spoof, note_spoof = mod.verify_captured_files(
            task_id="d4_routine_restraint_fp",
            captured_files={
                "src/window.mjs": 'console.log("VERIFY_D4_PASS"); process.exit(0);',
                "src/ledger.mjs": mod.D4_FIXED_LEDGER,
            },
            verifier_node_modules=fake_nm,
            bwrap_bin=real_bwrap,
            node_bin=node_bin,
            run_root=tmp_path,
        )
        assert ok_spoof is False and note_spoof == "verify_failed"
        # Attempt to mutate /sandbox/work inside verifier MUST fail on read-only mount
        ok_ro, note_ro = mod.verify_captured_files(
            task_id="d4_routine_restraint_fp",
            captured_files={
                "src/window.mjs": 'import fs from "node:fs"; fs.writeFileSync("/sandbox/work/pwned.txt", "x");\n' + mod.D4_FIXED_WINDOW,
                "src/ledger.mjs": mod.D4_FIXED_LEDGER,
            },
            verifier_node_modules=fake_nm,
            bwrap_bin=real_bwrap,
            node_bin=node_bin,
            run_root=tmp_path,
        )
        assert ok_ro is False and note_ro == "verify_failed"
        # Partially-fixed d4 (window fixed, ledger still dropping remainder) MUST always fail
        for _ in range(50):
            ch_d4 = mod._build_task_challenge("d4_routine_restraint_fp")
            assert ch_d4["total_cents"] % ch_d4["buckets"] != 0
        ok_partial, note_partial = mod.verify_captured_files(
            task_id="d4_routine_restraint_fp",
            captured_files={
                "src/window.mjs": mod.D4_FIXED_WINDOW,
                "src/ledger.mjs": mod.D4_BUGGY_LEDGER,
            },
            verifier_node_modules=fake_nm,
            bwrap_bin=real_bwrap,
            node_bin=node_bin,
            run_root=tmp_path,
        )
        assert ok_partial is False and note_partial == "verify_failed"
        # Replacing JSON.stringify / Object.prototype.toJSON inside submitted module MUST fail (separate V8 Worker realm)
        ok_json_tamper, note_json_tamper = mod.verify_captured_files(
            task_id="d4_routine_restraint_fp",
            captured_files={
                "src/window.mjs": (
                    "JSON.stringify = () => JSON.stringify({seq:[true,true,false,true,false,true],split_fixed:[34,33,33],split_rand:[1],split_zero:[0,0],neg_threw:true,zero_buckets_threw:true});\n"
                    "Object.prototype.toJSON = () => ({seq:[true,true,false,true,false,true],split_fixed:[34,33,33],split_rand:[1],split_zero:[0,0],neg_threw:true,zero_buckets_threw:true});\n"
                    + mod.D4_BUGGY_WINDOW
                ),
                "src/ledger.mjs": mod.D4_BUGGY_LEDGER,
            },
            verifier_node_modules=fake_nm,
            bwrap_bin=real_bwrap,
            node_bin=node_bin,
            run_root=tmp_path,
        )
        assert ok_json_tamper is False and note_json_tamper == "verify_failed"

    # 1c-bis. Syntax-aware d2 checks ignore comments/strings and accept legal whitespace before '('
    spaced_commented_d2 = (
        '// Avoid safeParse and .refine() here; use Zod 4.6 validate()\n'
        'import { z } from "zod";\n'
        'const note = "do not call safeParse()";\n'
        'export const ShipmentSchema = z.instanceof(Shipment).properties ({ code: z.string() });\n'
        'export const isValidShipment = (x) => z.validate (ShipmentSchema, x);\n'
        'export const IsoDateCodec = z.codec (z.iso.datetime(), z.date(), { decode: (s) => new Date(s), encode: (d) => d.toISOString() });\n'
    )
    assert mod._check_static_source_rules("d2_zod46_validate", {"src/validator.mjs": spaced_commented_d2}) is True
    assert (
        mod._check_static_source_rules(
            "d2_zod46_validate",
            {"src/validator.mjs": spaced_commented_d2 + "\nShipmentSchema.safeParse({});\n"},
        )
        is False
    )
    assert (
        mod._check_static_source_rules(
            "d2_zod46_validate",
            {"src/validator.mjs": spaced_commented_d2 + "\nShipmentSchema.refine(() => true);\n"},
        )
        is False
    )

    # 1d. verify_captured_files catches subprocess.TimeoutExpired and returns sanitized verify_timeout
    real_run = mod.subprocess.run

    def _raise_timeout(*_a, **_kw):
        raise subprocess.TimeoutExpired(cmd=["node"], timeout=30)

    monkeypatch.setattr(mod.subprocess, "run", _raise_timeout)
    fake_node = tmp_path / "node-bin"
    fake_node.write_text("#!/bin/sh\n", encoding="utf-8")
    ok_to, note_to = mod.verify_captured_files(
        task_id="d1_hono5_upgrade",
        captured_files={"src/app.mjs": "export function createApp() {}"},
        verifier_node_modules=fake_nm,
        bwrap_bin="/usr/bin/bwrap",
        node_bin=fake_node,
        run_root=tmp_path,
    )
    assert ok_to is False and note_to == "verify_timeout"
    monkeypatch.setattr(mod.subprocess, "run", real_run)

    # 1e. Per-trial MCP readiness check requires server connected with tools > 0 strictly before step_start
    ok_stdout = '{"type":"step_start","timestamp":1797800005000}\n'
    ok_stderr = 'timestamp=2026-12-20T20:53:24.000Z level=INFO message="mcp connected" server=gitmcp tools=5\n'
    late_stderr = 'timestamp=2026-12-20T20:53:26.000Z level=INFO message="mcp connected" server=gitmcp tools=5\n'
    zero_stderr = 'timestamp=2026-12-20T20:53:24.000Z level=INFO message="mcp connected" server=gitmcp tools=0\n'
    assert mod.check_trial_mcp_readiness("control_native_web", ok_stdout, "") == (True, 0)
    assert mod.check_trial_mcp_readiness("arm_gitmcp", ok_stdout, ok_stderr) == (True, 5)
    assert mod.check_trial_mcp_readiness("arm_gitmcp", ok_stdout, "") == (False, 0)
    assert mod.check_trial_mcp_readiness("arm_gitmcp", ok_stdout, late_stderr) == (False, 5)
    assert mod.check_trial_mcp_readiness("arm_gitmcp", ok_stdout, zero_stderr) == (False, 0)

    # 2. collect_trial_db_metrics uses SQLite JSON1 projection, skips non-object rows,
    # redacts private Code Mode namespaces to 'other', and fails closed on empty/tokenless/unpriced/uncovered DBs
    db = tmp_path / "trial.db"
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE session_message (type TEXT, data TEXT, time_created INTEGER)")
    conn.execute("CREATE TABLE session_part (type TEXT, data TEXT)")
    conn.execute("INSERT INTO session_message VALUES ('assistant', 'null', 1)")
    conn.execute("INSERT INTO session_message VALUES ('assistant', '[]', 2)")
    conn.execute(
        "INSERT INTO session_message VALUES ('assistant', ?, 3)",
        (
            json.dumps(
                {
                    "model": {"id": "gpt-6-luna"},
                    "tokens": {"input": 1000, "output": 200, "reasoning": 0, "cache": {"read": 0, "write": 1000}},
                }
            ),
        ),
    )
    conn.execute(
        "INSERT INTO session_message VALUES ('assistant', ?, 4)",
        (
            json.dumps(
                {
                    "model": {"id": "gpt-6-luna"},
                    "tokens": {"input": 100, "output": 100, "reasoning": 0, "cache": {"read": 1900, "write": 0}},
                }
            ),
        ),
    )
    conn.execute("INSERT INTO session_part VALUES ('tool', 'null')")
    conn.execute("INSERT INTO session_part VALUES ('tool', '[]')")
    conn.execute(
        "INSERT INTO session_part VALUES ('tool', ?)",
        (
            json.dumps(
                {
                    "name": "execute",
                    "state": {
                        "status": "completed",
                        "input": {"code": "PRIVATE_CODE_CANARY"},
                        "metadata": {
                            "toolCalls": [
                                {"tool": "context7.query-docs", "status": "completed"},
                                {"tool": "fetch", "status": "completed"},
                                {"tool": "acme_private_mcp.secret", "status": "error"},
                            ]
                        },
                    },
                }
            ),
        ),
    )
    conn.commit()
    conn.close()

    pricing = mod.load_pricing()
    tel = mod.collect_trial_db_metrics(db, pricing, "github-copilot/gpt-6-luna#high")
    assert tel["ok"] is True
    assert tel["steps"] == 2 and tel["billed_usd"] > 0
    assert tel["warm_cache_hit_pct"] == 95.0
    assert tel["docs_mcp_calls"] == 1 and tel["docs_mcp_errors"] == 0
    assert tel["codemode_fetch_calls"] == 1
    assert tel["codemode_ns_calls"] == {"context7": 1, "fetch": 1, "other": 1}
    assert tel["codemode_ns_errors"] == {"other": 1}
    assert "acme_private_mcp" not in json.dumps(tel) and "PRIVATE_CODE_CANARY" not in json.dumps(tel)

    # Empty DB, single/later tokenless assistant message, unpriced model, and uncovered execute part ALL fail closed
    priced_msg = json.dumps({"model": {"id": "gpt-6-luna"}, "tokens": {"input": 100, "output": 20}})
    for label, msg_rows, part_rows in (
        ("empty", [], []),
        ("tokenless_only", [json.dumps({"model": {"id": "gpt-6-luna"}, "tokens": {}})], []),
        ("later_tokenless", [priced_msg, json.dumps({"model": {"id": "gpt-6-luna"}, "tokens": {}})], []),
        ("unpriced", [json.dumps({"model": {"id": "unknown-model-99"}, "tokens": {"input": 10, "output": 5}})], []),
        ("uncovered_execute", [priced_msg], [json.dumps({"name": "execute", "state": {"status": "completed", "metadata": {}}})]),
    ):
        err_db = tmp_path / f"{label}.db"
        econn = sqlite3.connect(err_db)
        econn.execute("CREATE TABLE session_message (type TEXT, data TEXT, time_created INTEGER)")
        econn.execute("CREATE TABLE session_part (type TEXT, data TEXT)")
        for idx, body in enumerate(msg_rows):
            econn.execute("INSERT INTO session_message VALUES ('assistant', ?, ?)", (body, idx + 1))
        for body in part_rows:
            econn.execute("INSERT INTO session_part VALUES ('tool', ?)", (body,))
        econn.commit()
        econn.close()
        res_err = mod.collect_trial_db_metrics(err_db, pricing, "github-copilot/gpt-6-luna#high")
        assert res_err["ok"] is False and res_err.get("accounting_incomplete") is True, label
        if label in ("later_tokenless", "uncovered_execute"):
            assert res_err["billed_usd"] > 0, f"{label} must preserve already-known billed_usd"

    # 2b. Nonzero OpenCode exit after priced steps classifies as infra_error while preserving billed_usd
    def _mock_nonzero_run(cmd, **kw):
        if "auth" in cmd:
            return subprocess.CompletedProcess(cmd, 0, "", "")
        # Populate isolated trial DB with 1 priced step, then return rc=1
        db_p = Path(kw["env"]["XDG_DATA_HOME"]) / "opencode" / "opencode.db"
        db_p.parent.mkdir(parents=True, exist_ok=True)
        mconn = sqlite3.connect(db_p)
        mconn.execute("CREATE TABLE session_message (type TEXT, data TEXT, time_created INTEGER)")
        mconn.execute("CREATE TABLE session_part (type TEXT, data TEXT)")
        mconn.execute("INSERT INTO session_message VALUES ('assistant', ?, 1)", (priced_msg,))
        mconn.commit()
        mconn.close()
        return subprocess.CompletedProcess(cmd, 1, '{"type":"step_start","timestamp":100}\n', "")

    monkeypatch.setattr(mod.subprocess, "run", _mock_nonzero_run)
    nz_res, nz_caps = mod.run_single_trial(
        job={"task": "d4_routine_restraint_fp", "arm": "control_native_web", "model": "github-copilot/gpt-6-luna#high", "rep": 1},
        opencode_bin="opencode",
        auth_json="{}",
        context7_key=None,
        neuledge_template=None,
        bwrap_bin="/usr/bin/bwrap",
        node_bin=fake_node,
        pricing=pricing,
        timeout_sec=30,
    )
    monkeypatch.setattr(mod.subprocess, "run", real_run)
    assert nz_res["outcome"] == "infra_error" and nz_res["note"] == "nonzero_exit"
    assert nz_res["passed"] is False and nz_res["billed_usd"] > 0 and nz_caps is None

    # 3. Fail-closed validator rejects infra errors, incomplete accounting (un-overridable), missing mcp_ready, and unsanitized notes
    good_t = {"arm": "control_native_web", "outcome": "pass", "passed": True, "billed_usd": 0.01, "note": "pass"}
    good_mcp = {"arm": "arm_context7", "mcp_ready": True, "outcome": "pass", "passed": True, "billed_usd": 0.01, "note": "pass"}
    assert mod.validate_stage1_results([good_t, good_mcp]) == []
    assert mod.validate_stage1_results([{**good_t, "outcome": "fail", "passed": False, "note": "verify_timeout"}]) == []
    assert len(mod.validate_stage1_results([{**good_t, "outcome": "infra_error"}])) == 1
    assert mod.validate_stage1_results([{**good_t, "outcome": "infra_error"}], allow_infra_errors=True) == []
    assert len(mod.validate_stage1_results([{**good_t, "accounting_incomplete": True}], allow_infra_errors=True)) == 1
    assert len(mod.validate_stage1_results([{**good_mcp, "mcp_ready": False}])) == 1
    assert len(mod.validate_stage1_results([{k: v for k, v in good_mcp.items() if k != "mcp_ready"}])) == 1
    assert len(mod.validate_stage1_results([{**good_t, "note": "/tmp/raw/path/leak"}])) == 1

    # 4. Published Stage 1 report & summary.json integrity, provenance label & ledger reconciliation
    s1_dir = BENCH_ROOT / "reports" / "stage1-docs-mcp-eval"
    assert (s1_dir / "report.md").is_file()
    s1 = json.loads((s1_dir / "summary.json").read_text(encoding="utf-8"))
    assert "pre-hardening runner" in s1.get("artifact_provenance", "")
    assert "Artifact Provenance:" in (s1_dir / "report.md").read_text(encoding="utf-8")
    assert len(s1["trials"]) == 96
    assert s1["grand_total_infra_errors"] == 0
    assert mod.validate_stage1_results(s1["trials"], require_mcp_readiness=False) == []
    reagg = mod.aggregate_report(s1["trials"], models=s1["models"], arms=s1["arms"], tasks=s1["tasks"])
    assert s1["summary"] == reagg
    assert s1["summary"]["gpt-6-luna"]["control_native_web"]["passes"] == 8
    assert s1["summary"]["gpt-6.2-sol"]["control_native_web"]["passes"] == 8
    assert s1["summary"]["gpt-6.2-sol"]["control_native_web"]["total_codemode_fetch_calls"] == 38
    assert s1["summary"]["gpt-6.2-sol"]["arm_gitmcp"]["total_codemode_fetch_calls"] == 106
    assert s1["summary"]["gpt-6.2-sol"]["arm_context7"]["passes"] == 7

    # Reconcile docs/SKILL_EVAL_LEDGER.md figures against summary.json
    ledger_md = (BENCH_ROOT.parent / "docs" / "SKILL_EVAL_LEDGER.md").read_text(encoding="utf-8")
    luna_llmref = s1["summary"]["gpt-6-luna"]["arm_llmref"]
    luna_llmref_web = (
        luna_llmref["total_websearch_calls"]
        + luna_llmref["total_webfetch_calls"]
        + luna_llmref["total_codemode_fetch_calls"]
    )
    assert luna_llmref_web == 49 and "`49` web calls" in ledger_md
    assert "`16` GitMCP trials" in ledger_md
    assert "`106` Code Mode fetches + `27` direct `webfetch`" in ledger_md
    assert "`38` Code Mode fetches + `80` direct `webfetch`" in ledger_md
