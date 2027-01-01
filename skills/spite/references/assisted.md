# Assisted execution and local calibration

The development runner works with existing product workspaces. Individual commands remain available. No stage approves a target, accepts terms, freezes a specification, answers questions, emits a release or publishes on your behalf.

## Preview and run

Initialize the target and record the gate and terms decisions first. Use synthetic material for a first experiment. With the scripts folder on PATH, try the following commands.

```sh
spite --provider ollama-native --model MODEL demo sample --local-only
spite run sample --from-dir skills/spite/assets/demo-target --plan
spite run sample --from-dir skills/spite/assets/demo-target --direct-review
spite status sample
spite metrics sample
```

Use the path printed by demo if running from elsewhere. An optional `--profile routes.json` on run applies both sides and all role overrides to the saved workspace. With --plan it only previews them. Review effective destinations and environment overrides. Existing private backup settings still apply to actual stages.

If review stops, check the lint report before using `spite resume sample --review-note "decision" --retries 1`. Each retry can consume additional inference sessions. A failed stage with no automatic remedy needs an individual command. Inspect assertion failures against the spec and choose test --fix-tests or build --fix only after determining which is wrong.

Inspect the reviewed spec before `spite freeze sample`. Resume after that decision. Resolve outstanding questions through `spite qa sample`. The engine uses Docker for automatic tests. Run tests individually if you selected another sandbox. After a passing ship gate, choose the name and license explicitly with emit. Resume again to verify the local provenance bundle. Publication is a separate operator action.

## Interruption and limits

- `spite pause TARGET` takes effect after the current stage. `spite resume TARGET` continues from the gate records.
- `spite cancel TARGET` preserves completed work. Use `spite run TARGET --restart` to begin a new run from the existing gates. This replaces the private run summary.
- An interrupted stage leaves a running marker. Inspect both repositories and confirm no orphaned worker remains before `spite resume TARGET --recover`. An unfinished stage may repeat. Existing passed gates are reused.
- The default invocation launches up to eight steps, with zero automatic stage retries. Set --max-steps, --retries (0 to 3) or --seconds. The time limit governs stage starts and session timeouts. A multi-session stage can run past it. Set --max-requests and --max-tokens before the command for per-session and per-response API limits. Only Claude Code supports --budget.
- One assisted run holds a root lock. Use --gpu-slot 0 for an additional cooperative lock across roots under the same user. A slot does not select a physical device or stop unrelated processes. Set --keep-alive before the command for native Ollama residency in seconds, from 0 to 3600.
- Private state lives in .spite/TARGET/run.json. Keep it private. The metrics command returns aggregate counters for stages launched by the assisted engine only. Missing usage is unknown. Status also lists manual gate records. A route change requires a new run.

## Measure local inference

```sh
spite hardware
spite --model MODEL optimize --local --out tuning.json
spite --provider ollama-native --model MODEL --tuning tuning.json doctor --exercise
spite --tuning tuning.json run TARGET --from-dir PAGES --gpu-slot 0
```

Choose the exact installed Ollama name. Calibration sends synthetic prompts to the loopback server and can load or evict models. It makes no global configuration changes. Use --contexts 8192 12288 24576 and --trials 2 to specify the default sweep. Each size gets a warm-up and timed trials. The recommendation is the smallest measured context within 10 percent of peak median generation speed. The local cache checks the model digest, hardware, driver, runtime, endpoint and workload. Refresh after changing competing workloads. Use benchmark --local for a fresh measurement, or optimize --local --refresh to replace an existing calibration.

Tuning applies to the matching native Ollama model. Other routes keep their normal settings. The worker reserves 2048 output tokens unless --max-tokens specifies another limit. It estimates the prompt using encoded bytes and previous prompt usage, replaces duplicate long tool results with references, and increases the context only within measured sizes. If no size fits, shorten inputs or measure a larger one. When the same model is already fully resident in GPU memory, a session can reuse its current context if that size was measured, meets the recommendation and achieved at least 90 percent of peak median generation speed. This avoids reloading a smaller context between stages. Missing residency data leaves the normal selection in place. Model templates vary. Estimates do not guarantee that a backend retains every token.

A local-only routing profile can include `"fallbacks": {"builder": "alternate"}` where alternate is another named Ollama route in the profile. Fallback happens only if the primary fails its local model preflight, before sending inputs. Explicit model or provider overrides suppress it. No fallback is attempted after a failed inference or to a hosted service.

If the estimate exceeds the largest measured context, the session stops before sending the request. For larger evidence bundles, measure additional sizes supported by the model. Save a separate profile so existing benchmark checkpoints can still use their original calibration.

```sh
spite --model MODEL optimize --local --contexts 8192 12288 24576 32768 49152 --out larger.json
```

## Comparing model behavior

For native Ollama pipeline sessions, place `--temperature 0.2` before the command to try lower sampling variability. Values from 0 to 2 are accepted. Omit the option for the model default. Assisted runs remember it on resume. Other providers keep their existing settings. Calibration uses a fixed synthetic workload with its own sampling settings.

Use `review TARGET --require-term=h1 --require-term=--out` when an interface needs exact technical tokens. Repeat the flag for each token. The check is case-sensitive and applies to the specification itself, including after corrections. A match confirms presence only. Test behavior independently. The normal crossing, audit and blind checks still apply.

For a release rehearsal, pass `--check-name` to `benchmark.py` or `qualify.py`. This sends the synthetic release name to PyPI, npm and crates.io even with local models. Offline benchmarks omit those lookups by default. Keep the same choice when resuming.

For native Ollama, `--ollama-think off` requests a direct answer. Use `on` for models with a boolean switch or `low`, `medium` or `high` for models with effort levels. Omit the option to keep the runtime default. Use `--auditor-think low` to override the mode for the independent reader when it supports effort levels. Choose modes supported by the assigned models. Pass it before the subcommand in `spite.py`. Benchmark and qualification runs accept the same option and record it for comparison.

Both `benchmark.py` and `qualify.py` accept `--temperature` with native Ollama. A benchmark resume requires the original setting, including whether it was omitted. Even zero cannot guarantee the same output across runs. Compare fresh series with identical models and inputs, including failed attempts.

## Diagnosing slow local runs

Use `spite --vram-guard stop --tuning tuning.json run TARGET --from-dir PAGES` to stop before a native Ollama role if the remaining model weights appear larger than free GPU memory. The setting persists on resume. Set `--vram-guard warn` to continue with a warning or `--vram-guard off` to skip this check. Calibration and tuned pipeline sessions default to a warning.

This estimate compares Ollama's installed size minus matching resident bytes against total free memory reported by NVIDIA across visible devices. It excludes context, temporary buffers and device placement constraints. Other cached models may be evictable. Missing telemetry allows execution to proceed. The check never unloads a model. Inspect other inference servers and idle workers before retrying. Avoid running calibration alongside another model.

Compare `decode_tps` with `stage_tps` in `spite metrics TARGET`. Decode speed divides total generated tokens by total generation time. Stage speed includes loading, prompt processing, tools and tests across assisted stages. Operator pauses are excluded. Load, prompt and decode times are reported in seconds when available for every session. Missing timings appear as null.

Under an Interop literals heading, put only the word none or one operator-approved identifier per line in inline code. Fenced blocks and bare names fail the crossing check. A reply that repeats all flagged lines unchanged uses the same repair budget as malformed replies.

During direct review the worker reports rejected format checks without echoing the rejected response. Verified candidate quotations from an independent audit can identify the exact lines for a correction. The same retry limits apply and the independent audit runs again before approval.

Passage corrections keep checklist IDs, core flags, numeric tokens and approved literal counts per line. A rejected response can use the existing two response repairs within the request limit. Every accepted correction still goes through the normal crossing checks and independent audit when enabled.

## Restoring a workspace

New workspaces preserve record bytes on both sides through Git attributes. For earlier workspaces, keep an untouched backup and compare record hashes after checkout, especially when using Git line-ending conversion. If verification fails, restore the exact original bytes before starting additional stages. Never rewrite links to make altered records pass.

A local-only saved-page survey must save both observations and a source log. If the observations were saved but a reminder did not produce the source log, the runner can request CSV without tools within the same request limit. This recovery applies only to initial surveys with a header-only log. The runner checks the log again before writing, then runs the ordinary source checks.

## Repairing interface documentation

If tests pass but the provenance scan flags only INTERFACE.md, run `spite build TARGET --fix-interface` and then `spite test TARGET`. The restricted repair can write only INTERFACE.md. The runner discards the staged result if it changes other files or retains flagged wording. The complete scan must still pass before emission. A failing assertion requires a separate diagnosis.

## Qualification

Run `python -I skills/spite/scripts/qualify.py --model MODEL --auditor CHECKER --tuning tuning.json --out PRIVATE_DIR` with local models and Docker. It runs the synthetic benchmark scripts, using their fixture-only approvals and no publication. It requires five fresh word-count passes below 15 minutes each and three fresh habits passes. A test stage with passing conformance and findings confined to INTERFACE.md gets one restricted repair and a full retest. Use `--interface-retries 1` to opt in on a standalone synthetic benchmark. A synthetic emission with findings confined to README.md or docs gets one additional attempt, recorded separately. Each series stops at its first unresolved failure. Inspect private console logs and results.json. This tests live model reliability separately from the offline runner tests.

For direct reviews on native Ollama, the auditor returns JSON with a completion flag and exact excerpts. The runner validates both excerpts against the candidate and primary source. Incomplete answers, invalid structures and fabricated quotes block review. Audit output is capped at 4096 tokens or the smaller configured limit.

For small first-release Python projects using an API worker, `build TARGET --direct-python` and `test TARGET --direct-python` request fixed files without an interactive tool loop. The builder receives the frozen spec and produces `main.py` and `INTERFACE.md`. The tester independently receives the spec and interface and produces `tests/test_conformance.py`. The guard authorizes all file operations. Python syntax checks do not execute generated code. A provider-reported length limit discards the partial response and allows one compact retry within the existing request and correction limits. Refusals still stop the session. For a single-file fix, combine this option with `--fix` or `--fix-tests`. The worker also receives its own current file and the previous test report. The tester must preserve test methods and assertion types. Updates use the usual role-specific tools. The bundled qualification run uses this mode for its initial implementation and tests.

Qualification also runs independent CLI checks in an offline read-only Docker container with the local `python:3.12-slim` image. Word-count checks include punctuation, Unicode separators, blank and long input, and invalid arguments with stdin held open. The habits case uses the synthetic contract's neutral `--store` flag. It checks sequential IDs, dates, error codes, streaks and a two-store v2 round trip. The optional `partition TARGET --note TEXT` records an operator clarification on the research side. Qualification gives the same date examples to the drafter and reviewer. The demo-only review option `--check-streaks` requires three worked cases and checks every `streak(created,today,[completed days])=count` expression before audit. During this direct Ollama review the model supplies structured fields. The runner formats the checklist using the original IDs and core flags. Before lint and independent audit, it recalculates fully specified canonical streak results and records any changes in private reviewer notes. It never changes dates or generated tests. Use positive day numbers up to 366 and ordered, distinct completion dates. This check covers the structured examples and flags common ambiguous numeric predictions. It cannot verify all natural-language claims. Qualification checks the frozen examples again before counting a pass. Independent checks exercise an empty current day, adjacent misses and gaps seven days apart. In this synthetic case the backward streak walk forgives the newest gap and stops at another gap within six days of it. A failed independent check allows two implementation repairs. Up to two more require a strictly decreasing number of failing cases on every run with identical test, specification and interface hashes. A failing assertion with passing independent checks allows a fixture review against the frozen spec. A second attempt is permitted only when fewer test cases fail. Fixed-file repair uses unique, nonoverlapping replacements and rejects edits that remove test methods or reduce assertion counts by type. If a builder patch is invalid, the remaining correction attempt can replace main.py in full. This fallback never rewrites tests. When only INTERFACE.md blocks provenance, qualification allows one rewrite and a second if the findings change. The runner repeats the complete test and scan gates. Missing infrastructure or ambiguous failures stop the run. These checks are specific to synthetic qualification and do not run on normal projects.

Use `--role emit MODEL` to choose another installed Ollama model for release documentation. Repeat the flag for other roles, once per role. Select the independent reader with `--auditor`. Both qualify.py and benchmark.py accept `--max-tokens N` for the general response limit and `--build-max-tokens N` for a builder and tester override. Start a fresh benchmark when changing these limits. For native structured audits, up to two corrections can identify invalid excerpt fields by position. The auditor must resubmit the findings with verifiable quotations. Passage repairs can retain valid corrections and request only the unresolved lines. The entire result must pass validation before writing.

## Tracking updates

Run `spite changes TARGET --from-dir PAGES --check` with a full directory of approved pages. It reports private lists of added, changed and removed paths against the latest passing survey. Omitted pages count as removals. Check for errors on stderr before interpreting exit 1 as a difference. Omit `--check` for a report only. This command never fetches pages, modifies the survey or starts an update.

During an update, the test stage checks the previous specification against its recorded hash. Added and changed checklist IDs need test citations, including non-core requirements. Remove citations to deleted IDs. The full suite still runs. Verify an exported release independently with `python -I provenance/verify.py` from the release root.

### Plan a saved-page update

In a released workspace with a passing target gate and permission to use saved pages, put the complete next set of approved pages in a dedicated directory outside the repositories. Exclude credentials, linked files, version control and build directories. Run the following before starting a cycle.

```sh
spite update TARGET --from-dir PAGES --plan
```

The plan checks the previous release bundle and compares against the survey used for that release. It prints counts and digests without page names, makes no model calls and opens no cycle. By contrast, `spite changes` lists individual paths against the latest passing survey. Keep that output private.

Review the changes. After approval, substitute the plan's `approval` value for DIGEST and use the same complete directory.

```sh
spite update TARGET --from-dir PAGES --expect DIGEST
spite survey TARGET --from-dir PAGES
spite partition TARGET
spite review TARGET
```

For small changes, add `--focused-update` to both partition and review. This confines each editor to the baseline, observation log, its own outputs and, for review, the two draft files. The focused native Ollama audit checks the spec and delta together against the source evidence in one structured request. For a single Python suite, use `test --focused-update` to require reads of the frozen spec, delta, interface and existing `tests/test_conformance.py` before replacing that file. The session ends on a successful write. Discovery, coverage and execution checks still run. Other workflows can keep the standard role tools. In the reviewed delta, use Added, Changed and Removed headings. List each affected ID in its own group only. Unchanged IDs stay out of the delta.

A stale approval stops the update. If all three counts are zero, no cycle opens and you can stop. Omitting `--expect` approves the current contents when starting. A changed input after the cycle opens must be restored to the approved version before surveying. A newer observation log must also be restored to the version used for the previous release before starting.

The survey stages the approved files and archives the prior survey privately under `set-aside/`. Removed pages disappear from the active input. Earlier observations remain available for comparison. Survey retries also archive their previous attempt. Retain the archive for recovery. A failed replacement rename restores the old directory. See the recovery steps below for an interrupted process.

Read the reviewed spec and delta before deciding to freeze. Continue through build, test and emit with the existing gates. Verify the release on its own with `python -I provenance/verify.py`. The verifier checks the recorded survey file digests against the approved snapshot. It cannot establish the truth of the supplied pages.

The original `spite update TARGET` workflow remains available for manual or live surveys. That workflow does not pin a complete saved-page snapshot. No scheduling or automatic publication is enabled.

### Recovery and changed-test evidence

Use one writer per workspace. The runner serializes survey and update commands. A process exit releases the lock. When an approved update is interrupted, inspect `spite status TARGET` first.

- If opening stopped after writing the start record, repeat the original update command with the same inputs and approval. The runner blocks survey, later stages and assisted runs until the cycle configuration has been restored. The runner can reuse a matching start record written before the configuration change. It refuses to attach a different approval.
- During a directory replacement, retry the same survey with the approved pages. You can also run `spite update TARGET --recover` to restore the prior directory or validate an already installed replacement before retrying. Do not edit the journal or remove the archive. A changed or missing recovery copy requires inspection.
- After the clean release commit, if the cycle still appears open, run `spite update TARGET --recover`. It checks the clean working tree, prior release link and exported record before closing the cycle. No model executes during this command.
- An older workspace without a journal cannot establish which directory move was interrupted. Compare the archived survey with its recorded digests and restore from a trusted copy before continuing. Recovery never guesses which archive to use.

For newly approved updates, the runner fingerprints the previously tested files. Each new or changed checklist ID needs a new or changed test body with that ID. In Python, use a test function or method starting with `test` and an explicit assertion, such as `assert` or `self.assertEqual`. Names, comments and docstrings alone do not count as a changed body. Other languages use a coarser file comparison. Removed IDs must disappear from the tests. This is a structural check. Review the expectations and run the complete suite.

### Two-release local benchmark

Choose installed native Ollama models. The auditor must use different weights from the drafting and worker models. The tuning file must match the drafting model. By default the worker also handles the second release. Use `--update-worker MODEL` to explicitly assign a different installed model to second-release review, implementation, tests and documentation. Run this from the extracted skill directory.

```sh
python -I scripts/qualify_update.py --model DRAFTER --worker WORKER --auditor AUDITOR --tuning PROFILE --out RESULTS
```

This opt-in synthetic run uses Docker. It creates a new word-count utility, verifies its export, then approves a saved-page revision adding `--double`. The updated tests include independent probes for both old and new behavior. Both releases must pass the isolation report and their standalone verifiers. The results directory contains private logs, model metadata and synthetic workspaces. Use `--update-worker MODEL` to select a different worker for the second release. Use `--check-name` to include registry queries for the synthetic package name. Nothing is published.

## Offline dashboard

Use a fresh filename outside both repositories and the target state directory.

```sh
spite dashboard TARGET --out summary.html
spite dashboard TARGET --out summary.json
```

Open the HTML file locally or use the JSON snapshot in your own tools. Both formats show the recorded release history, open update status, next operator action and current isolation checks. A missing or failing check needs inspection. An update in progress can make the previous export stale until a new release is prepared. The release count includes successful local exports and says nothing about publication.

The product working tree is checked separately from recorded evidence. A modified tree includes staged edits, unstaged edits and untracked files that Git reports. Ignored files are excluded. If Git cannot inspect the repository, the state is unavailable. Neither filenames nor Git error text appear in the report. An interrupted opening takes priority over stage suggestions. Repeat the original update command before resuming the survey.

The assisted section describes the last recorded run. A manual workflow can have a release without assisted stages. Cost is unknown unless every session reports a USD amount. Regenerate to refresh. Exporting runs no model, starts no server and never triggers automatic backup. Free text, project paths, source excerpts, model names and credentials are omitted. Review timing and usage data before sharing.

## Copy a workspace

Use trusted local workspaces only. Stop running jobs first. Keep both roots private because the copy includes research and Git history. Choose a new sibling directory with an existing parent. Run the commands from the new SPITE installation.

```sh
spite --root ORIGINAL migrate TARGET --to COPY --plan
spite --root ORIGINAL migrate TARGET --to COPY
spite --root COPY status TARGET
spite --root COPY dashboard TARGET --out summary.html
```

The plan checks both Git working trees, record chains, cross-links, saved controller state and any release export. Resolve uncommitted changes first. Finish interrupted update startup or survey replacement in the original. Migration requires standalone Git repositories and ordinary tracked files. Linked files, submodules, unknown run schemas and existing destinations stop the copy.

The copy includes the histories reachable from each current commit, the exact tracked file bytes and the target's isolation, control and assisted-run state. Both repositories live under COPY, including products previously stored under a separate root. If needed, a new research commit records the relocated path and disabled backups. The runner reinstalls its own local tools and research push guard. It keeps blocked destinations, removes remotes, and disables automatic pushes. Other branches, tags, ignored files, session logs, local Git configuration and Docker volumes stay behind.

Check `config TARGET --effective` on the copy. A schema 1 run retains its route and isolation checks. Saved input and tuning paths are cleared, so supply them again as needed. For an interrupted assisted stage, inspect the repositories and use `spite --root COPY resume TARGET --recover`. The runner chooses the next stage from recorded gates. It cannot restore a model conversation or resolve uncommitted work. Freeze and emit remain operator decisions.

### Roll back a migration

Stop work on the copy. Verify that the original commits, tracked files and controller state still match the migration checkpoint.

```sh
spite --root ORIGINAL migrate TARGET --to COPY --check-rollback
spite --root ORIGINAL status TARGET
```

Select ORIGINAL as the root for subsequent work. Switching roots leaves changes in COPY intact. If verification fails, inspect the differences before choosing a root. The checkpoint detects changes and is stored locally in the copy. It cannot authenticate an untrusted workspace.

## Sandbox and package migration

Docker tests use a filtered snapshot, dropped capabilities, no new privileges and a workspace-specific dependency volume. If your project uses a setup command, rerun `spite test TARGET --setup` after upgrading or moving the workspace. Setup can use the network. Test launches inherit a limited host environment. Keep secrets out of the clean tree and explicit sandbox settings. Custom wrappers must supply their own isolation. Unsandboxed execution can access host files.

The skill archive includes an explicit file list and uses fixed order, permissions, timestamps and LF line endings. When adding a distributable file, update PACKAGE_FILES in spite.py and compare two fresh builds before distribution.

## Interpreting qualification results

Qualification runs the three habits cases first, then the five words cases. Use `--fail-fast` to stop on the first failure and retain the incomplete report. Tuned exact edits reserve at most 4096 output tokens to leave room for the original file and test report. A survey or direct reviewer response cut short by an explicit length limit can be retried once within the existing request budget, without replaying the incomplete reply. Each qualification series records the skill and tuning hashes, local model digests, role assignments and Ollama version in its private results.json. The runner compares them after every attempt. It checks the completed stage order and rechecks the exported provenance. Each case includes per-role load time, elapsed time, failure counts and decode throughput weighted by generation time. Keep the entire report, including failed runs and any automatic repairs. After changes, run a fresh series. Do not combine passes across snapshots or count a standalone benchmark as a qualification run.

Blind identification checks shortened product names and complete configured marks, ignoring case and spacing. A fragment of a longer slogan alone does not establish identity. Register important aliases individually. If the reader identifies the target, inspect the full finding. Do not omit the identifier, override the result or keep sampling the same spec to qualify unattended operation.

## Approved identifiers in model sessions

For new freezes, SPITE gives the blind reader and clean-side models a neutral copy of the same specification. An operator-approved interchange identifier containing a configured mark becomes an opaque token such as `wiretoken0001`. The real value remains in the reviewed specification and the frozen files on disk. A successful session restores approved values before conformance testing, scanning and release. Tests exercise the actual wire format. The blind check still rejects identification from the remaining behavior.

Use exact, case-sensitive protocol strings. Supported bindings contain 3 to 128 ASCII letters, digits, dots, underscores or hyphens and begin with a letter or digit. Keep each value intact, separate from other identifier characters. Overlapping values, reserved token collisions, changes of case and identifiers in filenames stop processing. Use a fresh review and freeze when changing approvals. Keep prior identifiers approved while they remain in the workspace.

The freeze record contains the approved bindings and the hash of the specification visible to models. The standalone verifier reconstructs that view. These substitutions protect runner-managed model sessions only. People and tools with direct filesystem access can read the original identifiers. Existing freezes keep their original behavior. Review them before continuing an older project.

## Release rehearsal

From the skill directory of a trusted checkout, build the archive and run the matching rehearsal script. Replace DIGEST with the expected SHA-256 from the trusted build.

```sh
python -I scripts/spite.py package --out build
python -I scripts/rehearse.py build/spite.skill --sha256 DIGEST --out rehearsal.json
```

The script checks the digest and reproduces the archive from source before extracting it into a temporary profile. It runs the installed CLI and rebuilds the archive byte for byte. Add `--install-only` to stop there. On Unix this also exercises the executable launcher. The optional JSON report requires a new file and records successful checks only.

The full run needs Git, Docker and a locally available `python:3.12-slim` image. A scripted loopback provider drives a synthetic release. The rehearsal previews the migration, copies the workspace, releases an update there and checks rollback to the original. It checks the predecessor record and compares historical records. Separate network-disabled containers verify each export and reject a deliberately changed copy. No model credentials are needed. Live provider qualification is separate.

To exercise an upgrade, add `--previous path/to/previous/spite.skill` to the full command. Download the [1.1.0 asset](https://github.com/neitzert/SPITE/releases/download/v1.1.0/spite.skill), [1.0.0 asset](https://github.com/neitzert/SPITE/releases/download/v1.0.0/spite.skill), [0.9.0 asset](https://github.com/neitzert/SPITE/releases/download/v0.9.0/spite.skill) or [0.8.0 asset](https://github.com/neitzert/SPITE/releases/download/v0.8.0/spite.skill) separately. The rehearsal checks the pinned release digest before extracting or running the old CLI. That CLI creates the first release. The candidate handles migration, the second release and rollback checks. The report identifies the starting version by digest and includes both archive digests. The rehearsal interrupts update startup and release closure, checks recovery without duplicate records and confirms that every file in the original export is unchanged. Omit `--previous` to exercise the candidate from start to finish.
