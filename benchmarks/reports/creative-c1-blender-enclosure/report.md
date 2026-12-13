# Agent-Toolkit Benchmark Report

## Summary by Arm

| Arm | Pass Rate (95% Wilson CI) | Infra | Total Billed $ | All-Attempts $/Pass | Avg Steps | Avg Kids | Cache Hit (Warm) | Compactions | Avg Time |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| luna-artist-blender-mcp | 2/2 (100.0%) [34-100%] | 0 | $1.463 | $0.732 | 24.5 | 1.00 | 87.5% (86.3%) | 0 | 374s |
| luna-blender-skill | 2/2 (100.0%) [34-100%] | 0 | $0.061 | $0.030 | 32.5 | 0.00 | 94.9% (94.7%) | 0 | 368s |
| luna-direct | 1/2 (50.0%) [9-91%] | 0 | $0.048 | $0.048 | 22.0 | 0.00 | 92.2% (91.0%) | 0 | 410s |
| sol-artist-blender-mcp | 2/2 (100.0%) [34-100%] | 0 | $2.432 | $1.216 | 44.5 | 1.00 | 90.8% (90.5%) | 0 | 477s |
| sol-blender-skill | 2/2 (100.0%) [34-100%] | 0 | $0.683 | $0.341 | 27.5 | 0.00 | 94.3% (94.7%) | 0 | 292s |
| sol-direct | 1/2 (50.0%) [9-91%] | 0 | $0.781 | $0.781 | 27.0 | 0.00 | 93.5% (94.2%) | 0 | 481s |

## Per-Trial Outcomes

| Task | Arm | Outcome | Steps | Kids | Subagents | Skills | Cost ($) | Cache % | Time |
| --- | --- | --- | ---: | ---: | --- | --- | ---: | ---: | ---: |
| c1-blender-enclosure | luna-artist-blender-mcp | pass | 17 | 1 | artist:1 | blender-modeling:2 | $0.543 | 83.8% | 294s |
| c1-blender-enclosure | luna-artist-blender-mcp | pass | 32 | 1 | artist:2 | blender-modeling:2 | $0.920 | 88.7% | 455s |
| c1-blender-enclosure | luna-blender-skill | pass | 25 | 0 | artist:1 | blender-modeling:1 | $0.024 | 92.9% | 286s |
| c1-blender-enclosure | luna-blender-skill | pass | 40 | 0 | — | blender-modeling:1 | $0.037 | 95.9% | 449s |
| c1-blender-enclosure | luna-direct | pass | 30 | 0 | artist:1 | — | $0.029 | 94.1% | 481s |
| c1-blender-enclosure | luna-direct | fail | 14 | 0 | artist:1 | — | $0.019 | 86.7% | 340s |
| c1-blender-enclosure | sol-artist-blender-mcp | pass | 55 | 1 | artist:1 | blender-modeling:2 | $1.252 | 92.7% | 478s |
| c1-blender-enclosure | sol-artist-blender-mcp | pass | 34 | 1 | artist:2 | blender-modeling:2 | $1.179 | 87.7% | 475s |
| c1-blender-enclosure | sol-blender-skill | pass | 24 | 0 | artist:1 | blender-modeling:1 | $0.305 | 94.5% | 273s |
| c1-blender-enclosure | sol-blender-skill | pass | 31 | 0 | artist:1 | blender-modeling:1 | $0.377 | 94.1% | 311s |
| c1-blender-enclosure | sol-direct | timeout (AgentTimeoutError) | 32 | 0 | artist:1 | — | $0.395 | 94.3% | 481s |
| c1-blender-enclosure | sol-direct | pass | 22 | 0 | artist:1 | — | $0.387 | 92.3% | 481s |
