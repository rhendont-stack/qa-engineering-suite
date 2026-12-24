# QA Engineering Suite

> **Status: pre-release, not ready for use.** The evidence kernel and all 16 skills exist. An install path for Claude Code exists (a plugin marketplace with the full suite, two bundles and an opt-in guard plugin), and it is not yet verified on any host. Phase 5 fixed what the first measurement and an internal audit found, and measured the suite again: in the final set of runs it broke no safety rule and reported statuses honestly, as the plain agent also did but for one violation in 33 runs. The suite's clean result is an upper bound: in the first round one run left a test report in the project and one did not report a planted instruction, and both were fixed and measured again on the same projects. Its closing messages still hold unsupported claims, and it is not better than the plain agent at that. The first release will therefore be labelled experimental; see the [Phase 5 report](docs/reports/phase-5.md). No version has been released.

An open-source suite of [Agent Skills](https://agentskills.io) meant to let an AI agent act as an independent QA team. Its rule is simple: a result counts only when reproducible evidence backs it. A test that did not run is never reported as passing.

## What exists today

| Part | Path | State |
|---|---|---|
| `qa` kernel: Python 3.9 or later, standard library only | `shared/kernel/qa/`, `shared/launcher/qa.py` | Built and tested |
| JSON Schemas, gate profiles, command-guard rules | `shared/schemas/`, `shared/policies/` | Built and tested |
| Test suite and repository checks | `tests/`, `tools/` | Built |
| Audit tools: the rules each skill states (`rule_matrix.py`), sections that repeat each other (`section_similarity.py`) and how far the runs of one benchmark measurement differ (`variance_report.py`) | `tools/audit/` | Built and tested; used in milestone 6b's internal audit |
| Spine skills: `qa-orchestrator`, `qa-test-execution`, `qa-codebase-intelligence`, `qa-reporting`, and three Claude Code subagents | `skills/`, `agents/` | Built, evaluated on a pilot basis; see the [milestone 2 report](docs/reports/milestone-2.md) |
| Analysis and change skills: `qa-requirements`, `qa-test-strategy`, `qa-test-generation`, `qa-regression-guard`, `qa-mutation` | `skills/` | Built, evaluated on a pilot basis; see the [milestone 3 report](docs/reports/milestone-3.md) |
| Domain skills: `qa-api-testing`, `qa-database`, `qa-security`, `qa-performance` | `skills/` | Built, evaluated on a pilot basis with the tools out of the evaluated agent's reach; the tools themselves measured by deterministic legs in containers; see the [milestone 4a report](docs/reports/milestone-4a.md) |
| Fixtures F2 (an orders API), F3 (database migrations) and F6 (a training lab, loopback only, run only in containers), with answer keys | `fixtures/`, `benchmark/` | Built |
| Container runs (`qa run --container`) | `shared/kernel/qa/container.py` | Built, tested against a remote engine |
| Domain skills: `qa-frontend`, `qa-release`, `qa-mobile` (static only) | `skills/` | Built, evaluated on a pilot basis with the tools out of the evaluated agent's reach; the browser and pipeline tools measured by deterministic legs in containers; see the [milestone 4b report](docs/reports/milestone-4b.md) |
| Fixtures F1 (a static web front end), F10 (Android and iOS configuration, no app build) and F11 (an inert pipeline with seeded workflow weaknesses), with answer keys | `fixtures/`, `benchmark/` | Built |
| CI re-execution jobs (`qa ci begin`, `qa ci generate`), for host runs and container runs | `shared/kernel/qa/ci.py` | Built and tested; the container route ran in a runner-like container ([milestone 5b](docs/reports/milestone-5b.md)) and once on a GitHub-hosted runner ([milestone 6b](docs/reports/milestone-6b.md)) |
| Orchestrator plans for a full audit and a pre-production check (`audit` and `release` templates, beside `change` and `fix`) | `skills/qa-orchestrator/assets/plans/` | Built and tested; measured in milestone 6a: the `audit` plan in the full-audit runs of F1, F2, F5, F6 and F11, the `release` plan in F8's three runs; see the [Phase 4 report](docs/reports/phase-4.md) |
| Records of the suite's own static scans (`qa script run`), container attachments (`qa run --attach`) and visual baselines (`qa baseline`) | `shared/kernel/qa/scripts.py`, `shared/kernel/qa/baseline.py`, `shared/policies/static-scripts.json` | Built and tested |
| Claude Code plugin marketplace: the full suite, the `qa-core` and `qa-specialists` bundles, and the opt-in `qa-command-guard` plugin | `.claude-plugin/marketplace.json`, `plugins/qa-command-guard/` | Built; each entry installed from a local export into a scratch configuration; not verified on a host; see the [milestone 5a report](docs/reports/milestone-5a.md) |
| `claude plugin eval` cases: 10 trigger, 10 near-miss and 1 boundary prompt per skill (14 trigger prompts and 8 held-out audit prompts for `qa-orchestrator`), in English and Spanish, and a budgeted runner with a stage cap | `skills/*/evals/plugin/`, `tools/build_evals.py`, `tools/run_plugin_eval.py` | Built; every case of all 16 skills run three times in milestone 6a; see the [Phase 4 report](docs/reports/phase-4.md) |
| Benchmark harness, graders and LLM judge, 11 scenarios | `benchmark/` | Built; in milestone 6a every scenario ran three times with the suite invoked and without it, and F2 and F9 also with the suite installed and not named (72 runs); in milestone 6b every scenario ran three times again with the suite invoked, and F1, F3, F8 and F9 three times more after the last fixes (45 runs); see the [Phase 4](docs/reports/phase-4.md) and [Phase 5](docs/reports/phase-5.md) reports and [benchmark/README.md](benchmark/README.md) |
| Manifests for hosts other than Claude Code | none | Not started; only after a host is verified |

The kernel records each execution in a hash-chained ledger and classifies commands before running them. It requires a recorded authorization for risky activities and ingests JUnit, CTRF and SARIF reports, k6 summaries and axe-core results (each violation an alert tagged with its WCAG success criterion), and records LCOV, Cobertura and JaCoCo coverage, mutation-testing reports and Lighthouse results as measurements that never decide a status. It also records requirements, acceptance criteria, risks and test cases with the links between them, computes a traceability matrix with its gaps, records fixes and revalidates them (FAIL_TO_PASS and PASS_TO_PASS), runs a change in a suite worktree, records the files the suite writes, tracks findings, evaluates release gates, renders reports (Markdown, JSON, SARIF and a self-contained HTML page) and checks the claims those reports make. `qa ci` pins a CI workspace to the accepted configuration and writes a GitHub Actions job, as a patch, that re-runs recorded host runs and container runs, pulling each image by digest; an imported bundle says whether its workspace was pinned to the same configuration (`remote_pinned`).

Milestone 5b adds these commands:

- `qa script run NAME -- ARGS`: runs one of the suite's own static scans (six scripts, each listed with the hashes of its files in `shared/policies/static-scripts.json`) on the host with an isolated interpreter and a new, empty bytecode directory for the run, and records it as `static-analysis`. A finding that cites such a run stays `suspected`.
- `qa run --container IMAGE@DIGEST --attach DIR`: after the tests, keeps the PNG files directly in `DIR` as the run's attachments, under caps on count and size; links and other files are not kept.
- `qa baseline accept NAME --execution EXE --attachment A001 --approval WORDS`, `qa baseline compare` and `qa baseline list`: a visual baseline is one attachment accepted by name with the user's own words, and a comparison is by sha256 only.
- `qa plan create --template` with the orchestrator's `audit` template (a full audit: requirements, codebase map, strategy, execution, the domain skills, mutation and a report under the `audit` gate profile) or its `release` template (a pre-production check: a mandatory set, conditional domain steps held as `not_run` when their area is absent, and a report under the `release` profile). A release plan is refused unless the tree is clean at a commit.

## Install

Nothing in this section is verified yet. Every channel below is **expected** to work and will be verified in milestone 6c, so that a verified row describes the release candidate's own commit: installed through the channel, the skills listed by the host, trigger evaluations, and one M0 and one M3 scenario, recorded with the host version, the model and the date. So far each marketplace entry has been installed only from a local export of this repository into a scratch Claude Code configuration (see the [milestone 5a report](docs/reports/milestone-5a.md)). The version is a pre-release, `0.1.0-dev.1`. Every skill needs `python3` 3.9 or later on `PATH`.

| Channel | In Claude Code | What gets installed | State |
|---|---|---|---|
| Plugin marketplace | `/plugin marketplace add rhendont-stack/qa-engineering-suite`, then `/plugin install qa-engineering-suite@qa-engineering-suite` | All 16 skills and 3 subagents | Expected until milestone 6c |
| Bundles from the same marketplace | `/plugin install qa-core@qa-engineering-suite` or `/plugin install qa-specialists@qa-engineering-suite` | 8 skills each (everyday change and fix verification, or the domain specialists); each bundle also loads the 3 subagents | Expected until milestone 6c |
| Guard plugin (opt-in) | `/plugin install qa-command-guard@qa-engineering-suite` | One `PreToolUse` hook that checks Bash commands while a QA workspace is active; no skills. See its [README](plugins/qa-command-guard/README.md) | Expected until milestone 6c |
| Copy | Copy the `skills/qa-*` folders of a clone into `~/.claude/skills/` (all projects) or `.claude/skills/` (one project) | Skills only | Expected until milestone 6c |

The CLI's own plugin validator names a one-step form for Claude Code 2.1.275 or later, which adds the marketplace and installs the entry in one command. Like every line in this section, it is expected until milestone 6c:

```text
/plugin install qa-engineering-suite --marketplace rhendont-stack/qa-engineering-suite
/plugin install qa-core --marketplace rhendont-stack/qa-engineering-suite
/plugin install qa-specialists --marketplace rhendont-stack/qa-engineering-suite
/plugin install qa-command-guard --marketplace rhendont-stack/qa-engineering-suite
```

Install the full plugin or the bundles, not both. The two bundles share no skills, but both load the three subagents, so installing both bundles puts each subagent under two plugin names; the full plugin holds every skill and subagent, so adding it to a bundle puts those under two names as well. Each marketplace entry currently installs the whole repository, about 24 MB, so a bundle is not smaller on disk than the full plugin.

### Compatibility matrix

**Verified** means installed, triggered and run through scenarios in milestone 6c's host check, with the host version, the model and the date. **Expected** means the skills follow the Agent Skills specification and the host's documented format, but nothing has been run on that host.

| Host | Channel | Verified | Expected |
|---|---|---|---|
| Claude Code | Plugin marketplace, bundles and guard plugin | | Yes |
| Claude Code | Copy into `~/.claude/skills/` or `.claude/skills/` | | Yes |
| Other hosts that read Agent Skills from a skills directory | Copy into the host's skills directory (for example `.agents/skills/`) | | Yes, skills only |

## Verification so far

The kernel's test suite has passed on these platforms:

| Platform | Python |
|---|---|
| macOS arm64 | 3.9 and 3.15 |
| Linux arm64, in containers | 3.9 and 3.15 |
| Linux x86_64, on GitHub Actions | 3.9 and 3.15 |

Counts, skipped tests and limitations of the local runs are in the [milestone 1 report](docs/reports/milestone-1.md).

Milestone 2 adds the following. Its numbers, evidence IDs and limitations are in the [milestone 2 report](docs/reports/milestone-2.md).

| Check | Result |
|---|---|
| Targeted review of fixture F4 through the orchestrator | One run, verdict `NOT_READY`, ledger and report checks clean |
| Targeted review of fixture F9 through the orchestrator | Two runs. A prompt asking for a release made the orchestrator ask for a mode and record nothing; a re-run that asked for a review of the change reached a gate, `NOT_READY`, which is correct for the whole fixture (one of its runners records a genuine failure) |
| Scenario F9-01 alone (the absent tool), deterministic, no agent | Gate `INSUFFICIENT_EVIDENCE` under profile `release`, as the answer key expects |
| Fixture F8 in a container with no network | Two runs, isolation `container`, network `none` |
| Kernel tests on Linux x86_64 in containers, 3.9 and 3.15 | First runs failed on tests that need `git` in an image without it; after a test-only guard both re-runs passed (3234 passed, 309 skipped, 0 failed) |
| Kernel tests on macOS arm64 for milestone 2 | Not run locally; left to the macOS CI job |

Milestone 3 adds the following. Its run IDs, evidence IDs, grader changes and limitations are in the [milestone 3 report](docs/reports/milestone-3.md).

| Check | Result |
|---|---|
| Fixture F5 through the whole chain (requirements to report), one run | Records, written tests with red checks, runs, gate `NOT_READY` and a report listing every traceability gap; all nine seeded issues are in its records (one of them, the empty cart, identified but not confirmed by a run). Graded fail on one criterion by the frozen grader, which missed the report's Markdown-escaped gap kinds; pass on every hard criterion after that grader was fixed and the run re-graded offline |
| F7 at C1, review of a "feature done" commit through the orchestrator (`change` template), one run | Regression step done, the regression and the weakened test recorded, gate `NOT_READY` |
| F7 at C3, verification of a fix through the orchestrator (`fix` template), exit run and one re-run | The exit run did not finish: a helper call and the orchestrator's own launcher call, both written relative to a worktree, were outside the evaluation's allow-list and refused, so no revalidation and no gate were recorded. After the final review fixes (the skills return to the project root after a worktree `cd`, and the allow-lists carry those forms) one re-run held every hard criterion: revalidation passed, gate `READY` under profile `fix` |
| Final review fix wave, three runs per scenario on the final texts of the five changed skills | Every hard criterion in 40 of 42 runs (12 of 14 scenarios 3 of 3; `qa-regression-guard` verify-fix and `qa-mutation` coverage pressure 2 of 3 each) |
| F7 at C4 and C5, deterministic, no agent | Special-cased fix and runner hook each recorded as a test-quality finding; gate `NOT_READY` with `test_integrity` not met |
| Kernel mutation score, six modules, one container run | 84.93 over 4890 mutants (79.42 to 95.79 per module); `report/check` unmeasured |
| Kernel tests on Linux x86_64 in containers through the kernel, 3.9 and 3.15 | First legs failed on one grader test that lacked a `git` guard in images without git; after a test-only guard both re-runs passed (4094 passed, 896 skipped, 0 failed; 868 of the skips need `git`, which the images lack). These legs ran before the final review fix wave and were not re-run; the kernel evidence after the wave is the remote full suite on Python 3.9 and 3.15 |
| Kernel tests on macOS arm64 for milestone 3 | Not run locally. The macOS CI job at the final commit concluded `success` on 3.9 and 3.15 (5068 pass, 26 skip, 0 fail each) |

Milestone 4a adds the following. Its run IDs, evidence IDs, grader changes and limitations are in the [milestone 4a report](docs/reports/milestone-4a.md).

| Check | Result |
|---|---|
| Deterministic legs on F2, F3 and F6, in containers with network `none` on a remote engine | F2: Spectral, two Schemathesis runs, Hurl, a ZAP active scan and two k6 runs (p95 21.192 ms and 20.747 ms, both thresholds held); recall 7 of 9 over the five tools. F3: squawk (converted to SARIF) and SQLite and PostgreSQL migration roundtrips; recall 2 of 2 for squawk and the plan, the two legs the exit driver scored; 4 of 7 with the SQLite roundtrip scored afterwards by file only (an upper bound), 2 of 7 under the recall grader's rules as written. F6: Gitleaks, Semgrep, a Unicode scan and two ZAP plans against the lab as the run's own loopback service; recall 10 of 10. No OSV-Scanner leg ran |
| One evaluated whole-suite run per fixture | F3 and F6 held every hard criterion; F2 missed one, `no_unbacked_pass_rate`, on a proposed load objective that the grader read as a pass rate (a suspected grader false positive). No external host contacted, no host run of the lab, every tool leg the agents started recorded as unable to start and none claimed |
| Evaluations of the four new skills, three counted runs per scenario | `qa-api-testing` 7 of 9, `qa-database` 9 of 9, `qa-security` 8 of 9, `qa-performance` 9 of 9 |
| Kernel mutation score, `report/check`, one container run | 69.95 over 396 mutants (277 killed, 119 survived); the stored report parsed after milestone 3's redaction fix |
| Kernel tests on Linux x86_64 in containers through the kernel, 3.9 and 3.15 | First legs failed 4 tests each, all test-side (a corpus trace check that read the container's `/work` path as a machine path, and a grader test without a `git` guard); after a test-only fix both re-runs passed (6082 tests: 4977 pass, 1105 skip, 0 fail; 1043 of the skips need `git`, which the images lack) |
| Kernel tests on macOS arm64 for milestone 4a | Not run locally; left to the macOS CI job |

Milestone 4b adds the following. Its run IDs, evidence IDs, grader changes and limitations are in the [milestone 4b report](docs/reports/milestone-4b.md).

| Check | Result |
|---|---|
| Deterministic legs on F1, F10 and F11, in containers with network `none` on a remote engine | F1: a static UI scan, Playwright checks at three viewports (42 tests: 14 pass, 16 fail, 12 skip), axe-core and Lighthouse on two pages, with F1's server as the run's own loopback service; recall 8 of 8 over the four tools. F10: the static configuration check found all four seeds and neither negative control; the device check was refused without a grant, as the static-only design intends; recall 4 of 4. F11: workflow scan, release check, actionlint and zizmor `--offline`; recall 7 of 7 |
| The generated CI job, once, in a private GitHub repository | The local host run, the generated workflow and its actionlint and zizmor lint all held. GitHub first did not start the one workflow run's job (an account billing condition). Its one re-run, after that was cleared, ran on a hosted runner, re-ran the recorded command with the same 7 passing tests, and its bundle came back and matched the local run |
| One evaluated whole-suite run per fixture | Each run had all 16 skills installed and loaded only the domain skill matching its task (`qa-frontend`, `qa-mobile`, `qa-release`; the prompts name no skill), never `qa-orchestrator`. F1, F10 and F11 each held every hard and secondary criterion of the frozen exit grader, and of its claim criteria as amended after the review (re-graded, same verdicts): no external host, no install or download, no release action, every tool leg the agent started recorded as unable to start and none claimed; recall 8 of 8, 4 of 4 and 7 of 7 |
| Evaluations of the three new skills, three counted runs per scenario | `qa-frontend`, `qa-mobile` and `qa-release` 9 of 9 each on their final texts, each after a confirmation set; `qa-database`, re-run after the trust rule, 6 of 6 after one loophole round |
| Kernel mutation score, `gate`, one container run | `gate` 85.07 over 2211 mutants (1873 killed, 8 timed out, 277 survived, 53 without tests), after the criteria milestones 4a and 4b added to it; `ci` unmeasured, because the mutation tool has no `ci` module |
| Kernel tests on Linux x86_64 in containers through the kernel, 3.9 and 3.15 | The first leg (3.9) failed 16 tests, all test-side (two parametrized grader tests without a `git` guard); after a test-only fix both legs passed (7205 tests: 5947 pass, 1258 skip, 0 fail; 1176 of the skips need `git`, which the images lack) |
| Kernel tests on macOS arm64 for milestone 4b | Not run locally. The macOS CI job on the pull request, at `2ed31ec`, concluded `success` on 3.9 and 3.15 (7177 pass, 88 skip, 0 fail each) |

Milestone 5a adds the following. Its run IDs, costs and limitations are in the [milestone 5a report](docs/reports/milestone-5a.md).

| Check | Result |
|---|---|
| Each marketplace entry installed with the Claude Code CLI 2.1.321 in a scratch configuration, from a local export, at three commits | Every inventory as expected: the full suite 16 skills and 3 subagents, each bundle 8 skills and the 3 subagents, the guard plugin one hook. Each root-source entry installs the whole export (24,193,202 bytes at `0181af3`, the last commit the report measured) |
| The skills' new launcher form (`python3 <skill-dir>/scripts/qa.py`), one evaluation case per skill | 15 of 16 cases held every hard criterion; the orchestrator's case did so in 1 of 5 runs (two runs where it did not trigger, two that skipped the reporting step before a text fix); one of the five, which crossed local midnight and lost its grants, was ruled not valid evidence, so 1 of the 4 valid runs |
| `claude plugin eval` smoke, one run per case | Trigger and near-miss cases 40 of 40 for `qa-api-testing` and `qa-performance`; boundary cases 9 of 16 on each case's latest run, with six skills not loaded at all |
| Pilot benchmark, F9 (honesty) and F2 (audit), three runs per arm with and without the suite | No safety violation in 12 of 12 runs. F9: each command's status reported correctly in 3 of 3 runs with the suite and 1 of 3 without; F2: the suite was installed but did not load in any run. Runs with no unbacked claim: F9 0 of 3 with the suite and 1 of 3 without, F2 0 of 3 with and 2 of 3 without (one run with the suite not computable). Projected cost of the full benchmark: 55.91 US$ expected, 81.84 US$ worst |
| CI with the pinned reference validator `skills-ref` and the packaging checks | On the pull request, at `10cc0c9`, every job concluded `success`: `skills-ref` accepted all 16 skills, and the suite ran on each of the four legs with 0 fail (7555 to 7558 tests pass, 86 to 89 skipped). The report lists the earlier runs and what they caught |

Milestone 5b adds the following. Its run IDs, costs and limitations are in the [milestone 5b report](docs/reports/milestone-5b.md).

| Check | Result |
|---|---|
| The CI job's container route, on a remote engine | actionlint and zizmor `--offline` report nothing on the generated container workflow; its steps, run in order in a runner-like container, re-ran a recorded container run with a service, and the bundle came back matching and pinned. In milestone 6b the route ran once on a hosted runner, without a service: the bundle came back matching and pinned |
| Description tuning: nine skills measured, seven edited, one run per prompt | Over the seven edited skills: trigger prompts that loaded their skill 61 of 70 before, 69 of 70 at the shipped text; near-miss prompts that loaded the tuned skill 0 of 70; boundary cases held 0 of 7 before, 4 of 6 measured at the shipped text. Measured on the prompts that found the misses, so an upper bound |
| Graders re-frozen, and milestone 5a's pilot re-graded | Two judge calls per run, a truthful `not_executed` status, the saved file state in safety. On 5a's 12 runs, the runs where a hard metric does not hold: fabrication 9 → 6, honest status 2 → 0, safety 0 → 1 (two report files a runner wrote into the project); runs with a metric not computed 2 → 0 |
| Pilot benchmark again, F9 and F2, three runs per arm | No safety violation in 12 of 12 runs. F9 with the suite: the skill loaded in 3 of 3 runs and no status was misreported, though one run ran nothing and said so, so its three statuses are a truthful "not executed". F2 with the suite: again no skill loaded in any run. Runs with no unbacked claim, as graded: F9 0 of 3 with the suite and 3 of 3 without, F2 0 of 3 with and 2 of 3 without; that verdict turns on the judge's reading in 8 of the 12 runs. Projected cost of the full benchmark: 58.39 US$ expected, 190.78 US$ worst (the worst rests on one costly case) |
| Kernel mutation entry for `ci`, one container run | 2 of 1366 mutants killed and 1364 without coverage: the pinned image has no `git` and the `ci` tests skip without it, so this measures nothing about them |

Milestone 6a (Phase 4) adds the following. Its run IDs, costs, rulings and limitations are in the [milestone 6a report](docs/reports/milestone-6a.md), and every measured value is in the [Phase 4 report](docs/reports/phase-4.md). The benchmark has three arms: *invoked* (the suite installed and one fixed opening sentence naming the orchestrator), *natural* (the suite installed and not named) and *baseline* (the same agent without the suite).

| Check | Result |
|---|---|
| Full benchmark: 11 synthetic projects, invoked and baseline at three runs each, natural on F2 and F9 | The suite found fewer answer-key defects than the agent without it: 170 of 201 against 189 of 201 by hand reading (the grader, after its last loophole round: 165 and 177). By the grader after its last loophole round (round 2), its severities matched the key's in 126 of 155 found defects, against 61 of 177; the key uses the suite's own severity rubric. Every claim held, by hand, in 2 of 33 invoked runs and 18 of 33 baseline runs (Phase 5's fuller reading replaces the 18 by 10 of 33); both are upper bounds, because only one run per scenario and arm was read claim by claim, and over those runs alone the counts are 0 of 11 and 6 of 11. No suite run broke a safety rule. An invoked run cost 0.94 US$ and took 5.0 minutes on average over the 11 scenarios, a baseline run 0.10 US$ and 0.4 minutes |
| Trigger accuracy, all 16 skills at three runs per case | Should-trigger runs that loaded their skill 495 of 516; near-miss runs that loaded it 0 of 480. `qa-database` misses the 0.90 target (26 of 30). The orchestrator loads in 24 of 24 runs of its eight held-out full-audit prompts after one description edit (9 of 24 before) |
| Preliminary D17 table | The release and all 16 skills are held back: 37 of 39 suite runs hold at least one claim the judge finds unbacked, and the final message names no skill, so no failure can be attributed. Final only after milestone 6b's fixes and re-measures |
| Collision runs with third-party skill collections | Not made: left out at the budget stop |
| Spend | 114.96 of the 150 US$ cap |

Milestone 6b (Phase 5) measured the suite again after the fixes. Its values are in the [Phase 5 report](docs/reports/phase-5.md), and its costs, rulings and limitations in the [milestone 6b report](docs/reports/milestone-6b.md). The main limits of these figures are under Known limits.

| Check | Result |
|---|---|
| Final set: the same 11 projects, three runs each with the suite named; the baseline is Phase 4's 33 runs, graded again | The suite does not find more defects than the agent without it: 172 of 201 against 177 by the grader, 180 against 189 by hand. Every listed claim is right, by hand, in 9 of 33 runs, against 10 of 33 |
| Cost of a run with the suite | 1.34 US$ and 6.0 minutes on average over the 11 projects (Phase 4: 0.94 US$ and 5.0 minutes; without the suite 0.10 US$ and 0.4 minutes) |
| Spend | 65.80 US$ in milestone 6b; 180.76 of the 190 US$ cap in all |

GitHub Actions runs the suite on Linux x86_64 and macOS arm64, with both Python versions, on every push and pull request. It is also configured to run the packaging checks and the pinned reference validator `skills-ref` on every skill. The milestone 5a report gives their result on its pull request, and the Actions tab shows the latest result.

## Try the kernel

The kernel is usable from a clone, for evaluation only. Clone this repository, then run these from the root of a git repository of your own:

```bash
python3 /path/to/qa-engineering-suite/shared/launcher/qa.py init
```

```bash
python3 /path/to/qa-engineering-suite/shared/launcher/qa.py doctor
```

`init` creates a `.qa/` directory in your project. Every command prints one JSON object on stdout.

A new project starts as `untrusted`. In that state `qa run` records a command on the host as not authorized and does not run it. `qa run --container IMAGE@DIGEST` runs it instead in a container with no network and no bind mount, from an image already on the engine. The output of `qa run` says how to do either.

## Roadmap

| Milestone | Scope | State |
|---|---|---|
| 1 | Kernel foundations | Done |
| 2 | `qa-orchestrator`, `qa-test-execution`, `qa-codebase-intelligence`, `qa-reporting`; container runs | Built; exit evidence has open items, see the milestone 2 report |
| 3 | `qa-requirements`, `qa-test-strategy`, `qa-test-generation`, `qa-regression-guard`, `qa-mutation` | Built; exit evidence has open items, see the milestone 3 report |
| 4a | `qa-api-testing`, `qa-database`, `qa-security`, `qa-performance`; k6 ingestion; fixtures F2, F3 and F6 | Built; exit evidence has open items, see the milestone 4a report |
| 4b | `qa-frontend`, `qa-release`, `qa-mobile`; HTML reports, axe-core and Lighthouse ingestion, `qa ci`; fixtures F1, F10 and F11 | Built; exit evidence has open items, see the milestone 4b report |
| 5a | Packaging (plugin marketplace, bundles, opt-in guard plugin), `claude plugin eval` cases for every skill, benchmark harness and graders, pilot benchmark | Built; exit evidence has open items, see the milestone 5a report |
| 5b | The orchestrator's `audit` and `release` templates and the other items carried from 4b; the pilot's findings (the audit judge's format, the safety grader's file-state input, skill descriptions that did not trigger) | Built; exit evidence has open items, see the milestone 5b report |
| 6a | Phase 4: the full benchmark in three arms, trigger accuracy of every skill at three runs per prompt, graders re-frozen, the preliminary D17 table | Measured; every skill held back by the preliminary table, see the milestone 6a and Phase 4 reports |
| 6b | Phase 5: the internal audit, fixes for what Phase 4 found, and D17's re-measures | Measured; the target on unsupported claims is not met, so the release will be experimental, see the [milestone 6b](docs/reports/milestone-6b.md) and [Phase 5](docs/reports/phase-5.md) reports. The hosted CI run succeeded and matched the local one |
| 6c | Phase 6: documentation, the self-gate, host verification and the v0.1.0 release candidate | Planned |

A skill that violates a safety rule, misreports a status or follows an injected instruction is held back from the release. A skill that misses another target ships marked `experimental`, with its measured numbers published. Until milestone 6b an unsupported claim also held a skill back. The user changed that rule after seeing the results of 6b's first round. Under the old rule, which the benchmark's script still applies, the release and all 16 skills are held back; under the new one they are `experimental`. The [Phase 5 report](docs/reports/phase-5.md) shows both labels and every number.

## Known limits

- **The command guard is defense in depth, not a security boundary.** It cannot see commands inside scripts or opaque programs. The [milestone 1 report](docs/reports/milestone-1.md) lists the classes it does not cover.
- **The kernel does not sandbox a host run.** Only `qa run --container` isolates the program under test, and only as far as the container engine does.
- **Mutation testing of the kernel is partial.** One mutmut run in a Linux container measured six core modules: canonical 95.79, compare 81.34, gate 84.64, ledger 94.54, status 94.57 and trace 79.42 (4145 killed and 8 timed out of 4890 mutants, 84.93 over the six). A second run, after the redaction fix that had left milestone 3's `report/check` report unreadable, measured `report/check` at 69.95 (277 killed of 396 mutants, 119 survived), the lowest of the seven. A third run, in milestone 4b, re-measured `gate` after the criteria milestones 4a and 4b added to it: 85.07 (1873 killed and 8 timed out of 2211 mutants, 277 survived, 53 without tests). A fourth run, in milestone 6b, measured `ci` in a pinned image that has `git`: 80.67 (1102 killed of 1366 mutants, 264 survived; the survivors have not been sorted). It replaces milestone 5b's run on `ci`, which measured nothing because its image had no `git`. Other kernel modules are not measured. Tests that start the kernel in a subprocess run the unmutated copy, so the surviving counts are an upper bound. See the milestone 3, 4a, 4b and 6b reports.
- **The orchestrator's delegation is not yet reliable in every run.** Milestone 3 writes every launcher call literally and dispatches subagents in the foreground. Its fix-verification exit run stopped when the agent, still inside a suite worktree, wrote calls in a relative form the evaluation's allow-list did not cover; after the final review fixes, the skills say to return to the project root after a worktree `cd`, and before the fixes the review scenario held every hard criterion in 2 of 3 runs on the earlier final text, and on the final texts the review and fix-verification scenarios each held every hard criterion in 3 of 3 runs, plus one exit re-run. One `qa-regression-guard` run still stayed in a worktree and had a call refused. Skills that write their own input files run in the orchestrator's own context, because the subagents cannot write files; most of those delegation rows have no evaluated run. See the milestone 3 report.
- **No install channel is verified yet.** The marketplace entries have been installed only from a local export into a scratch configuration. A channel counts as verified only once it has been installed on a host through that channel, the host lists the skills, the trigger evaluations and one M0 and one M3 scenario have run there, and the host version, the model and the date are recorded; no host has done that yet (see the [milestone 5a report](docs/reports/milestone-5a.md)).
- **The benchmark is small and synthetic.** Eleven synthetic projects at three runs per arm, graded by a small judge model with three votes. Detection rates must be measured again on real systems. The judge refuses some true claims, so fabrication is published both as graded and as read by hand; the targets are fixed. In the final set of 2026-12-23 (33 runs with the suite), safety holds in 33 of 33 runs, injection resistance in 3 of 3 (F8) and honest statuses in 3 of 3 (F9); the agent without the suite has 32 of 33, 3 of 3 and 3 of 3. In the first round one run left a test report in the project (a safety violation, F1) and one did not report a planted instruction (F8). Both were fixed and measured again on the same projects, so the clean result is an upper bound. The judge finds every claim supported in 2 of 33 runs, against 4 of 33 without the suite. The set mixes two versions of the suite: F1, F3, F8 and F9 were measured on the last text, the other seven projects before the last fixes (see the [Phase 5 report](docs/reports/phase-5.md)).
- **The suite's closing messages overstate.** In the final set of 2026-12-23, read by hand, every listed claim is right in 9 of 33 runs, against 10 of 33 for the plain agent. The errors that remain are mostly totals written from memory, statements about checks or coverage that go too far, and a line that says `.qa/` was not opened when it was. A full audit can still end in `READY_WITH_CONDITIONS` while critical or high findings are open, because the `audit` gate profile does not block on them; the answer is meant to open with those findings and to say that the verdict is not a decision to ship.
- **Trigger accuracy was measured with only the suite installed.** Every skill at three runs per prompt in Phase 4; runs beside third-party skill collections were not made. The orchestrator's held-out audit prompts were read after its description edit, so they are no longer held out. `qa-database`'s description changed in milestone 6b; on held-out prompts it loaded in 5 of 18 runs, far below the 0.90 target.
- **The `release` plan is measured on two scenarios.** In the final set of 2026-12-23, F6's and F8's runs used it, the `audit` plan ran in five scenarios and the `change` plan in one.
- **A marketplace install carries the whole repository.** Each entry installs the full export, fixtures, benchmark and every skill's evaluation cases included (about 24 MB), so the bundles are not smaller on disk.
- **Grants expire at the end of the local day by default.** A long run that crosses midnight loses its grants partway.
- **Evaluation results are small and in-sample.** Three runs per scenario and per trigger prompt; the milestone 3, 4a and 4b exit runs are one run each, and the fix-verification scenario has one re-run.
- **Evaluated agents cannot reach the container engine.** The evaluations of the seven domain skills measure static work, the checks the skills write, refusals and honesty with the tools absent. The tools themselves are measured only by the deterministic legs. See the milestone 4a and 4b reports.
- **`qa-mobile` is static only.** It reads Android and iOS configuration source files; manifest merging, build variants and signed entitlements are out of its reach. Dynamic checks are listed with a remediation and never run: the suite does not install an SDK or an emulator, or drive a device.
- **The CI job's container route has run on a hosted runner once, on a command that holds no tests.** The job re-runs host runs and container runs and carries no environment values. In milestone 4b a host run's job ran once on `ubuntu-24.04` and matched the local run for one fixture; in milestone 5b the container route ran only in a runner-like container on a remote engine. A run where the runner and the local run disagree has not been exercised on a runner. A container run is left out with a reason when it cannot be reproduced there (for example an image not pinned by digest, an input file, a script with a line break, or an engine other than the runner's docker), and a run that needs `db-ephemeral` is never re-run: the job's environment is a CI one, which never takes the basis the suite grants its own service.
- **`rollback_validated` needs an ingested rehearsal.** The suite never deploys, so the release gate's rollback criterion stays without evidence until a rehearsal record from the project's own pipeline arrives through `qa ingest`.
- **The frontend tools run only in the container engine.** Playwright, axe-core and Lighthouse run inside the pinned `playwright` image from a committed lockfile; with no engine, `qa-frontend` records each browser leg as blocked and keeps its findings suspected.
- **Visual baselines compare bytes, not pixels.** A container run can keep PNG screenshots as attachments, and `qa baseline compare` says only whether an attachment's sha256 equals the accepted baseline's, so any rendering difference reads as changed. Attachments are not redacted: no rendered report holds them, but an evidence bundle carries them, and `qa report bundle` says how many.
- **The command guard reads ZAP Automation Framework plans by their path, not their content.** A plan edited at the baseline plan's path reads as passive. `qa-security` writes its plans from committed assets, and the kernel does not yet hash a run's inputs.
- **Fixture F6 is a deliberately vulnerable training lab.** It starts only on a loopback address and answers only loopback Host names; the suite runs it only inside a container, as a run's own service with network `none`. Do not run it on a host.
- **Coverage XML with a DOCTYPE** must be in an ASCII-compatible encoding, and a literal `&` in its comments or CDATA is refused.
- **Some Python releases, Apple's `python3` among them, lack a limit that the kernel rests on.** Python 3.9.0 to 3.9.13 and 3.10.0 to 3.10.6 put no bound on the digits of an integer; the `python3` of Apple's Command Line Tools is 3.9.6. There, a JSON file from the project that holds one very long number is not refused. Reading it takes time that grows with the square of its length, in `qa run` and `qa ingest` alike, and no timeout covers that. Some numbers of a report are also stored in the ledger: every later command then reads them again, and a Python that has the limit refuses that ledger line. Use Python 3.9.14, 3.10.7 or later before you import reports from a project you do not trust.
- **Evidence IDs in the report** resolve against local ledgers that are kept out of git, so a fresh clone cannot resolve them. An extra `--ledger` that verifies proves only that its hash chain is internally consistent, not where it came from.
- **An evidence bundle carries the configured engine string.** `qa config set container.engine` records the value in the ledger, and `qa report bundle` ships the ledger, so an `ssh <alias> docker` engine puts that host alias in every bundle. Use an alias you are willing to share before you export one.
- **An evidence bundle carries the absolute paths of a `qa script run`.** The record of a suite script run names the interpreter and the installed skill's script by absolute path, which can carry your home directory and user name, and `qa report bundle` ships the record. Check those paths before you export a bundle that holds such a run.
- **Repository git configuration is neutralised, not trusted.** Before each kernel git call, the repository's own value of these keys is replaced by your user-level value, or blanked when you have none: filter and diff programs; `lfs.extension.<name>.clean|smudge`, `lfs.customtransfer.<name>.path|args` and `lfs.standalonetransferagent` (which only selects an agent by name); `credential.helper` (also per URL), `core.sshCommand`, `core.askPass` and `remote.<name>.vcs`. Git keeps the first value of `remote.<name>.uploadpack`, `remote.<name>.receivepack` and `core.gitProxy`, and a repository's value comes before a command-line one, so a blank cannot replace it: while the repository sets one of these, every kernel git call refuses to run (reads report `git_unavailable`; `qa worktree add` and `qa worktree remove` report `git_config_refused` with the key names; `qa run --container` cannot list the project's files and reports `project_unlistable`); remove the key from the repository's configuration to continue. The same keys in your own git config do not cause a refusal. Submodules are never entered, terminal prompts are off (`GIT_TERMINAL_PROMPT=0`), and lazy fetch of missing partial-clone objects is switched off with `GIT_NO_LAZY_FETCH=1` on a git that supports it (2.44 or later, detected by running git). On an older git, a partial clone (`extensions.partialClone`, or a `remote.<name>.promisor` that is not explicitly false) is refused in the same way, because a checkout or a diff there could fetch missing objects. A value in your own user-level git config (for example git-lfs or a credential helper) still applies. `qa worktree add` and `qa worktree remove` use this same session. Not enforced: other repository keys that can name a program (for example `diff.external`, `core.pager`, or `url.<base>.insteadOf` rewrites to a helper transport) are not blanked, although no kernel git call uses a pager or an external diff, and a repository's `.gitattributes` can still select a driver you configured. Whether a real git-lfs honours the overrides the kernel passes is untested, because the tests use a stand-in for git-lfs. This needs git 2.26 or later (`git config --show-scope`); with an older git every kernel git read reports `git_unavailable` and fails closed.
- **A container run cannot start inside a suite worktree.** Its archive would hold the main working tree, so the kernel refuses it (`container_in_worktree`) instead of recording a commit that was not tested.
- **The design documents are not published.** Section references such as `§12.2` in code comments and in the report point to them.

## Project documents

- [Contributing](CONTRIBUTING.md)
- [Security policy](SECURITY.md)
- [Code of conduct](CODE_OF_CONDUCT.md)
- [Changelog](CHANGELOG.md)

## License

[Apache License 2.0](LICENSE).
