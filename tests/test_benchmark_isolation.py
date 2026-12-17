"""Offline unit tests for benchmark credential barrier, fail-closed pricing & all-attempts $/pass."""

from __future__ import annotations

import json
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
    assert "other_skill" in parsed["skills_invoked"]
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

    # 5. Pinned control SHA validation (rejects refs without steps: 40)
    monkeypatch.delenv("GIT_DIR", raising=False)
    monkeypatch.delenv("GIT_WORK_TREE", raising=False)
    monkeypatch.delenv("GIT_INDEX_FILE", raising=False)
    arms, sha = mod.load_arm_agents(mod.DEFAULT_CONTROL_REF)
    assert len(sha) == 40 and sha == mod.DEFAULT_CONTROL_REF
    assert set(arms.keys()) == {"control_steps40", "ablation_unbounded_only", "treatment_unbounded_batched"}
    with pytest.raises(ValueError, match="steps: 40"):
        mod.load_arm_agents("HEAD")
