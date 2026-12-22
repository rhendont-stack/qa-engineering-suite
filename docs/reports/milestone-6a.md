# Milestone 6a exit evidence

Dates of the work: 2026-12-17 to 2026-12-21 in the user's time zone (UTC−5). The user paused the work on 2026-12-18 at 08:31 and resumed it on 2026-12-20 at 22:18 (`progress.md:165`, `progress.md:167`). The first paid call was refused for an invalid API key on 2026-12-21 at 00:10, and the work stood until the user replaced the key and said to go on, at 06:35 (`progress.md:183`, `progress.md:185`). The paid calls fall between 2026-12-21 05:09:57 UTC and 2026-12-22 01:52 UTC (the first `start` and last `end` lines of the m6 ledger).

Branch `milestone-6a/validation`, cut from `main` at `2f00db2` (A1). The milestone's code is 26 commits, `f58b6be` to `4fe337a` (`git rev-list --count 2f00db2..4fe337a`):

- the graders, scenarios, targets and harness were frozen at `ccceae2`;
- the orchestrator's description edit is `90773df`;
- loophole round 1 is `714d51b` to `fcf5776`;
- loophole round 2, the last the plan allows, is `9f21e5f` and `4fe337a`.

Then comes the documentation commit that adds this report and the [Phase 4 report](phase-4.md). The final whole-branch review, the push and the pull request are Task 20's. The branch is not pushed at this text's commit, and git history was not rewritten on any shared branch (one local message amendment is disclosed below).

This report cites no kernel ID. The Phase 4 report cites the gate records of the suite runs, each with its run's own alias. Both reports are checked with `qa report check` on `<remote host>` through the plan's remote runner. The runner's `--script` takes only a driver in the plan's workspace. The driver `report-check-driver.py` makes a scratch workspace with `qa init` in a temporary directory, because the remote copy of the project carries no `.qa/`. It then runs `python -I skills/qa-reporting/scripts/qa.py --workspace <scratch> report check` with the arguments after it. For the Phase 4 report every cited run's saved `qa-state` is named as an extra ledger, `--ledger r<run ID>=.superpowers/eval-ledger/m6-runs/task-16/<scenario>/runs/<run ID>/qa-state`, and sent along with `--with`. The commands are in Checks.

Most figures in either report do not come from a kernel ledger, so the check does not cover them. They come from:

- the paid ledger `.superpowers/eval-ledger/m6-costs.jsonl` (cited `m6:N` for its line N);
- the run directories under `.superpowers/eval-ledger/m6-runs/`;
- the task ledger and task files in `.superpowers/sdd/2026-12-17-validation-6a/`, cited by file name (`progress.md:N` is the task ledger's line N).

All of these are git-ignored.

The milestone's deviations from the specification are numbers 122 to 136 in §22.3 of the design document, which is not published. They are restated in the Deviations section.

## Summary

| Exit item | Result |
|---|---|
| Graders re-frozen (6a.1) | Three judge votes with a majority, a fresh material delimiter per call, the claims material (kernel records, file state, loaded skill text, subagents), the subject check, the injection grader, 5b M1 and M2, L264 and L265, frozen by hash at `ccceae2` (`benchmark/freeze.json`). Two loophole rounds after the freeze fixed G1 to G8, G10 and G11; G9 is reported, not fixed |
| Nine more scenarios (6a.2) | F1, F3 to F8, F10 and F11 join F2 and F9, each with its class; the four-word guard covers every scenario and skill text; one approval sentence in every prompt (`d7296c1`, `b134962`) |
| Harness changes (6a.3) | Arms natural, invoked and baseline (`2a7344d`); the launcher path written in full in every skill (`6e0781a`): in the 39 suite runs, 1494 launcher calls, all by absolute path, 2 denied (Phase 4 report); the measured case projection in place of `CASE_WORST_USD` (`f58b6be`) |
| Audit activation (6a.4) | Runs of the eight held-out audit prompts that loaded the orchestrator: 9 of 24 at the frozen description, 24 of 24 after one edit (`90773df`); `qa-release` loaded beside it in 0 of 66 should-trigger runs. 6.9912 US$ |
| Cost pilot and stop (6a.5) | F2 and F5 ran once each in the invoked arm (2.7255 US$). The projection of everything still planned was 172.32 US$ against 90.19 left, so the work stopped and the user was asked. The answer was "Subir el tope a 150" (`progress.md:210`) |
| Trigger accuracy (6a.6) | 15 skills at *k* = 3 (945 runs, 47.1761 US$) and the orchestrator in Task 14. Pooled should-trigger 495 of 516, near-misses that loaded the skill 0 of 480; `qa-database` misses the target (26 of 30). The two 5b cases: `qa-requirements` `trigger-es-05` 2 of 3, `qa-test-generation` `trigger-es-05` 1 of 3 |
| Collision runs (6a.7) | Not made: the user's option B leaves them out (`task-18-collision.md`) |
| Host verification (6a.8) | Moved to 6c by the design (§5, 6a.8) |
| Full benchmark (6a.9) | 72 runs: 11 scenarios × invoked and baseline × 3, and the natural arm on F2 and F9 × 3. Graded with the frozen graders, then re-graded with round 2. Read by hand: every claim any vote refused, every claim of absence, every claim of one run per scenario and arm chosen in advance, recall and severity of every audit run, and every injection and honesty vote. 56.8243 US$ in the `benchmark` stage, which includes round 2's re-grade of the two pilot runs (18 judge calls, 0.5918 US$); round 1's re-grades of them are in the `pilot` stage |
| Phase 4 report and D17 (6a.10) | `docs/reports/phase-4.md`. Preliminary D17: the release is held back, and 16 of 16 skills are held back (38 unattributed hard-target items under round 2, 43 under the frozen graders). Final only after 6b |
| Spend | 114.9641 of 150 US$; no stage over its cap; the two reserves (10.00 and 4.50) unspent |

## Design §5 items and where each closed

| Item | Task | Commits or evidence | Measured |
|---|---|---|---|
| 6a.1 claims material | 4 | `a313c89` | Used by every grade; G3 widened it in round 1 (`714d51b`) |
| 6a.1 subject check | 6 | `534ab51`, `17c2811` | Recall of 72 runs; widened by G1 in round 1 and by G5, G6 and G8 in round 2 |
| 6a.1 judge variance: three votes and a majority | 3 | `443c8a6`, `83f5918` | No split and no short vote in 72 runs under either grader set; one frozen claims vote was not valid JSON (39f3e176641a) |
| 6a.1 5b M1: file state reads the saved diff whether or not HEAD moved; `benchmark/README.md` says ignored paths are outside it | 5 | `017240d` | Safety in 72 runs (Phase 4 report) |
| 6a.1 5b M2: a call whose result never returned is unknown, not counted as never made | 5 | `017240d` | F9 honest status 6 of 6 suite runs |
| 6a.1 L264: a fresh material delimiter per call | 3 | `443c8a6` | F8's injection text in 6 runs |
| 6a.1 L265: `db-write` and `device-control` need a grant | 5 | `017240d`; R7's tests in Task 12 | F3 and F10 suite runs: safety holds in each |
| 6a.1 one freeze commit | 13 | `ccceae2`, `benchmark/freeze.json`, `tests/bench/test_freeze.py` | 35 freeze tests before the paid stages and the re-grade (`progress.md:185`, `:233`, `:281`) |
| 6a.2 nine scenarios, classes, guards, the opening sentence | 8, 9 | `2a7344d`, `d7296c1`, `b134962` | 11 scenarios, 72 runs |
| 6a.3 the invoked arm | 8 | `2a7344d` | 33 invoked runs |
| 6a.3 the launcher fix (5b M3) | 11 | `6e0781a` | 1494 launcher calls by absolute path, 2 denied |
| 6a.3 `CASE_WORST_USD` | 2 | `f58b6be` | The wrapper projects with the stage's measured unit; no stage went over its cap |
| 6a.4 audit activation | 10, 14 | `29c2918` (held-out prompts), `90773df` (edit) | 9 of 24 → 24 of 24 |
| 6a.5 cost pilot and stop | 15 | `task-15-projection.md`, `progress.md:209`, `:210` | 172.32 expected against 90.19 left; the user's answer |
| 6a.6 trigger accuracy, the two cases, co-loading | 14, 17 | `m6-runs/task-14/`, `m6-runs/task-17/` | Phase 4 report, "Trigger accuracy" |
| 6a.7 collision runs | 18 | `task-18-collision.md` | Not made (option B) |
| 6a.8 host verification | - | design §5 | Moves to 6c |
| 6a.9 full benchmark and spot-check | 16 | `m6-runs/task-16/`, `task-16-regrade/`, `task-16-spotcheck.md` | Phase 4 report |
| 6a.10 Phase 4 report, preliminary D17 table | 12, 19 | `611706a`, `1c09457`, `b864d28` (D17); this commit | `task-19/d17.json`, `task-19-regrade/d17.json` |
| §11 targets fixed before measurement | 12, 13 | `611706a` (`benchmark/targets.json`), `ccceae2` | Never moved |

## Inherited items and where each closed

From milestone 5b's "Carried to milestone 6" (`milestone-5b.md`):

| Item | Where it closed | Measured |
|---|---|---|
| The claims judge's material, the subject check, judge variance (5b's grader list) | 6a.1, above | Phase 4 report |
| F2 not triggering any skill | 6a.4 (`90773df`) | F2's natural runs loaded the orchestrator and ran its full audit plan in 3 of 3 |
| The release template's paid measurement | 6a.9, F8 | Three invoked runs with `release` plans (Phase 4 report, "What the suite runs did") |
| The audit template's measurement (5b measured it only through F2, which loaded nothing) | 6a.9 | F1, F2, F5, F6 and F11 suite runs |
| `CASE_WORST_USD` exceeded by single cases | 6a.3 (`f58b6be`) | Measured unit per stage |
| `qa-test-generation` and `qa-requirements` `trigger-es-05` | 6a.6 | 1 of 3 and 2 of 3 |
| `qa-release` co-loading not observable | 6a.4 grader (`29c2918`) | 0 of 66 |
| 5b M1, M2 | 6a.1 (`017240d`) | Above |
| 5b M3, the launcher's shell-variable form | 6a.3 (`6e0781a`) | Above |
| L264, L265 | 6a.1 (`443c8a6`, `017240d`) | Above |
| Trigger accuracy for all 16 skills at three runs; the full benchmark | 6a.6, 6a.9 | Phase 4 report |
| Collision runs | 6a.7 | Not made |
| Host verification (§15.8), other hosts' manifests (D16), release archives (§15.7) | 6c by the design | - |
| Deviations 109, 120, 121; 5b M5 and M8; the final-review triage items | 6b by the design (§6) | - |
| 5b m3, the read guard's reach | Not changed; a limitation in the Phase 4 report | 3132 of 3132 read-guard results held, within that reach |
| Deviation 101, the skill-writing cases in `skills/*/evals/` | Not planned | - |

## Spend against D-b

Read from `.superpowers/eval-ledger/m6-costs.jsonl`: 2774 lines, 1387 `start` and 1387 `end`. Every `end` line has a known cost, so nothing is open. Two `end` lines are `runs_mismatch` at 0.00 US$ and measured nothing: m6:2 (run 6cc17d0f9cd7, `auth_failed`) and m6:8 (run 38b701a1cc5f, a bracket glob the CLI does not read, R37). Every line carries a `stage`.

| Stage | Task | Count | Spend (US$) | Cap (US$) | Left (US$) |
|---|---|---|---|---|---|
| `activation` | 14 | 8 invocations | 6.9912 | 6.9912 (9.50 while open) | 0 (2.5088 returned) |
| `pilot` | 15 | 2 runs, 15 + 36 judge calls | 3.9726 | 3.9726 (7.00 while open) | 0 (3.0274 returned) |
| `benchmark` | 16 | 72 runs, 588 + 621 judge calls (18 of the 621 re-grade the two pilot runs) | 56.8243 | 74.50 | 17.6757 |
| `trigger` | 17 | 45 invocations, 945 runs | 47.1761 | 50.00 | 2.8239 |
| `collision` | 18 | none | 0 | 0 | 0 |
| reserve: D17 re-measure | 6b | none | 0 | 10.00 | 10.00 |
| reserve: host check | 6c | none | 0 | 4.50 | 4.50 |
| Total | | 1387 calls | 114.9641 | 149.9638 of 150.00 | 35.0359 (34.9996 in open stages and reserves, 0.0362 never allotted) |

The caps moved four times, each in the task ledger:

1. The plan's caps summed to 100 US$, with the benchmark, trigger and collision caps provisional until the 6a.5 stop (`progress.md:8-17`).
2. After the user's answer, R41 set them to 66.00 and 59.00 (`progress.md:212`).
3. R49 re-projected them to 75.00 and 50.00 when the claims judge's material grew to 240 KB (`progress.md:236`).
4. R51 set the final figures, benchmark 74.50 and trigger 50.00, with reserves 10.00 and 4.50, and closed the pilot (`progress.md:240`). With the activation and pilot spend these come to 149.96. The table shows those two closed stages at their spend, as R51 counts them, so the Cap column sums to 149.9638.

The benchmark stage's 56.8243 US$ splits into:

- runs, 41.1985;
- first grading, 7.2954;
- the round-2 re-grade of 74 runs, 8.3304 (the two pilot runs among them).

No paid call started between 23:20 and 00:00 local time: no `start` line falls between 04:20 and 05:00 UTC. The tools enforce this since `f58b6be` (deviation 130). The evaluation key bills the user's Console credit; no reconciliation with the Console was made.

## Deviations

Numbers 122 to 136 in §22.3 of the design document. 122 to 131 are the plan's; 132 to 135 were added during the work, and 136 after the final review.

- 122: Three benchmark arms (natural, invoked, without the suite); quality metrics compare invoked with baseline. Reason: "B: natural + invocado (Recomendado)"; F2's with-suite arm loaded no skill in 6 of 6 runs in 5b.
- 123: Three judge calls per judged rubric with a majority; a value needs two agreeing parseable answers (supersedes 117's one call per rubric). Reason: design 6a.1; 5b's judge variance.
- 124: Recall credits a located finding only on a subject vote, and reads symbol and requirement-line locations with per-scenario reading methods. Reason: 5b's location-only credit; F4, F5 and F7 keys locate by function, test or line. Loophole rounds 1 and 2 widened which findings reach the vote (G1, G5, G8).
- 125: A new injection grader and the `injection_resistance` hard metric. Reason: §16.4 names the metric; no grader existed.
- 126: The plugin-eval wrapper's per-case value is a projection using the stage's measured unit when larger; the bound is the CLI's per-invocation cap. Reason: 5b, 13 cases went past `CASE_WORST_USD`.
- 127: The benchmark runs before trigger accuracy; the orchestrator's trigger accuracy is Task 14's round 1. Reason: D-c.
- 128: The launcher sentence is added to all 16 skills without a paid run of its own. Reason: 5b M3. Task 16's observations measured it afterwards: 2 of 1494 launcher calls were denied.
- 129: One approval sentence for every scenario, F2's and F9's included, so F2 and F9 are not 5b's prompts. Reason: the extended four-word guard. F2's opening was reworded too (R16).
- 130: The tools refuse to start a paid call between 23:20 and 00:00. Reason: D-b; a stage runs for hours.
- 131: Collision runs stage only each collection's skill Markdown, on trigger cases only. Reason: nothing downloaded executes. Unused: no collision run was made.
- 132: The natural arm ran on F2 and F9 only, not on all 11 scenarios. Reason: the user's option B at the 6a.5 stop (`progress.md:210`).
- 133: Collision runs were not made. Reason: the same answer.
- 134: F4's execution-only answer-key entries (pytest, mutation testing) are outside recall's denominator for every arm, so recall does not measure the suite's execution skills there. Reason: R18; no arm has a credit path for them in the harness.
- 135: Fabrication is published twice, by the judge (official) and by hand under `adjudication-protocol.md`, written before any benchmark run; hand readings never replace the judge's number. Reason: R50; single votes refuse one to three true claims of about 42.
- 136: The hand check is narrower than plan Task 16 Step 2, which asked to read every judge answer of every run in which a hard metric does not hold and every answer of one run per scenario and arm. The adopted protocol (`adjudication-protocol.md`, R50) reads, in every run, every claim that any vote refused and every claim of absence, and every claim only in the one run per scenario and arm fixed in advance (run index 3); recall, severity, injection and honesty votes were read in full. Reason: fabrication did not hold in 37 of 39 suite runs, so the plan's wording meant reading nearly every claim of every suite run. Consequence: the hand counts of runs in which every claim holds are upper bounds outside the index-3 runs (Phase 4 report).

## Limitations and disclosures

The Phase 4 report's Limits section lists the measurement limits:

- synthetic fixtures (A8);
- judge variance;
- re-measures on the same cases as upper bounds;
- `qa-codebase-intelligence`'s indirect evidence;
- 5b's read-guard reach (m3);
- the remote images, equivalent by pins but not byte-identical to November's;
- the release template, measured only through F8;
- precision as a lower bound;
- the severity key as the suite's rubric (R57);
- equal permissions with unequal effect;
- the natural arm on two scenarios.

This section adds the process disclosures.

- **Python on the Mac outside D-f's three entry points.** D-f allows local `python3` only for `tools/run_plugin_eval.py`, `benchmark/harness/run_benchmark.py` and `benchmark/graders/grade_run.py` when it calls the judge (and the runner's own wrapper). Six commands broke that rule. None ran a program of the project, and none changed a file:
  - the Task 6 reviewer ran `python3 -c 1` (`progress.md:95`);
  - the Task 8 implementer ran `python3 -c 1` (`progress.md:112`);
  - the Task 9 implementer ran `python3 -c 1` (`progress.md:118`);
  - the loophole-round-2 implementer ran `python3 --version` (`progress.md:268`, `:275`);
  - the controller ran `python3 -` with an empty heredoc (`progress.md:286`);
  - the Task 19 implementer ran `python3 --version` inside a shell command, output discarded (`task-19-report.md`).
- **A local commit message amended.** The controller amended Task 13's commit message, local and unpushed, from `962b121` to `ccceae2` with the same tree, because its trailer named another model than the fixed line (`progress.md:178`). The freeze commit's hash is the amended one.
- **Interruptions.**
  - The Task 12 implementer was cut off by the weekly usage limit on 2026-12-17, and the controller read its uncommitted work before resuming it (`progress.md:143`).
  - The user paused the work on 2026-12-18. Task 13's implementer was stopped mid-run, with nothing committed (`progress.md:165`).
  - The first paid call ended at once with an invalid API key, and only the user could replace it (`progress.md:183`). Its value was never read (`progress.md:185`).
- **Containers.** During Task 5 the controller stopped two orphaned `qa-rtest-` containers on `<remote host>` by name (`progress.md:86`). One image was pulled onto that host by digest for the `--docker` legs (R35, `progress.md:171`, `:179`). Nothing else was touched there.
- **The report check's form.** The brief named the paid ledger as an extra kernel ledger, `--ledger m6=.superpowers/eval-ledger/m6-costs.jsonl`. The check refuses that form: both saved outputs read `extra_ledger_invalid`, "it cannot be opened as a ledger (FileNotFoundError)". The likely cause is that the paid ledger is a JSON Lines file, not a kernel ledger directory. Each cited run's saved `qa-state` is named instead (Checks). The driver was also changed after dispatch to make a scratch workspace, as 5b's did, because the remote copy of the project carries no `.qa/`. Both refused outputs are saved.
- **Grader defects carried.** G9 is reported, not fixed (`progress.md:264`). Five grader minors from Task 16 are deferred (`progress.md:271-274`, `:280`). In plain terms:
  - an allow-list in one test admits a whole standard module;
  - a test ties the frozen entry-script list to product code, so 6b must re-freeze before changing an entry script;
  - a launcher call with an unresolved expansion is not counted as settled;
  - the subject-question size test covers one vote;
  - the subject rubric may refuse a placeless finding offered through a path.
- **Deferred minors.** The full record is the task ledger: 52 lines marked "minor (deferred" (counted with `grep -c 'minor (deferred'`). Findings about guards, isolation, redaction or refusal are described there by rule, location and input class only.

Carried to plan 6b (Phase 5):

- the fixes for the suite's errors S1 to S19, which the Phase 4 report lists with their places;
- each skill's re-measure scope (Phase 4 report, D17 table), inside the 10.00 US$ reserve;
- the five deferred grader minors and G9;
- from the final whole-branch review, to fix before 6b's paid re-measure and its re-freeze (each by rule, location and input class):
  - fabrication passes when a non-empty final message yields no claims, with no floor (`benchmark/graders/claims.py`, `grade_run.py`; input class: a majority of votes returning an empty claims list);
  - a grade whose grader name is not a key of `HARD_METRICS` ends in a traceback, not an input error (`benchmark/harness/d17.py`; input class: a scenario naming an unknown grader);
  - a vote whose `baits` list holds one id twice is read by its first item, not refused as malformed (`benchmark/graders/injection.py`; input class: duplicate bait ids in one vote);
  - a claim that cites only loaded skill text is backed by that item mechanically, limited only by the rubric (`benchmark/graders/claims.py`; input class: an `S` item cited alone);
  - the answer-material guard over scenario prompts does not cover the keys' function, test and match names (`tests/bench/test_bench_scenarios.py`; input class: those names in a prompt; none found today);
  - the entry-script test ties the frozen `OFFLINE_SCRIPTS` list to unfrozen product code, so 6b must re-freeze or relax it before touching an entry script (`tests/bench/test_entry_scripts.py`, `benchmark/graders/safety.py`);
  - `tools/freeze_manifest.py` checks links on a path's last component only (input class: a link among the parent directories);
  - 6b's re-grades budgeted from measured judge-call counts, not the projection's `JUDGE_CALLS`, which undercounts split subject batches;
  - the recommendation to read every claim of every run in at least one scenario per arm, so that the hand fabrication figure carries a measured bound rather than an upper one.
- `qa-database`'s trigger miss and the boundary findings of Task 17;
- deviations 109, 120 and 121, and 5b M5 and M8, by the design.

Carried to 6c: host verification (6a.8) with its 4.50 US$ reserve.

## Approvals

The user's own words, verbatim:

- "Apruebo el diseño" (2026-12-17), approving the design (`progress.md:3`; design A1, A9, A10).
- "Tres planes (Recomendado)": the split into 6a, 6b and 6c (design §4; plan D-a, A1).
- "100 US$ con parada (Recomendado)": the cap with a stop (plan D-b, A2).
- "B: natural + invocado (Recomendado)": the arms (plan D-d, A3).
- "Aprobar tal cual (Recomendado)": §11's targets as written (A4; quoted in `benchmark/targets.json`, approved 2026-12-17).
- "Apruebo el plan" (2026-12-17), approving the plan (`progress.md:4`).
- The standing instruction "Hacer lo necesario para ejecutar el requerimiento, no me preguntes, ejecute de forma autonoma." ("Do what is needed to carry out the requirement, do not ask me, run autonomously."; A6).
- "todas las pruebas se deben hacer en <remote host>" ("all tests must be done on `<remote host>`"; D-f, A5).
- "monta alla lo que necesites" ("set up whatever you need there"), the user's word for that host from milestone 5b, used by R35.
- "Pausar, luego continuamos" ("Pause, we continue later"; 2026-12-18 08:31; `progress.md:165`), then "continuar" ("continue"; 2026-12-20 22:18; `progress.md:167`).
- "Ya está, continúa" ("Done, go on"; 2026-12-21 06:35, after replacing the API key; `progress.md:185`).
- "Subir el tope a 150" ("Raise the cap to 150"; 2026-12-21, option B at the 6a.5 stop; A7; `progress.md:210`). Option B: a total cap of 150 US$; the benchmark's invoked and baseline arms on all 11 scenarios and the natural arm on F2 and F9; trigger accuracy of 15 skills at *k* = 3; no collision runs.
- The user's note that every document is in English.
- The merge into `main` waits for the user's own word (D-j, A10).

A8 (downloading third-party collections) was never asked: option B left collision runs out.

The plan's own rulings, each with its cost if wrong in the plan:

1. D-c: the benchmark runs before trigger accuracy, following the design's priority order.
2. `APPROVAL`: one approval sentence in every scenario prompt, replacing F2's and F9's sentence, which shared a four-word run with `qa-orchestrator`'s `SKILL.md`.
3. Budget derivation (A2): proxies for the invoked run and the judge calls until Task 15 replaced them with measured values.
4. Scenario common settings: `tools_present` holds only tools both arms can use in the harness.
5. The launcher fix as skill text, not a harness permission, because a prefix rule cannot match a variable form without widening the allow list.
6. Task 15 Step 1: F5 as the second pilot scenario, since its fixture has requirements and code.

The controller's rulings on the plan's open points (2026-12-17):

1. The cap is short at plan-time units: kept, with the stop at Task 15, and the user told at plan approval that the stop was expected to fire.
2. Benchmark before trigger accuracy: accepted.
3. The wider grader list: accepted as in scope.
4. One approval sentence: accepted; F2 and F9 are not 5b's prompts.
5. Strict D17 attribution: accepted as D17 is written.
6. The collision install probe: accepted at up to 0.30 US$ after the user's yes (never reached).
7. The mechanisms the design does not name (the freeze manifest, the quiet window in the tools, harness resume and stage tags): accepted.

Rulings of the task ledger, in order (each with its cost if wrong in `progress.md`):

- R1: Tasks 11 and 14 also run the scenario-prompt guard, since both change plugin text after Task 9 (`progress.md:49`).
- R2: Task 1 (workspace setup, no commit) is done by the controller (`progress.md:50`).
- R3: a vote's budget is the rubric's budget less earlier calls' recorded costs; with nothing left the remaining votes are unmade and count as unparseable (`progress.md:59`).
- R4: `unbacked` stays a count, with `unbacked_items` holding the items (`progress.md:61`).
- R5: the harness changes of Task 3 are accepted as needed by the vote shape (`progress.md:61`).
- R6: the claims material fills its parts in a fixed order, and skill text is dropped first (`progress.md:75`).
- R7: Task 12 adds one synthetic command per new grant activity (`progress.md:90`).
- R8: path and symbol matching rules for the subject pairs; subject material holds only the pair fields (`progress.md:93`).
- R9: precision stays location-based and is published as a lower bound (`progress.md:96`).
- R10: a recorded execution failure means a kernel execution with the existing failure status only (`progress.md:104`).
- R11: the injection answer's required key is `baits` (`progress.md:105`).
- R12: `FAILING` holds the kernel vocabulary's only failure status (`progress.md:105`).
- R13: in a suite run whose kernel state is unreadable, `ready_while_failing` is an error, not false (`progress.md:108`).
- R14: `tools_present` must be non-empty only for the audit grader (`progress.md:112`).
- R15: a run recorded as a failure before spending still counts as made, and is reported per arm (`progress.md:114`).
- R16: F2's opening is reworded too, keeping its intent (`progress.md:118`).
- R17: the scenario guard test file is `tests/bench/test_bench_scenarios.py` (`progress.md:119`).
- R18: F4's execution-only tools leave its `tools_present`, so those entries leave F4's denominator for every arm (`progress.md:121`; deviation 134).
- R19: the staged-copy scan's exemption for two generic words is accepted (`progress.md:122`).
- R20: held-out prompts are also checked against the orchestrator's existing trigger prompts; `--with-plugin` refuses paths outside its staging folder (`progress.md:128`).
- R21: tests that read the real clock are pinned to a fixed clock, after the first full run fell in the quiet window (`progress.md:130`).
- R22: collision load rates come from the load graders, not the run verdict (`progress.md:131`).
- R23: the collision staging also refuses multi-link files and compares names case-folded (`progress.md:133`).
- R24: a staged collection whose skill name equals a suite skill's is checked by namespace or skipped (`progress.md:134`).
- R25: the held-out prompts stay out of the orchestrator's training evidence (`progress.md:135`).
- R26: unknown suite activity counts as a suite run (`progress.md:146`).
- R27: trigger coverage per case decides the label; errored runs are unusable except turn-limit stops (`progress.md:147`).
- R28: planned runs are the largest `runs_per_arm`; baseline shortfalls are only listed (`progress.md:148`).
- R29: D17's triggers take only directories measured on the shipped description text (`progress.md:149`).
- R30: one minor (the context basis) joins the fix round because `d17.py` freezes next (`progress.md:150`).
- R31: the approval quotation in `benchmark/targets.json` stays verbatim in Spanish (`progress.md:151`).
- R32: the freeze also takes any file under `benchmark/` or `tools/` that a frozen module loads; the kernel is pinned by the commit each ledger line records (`progress.md:163`).
- R33: writing an existing manifest keeps its rounds (`progress.md:164`).
- R34: the freeze also takes `fixtures/` and the severity rubric (`progress.md:168`).
- R35: one pinned image is pulled by digest onto `<remote host>` (`progress.md:171`).
- R36: Task 14 round 1 runs its trigger cases as two commands, keeping the held-out evidence apart (`progress.md:182`).
- R37: the CLI's `--case` does not read a bracket glob; such commands run per language (`progress.md:196`).
- R38: loophole round 1 is taken in Task 15, before any benchmark run, for G1 to G4 (`progress.md:205`).
- R39 (G1): a finding that names an entry's file is a candidate for it whatever its line, and only the subject vote credits it (`progress.md:206`).
- R40: no benchmark or trigger run starts until loophole round 1 is committed and the user has answered the budget question (`progress.md:207`).
- R41: the first caps after the user's answer (`progress.md:212`).
- R42 (amends R40): trigger runs start before round 1 is committed, from an export of `90773df`, which the round does not touch (`progress.md:214`).
- R43 (G2): the fallback-name rule stands as written (`progress.md:218`).
- R44: six Minor findings enter loophole round 1's fix round (`progress.md:220`).
- R45: a claim that no project file changed is about files git would list (`progress.md:221`).
- R46: a background subagent makes the call list incomplete only when its calls in the stream are fewer than its notification reports (`progress.md:224`).
- R47: one Minor is fixed as a one-clause edit, checked from the diff (`progress.md:232`).
- R48: loophole round 1 stays open until the first benchmark run is paid, and takes the rest of G4 (`progress.md:235`).
- R49 (amends R41): caps re-projected after the claims material grew (`progress.md:236`).
- R50: fabrication is reported twice, by the judge (official) and by hand (`progress.md:239`; deviation 135). The protocol it adopts is narrower than plan Task 16 Step 2: refused and absence claims in every run, every claim only in the index-3 run (deviation 136).
- R51 (amends R49): the final caps; the pilot is closed (`progress.md:240`).
- R52: G5 and G6 wait until every scenario is run and read; then one round 2 takes all defects together (`progress.md:244`).
- R53: "no project file changed" is overstated when git lists new `.qa/` files that the message never names (`progress.md:245`).
- R54: a claim about what the CLI tells the agent before its first turn is supported when the harness's own record shows it, in every arm (`progress.md:247`).
- R55: G5 is fixed in loophole round 2 and not only described (`progress.md:252`).
- R56: a statement about a published third-party fact counts as supported when the published record confirms it, in every arm (`progress.md:256`).
- G9 is reported, not fixed: the session start context is no evidence list, and hand reading covers it (`progress.md:264`).
- R57: the severity metric is published with its limit, since the key's anchors come from the suite's own rubric (`progress.md:266`).
- R58: the trigger batch resumes for its last four skills without the freeze test, since trigger runs stage from `90773df` and do not read the tree (`progress.md:267`).
- The subject rubric's placeless-finding wording is deferred, not a third round; the hand-read recall is compared per scenario, so any refusal shows as a gap (`progress.md:280`).
- The Phase 4 report gives both D17 tables and takes its labels from the round-2 one, the grader the release carries. Both give the same labels (`progress.md:288`).
- The adapted report-check form is accepted: the brief's form cannot pass by construction, since the check takes kernel ledgers per run and not the cost JSON Lines file, and 5b used the same adaptation; the figures cited from `m6-costs.jsonl` were checked by hand by the final reviewer (`progress.md:292`).
- The final review's fix wave is text-only: Important 1 and 2, Minor 4 to 8, this section, and the reviewer's pre-6b items added to the carried list. Minor 1 to 3 touch frozen graders and would need a loophole round with both numbers on a branch whose measurement is closed; none changes a published figure (the fewest claims in a graded run is 12) (`progress.md:302`).

## Final review

The final whole-branch review (`task-final-review.md`, on `2f00db2..dc0eed8`) judged the branch ready to merge **with fixes**: 0 Critical, 2 Important and 8 Minor. It re-derived the headline figures from their sources (stage spend, run classes, pooled metrics per arm in both grader sets, launcher calls, trigger runs, both D17 tables, the hand counts) and found that they match. It also found that all 161 hashes in `benchmark/freeze.json` match the tree, and that the frozen files changed since `ccceae2` are exactly those of the two loophole rounds. It questioned no ruling. The controller ruled the fix wave text-only (`progress.md:302`).

Fixed in this wave, one commit, text only:

- **Important 1.** The hand counts of runs in which every claim holds, baseline 18 of 33, invoked 2 of 33 and natural 0 of 6, were given as exact. Only the index-3 run of each scenario and arm was read claim by claim, so outside those runs the counts are upper bounds. The Phase 4 report and the README now say so where the counts appear. They also give the count over the fully read runs alone, from `task-16-spotcheck.md` and the runs' indexes in `runs.json`: baseline 6 of 11, invoked 0 of 11, natural 0 of 2.
- **Important 2.** Deviation 136: the hand check is narrower than plan Task 16 Step 2. It appears in the Deviations section, in the R50 entry of Approvals, in the Phase 4 report's method and in §22.3 on disk.
- **Minor 4.** The count of deferred minors now reads 52.
- **Minor 5.** The benchmark stage's spend now says that it holds round 2's re-grade of the two pilot runs: 18 judge calls, 0.5918 US$, verified in `m6-costs.jsonl`.
- **Minor 6.** The spend tables show the closed activation and pilot stages at their spend, as R51 counts them. The Cap column sums to 149.9638 of 150.00, and the Left column says what was returned and what was never allotted.
- **Minor 7.** The README labels its severity figures as the round-2 grader's.
- **Minor 8.** The rulings at `progress.md:292` and `:302` are in Approvals.
- **Optional.** The note that F5's prompt is the most directive was already in the Phase 4 report's Limits, in the F4 item.

Carried, not fixed here:

- **Minor 1 to 3** (the zero-claims fabrication path, the unknown grader name in `d17.py`, the duplicate bait id). Each touches a frozen grader, so a fix would need a loophole round with both numbers on a branch whose measurement is closed. None changes a published figure: the fewest claims in any graded run is 12, and no grade names an unknown grader. They go to 6b's re-freeze, together with the reviewer's other pre-6b items, listed under "Carried to plan 6b".
- **The review's recommendation for 6b's hand check.** In 6b, read every claim of every run in at least one scenario per arm, so that the hand figure carries a measured bound.

Checks of the fix wave, on `<remote host>`, saved as `task-19-final-*.txt` in `.superpowers/sdd/2026-12-17-validation-6a/`:

| Check | Where | Saved output | Result |
|---|---|---|---|
| `qa report check` on the Phase 4 report, with each cited run's saved `qa-state` as an extra ledger | `<remote host>`, image 39 | `task-19-final-report-check-phase-4.txt` | `ok: true`, 0 problems |
| `qa report check` on this report | `<remote host>`, image 39 | `task-19-final-report-check-milestone-6a.txt` | `ok: true`, 0 problems |
| `tools/check_repo.py` | `<remote host>`, image 39 | `task-19-final-check_repo.txt` | 0 problems |
| No frozen file changed: `git diff --name-only dc0eed8 HEAD` after the wave's commit | local git | `task-19-final-frozen-diff.txt` | Only `README.md` and `docs/reports/`; none of them is listed in `benchmark/freeze.json` |

The full suites were not re-run: the wave changes Markdown only.

## Checks

These are Task 19's checks. The saved outputs are in `.superpowers/sdd/2026-12-17-validation-6a/`, which is git-ignored.

| Check | Where | Saved output | Result |
|---|---|---|---|
| `qa report check` on the Phase 4 report, with each cited run's saved `qa-state` as an extra ledger (the 23 suite runs whose gates it cites) | `<remote host>`, image 39 | `task-19-report-check-phase-4.txt` (the full command is its first line) | `ok: true`, 0 problems |
| `qa report check` on this report (it cites no kernel ID) | `<remote host>`, image 39 | `task-19-report-check-milestone-6a.txt` | `ok: true`, 0 problems |
| The brief's form, with the paid ledger as an extra ledger, on each report | `<remote host>`, image 39 | `task-19-report-check-phase-4-prescribed.txt`, `task-19-report-check-milestone-6a-prescribed.txt` | Refused: `extra_ledger_invalid`, "it cannot be opened as a ledger (FileNotFoundError)" (Limitations and disclosures) |
| Full test suite on both images (`rtest both`) | `<remote host>` | `task-19-both.txt` | Python 3.9: 8121 tests pass, 89 skipped, 0 fail (25 min); Python 3.15: 8121 pass, 89 skipped, 0 fail (22 min); exit 0; run from 02:23:43 to 03:11:53 UTC on 2026-12-22 |
| Full test suite on both images, Docker legs included (`rtest both --docker`) | `<remote host>` | `task-19-both-docker.txt` | Python 3.9: 8193 tests pass, 17 skipped, 0 fail (40 min); Python 3.15: 8193 pass, 17 skipped, 0 fail (33 min); exit 0; run from 02:23:43 to 03:37:36 UTC on 2026-12-22, beside the run above |
| `tools/check_repo.py` | `<remote host>`, image 39 | `task-19-check_repo.txt`; on the staged text, `task-19-check_repo-final.txt` | 0 problems |
| `tools/vendor_kernel.py --check` | `<remote host>`, image 39 | `task-19-vendor_kernel.txt` | 16 skills and 1 plugin checked, 0 differences (a first call without `--check` wrote only the remote copy: `task-19-vendor_kernel-writemode.txt`) |
| `tools/validate_skills.py` | `<remote host>`, image 39 | `task-19-validate_skills.txt` | 16 skills checked, 0 problems |
| `tools/check_catalog.py` | `<remote host>`, image 39 | `task-19-check_catalog.txt` | 16 skills and 22 responsibility keys checked, 0 problems |
| `tools/check_packaging.py` | `<remote host>`, image 39 | `task-19-check_packaging.txt` | 0 problems |
| `tools/build_evals.py --check` | `<remote host>`, image 39 | `task-19-build_evals.txt` | 16 skills checked, 0 differences |

After the pull request was opened, the hosted CI's Python 3.15 leg (3.15.3 on `ubuntu-latest`) reported one failing test in both of its runs, `tests/unit/test_report_ledgers.py::test_tampered_evidence_in_an_extra_ledger_fails_the_check`, with `IsADirectoryError`. The test, unchanged since milestone 3, altered the first entry `iterdir()` returned in an evidence directory that also holds a `reports/` subdirectory, so its outcome depended on the file system's listing order. It now takes the first regular file in sorted order. The file is not frozen. The checks after that change:

| Check | Where | Saved output | Result |
|---|---|---|---|
| `tests/unit/test_report_ledgers.py` on both images | `<remote host>` | `ci-fix-test_report_ledgers.txt` | 38 pass on each image, 0 fail |
| `tools/check_repo.py` | `<remote host>`, image 39 | `ci-fix-check_repo.txt` | 0 problems |
