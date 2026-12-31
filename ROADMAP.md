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

## 0.5.x isolation and local resources

Version 0.5.0 combines all ten planned isolation work items. The numbers below identify work items within this release. The local Ollama and Docker series passed three habits cases and five word-count cases with independent verification and isolation reports.

| Scope | Acceptance check |
| --- | --- |
| 0.5.0 sandbox | Probe a read-only Docker snapshot with synthetic files. Distinguish custom and direct runs. |
| 0.5.1 credentials | Filter inherited variables and select only the configured adapter's credentials. |
| 0.5.2 filesystem | Exclude linked files, private settings and prior releases from snapshots. |
| 0.5.3 network | Enforce role permissions, offline tests and opt-in setup networking. |
| 0.5.4 context | Keep role sessions separate. Pin policy across resumes and bound measured native Ollama contexts. |
| 0.5.5 workers | Separate offline adapter checks from opt-in live tool exercises. |
| 0.5.6 evidence | Compare both record chains, cross-links, frozen input and exported records. |
| 0.5.7 reporting | Provide offline HTML and JSON summaries without workspace content. |
| 0.5.8 regression | Test planted credentials, research markers, changed inputs and invalid policies. |
| 0.5.9 qualification | Repeat the 0.4 synthetic series, verify every isolation report, compare timings and reproduce the package. |

## Follow-up work

The release includes Docker boundary checks, saved-input comparison, update coverage checks, offline dashboards, release-chain verification and deterministic packaging. Custom sandbox isolation depends on the operator. Additional platform and CLI worker tests remain open.

| Milestone | Test for completion |
| --- | --- |
| 0.6 Continuous updates | Detect changes in approved inputs, recheck affected requirements and retain a verifiable history across two releases. |
| 0.7 Local dashboard | Show progress, failures, timings and costs when available. Exclude source excerpts and credentials from exported summaries. |
| 1.0 Stable release | Test migrations, recovery, reproducible packaging and independent provenance verification on supported platforms. |

Future milestones depend on passing the checks above. No automatic publication or cross-provider fallback is planned.
