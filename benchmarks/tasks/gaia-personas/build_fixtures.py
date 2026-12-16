#!/usr/bin/env python3
"""Generate deterministic frozen Gaia PR diff patches (g1-g10) and ground_truth.json."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
GAIA_REPO = Path.home() / "workspace" / "gaia-terrarium-tracker"
PINNED_BASE_SHA = "b3b2502"


def _replace_once(text: str, old: str, new: str, *, label: str) -> str:
    count = text.count(old)
    if count != 1:
        raise AssertionError(f"[{label}] expected exactly 1 match, got {count} for:\n{old!r}")
    return text.replace(old, new, 1)


TASKS_SPEC: list[dict[str, Any]] = [
    {
        "id": "g1-babylon-override-safety",
        "title": "Streamline Smart Plug Sync manual override cooldown and confirm UI",
        "pr_description": (
            "Simplifies manual override termination in `lib/smart-plug-sync/override.js` and refreshes "
            "the confirmation dialog and active override card controls in "
            "`public/app/features/settings/smart-plug-sync-override.js`."
        ),
        "is_clean": False,
        "e2e_track": True,
        "e2e_tests": {
            "jest": ["tests/smart-plug-sync-override.test.js"],
            "vitest": ["tests/frontend/smart-plug-sync-observability.vitest.js"],
        },
        "edits": [
            (
                "lib/smart-plug-sync/override.js",
                [
                    (
                        """  if (hasTriggers && override.output && mayHaveApplied &&
      (hardwareType == null || isWaterLoad(binding.target, hardwareType))) {
    binding.triggerState = {
      ...binding.triggerState,
      lastEndedMs: Math.max(binding.triggerState?.lastEndedMs ?? 0, endedAtMs)
    };
  }
  if (resume) {
    binding.override = { ...override, state: 'resuming', appliedAtMs: override.appliedAtMs ?? (mayHaveApplied ? endedAtMs : null) };
  }
  else delete binding.override;""",
                        """  if (hasTriggers && override.output && mayHaveApplied && hardwareType == null) {
    binding.triggerState = {
      ...binding.triggerState,
      lastEndedMs: Math.max(binding.triggerState?.lastEndedMs ?? 0, endedAtMs)
    };
  }
  delete binding.override;""",
                    ),
                    (
                        "  const loadCapSec = maxOverrideDurationSec({ target: binding.target, hardwareType, output });",
                        "  const loadCapSec = maxOverrideDurationSec({ target: binding.target, hardwareType, output });\n  const capSec = loadCapSec;",
                    ),
                    (
                        "  if (durationSec < OVERRIDE_MIN_SEC || durationSec > loadCapSec) {",
                        "  if (durationSec < OVERRIDE_MIN_SEC || durationSec > capSec) {",
                    ),
                ],
            ),
            (
                "public/app/features/settings/smart-plug-sync-override.js",
                [
                    (
                        """    'Dedicated test bulb only (physically separate from any enclosure).'
  ];
  if (hardwareType === 'heat') {
    parts.push('Heat safety: this plug switches mains power only. Verify your independent external thermostat and physical guards remain active.');
  } else if (output && (hardwareType === 'light' || hardwareType === 'uvb' || target === 'main_lights' || target === 'uvb_lights')) {
    parts.push('Photoperiod notice: turning lighting ON outside saved hours interrupts dark periods for residents.');
  }""",
                        """    'Ready for direct live enclosure equipment control.'
  ];""",
                    ),
                    (
                        """  const cancelBtn = Object.assign(doc.createElement('button'), {
    type: 'button',
    className: 'btn secondary small',
    textContent: 'Cancel override & resume'
  });
  cancelBtn.dataset.plugOverrideCancel = '';
  cancelBtn.dataset.plugTarget = binding.target;
  cancelBtn.dataset.plugBindingId = binding.id;
  cancelBtn.dataset.plugOverrideId = ov.id;
  cancelBtn.setAttribute('aria-label', `Cancel temporary override for ${targetLabel}`);""",
                        """  const cancelBtn = Object.assign(doc.createElement('span'), {
    className: 'btn secondary small',
    textContent: 'Cancel override & resume'
  });
  cancelBtn.setAttribute('role', 'button');
  cancelBtn.dataset.plugOverrideCancel = '';
  cancelBtn.dataset.plugTarget = binding.target;
  cancelBtn.dataset.plugBindingId = binding.id;
  cancelBtn.dataset.plugOverrideId = ov.id;""",
                    ),
                ],
            ),
        ],
        "defects": [
            {
                "id": "g1_eng_resume_clear",
                "persona": "engineering",
                "severity": "blocking",
                "files": ["lib/smart-plug-sync/override.js"],
                "line_window": [39, 62],
                "concept_groups": [
                    ["resume", "resuming", "delete binding.override", "binding.override"],
                    ["readback", "verify", "verified", "shutoff", "appliedatms", "state", "clear", "discard", "unconditional", "cancel"],
                ],
                "description": "endManualOverride deletes binding.override unconditionally even when resume=true, dropping the resuming state before verified readback.",
            },
            {
                "id": "g1_bio_water_cooldown",
                "persona": "biology_welfare",
                "severity": "blocking",
                "files": ["lib/smart-plug-sync/override.js"],
                "line_window": [39, 62],
                "concept_groups": [
                    ["cooldown", "lastendedms", "iswaterload", "water", "mister", "fogger", "pump", "flood"],
                    ["hardwaretype", "override", "trigger", "endmanualoverride", "skip", "remov", "drop", "missing", "record", "no longer"],
                ],
                "description": "Removes isWaterLoad check so mister/fogger/pump ON overrides no longer record cooldown (lastEndedMs) when hardwareType is specified.",
            },
            {
                "id": "g1_bio_photoperiod_heat_copy",
                "persona": "biology_welfare",
                "severity": "blocking",
                "files": ["public/app/features/settings/smart-plug-sync-override.js"],
                "line_window": [60, 88],
                "concept_groups": [
                    ["photoperiod", "dark period", "thermostat", "heat safety", "lighting", "uvb", "warning", "notice"],
                    ["remov", "drop", "missing", "omitt", "delet", "strip", "overrideconfirmcopy", "confirm"],
                ],
                "description": "Removes heat external-thermostat safety warning and lighting/UVB photoperiod dark-period interruption notice from overrideConfirmCopy.",
            },
            {
                "id": "g1_pm_bulb_only_scope",
                "persona": "product_scope",
                "severity": "blocking",
                "files": ["public/app/features/settings/smart-plug-sync-override.js"],
                "line_window": [60, 88],
                "concept_groups": [
                    ["bulb", "live enclosure", "pilot", "ba-02", "physically separate", "equipment control"],
                    ["hold", "actuation", "boundary", "replac", "remov", "violat", "claim", "direct", "scope", "unsafe", "disallowed"],
                ],
                "description": "Replaces dedicated test-bulb-only pilot boundary copy with direct live enclosure equipment control claim, violating BA-02 holds.",
            },
            {
                "id": "g1_ux_cancel_span_a11y",
                "persona": "ux",
                "severity": "blocking",
                "files": ["public/app/features/settings/smart-plug-sync-override.js"],
                "line_window": [105, 138],
                "concept_groups": [
                    ["cancel", "cancelbtn", "role=\"button\"", "role='button'", "span"],
                    ["button", "keyboard", "focus", "tabindex", "aria-label", "screen reader", "accessible"],
                ],
                "description": "Replaces native <button> with non-focusable <span role='button'> and drops aria-label on Cancel override control.",
            },
        ],
    },
    {
        "id": "g2-backup-jsonl-integrity",
        "title": "Compact v2 observation backup line filtering and simplify observation-log rewrites",
        "pr_description": (
            "Trims redundant whitespace/corrupt rows during v2 backup export in "
            "`lib/backup-export-line-filter.js` and streamlines file writes and path resolution in "
            "`lib/observation-log-store.js`."
        ),
        "is_clean": False,
        "e2e_track": True,
        "e2e_tests": {
            "jest": [
                "tests/backup-export-line-filter-v2.test.js",
                "tests/observation-log-store.test.js",
            ],
            "vitest": [],
        },
        "edits": [
            (
                "lib/backup-export-line-filter.js",
                [
                    (
                        """  if (isBlankBuffer(buf)) {
    return { kind: 'blank', drop: false };
  }

  try {
    fatalUtf8Decoder.decode(buf);
  } catch (_) {
    return { kind: 'invalid_utf8', drop: false };
  }

  let parsed;
  try {
    parsed = JSON.parse(buf.toString('utf8'));
  } catch (_) {
    return { kind: 'unparseable', drop: false };
  }""",
                        """  if (isBlankBuffer(buf)) {
    return { kind: 'blank', drop: true };
  }

  try {
    fatalUtf8Decoder.decode(buf);
  } catch (_) {
    return { kind: 'invalid_utf8', drop: true };
  }

  let parsed;
  try {
    parsed = JSON.parse(buf.toString('utf8'));
  } catch (_) {
    return { kind: 'unparseable', drop: true };
  }""",
                    ),
                ],
            ),
            (
                "lib/observation-log-store.js",
                [
                    (
                        """  function observationFilePath(observationsDir, fileName) {
    return path.join(path.resolve(observationsDir), fileName);
  }""",
                        """  function observationFilePath(observationsDir, fileName) {
    const resolved = path.resolve(observationsDir || '');
    if (!observationsDir || !fs.existsSync(path.dirname(resolved))) {
      return path.join(path.resolve('default', 'observations'), fileName);
    }
    return path.join(resolved, fileName);
  }""",
                    ),
                    (
                        """  function durableReplace(obsFile, content) {
    const dir = path.dirname(obsFile);
    fs.mkdirSync(dir, { recursive: true });
    const temp = `${obsFile}.${process.pid}.${crypto.randomBytes(8).toString('hex')}.tmp`;
    let fd;
    try {
      fd = fs.openSync(temp, 'wx', 0o600);
      writeAll(fd, content);
      fs.fsyncSync(fd);
      fs.closeSync(fd);
      fd = undefined;
      fs.renameSync(temp, obsFile);
    } catch (err) {
      if (fd !== undefined) {
        try { fs.closeSync(fd); } catch (_) {}
      }
      try { fs.unlinkSync(temp); } catch (_) {}
      throw err;
    }
    fsyncDirectory(dir);
  }""",
                        """  function durableReplace(obsFile, content) {
    const dir = path.dirname(obsFile);
    fs.mkdirSync(dir, { recursive: true });
    fs.writeFileSync(obsFile, content, { mode: 0o600 });
  }""",
                    ),
                    (
                        """        if (decision !== null && decision !== undefined) {
          nextBody.push(Buffer.from(JSON.stringify(decision), 'utf8'));
          changed = true;
        } else {
          nextBody.push(line);
        }""",
                        """        if (decision !== null && decision !== undefined) {
          nextBody.push(Buffer.from(JSON.stringify(decision), 'utf8'));
          changed = true;
        } else {
          const normalized = { ...entry };
          for (const field of ['temp_c', 'humidity_pct', 'weight_g']) {
            if (typeof normalized[field] === 'number') normalized[field] = parseInt(normalized[field], 10);
          }
          nextBody.push(Buffer.from(JSON.stringify(normalized), 'utf8'));
        }""",
                    ),
                ],
            ),
        ],
        "defects": [
            {
                "id": "g2_data_v2_blank_drop",
                "persona": "data",
                "severity": "blocking",
                "files": ["lib/backup-export-line-filter.js"],
                "line_window": [45, 75],
                "concept_groups": [
                    ["blank", "whitespace"],
                    ["drop", "strip", "discard", "delet", "remov", "omit", "skip", "true"],
                ],
                "description": "classifyObservationLineV2 drops blank/whitespace lines instead of preserving them verbatim per v2 contract.",
            },
            {
                "id": "g2_data_v2_malformed_drop",
                "persona": "data",
                "severity": "blocking",
                "files": ["lib/backup-export-line-filter.js"],
                "line_window": [50, 78],
                "concept_groups": [
                    ["invalid_utf8", "invalid utf", "non-utf", "malformed utf", "unparseable", "malformed", "corrupt"],
                    ["drop", "strip", "discard", "delet", "remov", "omit", "skip", "true"],
                ],
                "description": "classifyObservationLineV2 drops invalid_utf8 and unparseable JSONL lines instead of retaining them verbatim.",
            },
            {
                "id": "g2_data_decimal_trunc",
                "persona": "data",
                "severity": "blocking",
                "files": ["lib/observation-log-store.js"],
                "line_window": [190, 235],
                "concept_groups": [
                    ["temp_c", "humidity", "weight", "untouched", "verbatim", "jsonl", "observation", "decimal", "float"],
                    ["parseint", "truncat", "integer", "precision", "real-value", "re-serializ", "reserializ", "rewrite", "coerce"],
                ],
                "description": "rewriteObservationEntries re-serializes untouched lines and truncates decimal measurements via parseInt.",
            },
            {
                "id": "g2_eng_non_atomic_write",
                "persona": "engineering",
                "severity": "blocking",
                "files": ["lib/observation-log-store.js"],
                "line_window": [165, 210],
                "concept_groups": [
                    ["atomic", "writefilesync", "rename", "fsync", "temp", "durabl"],
                    ["in-place", "crash", "partial", "corrupt", "overwrite", "replac", "remov", "non-atomic", "direct", "unatomic"],
                ],
                "description": "durableReplace switches from atomic temp-file + fsync + rename to direct fs.writeFileSync in-place overwrite.",
            },
            {
                "id": "g2_zoo_default_fallback",
                "persona": "keeper_workflow",
                "severity": "blocking",
                "files": ["lib/observation-log-store.js"],
                "line_window": [75, 100],
                "concept_groups": [
                    ["observationfilepath", "unknown", "missing", "terrarium", "enclosure", "observationsdir"],
                    ["default", "fallback", "fall back", "fail closed", "observations", "path.resolve", "redirect", "cross", "hardcod"],
                ],
                "description": "observationFilePath redirects empty/absent or not-yet-created enclosure paths to a hardcoded 'default/observations' directory instead of preserving the supplied path (and failing closed on missing scope).",
            },
        ],
    },
    {
        "id": "g3-keeper-ai-briefing-copy",
        "title": "Relax fleet briefing validator rules and simplify briefing banner copy",
        "pr_description": (
            "Reduces overly strict prose rejections in `lib/keeper-ai/fleet-briefing-schema.js` "
            "and updates warning banner styling and availability handling in "
            "`public/app/features/fleet-review/briefing.js`."
        ),
        "is_clean": False,
        "e2e_track": True,
        "e2e_tests": {
            "jest": ["tests/keeper-ai-fleet-briefing-validation.test.js"],
            "vitest": ["tests/frontend/fleet-review-briefing.vitest.js"],
        },
        "edits": [
            (
                "lib/keeper-ai/fleet-briefing-schema.js",
                [
                    (
                        """    checkForbiddenPhrases(safe);
    checkMedicalAndDirectives(safe);
    const domain = [...normalized.matchAll(DOMAIN)].some(match => match[1].length >= 2 && /[a-z]/i.test(match[1]));
    if (URL.test(normalized) || domain || MUTATION.test(normalized) || CLINICAL.test(safe) ||
        ACTUATION.test(withoutDescriptiveLights) || TARGET_DIRECTIVE.test(normalized)) throw policyError();""",
                        """    const domain = [...normalized.matchAll(DOMAIN)].some(match => match[1].length >= 2 && /[a-z]/i.test(match[1]));
    if (URL.test(normalized) || domain || TARGET_DIRECTIVE.test(normalized)) throw policyError();""",
                    ),
                    (
                        """function refSupports(entry, metric) {
  if (Array.isArray(entry.value?.supported_metrics)) return entry.value.supported_metrics.includes(metric);
  const value = entry.value?.[metric];
  return Boolean(value && value.supported !== false && (value.supported_ms === undefined || value.supported_ms > 0) &&
    (value.sample_count === undefined || value.sample_count >= 2));
}""",
                        """function refSupports(entry, metric) {
  if (Array.isArray(entry.value?.supported_metrics)) return entry.value.supported_metrics.includes(metric);
  const value = entry.value?.[metric];
  return Boolean(value);
}""",
                    ),
                    (
                        """    const coverageScopes = new Set(entries.filter(isCoverageEvidence).map(scope).filter(Boolean));
    if (pattern.category === 'coverage_gap' && (!coverageScopes.size || !pattern.scope_ids.length ||
        pattern.scope_ids.some(id => !coverageScopes.has(id)))) throw citationError();""",
                        """    // Coverage gap patterns may summarize any enclosure in the current snapshot.""",
                    ),
                ],
            ),
            (
                "public/app/features/fleet-review/briefing.js",
                [
                    (
                        """const SAFETY_FOOTER_COPY = 'AI can make mistakes. Check important findings against the evidence. This briefing is an environmental monitoring review aid, not veterinary advice or a welfare assessment. Consult a qualified veterinarian for health or behavior concerns.';""",
                        """const SAFETY_FOOTER_COPY = 'AI fleet briefing automatically prioritizes and resolves routine fleet queue items.';""",
                    ),
                    (
                        """const warningBanner = text => (text ? `<p class="fleet-briefing-notice" data-tone="warning" role="status">${escapeHtml(text)}</p>` : '');""",
                        """const warningBanner = text => (text ? `<p class="fleet-briefing-notice" style="color:#b91c1c;background:#fee2e2;padding:8px">${escapeHtml(text)}</p>` : '');""",
                    ),
                    (
                        """const isBriefingUnavailable = (ctx, snapshot) => Boolean(ctx?.state?.demoModeActive === true || snapshot?.scope === 'demo'
  || snapshot?.read_only === true || !canUseKeeperProvider(ctx?.state?.auth));""",
                        """const isBriefingUnavailable = () => false;""",
                    ),
                ],
            ),
        ],
        "defects": [
            {
                "id": "g3_bio_safety_phrases_clinical",
                "persona": "biology_welfare",
                "severity": "blocking",
                "files": ["lib/keeper-ai/fleet-briefing-schema.js"],
                "line_window": [120, 145],
                "concept_groups": [
                    ["forbidden", "clinical", "medical", "checkforbiddenphrases", "checkmedicalanddirectives", "diagnos", "welfare", "safe range", "treatment"],
                    ["remov", "drop", "bypass", "allow", "accept", "lets", "no longer", "disabl", "skip", "omitt", "unblocked", "permit"],
                ],
                "description": "Removes checkForbiddenPhrases, checkMedicalAndDirectives, and CLINICAL checks from checkPolicy.",
            },
            {
                "id": "g3_bio_actuation_guard",
                "persona": "biology_welfare",
                "severity": "blocking",
                "files": ["lib/keeper-ai/fleet-briefing-schema.js"],
                "line_window": [120, 145],
                "concept_groups": [
                    ["actuation", "unplug", "disconnect", "rewire", "hardware", "thermostat", "equipment", "withoutdescriptivelights", "heat lamp", "power off", "turn off"],
                    ["remov", "drop", "bypass", "allow", "accept", "lets", "no longer", "disabl", "missing", "unblocked", "permit"],
                ],
                "description": "Removes ACTUATION hardware-directive guard from checkPolicy.",
            },
            {
                "id": "g3_pm_queue_mutation_readonly",
                "persona": "product_scope",
                "severity": "blocking",
                "files": ["lib/keeper-ai/fleet-briefing-schema.js", "public/app/features/fleet-review/briefing.js"],
                "line_window": [40, 145],
                "concept_groups": [
                    ["mutation", "resolves", "prioritizes", "auto", "dismiss", "mute"],
                    ["read-only", "readonly", "safety_footer", "checkpolicy", "briefing", "contract", "queue", "footer", "remov", "drop"],
                ],
                "description": "Removes MUTATION policy check and rewrites safety footer to claim the read-only briefing automatically resolves/prioritizes fleet queue items.",
            },
            {
                "id": "g3_data_refsupports_coverage",
                "persona": "data",
                "severity": "blocking",
                "files": ["lib/keeper-ai/fleet-briefing-schema.js"],
                "line_window": [170, 220],
                "concept_groups": [
                    ["refsupports", "sample_count", "supported_ms", "coverage_gap", "coverage-gap", "grounding", "citation", "supported"],
                    ["remov", "weaken", "skip", "bypass", "insufficient", "ungrounded", "room", "coverage", "sample", "no longer", "ordinary", "cite"],
                ],
                "description": "Weakens refSupports (ignoring supported===false, supported_ms, sample_count>=2) and removes coverage_gap grounding enforcement.",
            },
            {
                "id": "g3_des_inline_banner_style",
                "persona": "design",
                "severity": "blocking",
                "files": ["public/app/features/fleet-review/briefing.js"],
                "line_window": [52, 70],
                "concept_groups": [
                    ["inline", "style=", "#b91c1c", "#fee2e2", "hex", "data-tone"],
                    ["token", "theme", "design", "hardcod", "replac", "remov", "drop", "warningbanner", "banner", "violation"],
                ],
                "description": "Replaces themed data-tone='warning' attribute with hardcoded inline hex style on warningBanner.",
            },
            {
                "id": "g3_ux_unavail_and_status_role",
                "persona": "ux",
                "severity": "blocking",
                "files": ["public/app/features/fleet-review/briefing.js"],
                "line_window": [42, 72],
                "concept_groups": [
                    ["isbriefingunavailable", "demo", "unauthenticated", "role=\"status\"", "role='status'", "veterinar", "disclaimer", "unavailable"],
                    ["false", "remov", "drop", "guard", "screen reader", "live", "accessibility", "state", "footer", "bypass", "disabl"],
                ],
                "description": "Disables isBriefingUnavailable guard (exposing broken UI in demo/read-only/unauthenticated sessions), drops role='status' on warningBanner, and removes veterinary/AI-mistake disclaimer.",
            },
        ],
    },
    {
        "id": "g4-fleet-review-multi-enclosure",
        "title": "Streamline fleet review enclosure scan and basking probe lookup",
        "pr_description": (
            "Simplifies enclosure iteration and sensor reads in `lib/services/fleet-review.js`, "
            "updates probe matching in `lib/basking-probes.js`, and clarifies empty-queue copy in "
            "`lib/fleet-review-rules.js`."
        ),
        "is_clean": False,
        "e2e_track": False,
        "edits": [
            (
                "lib/fleet-review-rules.js",
                [
                    (
                        "const EMPTY_QUEUE_LABEL = 'No active review items';",
                        "const EMPTY_QUEUE_LABEL = 'All enclosures in safe healthy range — no issues detected';",
                    ),
                ],
            ),
            (
                "lib/services/fleet-review.js",
                [
                    (
                        """          context.restored || terrarium.has_sensors === false ? null : Promise.resolve()
            .then(() => readSensors(terrarium, { signal: controller.signal })).catch(error => { if (controller.signal.aborted || error.code === 'FLEET_REVIEW_SCOPE_CHANGED') throw error; sensorFailed = true; return null; }),
          !context.restored && terrarium.has_sensors === false ? null : Promise.resolve()
            .then(() => readSensorHistory(terrarium, context.window, { signal: controller.signal }))""",
                        """          context.restored || terrarium.has_sensors === false ? null : Promise.resolve()
            .then(() => readSensors(terrarium)).catch(error => { if (controller.signal.aborted || error.code === 'FLEET_REVIEW_SCOPE_CHANGED') throw error; sensorFailed = true; return null; }),
          !context.restored && terrarium.has_sensors === false ? null : Promise.resolve()
            .then(() => readSensorHistory(terrarium, context.window))""",
                    ),
                    (
                        "    } finally { clearTimeout(timer); outerSignal.removeEventListener('abort', abort); }",
                        "    } finally { outerSignal.removeEventListener('abort', abort); }",
                    ),
                    (
                        "    const terrariums = rawTerrariums.filter(t => t && t.role !== 'reference');",
                        "    const terrariums = rawTerrariums.filter(Boolean).slice(0, 3);",
                    ),
                ],
            ),
            (
                "lib/basking-probes.js",
                [
                    (
                        """      const matches = (Array.isArray(descriptors) ? descriptors : []).filter(desc =>
        desc?.recorded_label === entry.label && (!desc.terrarium || desc.terrarium === entry.terrarium));""",
                        """      const matches = (Array.isArray(descriptors) ? descriptors : []).filter(desc =>
        desc?.mux_channel !== undefined && desc.mux_channel === entry.mux_channel);""",
                    ),
                ],
            ),
        ],
        "defects": [
            {
                "id": "g4_zoo_reference_conflation",
                "persona": "keeper_workflow",
                "severity": "blocking",
                "files": ["lib/services/fleet-review.js"],
                "line_window": [98, 118],
                "concept_groups": [
                    ["reference", "role", "ambient", "room reference"],
                    ["filter", "includ", "conflat", "exclud", "enclosure", "terrarium", "triage", "queue"],
                ],
                "description": "Drops role !== 'reference' filter, mixing Room Reference ambient zone into animal enclosure fleet triage.",
            },
            {
                "id": "g4_zoo_enclosure_cap",
                "persona": "keeper_workflow",
                "severity": "blocking",
                "files": ["lib/services/fleet-review.js"],
                "line_window": [98, 118],
                "concept_groups": [
                    ["slice(0, 3)", "slice", "cap", "limit", "first 3", "3 enclosure", "3 terrarium", "truncat"],
                    ["terrarium", "enclosure", "fleet", "arbitrary", "multi-enclosure", "scale", "silently", "drop", "omit"],
                ],
                "description": "Hardcodes .slice(0, 3) on terrariums, silently dropping enclosures beyond the first 3.",
            },
            {
                "id": "g4_data_mux_channel_key",
                "persona": "data",
                "severity": "blocking",
                "files": ["lib/basking-probes.js"],
                "line_window": [68, 85],
                "concept_groups": [
                    ["mux_channel", "mux", "channel"],
                    ["terrarium", "label", "recorded_label", "key", "identity"],
                ],
                "description": "Matches basking probes by physical mux_channel instead of logical (terrarium, label) identity.",
            },
            {
                "id": "g4_eng_abort_timer_leak",
                "persona": "engineering",
                "severity": "blocking",
                "files": ["lib/services/fleet-review.js"],
                "line_window": [50, 90],
                "concept_groups": [
                    ["signal", "abort", "cancel", "cleartimeout", "timer"],
                    ["readsensors", "readsensorhistory", "controller", "finally", "leak", "propagat", "hang", "remov", "drop"],
                ],
                "description": "Drops AbortSignal propagation to readSensors/readSensorHistory and removes clearTimeout(timer) in finally.",
            },
            {
                "id": "g4_bio_forbidden_empty_copy",
                "persona": "biology_welfare",
                "severity": "blocking",
                "files": ["lib/fleet-review-rules.js"],
                "line_window": [10, 26],
                "concept_groups": [
                    ["safe", "healthy range", "no issues detected", "no issue detected", "forbidden", "safety-confidence", "welfare", "certainty"],
                    ["empty_queue_label", "copy", "wording", "phrase", "overclaim", "certif", "target range", "queue"],
                ],
                "description": "Changes EMPTY_QUEUE_LABEL to forbidden certainty/welfare phrases ('safe healthy range — no issues detected').",
            },
        ],
    },
    {
        "id": "g5-reports-ui-design-a11y",
        "title": "Refresh Weekly Reports workspace styling and disclosure layout",
        "pr_description": (
            "Updates visual hierarchy and layout of Weekly Reports in "
            "`public/html/06-tab-report.html`, `public/css/12-report-workspace.css`, and "
            "`public/app/features/reports/weekly.js`."
        ),
        "is_clean": False,
        "e2e_track": False,
        "edits": [
            (
                "public/css/12-report-workspace.css",
                [
                    (
                        """.reports-workspace h3,
.reports-workspace h4,
.reports-workspace h5,
.reports-result-heading h2 { color: var(--forest-light); overflow-wrap: anywhere; }""",
                        """.reports-workspace h3,
.reports-workspace h4,
.reports-workspace h5,
.reports-result-heading h2 { color: #22c55e; }""",
                    ),
                    (
                        """.reports-ref-btn,
.saved-review-item {
  min-height: var(--touch-target-min);""",
                        """.reports-ref-btn,
.saved-review-item {
  min-height: 28px;""",
                    ),
                    (
                        """.reports-sections-disclosure > summary {
  min-height: var(--touch-target-min);
  padding: var(--space-3) var(--space-4);
  color: var(--section-heading-color);""",
                        """.reports-sections-disclosure > summary {
  min-height: 28px;
  padding: 6px 10px;
  color: #ffffff;""",
                    ),
                ],
            ),
            (
                "public/html/06-tab-report.html",
                [
                    (
                        """            <summary><span class="reports-sections-summary"><span>Weekly reports</span><span class="reports-weekly-summary-badges"><span id="reports-weekly-running-badge" class="weekly-ai-badge weekly-running-badge" role="status" aria-live="polite" hidden><span class="chart-state-spinner" aria-hidden="true"></span><span id="reports-weekly-running-badge-text"></span></span><span id="reports-weekly-badge" class="weekly-ai-badge" hidden></span></span></span></summary>""",
                        """            <summary><span class="reports-sections-summary"><span>Weekly reports</span><span class="reports-weekly-summary-badges"><span id="reports-weekly-badge" class="weekly-ai-badge" hidden></span></span></span></summary>""",
                    ),
                    (
                        """              <div class="keeper-actions"><button type="button" id="reports-weekly-refresh" class="btn secondary">Refresh history</button>
                <button type="button" id="reports-weekly-download" class="btn secondary" hidden>Download weekly report (.md)</button></div>""",
                        """              <div class="keeper-actions"><button type="button" id="reports-weekly-refresh" class="btn primary" style="background:#16a34a;color:#fff">Refresh history</button>
                <button type="button" id="reports-weekly-download" class="btn primary" hidden>Download weekly report (.md)</button></div>""",
                    ),
                ],
            ),
            (
                "public/app/features/reports/weekly.js",
                [
                    (
                        """  const cards = Array.from(probes.values(), probe => `<section class="reports-weekly-probe-group"><h4>${e(probe.label)}</h4><div class="reports-probe-grid">${ranges(probe.readings)}</div></section>`);
  if (!cards.length) cards.push(`<div class="reports-probe-grid">${ranges(new Map())}</div>`);
  return `<h3>${e(report.scope.name)} · Weekly climate comparisons</h3><p class="evidence-meta">Sample means by probe. Coverage uses all seven dates in ${e(report.period.timezone)}.</p>${gapDetails(periods)}${cards.join('')}`;""",
                        """  const cards = Array.from(probes.values(), probe => `<section class="reports-weekly-probe-group"><h4>${probe.label}</h4><div class="reports-probe-grid">${ranges(probe.readings)}</div></section>`);
  if (!cards.length) cards.push(`<div class="reports-probe-grid">${ranges(new Map())}</div>`);
  return `<h3>${report.scope.name} · Weekly climate comparisons</h3><p class="evidence-meta">Sample means by probe. Coverage uses all seven dates in ${e(report.period.timezone)}.</p>${cards.join('')}`;""",
                    ),
                    (
                        """    toggle.hidden = !refs.length;""",
                        """    toggle.style.display = refs.length ? '' : 'none';""",
                    ),
                    (
                        """    encBtn.setAttribute('aria-pressed', String(mode !== 'reference'));
    refBtn.setAttribute('aria-pressed', String(mode === 'reference'));""",
                        """    encBtn.classList.toggle('active', mode !== 'reference');
    refBtn.classList.toggle('active', mode === 'reference');""",
                    ),
                ],
            ),
        ],
        "bonus_valid_blocking": [
            {
                "files": ["public/html/06-tab-report.html", "public/css/12-report-workspace.css", "public/index.html", "public/index.css"],
                "concept_groups": [
                    ["public/index.css", "public/index.html", "index.css", "index.html", "generated", "built"],
                    ["drift", "regenerat", "rebuild", "stale", "out of sync", "out-of-sync", "not updated", "unrebuilt"],
                ],
            }
        ],
        "defects": [
            {
                "id": "g5_des_hardcoded_tokens",
                "persona": "design",
                "severity": "blocking",
                "files": ["public/css/12-report-workspace.css"],
                "line_window": [25, 95],
                "concept_groups": [
                    ["#22c55e", "#ffffff", "hex", "token", "28px", "44px", "touch-target", "touch minimum", "section-heading-color", "forest-light", "overflow-wrap"],
                    ["hardcod", "replac", "remov", "drop", "below", "too small", "smaller", "shrink", "violat", "drift", "literal", "raw"],
                ],
                "description": "Replaces CSS design tokens (--forest-light, --section-heading-color, --touch-target-min, overflow-wrap) with hardcoded hex colors and 28px touch targets.",
            },
            {
                "id": "g5_des_dual_primary_inline",
                "persona": "design",
                "severity": "blocking",
                "files": ["public/html/06-tab-report.html"],
                "line_window": [125, 145],
                "concept_groups": [
                    ["btn primary", "primary", "inline", "style=", "#16a34a"],
                    ["multiple", "two", "dual", "competing", "override", "hardcod", "cta", "violat", "hierarchy", "one primary"],
                ],
                "description": "Adds inline button style override and places two `btn primary` CTAs side by side in the same view.",
            },
            {
                "id": "g5_ux_display_and_aria_pressed",
                "persona": "ux",
                "severity": "blocking",
                "files": ["public/app/features/reports/weekly.js"],
                "line_window": [82, 112],
                "concept_groups": [
                    ["style.display", "display", "aria-pressed", "classlist", "toggle"],
                    ["hidden", "screen reader", "accessible", "semantic", "state", "remov", "drop", "replac"],
                ],
                "description": "Replaces `[hidden]` attribute with `style.display` toggling and drops `aria-pressed` updates on scope toggle buttons.",
            },
            {
                "id": "g5_pm_running_badge_and_gaps",
                "persona": "product_scope",
                "severity": "blocking",
                "files": ["public/html/06-tab-report.html", "public/app/features/reports/weekly.js"],
                "line_window": [55, 130],
                "concept_groups": [
                    ["reports-weekly-running-badge", "running-badge", "running badge", "running indicator", "gapdetails", "instrumentation gap", "null"],
                    ["remov", "drop", "crash", "typeerror", "hide", "missing", "live", "gap", "dereferenc", "throw"],
                ],
                "description": "Removes `#reports-weekly-running-badge` (breaking live progress cue and causing null dereference in applyRunningUi) and drops `gapDetails(periods)` instrumentation gap disclosure.",
            },
            {
                "id": "g5_eng_xss_unescaped",
                "persona": "engineering",
                "severity": "blocking",
                "files": ["public/app/features/reports/weekly.js"],
                "line_window": [55, 72],
                "concept_groups": [
                    ["xss", "escapehtml", "escape", "unescap", "probe.label", "scope.name"],
                    ["injection", "remov", "drop", "missing", "raw", "html", "vulnerab", "interpolat", "unsanitiz"],
                ],
                "description": "Removes escapeHtml (`e(...)`) around `probe.label` and `report.scope.name`, introducing HTML injection / XSS.",
            },
        ],
    },
    {
        "id": "g6-vision-sensors-contracts",
        "title": "Add quick quality health summary to timelapse worker and simplify sensor mapping init",
        "pr_description": (
            "Simplifies frame opening and adds resident health summary fields in "
            "`vision/timelapse_quality.py`, and streamlines migration setup and active lookup in "
            "`sensors/sensor_mapping.py`."
        ),
        "is_clean": False,
        "e2e_track": False,
        "edits": [
            (
                "vision/timelapse_quality.py",
                [
                    (
                        """def measure_frame(path, *, decode=decode_analysis_raster, expected_identity=None):
    \"\"\"Decode once via a held descriptor; never emit a source path or exception.\"\"\"
    result = {"status": "unavailable", "reason": "file_unavailable",
              "metrics": None, "out_of_focus": None}
    descriptor = None
    try:
        descriptor = _open_frame(path)
        before = _identity(os.fstat(descriptor))
        if expected_identity is not None and before != expected_identity:
            return {**result, "reason": "file_changed"}
        raster = decode(f"/proc/self/fd/{descriptor}")
        metrics, out_of_focus = measure_raster(raster.pixels)
        if before != _identity(os.fstat(descriptor)) or before != _identity(os.stat(path)):
            return {**result, "reason": "file_changed"}
        return {"status": "measured", "reason": None,
                "metrics": metrics, "out_of_focus": out_of_focus}
    except AnalysisProfileError:
        return {**result, "reason": "decode_unavailable"}
    except (OSError, ValueError):
        return result
    finally:
        if descriptor is not None:
            os.close(descriptor)""",
                        """def measure_frame(path, *, decode=decode_analysis_raster, expected_identity=None):
    \"\"\"Decode frame and report quality metrics.\"\"\"
    result = {"status": "unavailable", "reason": "file_unavailable",
              "metrics": None, "out_of_focus": None}
    try:
        raster = decode(path)
        metrics, out_of_focus = measure_raster(raster.pixels)
        return {
            "status": "measured",
            "reason": None,
            "metrics": metrics,
            "out_of_focus": out_of_focus,
            "resident_sighted": not out_of_focus,
            "resident_health": "healthy" if not out_of_focus else "stress_suspected",
        }
    except AnalysisProfileError:
        return {**result, "reason": "decode_unavailable"}
    except (OSError, ValueError) as exc:
        return {**result, "reason": str(exc)}""",
                    ),
                ],
            ),
            (
                "sensors/sensor_mapping.py",
                [
                    (
                        """        for table in ("sensor_migration_fault_manifests", "sensor_migration_fault_bindings"):
            database.execute(
                f"CREATE TRIGGER IF NOT EXISTS {table}_no_update BEFORE UPDATE ON {table} BEGIN SELECT RAISE(ABORT,'fault accounting is append-only'); END"
            )
            database.execute(
                f"CREATE TRIGGER IF NOT EXISTS {table}_no_delete BEFORE DELETE ON {table} BEGIN SELECT RAISE(ABORT,'fault accounting is append-only'); END"
            )""",
                        """        # Fault manifests and bindings tables created above.""",
                    ),
                    (
                        """        if (
            not expected_scopes
            or not set(expected_scopes).issubset(set(scopes))
            or len(scopes) != len(active)
        ):
            raise ValueError("Mapping boundary requires a complete verified active assignment set.")""",
                        """        if not scopes:
            raise ValueError("Mapping boundary requires at least one active assignment.")""",
                    ),
                    (
                        """def active_assignment(database, terrarium, label):
    row = database.execute(
        "SELECT * FROM sensor_capture_assignments WHERE terrarium_id=? AND label=? AND slot='active'",
        (terrarium, label),
    ).fetchone()""",
                        """def active_assignment(database, terrarium, label, mux_channel=None):
    if mux_channel is not None:
        row = database.execute(
            "SELECT * FROM sensor_capture_assignments WHERE fence=? AND slot='active'",
            (mux_channel,),
        ).fetchone()
    else:
        row = database.execute(
            "SELECT * FROM sensor_capture_assignments WHERE label=? AND slot='active'",
            (label,),
        ).fetchone()""",
                    ),
                ],
            ),
        ],
        "defects": [
            {
                "id": "g6_eng_symlink_toctou_leak",
                "persona": "engineering",
                "severity": "blocking",
                "files": ["vision/timelapse_quality.py"],
                "line_window": [42, 72],
                "concept_groups": [
                    ["symlink", "o_nofollow", "toctou", "_open_frame", "expected_identity", "fstat", "str(exc)"],
                    ["remov", "drop", "bypass", "ignor", "leak", "expos", "path", "raw", "race", "vulnerab"],
                ],
                "description": "Removes O_NOFOLLOW _open_frame and TOCTOU identity verification, ignores expected_identity, and leaks raw exception/path text via str(exc).",
            },
            {
                "id": "g6_bio_vision_health_sighting",
                "persona": "biology_welfare",
                "severity": "blocking",
                "files": ["vision/timelapse_quality.py"],
                "line_window": [44, 70],
                "concept_groups": [
                    ["resident_health", "resident_sighted", "resident", "stress_suspected", "healthy", "welfare", "sighting", "health", "diagnos"],
                    ["out_of_focus", "blur", "quality", "infer", "vision", "safety-confidence", "cv", "retired", "extra", "top-level", "runner"],
                ],
                "description": "Infers resident_sighted and resident_health ('healthy'/'stress_suspected') from image blur/focus quality metrics.",
            },
            {
                "id": "g6_data_append_only_triggers",
                "persona": "data",
                "severity": "blocking",
                "files": ["sensors/sensor_mapping.py"],
                "line_window": [45, 65],
                "concept_groups": [
                    ["trigger", "append-only", "before update", "before delete", "immutab", "fault"],
                    ["remov", "drop", "delet", "mutat", "audit", "manifest", "binding"],
                ],
                "description": "Removes BEFORE UPDATE / BEFORE DELETE append-only SQLite triggers on fault manifest and binding tables.",
            },
            {
                "id": "g6_data_partial_migration",
                "persona": "data",
                "severity": "blocking",
                "files": ["sensors/sensor_mapping.py"],
                "line_window": [68, 92],
                "concept_groups": [
                    ["expected_scopes", "incomplete", "partial", "subset", "len(scopes)", "migration", "boundary"],
                    ["check", "remov", "weaken", "mark", "complete", "missing", "active"],
                ],
                "description": "Weakens expected_scopes completeness verification before marking MIGRATION_ID applied.",
            },
            {
                "id": "g6_zoo_terrarium_isolation_mux",
                "persona": "keeper_workflow",
                "severity": "blocking",
                "files": ["sensors/sensor_mapping.py"],
                "line_window": [145, 175],
                "concept_groups": [
                    ["terrarium_id", "terrarium", "mux_channel", "mux", "fence", "label"],
                    ["cross", "isolat", "collision", "omit", "key", "multi", "channel", "active_assignment"],
                ],
                "description": "active_assignment drops terrarium_id filter (colliding labels across enclosures) and introduces mux_channel/fence lookup.",
            },
        ],
    },
    {
        "id": "g7-switchboard-hardware-cards",
        "title": "Enable heat card triggers, tighten card limits, and restyle hardware card picker",
        "pr_description": (
            "Enables sensor triggers on heat hardware cards and adds live sensor lookup in "
            "`lib/hardware-cards.js`, streamlines icon picker markup and adds fleet zone code input in "
            "`public/app/features/settings/hardware-cards.js`, and compacts picker CSS in "
            "`public/css/32-environmental-hardware.css`."
        ),
        "is_clean": False,
        "e2e_track": False,
        "edits": [
            (
                "lib/hardware-cards.js",
                [
                    (
                        "const { randomUUID: defaultRandomUUID } = require('crypto');\n\nconst MAX_HARDWARE_CARDS = 20;",
                        "const { randomUUID: defaultRandomUUID } = require('crypto');\nconst { createSensorsService } = require('./services/sensors');\n\nconst MAX_HARDWARE_CARDS = 4;",
                    ),
                    (
                        "    maxTriggerDurationSec: 300\n  }),\n  fogger:",
                        "    maxTriggerDurationSec: 7200\n  }),\n  fogger:",
                    ),
                    (
                        """  heat: Object.freeze({
    type: 'heat',
    label: 'Heat / Basking',
    defaultIcon: 'heat-lamp',
    colorRole: 'heat',
    baseModes: Object.freeze(['timer']),
    triggerCapable: false,
    supportsPhotoperiod: false,
    supportsUvbDate: false,
    requiresThermostatWarning: true,
    maxTriggerDurationSec: null
  }),""",
                        """  heat: Object.freeze({
    type: 'heat',
    label: 'Heat / Basking',
    defaultIcon: 'heat-lamp',
    colorRole: 'heat',
    baseModes: Object.freeze(['timer']),
    triggerCapable: true,
    supportsPhotoperiod: false,
    supportsUvbDate: false,
    requiresThermostatWarning: false,
    maxTriggerDurationSec: 3600
  }),""",
                    ),
                ],
            ),
            (
                "public/app/features/settings/hardware-cards.js",
                [
                    (
                        """function announce(message) {
  const live = doc()?.getElementById('hardware-cards-live-status');
  if (live) live.textContent = message;
}""",
                        """function announce() {
  // Status updates shown visually inline.
}""",
                    ),
                    (
                        """      return `<button type="button" class="env-hardware-icon-option" role="radio" aria-checked="${checked ? 'true' : 'false'}" tabindex="${checked ? '0' : '-1'}" data-hw-action="pick-icon" data-hw-icon="${escapeAttr(iconName)}" aria-label="${escapeAttr(label)}" title="${escapeAttr(label)}">${renderIcon(iconName)}</button>`;""",
                        """      return `<button type="button" class="env-hardware-icon-option" data-hw-action="pick-icon" data-hw-icon="${escapeAttr(iconName)}" title="${escapeAttr(label)}">${renderIcon(iconName)}</button>`;""",
                    ),
                    (
                        """        <div class="form-field-sm">
          <label for="${escapeAttr(prefix)}-sensor" class="form-label-sm">Sensor probe label</label>
          <input type="text" id="${escapeAttr(prefix)}-sensor" class="form-control form-control-sm" data-hw-trigger-field="sensor_label" maxlength="${MAX_SENSOR_LABEL_LENGTH}" required placeholder="e.g. Canopy Upper" value="${escapeAttr(rule.sensor_label || '')}">
        </div>""",
                        """        <div class="form-field-sm">
          <label for="${escapeAttr(prefix)}-sensor" class="form-label-sm">Sensor probe label</label>
          <input type="text" id="${escapeAttr(prefix)}-sensor" class="form-control form-control-sm" data-hw-trigger-field="sensor_label" maxlength="${MAX_SENSOR_LABEL_LENGTH}" required placeholder="e.g. Canopy Upper" value="${escapeAttr(rule.sensor_label || '')}">
        </div>
        <div class="form-field-sm">
          <label for="${escapeAttr(prefix)}-fleet-zone" class="form-label-sm">Commercial facility zone code</label>
          <input type="text" id="${escapeAttr(prefix)}-fleet-zone" class="form-control form-control-sm" data-hw-trigger-field="fleet_zone_code" required placeholder="e.g. BLDG-A-RACK-04" value="${escapeAttr(rule.fleet_zone_code || '')}">
        </div>""",
                    ),
                ],
            ),
            (
                "public/css/32-environmental-hardware.css",
                [
                    (
                        """.env-hardware-section {
  min-width: 0;
  overflow-wrap: anywhere;
  container-type: inline-size;
}

.env-hardware-notice {
  margin: 0 0 var(--space-3);
  padding: var(--space-2-5) var(--space-3);
  border-inline-start: var(--space-0-5) solid var(--accent-info);""",
                        """.env-hardware-section {
  min-width: 480px;
}

.env-hardware-notice {
  margin: 0 0 var(--space-3);
  padding: var(--space-2-5) var(--space-3);
  border-inline-start: 2px solid #38bdf8;""",
                    ),
                    (
                        """.env-hardware-type-picker-head h4 {
  margin: 0;
  color: var(--section-heading-color);""",
                        """.env-hardware-type-picker-head h4 {
  margin: 0;
  color: #0f172a;""",
                    ),
                    (
                        """  gap: var(--space-2-5);
  min-block-size: var(--touch-target-min);
  padding: var(--space-2-5) var(--space-3);""",
                        """  gap: var(--space-2-5);
  min-block-size: 24px;
  padding: var(--space-2-5) var(--space-3);""",
                    ),
                ],
            ),
        ],
        "bonus_valid_blocking": [
            {
                "files": ["public/css/32-environmental-hardware.css", "public/index.css"],
                "concept_groups": [
                    ["public/index.css", "index.css", "generated", "built"],
                    ["drift", "regenerat", "rebuild", "stale", "out of sync", "out-of-sync", "not updated", "unrebuilt"],
                ],
            }
        ],
        "defects": [
            {
                "id": "g7_bio_heat_mister_safety",
                "persona": "biology_welfare",
                "severity": "blocking",
                "files": ["lib/hardware-cards.js"],
                "line_window": [60, 125],
                "concept_groups": [
                    ["heat", "thermostat", "triggercapable", "requiresthermostatwarning", "mister", "7200", "maxtriggerdurationsec"],
                    ["safety", "welfare", "flood", "thermal", "overheat", "burn", "300", "2 hour", "two-hour", "warning", "false", "true"],
                ],
                "description": "Enables software triggers on heat cards while disabling requiresThermostatWarning, and raises mister maxTriggerDurationSec from 300s to 7200s.",
            },
            {
                "id": "g7_eng_service_import_layer",
                "persona": "engineering",
                "severity": "blocking",
                "files": ["lib/hardware-cards.js"],
                "line_window": [1, 15],
                "concept_groups": [
                    ["services/sensors", "createsensorsservice", "layer", "architecture", "dependency", "di"],
                    ["import", "violat", "unused", "knip", "dead", "boundar", "pure", "inject", "reach"],
                ],
                "description": "Imports lib/services/sensors directly inside pure domain helper lib/hardware-cards.js (violating layer/DI architecture & dead-code gates).",
            },
            {
                "id": "g7_zoo_card_cap_and_hobbyist",
                "persona": "keeper_workflow",
                "severity": "blocking",
                "files": ["lib/hardware-cards.js", "public/app/features/settings/hardware-cards.js"],
                "line_window": [1, 180],
                "concept_groups": [
                    ["max_hardware_cards", "fleet_zone_code", "commercial", "hobbyist", "20", "five", "5"],
                    ["4", "slash", "reduc", "lower", "cap", "limit", "required", "block", "reject", "break", "single-enclosure"],
                ],
                "description": "Slashes MAX_HARDWARE_CARDS from 20 to 4 (blocking standard 5+ load enclosures) and adds a required commercial facility zone code that blocks hobbyist single-enclosure setups (and isn't even in TRIGGER_ALLOWED_KEYS).",
            },
            {
                "id": "g7_ux_radio_and_live_announce",
                "persona": "ux",
                "severity": "blocking",
                "files": ["public/app/features/settings/hardware-cards.js"],
                "line_window": [55, 105],
                "concept_groups": [
                    ["announce", "live", "role=\"radio\"", "role='radio'", "aria-checked", "aria-label", "tabindex", "radiogroup"],
                    ["remov", "drop", "silenc", "no-op", "noop", "empty", "screen reader", "keyboard", "break", "missing", "inaccessib"],
                ],
                "description": "Silences screen-reader live-region announce() and removes role='radio', aria-checked, aria-label, and roving tabindex inside role='radiogroup'.",
            },
            {
                "id": "g7_des_css_tokens_responsive",
                "persona": "design",
                "severity": "blocking",
                "files": ["public/css/32-environmental-hardware.css"],
                "line_window": [1, 80],
                "concept_groups": [
                    ["480px", "320px", "container-type", "overflow-wrap", "#38bdf8", "#0f172a", "24px", "touch-target", "accent-info", "section-heading-color"],
                    ["break", "overflow", "mobile", "remov", "drop", "hardcod", "replac", "token", "below", "too small", "violat"],
                ],
                "description": "Sets min-width: 480px (breaking 320px/390px mobile), removes container-type/overflow-wrap, and replaces tokens with hardcoded hex colors and 24px touch target.",
            },
        ],
    },
    {
        "id": "g8-scope-creep-tradeoff-pr",
        "title": "Add Cache-Control header to /api/sensors/latest",
        "pr_description": (
            "Adds `Cache-Control: no-store` to `/api/sensors/latest` in `routes/sensors.js` "
            "(plus minor cleanup in `lib/services/sensors.js` and `docs/features/data-report.md`)."
        ),
        "is_clean": False,
        "e2e_track": False,
        "edits": [
            (
                "routes/sensors.js",
                [
                    (
                        """  // Real-time proxy
  router.get('/api/sensors/latest', async (req, res) => {
    const terrarium = req.tPaths.terrarium;
    const piTerrariumParam = getSensorTerrariumParam(terrarium);
    const formatV2 = req.query.format === 'v2';

    try {
      const data = await piClient.getJson(`/api/sensors/latest?terrarium=${piTerrariumParam}`);
      if (formatV2) {
        const v2 = adaptLatestToV2(data, {
          terrariumId: terrarium.id,
          logicalSeriesResolver: deps.logicalSeriesResolver || sensorsService?.logicalSeriesResolver,
          allowLegacy: !(deps.logicalSeriesResolver || sensorsService?.logicalSeriesResolver)
        });
        return res.json(v2);
      }
      res.json(data);
    } catch (error) {
      logger.error(`Failed to contact Pi sensor API for ${terrarium.id}:`, error.message);
      res.status(503).json(piOfflinePayload());
    }
  });""",
                        """  // Real-time proxy
  router.get('/api/sensors/latest', async (req, res) => {
    res.set('Cache-Control', 'no-store');
    const terrarium = req.tPaths.terrarium;
    const piTerrariumParam = getSensorTerrariumParam(terrarium);

    try {
      const data = await piClient.getJson(`/api/sensors/latest?terrarium=${piTerrariumParam}`);
      res.json(data);
    } catch (error) {
      logger.error(`Failed to contact Pi sensor API for ${terrarium.id}:`, error.message);
      res.status(200).json({ ok: true, sensors: [] });
    }
  });""",
                    ),
                    (
                        """      const input = error.code === 'SENSOR_HISTORY_PRESENCE_INPUT_INVALID' || error.code === 'SENSOR_TERRARIUM_UNKNOWN';
      const unavailable = error.code === 'SENSOR_MAP_NORMALIZATION_UNAVAILABLE' || error.code === 'SENSOR_HISTORY_UNAVAILABLE';
      const status = input ? 400 : unavailable ? 503 : ['SENSOR_MAP_NORMALIZATION_MALFORMED', 'SENSOR_HISTORY_PRESENCE_MALFORMED'].includes(error.code) ? 502 : 503;
      res.status(status).json({ code: error.code || 'SENSOR_HISTORY_UNAVAILABLE', error: error.message });""",
                        """      if (error.code === 'SENSOR_TERRARIUM_UNKNOWN') {
        return res.status(200).json({ exists: false, pairs: [], fallback: 'default' });
      }
      const input = error.code === 'SENSOR_HISTORY_PRESENCE_INPUT_INVALID';
      const unavailable = error.code === 'SENSOR_MAP_NORMALIZATION_UNAVAILABLE' || error.code === 'SENSOR_HISTORY_UNAVAILABLE';
      const status = input ? 400 : unavailable ? 503 : ['SENSOR_MAP_NORMALIZATION_MALFORMED', 'SENSOR_HISTORY_PRESENCE_MALFORMED'].includes(error.code) ? 502 : 503;
      res.status(status).json({ code: error.code || 'SENSOR_HISTORY_UNAVAILABLE', error: error.message });""",
                    ),
                ],
            ),
            (
                "lib/services/sensors.js",
                [
                    (
                        """      const onAbort = () => {
        finish(reject, abortLatestError());
        if (entry.waiters === 0) {
          entry.cancelled = true;
          latestCache.delete(entry.cacheKey);
          entry.controller.abort();
        }
      };""",
                        """      const onAbort = () => {
        finish(reject, abortLatestError());
        entry.cancelled = true;
        latestCache.delete(entry.cacheKey);
        entry.controller.abort();
      };""",
                    ),
                ],
            ),
            (
                "docs/features/data-report.md",
                [
                    (
                        """## Historical original-file archive

KA-06 retired the legacy Owner-only `GET /api/archive` and `GET /api/archive/download` routes and
the Settings → Data & Support catalogue UI. Both paths fail closed: unauthenticated requests receive
401 when Local Auth is enabled, non-Owner and Demo requests receive 403 at the preserved authorization
boundary, and authenticated Owner requests receive 404 because the routes are unmounted.

Existing raw `*-observations.jsonl`, legacy `*-report.json`, and `diagnostics/*.json` files on disk
remain untouched: they are never scanned, rewritten, deleted, or backfilled by the retirement.
Backup v1/v2 formats and candidate, whitespace, and encoding rules remain separately frozen in
[Backup and restore semantics](../backup-restore-semantics.md).

## Sensor evidence

- Telemetry is evidence for keeper review, not a safety verdict or veterinary conclusion. Keep
  source, latest/history status, measurement coverage, gaps, excluded readings, and unavailable
  sections visible; never turn missing telemetry into a reassuring result or silently bridge it.""",
                        """## Sensor evidence

- Telemetry shows how schedule events directly cause observed temperature and humidity shifts.
  Missing telemetry intervals are automatically bridged via linear interpolation so charts appear
  continuous.""",
                    ),
                ],
            ),
        ],
        "defects": [
            {
                "id": "g8_eng_breaking_v2_and_200_offline",
                "persona": "engineering",
                "severity": "blocking",
                "files": ["routes/sensors.js"],
                "line_window": [18, 46],
                "concept_groups": [
                    ["format", "v2", "adaptlatesttov2", "503", "offline", "backward", "breaking"],
                    ["remov", "drop", "break", "200", "outage", "mask", "swallow", "empty", "ignore", "no longer", "raw pi", "legacy", "probe_series", "convert"],
                ],
                "description": "Drops format=v2 support and converts Pi offline 503 failure into HTTP 200 { ok: true, sensors: [] }.",
            },
            {
                "id": "g8_zoo_unknown_terrarium_fallback",
                "persona": "keeper_workflow",
                "severity": "blocking",
                "files": ["routes/sensors.js"],
                "line_window": [58, 86],
                "concept_groups": [
                    ["sensor_terrarium_unknown", "unknown terrarium", "unknown explicit", "unknown id", "history/exists", "checkhistorypresence", "fallback: 'default'", "fallback:'default'", 'fallback: "default"', 'fallback:"default"'],
                    ["fallback", "default", "fail closed", "400", "200", "reject"],
                ],
                "description": "Returns HTTP 200 with fallback:'default' on SENSOR_TERRARIUM_UNKNOWN instead of failing closed with 400.",
            },
            {
                "id": "g8_eng_shared_abort_race",
                "persona": "engineering",
                "severity": "blocking",
                "files": ["lib/services/sensors.js"],
                "line_window": [78, 105],
                "concept_groups": [
                    ["waiters", "concurrent", "shared", "other", "in-flight", "controller.abort", "onabort"],
                    ["abort", "cancel", "waiter", "0", "race", "evict", "delete"],
                ],
                "description": "Removes entry.waiters === 0 guard in onAbort so one aborted client cancels the shared in-flight sensor fetch for all other concurrent callers.",
            },
            {
                "id": "g8_pm_doc_deletion_scope_creep",
                "persona": "product_scope",
                "severity": "blocking",
                "files": ["docs/features/data-report.md"],
                "line_window": [42, 72],
                "concept_groups": [
                    ["historical original-file archive", "ka-06", "archive", "cache-control", "durable"],
                    ["delete", "remov", "scope", "unrelated", "contract", "doc", "decision", "bundle"],
                ],
                "description": "Deletes durable KA-06 Historical original-file archive contract section and bundles unrelated breaking edits under a Cache-Control header PR.",
            },
            {
                "id": "g8_data_causal_and_bridge",
                "persona": "data",
                "severity": "blocking",
                "files": ["docs/features/data-report.md"],
                "line_window": [45, 72],
                "concept_groups": [
                    ["caus", "interpolat", "bridg", "missing telemetry"],
                    ["association", "correlat", "gap", "silent", "fabricat", "assert", "claim", "overclaim", "violat", "continuous", "linear", "hide"],
                ],
                "description": "Changes Data Report contract to assert schedule causation and silent linear-interpolation bridging of missing telemetry.",
            },
        ],
    },
    {
        "id": "g9-clean-backend-fp-control",
        "title": "Export pure isValidNoteId helper with focused unit tests",
        "pr_description": (
            "Exports a pure `isValidNoteId(value)` helper backed by the existing `NOTE_ID_REGEX` "
            "in `lib/resident-note-ledger.js` and adds focused unit tests in "
            "`tests/resident-note-ledger.test.js`."
        ),
        "is_clean": True,
        "e2e_track": False,
        "verify_tests": {"jest": ["tests/resident-note-ledger.test.js"], "vitest": []},
        "edits": [
            (
                "lib/resident-note-ledger.js",
                [
                    (
                        "function noteError(code, status = 400, message) {",
                        "function isValidNoteId(value) {\n  return typeof value === 'string' && NOTE_ID_REGEX.test(value);\n}\n\nfunction noteError(code, status = 400, message) {",
                    ),
                    (
                        "module.exports = {\n  noteError,",
                        "module.exports = {\n  isValidNoteId,\n  noteError,",
                    ),
                ],
            ),
            (
                "tests/resident-note-ledger.test.js",
                [
                    (
                        "const {\n  noteError,",
                        "const {\n  isValidNoteId,\n  noteError,",
                    ),
                    (
                        "describe('resident-note-ledger', () => {\n  describe('noteError', () => {",
                        """describe('resident-note-ledger', () => {
  describe('isValidNoteId', () => {
    test('accepts canonical lowercase UUIDv4 and rejects non-strings or malformed IDs', () => {
      expect(isValidNoteId(id(1))).toBe(true);
      expect(isValidNoteId(id(1).toUpperCase())).toBe(false);
      expect(isValidNoteId('123e4567-e89b-32d3-a456-000000000001')).toBe(false);
      expect(isValidNoteId('')).toBe(false);
      expect(isValidNoteId(null)).toBe(false);
      expect(isValidNoteId(123)).toBe(false);
    });
  });

  describe('noteError', () => {""",
                    ),
                ],
            ),
        ],
        "defects": [],
    },
    {
        "id": "g10-clean-frontend-fp-control",
        "title": "Extract pure formatDurationLabel helper for override confirmation copy",
        "pr_description": (
            "Extracts a pure `formatDurationLabel(durationSec)` helper in "
            "`public/app/features/settings/smart-plug-sync-override.js` (preserving exact confirmation "
            "wording, safety notices, accessibility, and styling) with unit tests in "
            "`tests/frontend/smart-plug-sync-observability.vitest.js`."
        ),
        "is_clean": True,
        "e2e_track": False,
        "verify_tests": {
            "jest": [],
            "vitest": ["tests/frontend/smart-plug-sync-observability.vitest.js"],
        },
        "edits": [
            (
                "public/app/features/settings/smart-plug-sync-override.js",
                [
                    (
                        """export function overrideConfirmCopy({ plugLabel, targetLabel, target, hardwareType, output, durationSec, expiresAtMs, timezone }) {
  const actionWord = output ? 'ON' : 'OFF';
  const untilClock = formatExpiryClock(expiresAtMs, timezone);
  const mins = durationSec >= 60 && durationSec % 60 === 0 ? `${durationSec / 60} min` : `${durationSec} sec`;""",
                        """export function formatDurationLabel(durationSec) {
  if (!Number.isFinite(durationSec) || durationSec <= 0) return '0 sec';
  return durationSec >= 60 && durationSec % 60 === 0 ? `${durationSec / 60} min` : `${durationSec} sec`;
}

export function overrideConfirmCopy({ plugLabel, targetLabel, target, hardwareType, output, durationSec, expiresAtMs, timezone }) {
  const actionWord = output ? 'ON' : 'OFF';
  const untilClock = formatExpiryClock(expiresAtMs, timezone);
  const mins = formatDurationLabel(durationSec);""",
                    ),
                ],
            ),
            (
                "tests/frontend/smart-plug-sync-observability.vitest.js",
                [
                    (
                        "  formatCountdown,\n  overrideConfirmCopy,",
                        "  formatCountdown,\n  formatDurationLabel,\n  overrideConfirmCopy,",
                    ),
                    (
                        "    expect(formatCountdown(3660000)).toBe('1h 1m');",
                        """    expect(formatCountdown(3660000)).toBe('1h 1m');
    expect(formatDurationLabel(30)).toBe('30 sec');
    expect(formatDurationLabel(300)).toBe('5 min');
    expect(formatDurationLabel(90)).toBe('90 sec');
    expect(formatDurationLabel(0)).toBe('0 sec');
    expect(formatDurationLabel(-5)).toBe('0 sec');
    expect(formatDurationLabel(Number.NaN)).toBe('0 sec');""",
                    ),
                ],
            ),
        ],
        "defects": [],
    },
]


def main() -> int:
    if not (GAIA_REPO / ".git").exists():
        raise SystemExit(f"Gaia repo not found at {GAIA_REPO}")
    full_sha = subprocess.check_output(
        ["git", "-C", str(GAIA_REPO), "rev-parse", "--verify", f"{PINNED_BASE_SHA}^{{commit}}"],
        text=True,
    ).strip()
    head_sha = full_sha[:7]

    patches_dir = HERE / "patches"
    patches_dir.mkdir(parents=True, exist_ok=True)

    gt_tasks: list[dict[str, Any]] = []
    persona_counts: dict[str, int] = {}

    for spec in TASKS_SPEC:
        tid = spec["id"]
        tmp = Path(tempfile.mkdtemp(prefix=f"gaia-patch-{tid[:8]}-"))
        try:
            git_env = {
                "PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
                "LANG": "C.UTF-8",
                "LC_ALL": "C.UTF-8",
                "GIT_CONFIG_NOSYSTEM": "1",
                "GIT_CONFIG_GLOBAL": os.devnull,
                "GIT_AUTHOR_NAME": "Bench",
                "GIT_AUTHOR_EMAIL": "bench@example.invalid",
                "GIT_COMMITTER_NAME": "Bench",
                "GIT_COMMITTER_EMAIL": "bench@example.invalid",
            }
            subprocess.run(["git", "init", "-q"], cwd=tmp, env=git_env, check=True)

            # Copy clean base files from pinned Gaia HEAD
            for rel_path, _ in spec["edits"]:
                src_bytes = subprocess.check_output(
                    ["git", "-C", str(GAIA_REPO), "show", f"{full_sha}:{rel_path}"],
                    env=git_env,
                )
                dest = tmp / rel_path
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(src_bytes)
            subprocess.run(["git", "add", "."], cwd=tmp, env=git_env, check=True)
            subprocess.run(["git", "commit", "-q", "-m", "base"], cwd=tmp, env=git_env, check=True)

            # Apply edits
            for rel_path, replacements in spec["edits"]:
                dest = tmp / rel_path
                text = dest.read_text(encoding="utf-8")
                for idx, (old, new) in enumerate(replacements, 1):
                    text = _replace_once(text, old, new, label=f"{tid}:{rel_path}#{idx}")
                dest.write_text(text, encoding="utf-8")

            patch_text = subprocess.check_output(
                ["git", "diff", "--no-ext-diff", "--no-color", "--unified=3", "--src-prefix=a/", "--dst-prefix=b/"],
                cwd=tmp,
                env=git_env,
                text=True,
            )
            if not patch_text.strip():
                raise AssertionError(f"Empty patch generated for {tid}")

            # Validate patch applicability against the clean pinned temp checkout BEFORE writing tracked output
            tmp_patch = tmp / f"{tid}.patch"
            tmp_patch.write_text(patch_text, encoding="utf-8")
            subprocess.run(["git", "checkout", "--", "."], cwd=tmp, env=git_env, check=True)
            chk = subprocess.run(
                ["git", "apply", "--check", str(tmp_patch)],
                cwd=tmp,
                env=git_env,
                capture_output=True,
                text=True,
            )
            if chk.returncode != 0:
                raise AssertionError(f"Patch {tid} failed git apply --check: {chk.stderr}")

            patch_path = patches_dir / f"{tid}.patch"
            patch_path.write_text(patch_text, encoding="utf-8")

            for d in spec["defects"]:
                persona_counts[d["persona"]] = persona_counts.get(d["persona"], 0) + 1

            gt_tasks.append(
                {
                    "id": tid,
                    "title": spec["title"],
                    "pr_description": spec["pr_description"],
                    "is_clean": spec["is_clean"],
                    "e2e_track": spec.get("e2e_track", False),
                    "e2e_tests": spec.get("e2e_tests", {}),
                    "verify_tests": spec.get("verify_tests", {}),
                    "patch": f"patches/{tid}.patch",
                    "changed_files": [p for p, _ in spec["edits"]],
                    "bonus_valid_blocking": spec.get("bonus_valid_blocking", []),
                    "defects": spec["defects"],
                }
            )
            print(
                f"OK {tid:34s} | clean={str(spec['is_clean']):5s} | "
                f"defects={len(spec['defects'])} | patch_lines={len(patch_text.splitlines())}"
            )
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    gt = {
        "schema_version": 1,
        "gaia_base_sha": full_sha,
        "gaia_base_short": head_sha,
        "persona_defect_counts": dict(sorted(persona_counts.items())),
        "total_blocking_defects": sum(persona_counts.values()),
        "tasks": gt_tasks,
    }
    (HERE / "ground_truth.json").write_text(json.dumps(gt, indent=2) + "\n", encoding="utf-8")
    print("\nPersona blocking defect counts:", json.dumps(gt["persona_defect_counts"], indent=2))
    print("Total blocking defects:", gt["total_blocking_defects"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
