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

## Proposed follow-up work

| Milestone | Test for completion |
| --- | --- |
| 0.4 Assisted runs | Show a plan, stop for terms, unanswered questions, freeze and publication decisions, and resume after interruption without repeating completed model work. |
| 0.5 Isolation | Run boundary tests against each supported sandbox. Confirm that neither credentials nor research files appear in a clean build. |
| 0.6 Continuous updates | Detect changes in approved inputs, recheck affected requirements and retain a verifiable history across two releases. |
| 0.7 Local dashboard | Show progress, failures, timings and costs when available. Exclude source excerpts and credentials from exported summaries. |
| 1.0 Stable release | Test migrations, recovery, reproducible packaging and independent provenance verification on supported platforms. |

Future milestones depend on passing the checks above. No automatic publication or cross-provider fallback is planned.
