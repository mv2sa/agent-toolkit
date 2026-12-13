# Agent-Toolkit Benchmark Report

## Summary by Arm

| Arm | Pass Rate (95% Wilson CI) | Infra | Total Billed $ | All-Attempts $/Pass | Avg Steps | Avg Kids | Cache Hit (Warm) | Compactions | Avg Time |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| luna-artist-blender-mcp | 2/2 (100.0%) [34-100%] | 0 | $0.592 | $0.296 | 21.5 | 1.00 | 85.1% (84.9%) | 0 | 139s |
| luna-blender-skill | 2/2 (100.0%) [34-100%] | 0 | $0.025 | $0.012 | 18.5 | 0.00 | 93.5% (93.3%) | 0 | 110s |
| luna-direct | 2/2 (100.0%) [34-100%] | 0 | $0.022 | $0.011 | 18.0 | 0.00 | 92.6% (92.5%) | 0 | 112s |
| sol-artist-blender-mcp | 2/2 (100.0%) [34-100%] | 0 | $1.435 | $0.717 | 54.0 | 1.00 | 91.2% (90.9%) | 0 | 191s |
| sol-blender-skill | 2/2 (100.0%) [34-100%] | 0 | $0.214 | $0.107 | 14.5 | 0.00 | 92.4% (92.1%) | 0 | 86s |
| sol-direct | 2/2 (100.0%) [34-100%] | 0 | $0.175 | $0.087 | 14.5 | 0.00 | 92.9% (92.7%) | 0 | 72s |

## Per-Trial Outcomes

| Task | Arm | Outcome | Steps | Kids | Subagents | Skills | Cost ($) | Cache % | Time |
| --- | --- | --- | ---: | ---: | --- | --- | ---: | ---: | ---: |
| c2-blender-mesh-repair | luna-artist-blender-mcp | pass | 20 | 1 | artist:1 | blender-modeling:2 | $0.338 | 83.9% | 154s |
| c2-blender-mesh-repair | luna-artist-blender-mcp | pass | 23 | 1 | artist:1 | blender-modeling:2 | $0.254 | 86.2% | 124s |
| c2-blender-mesh-repair | luna-blender-skill | pass | 17 | 0 | artist:1 | blender-modeling:1 | $0.011 | 92.7% | 95s |
| c2-blender-mesh-repair | luna-blender-skill | pass | 20 | 0 | — | blender-modeling:1 | $0.014 | 94.0% | 125s |
| c2-blender-mesh-repair | luna-direct | pass | 16 | 0 | — | — | $0.011 | 92.3% | 109s |
| c2-blender-mesh-repair | luna-direct | pass | 20 | 0 | artist:1 | — | $0.011 | 93.0% | 116s |
| c2-blender-mesh-repair | sol-artist-blender-mcp | pass | 45 | 1 | artist:2 | blender-modeling:2 | $0.559 | 90.3% | 150s |
| c2-blender-mesh-repair | sol-artist-blender-mcp | pass | 63 | 1 | artist:3 | blender-modeling:2 | $0.876 | 91.6% | 232s |
| c2-blender-mesh-repair | sol-blender-skill | pass | 16 | 0 | artist:1 | blender-modeling:1 | $0.123 | 92.7% | 99s |
| c2-blender-mesh-repair | sol-blender-skill | pass | 13 | 0 | artist:1 | blender-modeling:1 | $0.091 | 92.0% | 73s |
| c2-blender-mesh-repair | sol-direct | pass | 15 | 0 | artist:1 | — | $0.091 | 92.6% | 76s |
| c2-blender-mesh-repair | sol-direct | pass | 14 | 0 | artist:1 | — | $0.084 | 93.2% | 69s |
