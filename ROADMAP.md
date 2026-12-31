# SPITE roadmap

The operator chooses the model and where data may go. Every route must respect the same role boundaries. New integrations stay optional. Release packages contain only the skill source, reference material, licenses and synthetic examples.

## 0.2.2 reliability checkpoint

- Keep failed test generation out of the clean repository and distinguish setup errors, missing tests and conformance failures.
- Diagnose failures from recorded evidence. Require explicit selection for an additional read-only model review.
- Record request counts, available token counts and timing privately. Resume synthetic benchmarks from saved stage boundaries.

## 0.3.0 provider support

- Configure both sides and individual roles with a previewable JSON profile. Keep credentials outside profiles.
- Exercise a guarded read and write with temporary synthetic data before committing to a long run.
- Test native tool histories, refusals and incomplete replies with fixtures. Track live qualification separately for each provider, model and server version. A successful tool probe alone cannot establish that a model can review a specification.
- Before recommending a route for unattended runs, complete both synthetic cases, check the review findings against the evidence and verify the resulting provenance. Keep the Codex worker experimental until tested with a pinned CLI image.

## 0.4.0 assisted runs and local optimization

Version 0.4.0 includes the work below. The numbers identify planning milestones and do not imply separate patch releases.

| Milestone | Implemented scope |
| --- | --- |
| 0.4.0 | Record-driven planning and assisted execution for saved sources |
| 0.4.1 | Local hardware inventory, native Ollama measurement and cached context recommendations |
| 0.4.2 | Role-specific profiles and explicit local-only preflight fallbacks |
| 0.4.3 | Bounded retries and diagnosis stops for ambiguous failures |
| 0.4.4 | Context budgets, measured expansion and duplicate tool result compaction |
| 0.4.5 | Cooperative GPU leases, model residency and stage limits |
| 0.4.6 | Operator checkpoints, pause, cancellation and interruption recovery |
| 0.4.7 | Terminal stage progress, session throughput and aggregate metrics |
| 0.4.8 | Experimental containerized OpenCode worker alongside Codex |
| 0.4.9 | Offline regressions and repeatable synthetic qualification harness |

One local Ollama configuration passed three consecutive habits runs and five consecutive word-count runs under 15 minutes each. Each export passed independent verification. The tests used saved synthetic pages, Docker isolation and automatic repairs. The results apply to the tested configuration.

## Follow-up work

The release includes Docker boundary checks, saved-input comparison, update coverage checks, offline dashboards, release-chain verification and deterministic packaging. Custom sandbox isolation depends on the operator. Additional platform and CLI worker tests remain open.

| Milestone | Test for completion |
| --- | --- |
| 0.5 Isolation | Run boundary tests against each supported sandbox. Confirm that neither credentials nor research files appear in a clean build. |
| 0.6 Continuous updates | Detect changes in approved inputs, recheck affected requirements and retain a verifiable history across two releases. |
| 0.7 Local dashboard | Show progress, failures, timings and costs when available. Exclude source excerpts and credentials from exported summaries. |
| 1.0 Stable release | Test migrations, recovery, reproducible packaging and independent provenance verification on supported platforms. |

Future milestones depend on passing the checks above. No automatic publication or cross-provider fallback is planned.
