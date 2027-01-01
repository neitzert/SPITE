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

## 0.6 continuous updates

Two reviews of the existing workflow narrowed this milestone. The runner already compares saved pages, checks checklist coverage, executes the full suite and verifies linked releases. Version 0.6 binds approval to a verified baseline and an exact replacement, rejects stale work and adds recovery for interrupted updates.

| Order | Change | Acceptance test |
| --- | --- | --- |
| 1 | Plan against the verified release | A later survey cannot change the comparison. Planning writes nothing, starts no model and never pushes. |
| 2 | Bind approval to the release and saved files | Changing either invalidates the plan. Unchanged inputs open no cycle. Invalid inputs fail before mutation. |
| 3 | Replace the saved survey | Removed pages disappear. Preserve the previous survey privately and restore it on failed installation. Reject secret files and links. |
| 4 | Enforce fresh stage evidence | Reusing an old survey, partition, review or freeze fails. Detect edits to the approved snapshot. |
| 5 | Verify the two-release path | Exercise the saved-input workflow through Docker, checklist impact, independent verification and evidence tampering. |
| 6 | Recover interrupted work | Test interruption at every write boundary, retry without duplicate records and document recovery for older workspaces. |
| 7 | Validate change coverage | Test new, changed and retired IDs separately. Require meaningful test changes for changed behavior and keep full regression coverage. |
| 8 | Qualify the archive | Repeat two-release scenarios from the extracted archive with live local workers. Recheck all 0.5 safety and packaging gates. |

Items 1 through 7 have automated coverage. Process-exit tests interrupt survey replacement before, between and after its two directory moves, and interrupt startup after recording approval. An identical retry reuses that record. For Python, added and changed requirements need new assertion-bearing test bodies. Other languages use file-level evidence. A changed body alone cannot prove that a test exercises the right behavior, so the two-release qualification also runs independent behavior checks.

Two live update trials and eight fresh single-release builds passed on the same extracted 0.6.0 archive. See [qualification results](README.md#060-qualification) for coverage.

Keep explicit operator decisions on approved sources, freeze and publication. Automated polling and publishing are outside this milestone. A change to a page does not itself prove a behavior change.

## 0.7 local dashboard

Version 0.7.0 combines release history, update state, next action, product working tree status, isolation evidence and assisted performance in offline HTML and JSON. Manual workspaces can export a snapshot without an assisted run. A dashboard export never triggers automatic backup. Tests cover private text, malformed state, protected destinations, stale evidence, interrupted startup and interrupted release closure. Publication guidance requires both a clean working tree and passing evidence.

Version 0.7.0 passed both live update trials and eight consecutive fresh builds using local Ollama and Docker. All twelve exports verified independently. Both dashboard formats matched the evidence for all ten workspaces.

## 0.8 migration and recovery

Version 0.8.0 adds copy-only migration and a read-only rollback check. It retains the two current Git histories, verifies recorded evidence and rebuilds local guards without carrying remotes or automatic pushes into the new root. Operators can return to the original root without deleting the copy.

The extracted archive migrated 40 single-release and six linked-release synthetic workspaces. Controller interruption tests cover survey, partition, review, build and test. Freeze and emit remain explicit operator decisions. A live upgrade from a 0.7 workspace produced a second verified release in the copy and preserved the original rollback checkpoint. The release archive passed eight fresh builds and two linked update trials. Migration and rollback checks passed on 56 synthetic workspaces.

## Follow-up work

The release includes Docker boundary checks, saved-input comparison, update coverage checks, offline dashboards, release-chain verification and deterministic packaging. Custom sandbox isolation depends on the operator. Additional platform and CLI worker tests remain open.

| Milestone | Test for completion |
| --- | --- |
| 0.9 Release rehearsal (complete) | Install the reproducible package on supported platforms, exercise a fresh release and an upgrade, then independently verify exports without a model or network. |
| 1.0 Stable release (complete) | Test migrations, recovery, reproducible packaging and independent provenance verification on supported platforms. |

Future milestones depend on passing the checks above. No automatic publication or cross-provider fallback is planned.

## 0.9.0 release rehearsal

The rehearsal installs a matching archive in a temporary profile, rebuilds it and exercises a new release, migration, update and rollback check. Use the published 0.8.0 archive with `--previous` to test an upgrade. Both paths passed on Windows and Ubuntu under WSL using Docker Desktop. Each run verified both exports without networking and rejected an altered copy.

Eight fresh builds and two linked update trials passed with local Ollama models. All twelve exports verified independently. Version 1.0 extends migration and recovery coverage across releases.

## 1.0.0 compatibility

The fresh install and direct upgrades from 0.8.0 and 0.9.0 passed on Windows and Ubuntu under WSL using Docker Desktop. Recovery tests interrupted update startup and release closure, confirmed that each release was recorded once and compared the original export byte for byte. Twenty retained synthetic workspaces from the two earlier versions also passed migration and rollback checks on Windows.

For future releases, keep earlier packages available for upgrade tests and repeat the recovery checks before expanding the supported platform list. The [upgrade guide](README.md#upgrade-and-recover) explains how to preserve the original workspace.

## 1.1.0 agent access

Provide a shared view of one trusted local workspace through the CLI and an optional MCP stdio server. Keep read-only access as the default. Operator mode requires a separate local decision for each stage. Test portable reports, ticket expiry, reconnects, cancellation, competing clients and the existing isolation boundaries. Keep publication outside the agent interface.

## 1.2.0 guided setup

Install the CLI in an isolated Python environment or use the portable skill. Check that the packages contain the same skill files. Test local, hosted and hybrid plans without sending project data during setup. Measure Eco, Balanced and Brrr with synthetic local inputs. Require a guarded tool exercise before recommending a model. Keep recommendations separate from active routes. Rehearse upgrades from 0.8.0 through 1.1.0 and verify the live synthetic exports offline.
