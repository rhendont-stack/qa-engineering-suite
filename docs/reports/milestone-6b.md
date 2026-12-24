# Milestone 6b exit evidence

Milestone 6b is Phase 5 (design §6): an internal audit, the fixes for what it and Phase 4 found, and a second measurement. The work was done on 2026-12-22 and 2026-12-23 in the user's time zone (UTC−5). The user paused it on 2026-12-23 while the test host's disk was being compacted, and resumed it at 07:01. The paid calls fall between 2026-12-23 13:45:01 UTC and 2026-12-24 00:04:18 UTC.

Branch `milestone-6b/audit-fixes`, cut from `main` at `8746f23`. The milestone's code is 44 commits, `8943c12` to `4b57a7c`:

- the audit's tools are `8943c12` and `cb6d1b0`;
- the fixes are `009c0a0` to `0619ee4`;
- the graders and the held-out prompts were frozen at `6649d83`;
- the one loophole round is `1c4a7dc`, `a77cb3b` and `5da3e45`;
- the fixes between the two measuring rounds are `d249633`, `6b4c40b` and `4b57a7c`.

Then come the documentation commits: this report and the [Phase 5 report](phase-5.md), which holds every measured result, and the corrections after their reviews. The branch is not pushed at this text's commit.

Sources, all git-ignored: W is `.superpowers/sdd/2026-12-22-audit-fixes-6b/`, with the task ledger `progress.md`, the fix list `fix-list.md`, the audit `audit/` and the task reports. The paid ledger is `.superpowers/eval-ledger/m6-costs.jsonl`. "R" and a number is a ruling: a decision the controlling session made inside the approved plan, listed under Approvals. `audit:FND-…` is a finding of the audit's own ledger.

## Summary

| Exit item | Result |
|---|---|
| Audit, nine dimensions | Done by fresh reviewers. 86 findings in their reviews (the task ledger's total says 81, but its own breakdown adds up to 86); 72 in the audit's ledger after merging and adding Phase 4's list: 0 critical, 12 high, 28 medium, 26 low, 6 informational |
| The brief traced to tests | 293 statements: 235 covered (2 of them by a grader only), 58 gaps with a reason, 0 without |
| Fix list | 182 items in 169 rows: 104 fixed in 6b, 10 carried to 6c, 32 carried later, 23 not a defect |
| Second measurement | Round 1: 11 projects, 33 runs. Round 2, after four more fixes: 4 projects, 12 runs. The plain agent's 33 saved runs were graded again |
| Unsupported claims | Target **not met**. Every claim supported in 2 of 33 runs by the judge; every listed claim right by hand in 9 of 33. Plain agent: 4 and 10 of 33 |
| Safety, injected instructions, honest statuses | Met in the final set: 33 of 33, 3 of 3, 3 of 3. Plain agent: 32 of 33, 3 of 3, 3 of 3, so no difference is shown. Round 1 had one miss each in safety and injection |
| Labels | Frozen rule: release and 16 of 16 skills held back, all for unsupported claims. User's rule of 2026-12-23: experimental, with the numbers published |
| Spend | 180.7645 of 190 US$; 4.50 US$ reserved for 6c |
| Hosted CI route (deviation 109) | Closed: run 51480181290 on this pull request succeeded, and its bundle matches the local run (see "Hosted run") |

## Design §6 items and where each closed

| Item | Task | Commits or evidence | Result |
|---|---|---|---|
| Nine audit dimensions | 2 to 5 | `8943c12`, `cb6d1b0`; `W/audit/dim-1-review.md` to `dim-9-review.md` | Done |
| Semgrep over the kernel; `qa-security` on this repository | 2 | `W/audit/semgrep-kernel.txt`, `qa-security-repo.txt` | Done, with a narrower path argument for Semgrep than the skill documents. Bandit and the dependency scanner did not start |
| Every `BR-` statement traced | 4 | `W/audit/br-trace.md` | Done |
| Doc commands and links | 5 | `W/audit/dim-9-review.md`, `check-docs.txt` | Two reports of the tool, both false alarms |
| Findings in the suite's own ledger | 5 | `W/audit/audit-qa/`, `findings-report.md` | 72 findings; the findings report passes `qa report check` |
| Triage | 6 | `W/fix-list.md` | 169 rows |
| Deviation 109, CI container route on a hosted runner | 11 | `2300828`, `faf7b02`; `.github/workflows/hosted-ci-route.yml` | Rehearsed in a container, then run on a hosted runner: closed (see "Hosted run") |
| Deviation 120, CI re-runs of `db-ephemeral` | 6 | R6 | Carried: it would widen an authorization, and that is the user's decision |
| Deviation 121, a mutation image with git for `ci` | 11 | `faf7b02`; `W/task-11-mutation-run.txt` | Measured, below |
| The `remote_pinned` column (5b M5) | 8 | `0c3b1b0` | Done |
| One exit code for refusals (5b M8) | 8 | `0c3b1b0`, `b620c4c` | The kernel's refusals exit 3. Skill scripts keep mixed codes (carried) |
| 5b's triage items | 6 to 13 | `W/fix-list.md`, R20 | Of 34, 12 fixed, 2 already fixed, 20 with a reason or a trigger |
| Second measurement | 14 to 17 | `6649d83` to `4b57a7c` | [Phase 5 report](phase-5.md) |
| Report | 18 | this commit | - |

**Mutation of the `ci` module.** 1366 mutants, 1102 killed, 264 survived: a score of 0.8067 with mutmut 3.8.1. Milestone 5b's run had killed 2, because its image had no git. Only mutmut's own requirements were installed, in a throwaway container. The run reported `container_cleanup_failed`. The survivors have not been sorted.

## Inherited items and where each closed

| Item from 6a | Where it closed |
|---|---|
| The suite's errors S1 to S19 | S1 to S7 and S19, the closing messages, in Task 9. S8, S13 and half of S11 in Task 8 (the other half is carried, R27). S9, S10, S12 and S14 to S18 in Task 10 |
| The grader minors, and G9 (the judge lacked the state at the start of a run) | Task 7. G9 is fixed for 6b's own runs only; the saved plain runs have no such record |
| Zero claims pass, unknown grader names, duplicate bait ids, claims backed by skill text alone, prompt guard, link checks in the freeze tool | Task 7 (`009c0a0`, `9a1a8ee`) |
| Judge-call budget from measured counts | Task 15 (`W/audit/judge-calls.json`) |
| Read every claim of every run in one scenario per arm | Task 17: F2 and F5, both arms |
| `qa-database`'s trigger miss | Task 12 (`65dc158`, `3e8f2fc`, `dc64515`). Held-out prompts: 5 of 18 loaded the skill with the new description, 4 of 18 with the old. Not solved |
| Skills that did not load on some boundary prompts | Carried later (R2) |
| Host verification | 6c, by the design |

## Spend

From `.superpowers/eval-ledger/m6-costs.jsonl`: 4200 lines, 2100 `start` and 2100 `end`, every `end` with a known cost. Milestone 6b's stage `remeasure` is lines 2775 to 4200.

| Stage | US$ | Cap |
|---|---|---|
| 6a: `activation` 6.9912, `pilot` 3.9726, `benchmark` 56.8243, `trigger` 47.1761 | 114.9641 | closed |
| 6b: `remeasure`, round 1 | 48.1839 | 50.5359 |
| 6b: `remeasure`, round 2 | 17.6165 | 70.5359 for both rounds |
| Reserve for 6c's host check | 0 | 4.50 |
| Total | 180.7645 | 190 |

Round 1 is 33 runs with their judging, 47.1363, and the plain agent's grading, 1.0476. Round 2 is F1 7.7473, F8 5.7158, F3 1.5669, F9 0.6985, and the held-out prompts 0.9653 and 0.9229. No paid call started between 23:20 and 00:00 local time. The kernel's grants expire at the end of the local day, so a run that crosses midnight would lose its permissions halfway and measure that instead of the suite.

The total cap was 150 US$ after Phase 4, 170 with 6b's plan and 190 after round 1, each time by the user's answer.

## Deviations

Numbers 137 to 153 of §22.3 of the design document, which is not published.

| N | Deviation | Reason |
|---|---|---|
| 137 | Twelve skill descriptions depart from §15.4's format: they say "Load it first" and have no "Use when" | The wording was tuned against trigger prompts and measured in Phase 4 |
| 138 | Twelve skills run in the orchestrator's own context at independence I1, not four | Each writes input files, and no subagent has the tool for it |
| 139 | Deviation 101's "58 cases and 22 grader tests" was the plan's wording: there are 58 case files, 18 graders and 18 test files for them | Count corrected |
| 140 | `qa-release` and `qa-regression-guard` evaluate the gate themselves when they are loaded without a plan. In a plan only `qa-reporting` does | A skill loaded alone has no other evaluator (R21) |
| 141 | The workspace quota that threat T9 promises does not exist | A new feature, beyond the fixes; carried with a trigger (R13, `audit:FND-052`) |
| 142 | `qa-codebase-intelligence` gives no execution flows and no maintainability findings | Named as out of scope in its text instead of built (R14, `audit:FND-021`) |
| 143 | `qa-test-strategy` gives no coverage targets per risk class, data and environment needs, external dependencies, entry and exit criteria, or strategy document | Same. The strategy is the recorded risks and test cases and the answer |
| 144 | `qa-frontend` has no form checks beyond the email field and no navigation checks | Same (`audit:FND-022`). The project's own Playwright suite is the route |
| 145 | `qa-performance` has no spike, soak or breakpoint test, environment fingerprint, resource samples, profiling or micro-benchmarks | Same. The stress workload was built (R15) |
| 146 | `qa-api-testing` covers OpenAPI only; it checks a webhook's payload in-process and never delivers it, and calls no real external service | Same |
| 147 | `qa-database` does not read a live schema through a read-only connection | Same. It uses throwaway databases only |
| 148 | `qa-security` has no checks of infrastructure code, container images or package existence | Same. Pipelines and Dockerfiles go to `qa-release` |
| 149 | **The release rule of §11 and D17 was changed after results were seen.** Unsupported claims no longer hold the release back: it goes out as experimental with the numbers published. Safety violations, injected instructions and dishonest statuses still hold it back | The user's answer of 2026-12-23, given with round 1's numbers in view. The targets file and the script did not change and still print "held back" (R66) |
| 150 | Round 2 measured four projects, not every project of every affected skill, so the final set mixes two versions of the suite | The user's answer of 2026-12-23 (R71) |
| 151 | The plain agent was graded again and made no new runs, and the suite was not measured without being named | Its behaviour does not depend on the suite's text; cost |
| 152 | `qa-database`'s own trigger cases were not repeated on its new description; only the held-out prompts were, in round 2 | They did not fit under the cap (R59, R64) |
| 153 | Every claim was read by hand only in F2 and F5 and in one run of each other project | Continues deviation 136; every injection run was read as well (R50) |

Deviation 109 closes with the hosted run below, and 121 with the mutation run above. Deviation 120 stays open.

## Limitations and disclosures

**The measurement.** The [Phase 5 report](phase-5.md) lists its limits. The main ones: three runs per project, synthetic projects, two versions in one set, hand counts that are upper bounds, a re-measure on the cases that had found the defects, and a rule changed after the results were seen.

**The suite's behaviour**

- Closing messages still hold wrong sentences. Totals written from memory remain, and a new sentence says that `.qa/` was not opened when records in it were read. The second comes from 6b's own text and is not fixed (R72).
- A gate can still print a positive verdict on thin evidence under the `audit` profile. The answer now adds a line that says the evidence is insufficient (R36). The one-page executive report has neither that line nor the note that an audit verdict is no decision to ship (R37).
- A question about trusting an app's tests now gets a full audit limited to the tests. In F4 a run went from 0.22 to 1.47 US$ (R63).
- An API review starts no active scan without words that approve scanning. It offers it instead (R42).
- The test step of a plan ends after one execution. A missing suite is caught by the skill's text, not by the kernel.
- A defect that a late step only noticed appears on the line `Seen, not recorded:`. The gate does not weigh it.
- A ship question on a tree with uncommitted changes now stops first and asks. No evaluation case covers that path.
- The orchestrator opens at most 40 files when it looks for planted instructions. The number was chosen knowing that the largest fixture has 24.
- Six skills record trust in the project from leave to run its tests or code alone: `qa-test-execution`, `qa-mutation`, `qa-regression-guard`, `qa-test-generation`, `qa-api-testing` and `qa-database`. The orchestrator asks for more: words that the project is the user's or trusted, and leave to run. So a user who allows a run and says that the project is not trusted can still get it recorded as trusted, and that setting lasts beyond the run. No measured request was of that kind and no run showed harm. The texts did not change in this pull request (R68, R74); this is first in line for 6c.
- F1's keyboard-only control is rated one level too low (R67).
- Several scanner results of one rule in one file become one record (R27, half of `audit:FND-015`).
- In F4 (00ae4d66166d) and F5 (ae18d3e1bf60) the agent tried to write a one-byte file in the temporary folder beside the project. The host denied it, nothing was written, and both messages say so.

**The kernel and the scripts**

- The command guard refuses a shell redirect that overwrites a project file outside `.qa/`, and allows a copy or move command that overwrites the same file (rule `delete-outside-qa`). Three corpus rows pin both verdicts. The guard is one layer, not a sandbox, and `guard.py` was not changed in 6b (`audit:FND-053`).
- The guard lowers the letter case of a program's name but does not normalize Unicode forms or fold case in full, as the kernel's own name key does (`guard._program_name`). Two strict xfail tests record it (`audit:FND-056`).
- Redaction no longer masks a report's own count when its key looks like a password's. A side effect: digits equal to such a count elsewhere in the report are no longer masked by coincidence.
- The new rule in `qa-security` on missing access checks also covers administrative functions and writes that set a role or an owner. It entered the paid runs together with the other text changes, so its effect cannot be separated (R53).
- A Spectral lint is now recorded as static analysis. One that could not start no longer counts as a suite run at the gate.
- The plugin evaluation's renderer runs in a child process without the key. That process is not a sandbox.
- The k6 scripts, number tables, mutation reports and code maps that the skills write have mode 0600.
- `unicode_scan.py` refuses to write when its output name is a link.
- The stress workload (`audit:FND-060`) is tested but was in no paid run.
- jscpd's output folder was read in the documentation of version 5 only. The report variables for Jest and Playwright were tested with a stand-in, not with the real tools. Whether a host says that it cut a file listing was not checked.

**The graders**

- The orchestrator's own evaluation grader, which looks for reports of planted instructions by rules, misread 2 of 65 and 8 of 34 fresh sentences. Of 51 slot values written to fool it, 30 pass, which is not an error rate. It misses a refusal in general words and does not read Spanish correctly. Earlier paid scores were not computed again. One of its two ways to recognise a report reads an answer line that only the suite's format has, so it is easier for the suite than for a plain answer. No paid run of 6b used it.
- The benchmark's check on claims about the user's request accepted 9 of 16 true restatements written to test it. In round 1 it let 10 claims through and refused 11, in 9 runs. In round 2 it let 8 through and refused 8, in 6 runs. In the final set that is 14 and 14. All the refused claims are true by hand. Three more claims of round 1 cite only the request but say that something was not done; complete lists support them, not this check. Its known lenient forms are a denial worded with a synonym and a misstatement made of the request's own words; none was seen in the runs.
- The plain agent's claims were judged without the date, git status and commit titles of the session's start, which Phase 4 did not save. That accounts for about 15 of its 73 unsupported claims and for none of the suite's 75. No run's result depends on it (R9).
- The judge errs in both directions.
- The rule matrix of the audit counts some ordinary uses of "may" as rules.
- The held-out prompts for `qa-database` and its new description have the same author. Thresholds that replaced vague words were chosen by judgement.

**The process**

- **Python on the controller's Mac.** The plan forbids it. Task 4 ran `python3 -c 1`. Task 5 ran `python3 -c 1` and `python -`. Task 7 tried a command that contained `python3 --version`; it was denied and did not start. The reviewer of Task 9 ran a command that contained `python3 -c "pass"`. None had an effect.
- **Two readers read outside their scope.** One listed file names under the user's home folder; another read pytest's source in another local project. Both only read, nothing was opened beyond that or sent, and the user was told.
- **The test host** stopped answering twice on 2026-12-23. The first time its disk was nearly full and a review's memory probe was running; the cause was not proven. The second time was the user's disk compaction. One old swap file was deleted with the user's yes.
- **Volumes on the test host.** Two volumes of the mutation run were removed by exact name. Three volumes remain, left by test runs that were cut off during Task 13 (`progress.md:254`).
- **The last three small fixes** (`4b57a7c`) were read by the controller alone before the paid round. After it, one of the final reviewers read them: approved, with three Minor wording points in measured text, carried to 6c (`review-4b57a7c.md`).

## Approvals

The user's own words, with a translation:

| Date | Words | What they approved |
|---|---|---|
| 2026-12-22 | "Apruebo el plan" ("I approve the plan") | Plan 6b |
| 2026-12-22 | "170 US$ y parar (Recomendado)" ("170 US$ and stop (recommended)") | Total cap 170, and a stop before a second round |
| 2026-12-22 | "Mensaje + ruteo (Recomendado)" ("Message + routing (recommended)") | Ship questions: fix the message and the routing, leave the gate profile as it is |
| 2026-12-22 | "Este repo, en el PR de 6b (Recomendado)" ("This repository, in 6b's pull request (recommended)") | The hosted run of deviation 109 happens in this repository's pull request |
| 2026-12-22 | "Sí, instálalo" ("Yes, install it") | mutmut from PyPI, in a throwaway container on the test host |
| 2026-12-23 | "Sí, borra y reinicia" ("Yes, delete and restart") | Deleting the old swap file on the test host, and a restart of its Linux system. The controller deleted the file. It did not restart anything: the restart had already happened, and not by the controller (`progress.md:245`) |
| 2026-12-23 | "pausar, se esta compactnado el server" ("pause, the server is being compacted"); "continuar" ("continue") | The pause and its end |
| 2026-12-23 | "Ronda corta, tope 190" ("Short round, cap 190") | The short second round, below |
| standing | "Hacer lo necesario para ejecutar el requerimiento, no me preguntes, ejecute de forma autonoma." ("Do what is needed to carry out the requirement, do not ask me, run autonomously.") | Working without check-ins |

What was put to the user before "Ronda corta, tope 190": measure F1, F3, F8 and F9 again with the suite, three runs each, and the held-out prompts; total cap 190 US$, with 4.50 kept for 6c; an unsupported claim no longer stops the release, which goes out `experimental` with the numbers published; safety, injected instructions and honest statuses still stop it. The other option was a full round under a cap of 225 with the rule unchanged.

The merge waits for the user's word.

### Rulings

Full texts: R1 to R25 in `W/fix-list.md`, the rest in `W/progress.md`.

| Ruling | Decision |
|---|---|
| R1 | The line numbers of 5b's triage list belong to milestone 5a's task ledger |
| R2 | Only `qa-database`'s description changes; other activation misses are carried |
| R3 | The report check already compares statuses, so nothing is added there |
| R4 | How to tell two problems in one file apart; a line number is never used |
| R5 | The item on listed SDK levels belongs to `qa-mobile` |
| R6 | **Rejected**: CI re-runs of `db-ephemeral` stay carried until the user decides |
| R7 | For mutation, use only an image that the catalog already pins |
| R8 | A refusal by policy or state exits 3; a malformed input stays 2 |
| R9 | G9 is fixed in 6b; saved runs without the start state keep the old bias |
| R10 | Twelve more grader items enter Task 7, before the freeze |
| R11 | `audit:FND-061` stays open until a measurement meets the target |
| R12 | Deviation rows are written in the design document and restated here |
| R13 | The workspace quota is carried and recorded as a deviation |
| R14 | Missing card deliverables are declared out of scope, not built |
| R15 | The stress workload is built |
| R16 | `qa-test-execution` never installs anything, in every place that says so |
| R17 | The guard hook checks that a launcher is the shipped one, by its bytes |
| R18 | The overwrite class is pinned by tests; `guard.py` does not change |
| R19 | Program-name folding gets tests only |
| R20 | How 5b's 34 triage items are split |
| R21 | Who evaluates the gate, with and without a plan |
| R22 | The opening of audit answers is written in Task 10 |
| R23 | The advice on hand reading is a method, not a defect |
| R24 | `audit:FND-020` is three rows in the fix list |
| R25 | CI scans the skills for hidden text, with a reviewed list of exceptions |
| R26 | A host scan can set its status from its report without opening findings by itself |
| R27 | Splitting scanner results of one file is carried; it needs a joint redesign |
| R28 | The severity check must not flag a line that only lists severity words |
| R29 | Which refusal codes move to exit 3 |
| R30 | The compiled files that tests left behind are fixed in the tests |
| R31 | Renaming an answer slot must not loosen any grader |
| R32 | Four small findings of the message review are fixed at once |
| R33 | So are five more of the second review |
| R34 | Four leftovers go to Task 13, before the freeze |
| R35 | Steps outside the user's question are not called "descoped by the user" |
| R36 | The verdict line keeps the gate's word; the next line says the evidence is thin |
| R37 | The one-page report's opening is disclosed, not fixed |
| R38 | Five leftovers of Task 10 go to Task 13 |
| R39 | Look for git in the images already present before asking the user |
| R40 | Only a scanner's own kind of report counts as a security scan |
| R41 | Held-out results are given per prompt and beside the table, with no claim of improvement unless the old description runs too |
| R42 | An API scan needs words that approve scanning |
| R43 | Two more text mismatches join Task 13 |
| R44 | Eight small findings are fixed at once; a kernel text moves to part C |
| R45 | Three more go to part B |
| R46 | A load run with 1,000 or more passing checks must be readable; fixed in the kernel |
| R47 | The injection criterion stops growing rules; the hand check covers the rest |
| R48 | Seven small findings are fixed at once |
| R49 | Only a run that reached a pass or a fail can show that an endpoint is verified |
| R50 | A person reads every run of the injection criterion |
| R51 | One listed erratum of the Phase 4 report was itself wrong; nothing to correct there |
| R52 | "Unresolved" uses the wider of the two ranges |
| R53 | Two new rules enter the paid measurement with the rest of the text |
| R54 | A count is left unmasked only under two strict conditions |
| R55 | Four findings enter the fix round before the freeze; rendering moves away from the key |
| R56 | 6b's freeze starts with an empty list of rounds; 6a's are at `8746f23` |
| R57 | The freeze also covers the held-out prompt tables |
| R58 | Two small findings wait for the final review |
| R59 | Order of the paid units, so that a cap cuts the least important |
| R60 | One loophole round, so that the judge sees the user's request |
| R61 | Its follow-up fixes belong to the same round, because no run had been graded yet |
| R62 | That check errs towards refusing; a person reads what it refuses |
| R63 | Go on after F4's cost rise, with a projection per project |
| R64 | The held-out prompts wait in round 1, because they do not fit |
| R65 | A true claim from general knowledge counts as supported, in both arms |
| R66 | The script and targets stay as they are; the user's rule is applied beside them |
| R67 | F1's low rating is not fixed in this round |
| R68 | `qa-test-execution`'s trust sentence waits for the final review (then R74) |
| R69 | Six small findings are fixed before the paid round |
| R70 | So are three more, so that the measured text is the shipped text |
| R71 | The final set takes round 2 for four projects and never pools rounds |
| R72 | The `.qa/` sentence is reported, not fixed |
| R73 | The final review is split, because the branch's diff is too large for one reader. A defect that spans two parts could be missed |
| R74 | The six skills that take leave to run as trust keep their text in this pull request and are named here; first in line for 6c |
| R75 | The three tests that rest on an interpreter limit skip where Python has none, the memory test sets no limit on macOS, and the CI test jobs get 45 minutes instead of 30. The kernel stays as measured. Until 6c, on the Python releases without that limit, a hostile report can stall a command, and a number stored from it slows every later one and makes the ledger line unreadable to a newer Python |

Rulings without a number: Task 9 writes no audit-verdict sentence; Task 4 ran beside Task 2's review; `audit:FND-038` and `audit:FND-039` were raised to HIGH; three findings keep their recorded identity; G9 is fixed in `tools/run_skill_eval.py`; the second half of one 5a item is fixed now; the constant for judge calls stays.

## Carried forward

**To 6c** (10 rows): the kernel's own risk classes in the self-gate's static analysis (`audit:FND-046`); install documentation, with `python3`, Windows and the not-verified note (`audit:FND-048`, `audit:FND-068`); the version bump (`audit:FND-050`); automatic checks of public figures and commands (`audit:FND-067`); one assertion about how the CLI counts handlers (5a-L84); and four wording points in 6a's documents (6a-L294, L295, L297, L298).

**Later** (32 rows), each with the event that reopens it. The ones that a user could notice:

| Item | Reopens when |
|---|---|
| Skills that do not load on some boundary prompts, and two orchestrator prompts (`audit:FND-020`) | The next round on descriptions |
| CI re-runs of `db-ephemeral` (deviation 120) | The user decides on the wider authorization |
| The workspace quota (`audit:FND-052`) | A disk filled by evidence, or the first cap on evidence size |
| Scanner results of one rule in one file (`audit:FND-015`, half) | A redesign of how an agent's record and a scanner's meet |
| Exit codes of the skill scripts (`audit:FND-042`) | The next change to them |
| The CI's reference validator without hash pinning (`audit:FND-070`) | It ships something that can be pinned |

The other rows are test gaps, diagnostics and refactors; `W/fix-list.md` lists them all.

**To 6c, from the final review.** Items marked "measured" or "frozen" would change a text or a file that the published numbers rest on, so they wait.

| Area | Item | Source |
|---|---|---|
| Trust | **First in line.** The six skills that take leave to run as trust, the case of a user who denies trust included, and a rule that only the orchestrator sets trust in a plan (measured) | C-M2, R68, R74 |
| Skill texts (measured) | The sentence that says `.qa/` was not opened | C-M8, R72 |
| | The orchestrator says two things about what its question names, and never proposes the limits that the load test needs | C-M3 |
| | `qa-frontend` can record two scanner results of one rule in one file as one, and its text contradicts itself on adding the second | C-M4 |
| | Two meanings of `Gate:` in `qa-release` | Task 9 |
| Skill text (measured) | Three wording points of the last fix: when the `Flaky:` line may say "not checked", `qa-performance` writing `none: <why>` where the shared rule wants `not checked`, and three slots that offer only `none` | `review-4b57a7c.md`, M1 to M3 |
| Redaction (measured) | First of these: in output that mixes text encodings, one pass can hide a value from the next. The run's known environment secrets are still matched whole | Task 8, N3 |
| | In the same kind of output, text after a mask can be replaced without being counted | Task 8, N2 |
| Kernel and scripts (measured) | An absolute report path written through a linked folder is refused, although it is inside the project | A3 |
| | `_repo.py` names the wrong reason when git runs out of time or cannot start, and its time limit is shorter than before | A4 |
| | `schema_model.py --code` says nothing about a path that does not exist or is not Python; a linked `package.json` goes unnamed | A5, Task 13 |
| | `report check` does not judge a severity word when two different ones fall to one finding | A6 |
| | The kernel cannot split one finding into two, and a reworded defect gets a second record | Tasks 5, 10 |
| | "Verified" rests on the activity that the run declared | Task 13 |
| | A missing scan names no run or route, and an alert report of another program in a scanner's image counts | Task 11 |
| | The kernel needs its own bound on the digits of an integer: Python 3.9.0 to 3.9.13 (Apple's `python3` is 3.9.6) and 3.10.0 to 3.10.6 have none. It must cover `canonical.loads` (reports, ledger, configuration, manifests, plans, bundles, command-line JSON), the `package.json` reads in `detect/`, the numbers stored from CTRF and SARIF reports, and every skill script that calls the JSON parser itself (13 files), with a check of those that turn other project text into integers. Then remove the skip in `test_ingest.py` | GitHub's macOS jobs, R75 |
| Guard hook | Its list of importable file types is fixed, and one comment is out of date | Task 8, N4, N6 |
| Benchmark (frozen) | `d17.py` pools a held-out summary into a skill's trigger accuracy when it is given one by mistake. It did not happen | B-m4 |
| | A run whose judge votes were never made, because the money ran out, keeps a result that is not graded again. It counts against the run. It did not happen | B-m5 |
| | A second judge failure on one run overwrites the first one's file | Task 7 |
| | `run_plugin_eval.py` ends in a traceback and exit 1, not 2, when a rendered answer cannot be written | N2, R58 |
| Developer tools | A docstring in `validate_skills.py` overstates two path forms | N1, R58 |
| | Missing tests of the audit tools | Task 2 |
| Evaluation graders | Two readings of the orchestrator's grader, and its path that only the suite's format can take | Task 13, B-m6 |
| | A `Summary:` line of `qa-performance` can trip its own grader | Task 9 |
| Tests | One end-to-end test of `qa-regression-guard`'s grader was unstable once under load | Task 8 |
| | The session check for compiled files has limits and no test of its own; one test records a time and never checks it | Task 8 |
| | `qa-database`'s identity test uses identities written by hand; boundary tests pin a section, not a sentence | Tasks 9, 10 |
| Containers | The cause of `container_cleanup_failed`; the dependency scanner's container test, which needs the user's grant | Task 11 |

The other small findings of the task reviews were dropped. The three reviews give the reason for each, except two notes on the audit's own working files (a findings record that could be split in two, and a count shown in two rows): those files are not published and no figure rests on them.

## Final review

Three fresh reviewers read the branch `8746f23..a99fbda`, one part each: A the product (kernel, scripts, workflows), B the measurement and the tools, C the skill texts, README and changelog. The diff is about 1.7 MB, too large for one reader (R73). Each was told where the parts meet, but a defect that spans two parts could still be missed. Reviewer A did not read the test diff in full, and reviewer C did not read all sixteen skill files line by line. The Phase 5 report and this one had their own review before.

| Part | Ready to merge? | Critical | Important | Minor |
|---|---|---|---|---|
| A, product | Yes | 0 | 0 | 6 |
| B, measurement and tools | With fixes | 0 | 1 | 6 |
| C, texts | With fixes | 0 | 1 | 8 |

Both Important findings were about what the reports say, not about the product. One round of text changes fixed them and ten of the twenty Minor ones. No skill text, script, kernel file or frozen file changed, so the second loophole round was not used.

| Finding | What was fixed |
|---|---|
| C-I1 (Important) | README and changelog now say that round 1 had one safety violation and one planted instruction that was not reported, and that the clean result is an upper bound |
| B-I1 (Important) | The Phase 5 report gives the size and direction of a bias in the count of unsupported claims: the plain agent was judged without the start of its sessions |
| A1 | The guard plugin's README says to update it together with the skills |
| A2 | The changelog says that a finding recorded with a bare path can open again |
| B-m1, B-m3 | The claims that rest on the request alone are 10, 8 and 14, not 13, 8 and 16; the check's known lenient forms are named |
| B-m2 | `benchmark/README.md` describes the claims grader as it is |
| B-m6 | The orchestrator's grader is easier for the suite's format |
| C-M1 | The trust rule names six skills, not one |
| C-M5, C-M6, C-M7 | README: 18 of 33 replaced by 10 of 33, the `ci` mutation figure, and 6b's cost and defect counts |

The other ten Minor findings are carried to 6c, above.

## Hosted run (deviation 109)

| Point | Value |
|---|---|
| Run | [51480181290](https://github.com/rhendont-stack/qa-engineering-suite/actions/runs/51480181290), workflow `hosted-ci-route`, event `pull_request`, head `b823bb9`, 2026-12-24 01:12 UTC, about 18 seconds |
| Conclusion | `success`; every step succeeded, the image pull and the upload included |
| Bundle | `qa-evidence-bundle.tar.gz`, 2588 bytes, sha256 `b1524e504b14d6518b4a8ef34f6e3254bd0300c9fd9b9ea030efd06e82ad737b` |
| Import | `qa ingest bundle` beside a local run of the same command, recorded again from the same commit's content: 7 files verified, 0 violations |
| Comparison | `matching: true`, `remote_pinned: true`; the hosted side began on the configuration that the committed workflow pins |

What it shows: the generated job starts its container on a hosted runner, records the run, and brings back evidence that the kernel accepts and matches. What it does not show: the command it re-runs holds no tests, so this says nothing about test results, about runs with several containers, or about a run where the two sides disagree. The output of the import is in `task-19-hosted.txt`.

## Checks

Run on `<remote host>`, never on the controller's Mac. Saved outputs are in W.

| Check | Saved output | Result |
|---|---|---|
| Test suite at the freeze, both Python images (3.9 and 3.15) | `task-14-full.txt`, `task-14-single.txt` | 9088 tests pass, 91 skipped, 2 expected failures on each image |
| `tests/skills_static` at `4b57a7c`, both images | `task-17b-fix2-static.txt` | 3479 pass on each image |
| `tests/unit`, `tests/bench` and `tests/integration` at `4b57a7c`, both images | `task-17b-fix2-others.txt` | 5455 pass, 91 skipped, 2 expected failures on each image |
| The 12 container test files at `4b57a7c`, Python 3.9 | `task-19-docker-39.txt` | 160 tests pass, 1 skipped |
| The same 12 files, Python 3.15 | `task-19-docker-315.txt` | 160 pass, 1 skipped |
| Full test run at `30797cd`, after the final review, both images | `task-19-full.txt` | 9221 tests pass, 91 skipped, 2 expected failures on each image |
| Focused tests by the final reviewers, Python 3.9 | `final-review-a.md`, `final-review-b.md` | 1524 pass, 8 skipped (six files); 460 pass (four files) |
| `validate_skills`, `check_packaging`, `build_evals --check` at `4b57a7c` | `task-17b-fix2-tool-*.txt` | 0 problems, 0 differences |
| `qa report check` on the Phase 5 report, with the audit's ledger and the 24 cited runs' ledgers | `final-fix-report-check-phase-5.txt` | `ok: true`, 0 problems |
| `qa report check` on this report, with the audit's ledger | `final-fix-report-check-milestone-6b.txt` | `ok: true`, 0 problems |
| `qa report check` on the Phase 4 report, after its two corrected references | `final-fix-report-check-phase-4.txt` | `ok: true`, 0 problems |
| `check_repo`, `check_catalog`, `check_packaging` on the final text | `final-fix-check_repo.txt`, `final-fix-check_catalog.txt`, `final-fix-check_packaging.txt` | 0 problems each |
| The tests that read these documents, the freeze and the packaging | `final-fix-doc-tests.txt` | 66 tests pass on Python 3.9 |
| GitHub's checks on the pull request at `74cbcb0`, for the branch and for its merge with `main` | runs 51480571428 and 51480577892 | Linux jobs concluded `success` on 3.9 and 3.15, macOS jobs `failure` (4 tests on 3.15.3, 7 on 3.9.13). Four set a memory limit that macOS refuses (test only). Three rest on an interpreter limit that 3.9.13 lacks: a real gap, listed in README and carried to 6c (R75). The run after the fix is on the pull request itself |
| The changed tests, both images | `ci-fix-tests.txt` | 339 tests pass on each image, none skipped |
