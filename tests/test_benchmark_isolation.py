"""Offline unit tests for benchmark credential barrier, fail-closed pricing & all-attempts $/pass."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

BENCH_ROOT = Path(__file__).resolve().parent.parent / "benchmarks"
if str(BENCH_ROOT) not in sys.path:
    sys.path.insert(0, str(BENCH_ROOT))

from adapters.opencode_bench import (  # noqa: E402
    HardenedOpenCodeBenchAgent,
    estimate_cost_usd_strict,
    load_pricing_config,
)
from scripts.analyze import analyze_trials, wilson_ci  # noqa: E402


def test_third_party_plugins_forbid_host_export_auth(tmp_path: Path):
    for arm in ("path-a-context-mode", "path-a-dcp"):
        with pytest.raises(RuntimeError, match="third_party_plugins"):
            HardenedOpenCodeBenchAgent(
                logs_dir=tmp_path,
                arm=arm,
                auth_mode="host_export",
            )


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
