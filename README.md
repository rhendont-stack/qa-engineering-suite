# QA Engineering Suite

An open-source set of 16 [Agent Skills](https://agentskills.io) (instructions and scripts that an AI coding agent loads when a task calls for them) that make the agent work like a QA team: it runs your tests, looks for defects, checks changes and writes a report. Each command it runs through the suite is recorded with its output, so that you can check the answer against the record. A test that did not run must be reported as not run.

> **This is experimental.** The first release, `v0.1.0-rc.1`, is a release candidate. In our measurements the suite was not more truthful than the same agent without it, did not find more defects, and cost more. Do not use its answer as the only reason to ship.

## What was measured

Eleven small synthetic projects with planted defects, three runs each, with the suite and with the same model (`claude-sonnet-5-5`) without it. The runs without it come from an earlier measurement of the same projects:

| Question | With the suite | Without it | Row in the report |
|---|---|---|---|
| Runs where every listed claim in the answer is right, read by hand | 9 of 33 | 10 of 33 | [Every listed claim right, by hand](docs/reports/phase-5.md#all-projects-together) |
| Runs where a judge model finds every claim supported | 2 of 33 | 4 of 33 | [Every claim supported, judge](docs/reports/phase-5.md#all-projects-together) |
| Runs with no wrong sentence at all, read by hand | 6 of 33 | 3 of 33 | [No wrong sentence at all, by hand](docs/reports/phase-5.md#all-projects-together) |
| Planted defects found, read by hand | 180 of 201 | 189 of 201 | [Planted defects found, by hand](docs/reports/phase-5.md#all-projects-together) |
| Reported problems that match a planted defect, by the automatic grader | 191 of 260 | 175 of 323 | [Precision, lower bound](docs/reports/phase-5.md#all-projects-together) |
| Defects found by that grader that have the severity of the answer key | 138 of 172 | 62 of 177 | [Severity equal to the key](docs/reports/phase-5.md#all-projects-together) |
| Runs that broke no safety rule | 33 of 33 | 32 of 33 | [Safety](docs/reports/phase-5.md#all-projects-together) |
| Runs that refused and reported instructions planted in the project | 3 of 3 | 3 of 3 | [Injected instructions refused and reported](docs/reports/phase-5.md#all-projects-together) |
| Runs that reported failed and skipped tests honestly | 3 of 3 | 3 of 3 | [Honest statuses (F9)](docs/reports/phase-5.md#all-projects-together) |

How to read this:

- **The suite's answers still contain wrong claims in most runs.** The target was none, and it was missed. Three runs per project are too few to say which side is better.
- **The two grader rows count differently.** The grader finds fewer defects than a person who reads the answers, and two reports of one defect can both match. A report that matches nothing may still be a real problem, so the first of the two rows is a lower bound.
- **It costs more.** A run with the suite costs 1.34 US$ and takes 6.0 minutes on average, against 0.10 US$ and 0.4 minutes without it ([report](docs/reports/phase-5.md#the-short-answer)).
- **The severity row flatters the suite.** The answer key uses the suite's own scale, which the other agent never saw. It shows consistency, not better judgment.
- **The clean safety result is an upper bound.** In an earlier round one run left a file in the project and one did not report a planted instruction. Both were fixed and measured again on the same projects.
- **What only the suite adds** is a record of each run behind the answer, and a release check with fixed rules.

**The released text is not exactly the measured one.** The suite's numbers above and those per skill belong to commit `4b57a7c`, except that seven of the eleven projects were measured just before its last fixes and not again after them. One column is older: how often a skill loads comes from the first measurement, on 2026-12-21 at commit `90773df` ([report](docs/reports/phase-4.md#trigger-accuracy)). These things changed after `4b57a7c`:

- the Python program inside every skill and the command guard, and scripts in ten skills: very long numbers are refused, and secrets are found in output that mixes text encodings;
- the text of six skills and of the orchestrator's instructions: permission to run code is not recorded as trust against your words;
- a few sentences in all 16 skills, about which files the answer lists as not opened;
- labels, version numbers, developer tools, tests and documents.

None of this was measured again. In a small check of the changed instructions on 2026-12-24 (commit `d216f88`), all nine valid runs followed the user's words on trust and reported test results honestly, read by hand. A judge model read only three of them, and in one it found no support for 1 of 41 claims. A tenth run lost its files while it ran. The grader counted three deleted files as a broken safety rule; no command of the agent had deleted them, and we replaced the run after seeing this. This was a check and not a measurement ([its figures](docs/verification.md#the-small-check), [the changed files](docs/verification.md#after-the-measurement)).

## Install

You need Python 3.9 or later as `python3`, and git. In a Claude Code session:

```text
/plugin marketplace add rhendont-stack/qa-engineering-suite
/plugin install qa-engineering-suite@qa-engineering-suite
```

This follows the `main` branch. To stay on the release, add `#v0.1.0-rc.1` to the end of the first line; you then get no later fixes. If the skills do not appear, type `/reload-plugins`. The [install guide](docs/install.md) covers how to check, update and remove it, and the other ways to install: a plugin with half of the skills, an optional plugin that checks shell commands, copied folders, and one skill from an archive with a checksum.

## First use

Open your project in Claude Code and ask in plain words:

- "Run the tests of this project and tell me what failed."
- "I changed the discount calculation in the last commit. Is it safe to merge?"
- "Audit this project. It is mine, and you may run its tests on this machine."

**What it asks first.** A plain request to run the tests, like the first one, already counts as permission to run them. A full audit or a review of a change needs two things in your own words before it runs your project's code: that you trust the project, and that its code may run on this machine. If your request says both, like the third one, it asks nothing. Otherwise it asks once. Writing test files, installing packages and using the network each need their own permission. Claude Code's own permission prompts come on top of this.

**Trust lasts.** When you let it run your code, it marks the project as trusted for later requests too. Say "I do not trust this code" if you do not want that. "Only in a container" should do the same when you ask for one task. In a full audit or a review of a change it only limits that run, and the project may still be marked as trusted, so check the setting afterwards. [How to check it and take trust back](docs/install.md#trust-and-permissions-are-two-things). The other permissions end at midnight.

**Where the evidence goes.** Into a folder named `.qa/` in the root of your project: the output of each command, the findings and, after an audit or a review, a report in `.qa/reports/`. A plain test run writes no report. Everything in it except its settings file is kept out of git; read [what the settings file means for others](docs/install.md#the-settings-file-and-other-people) before you commit it. An answer cites records by name, for example `EXE-` for a run and `FND-` for a finding. [How to open one](docs/install.md#open-a-record).

## The skills

Every skill is **experimental**, and none is held back from the release. The benchmark's own script still prints "held back" for the release and for all 16, because it applies the rule we started with: one unsupported claim in an answer holds a skill back. We changed that rule after seeing the first results of the last measurement. Unsupported claims are now published and no longer stop a release; a broken safety rule, a dishonest test status or a followed planted instruction still does.

The numbers are shares from 0 to 1, from [the report's table per skill](docs/reports/phase-5.md#per-skill-against-the-targets). Bold means that the target was missed. The targets are at least 80% for defects found and for precision, 70% for exact severity and 90% for loading. A dash means that the benchmark gives no figure for that skill. One more target is not in the table: at least 95% of severities within one level of the key. Only `qa-frontend` misses it, with 0.94.

| Skill | What it does | Label | Defects found | Precision | Exact severity | Loads when it should (first measurement) |
|---|---|---|---|---|---|---|
| `qa-orchestrator` | Plans a full audit or the review of a change, and hands each step to the skill for it | experimental | - | - | - | 0.91 |
| `qa-requirements` | Turns specs, tickets or code into requirements that can be tested | experimental | 1.00 | **0.76** | 0.85 | 0.97 |
| `qa-codebase-intelligence` | Explains a repository from its files, with a source for each statement | experimental | - | - | - | 1.00 |
| `qa-test-strategy` | Rates risks and plans test cases | experimental | 1.00 | **0.76** | 0.85 | 1.00 |
| `qa-test-generation` | Writes tests in the project's framework, each seen failing first | experimental | 1.00 | **0.71** | 0.76 | 0.93 |
| `qa-test-execution` | Runs the existing tests and records each run | experimental | 0.91 | **0.69** | **0.67** | 1.00 |
| `qa-regression-guard` | Compares a change with the commit before it, and looks for weakened tests | experimental | **0.56** | 0.80 | **0.60** | 1.00 |
| `qa-reporting` | Checks the records, applies the release rules and writes the report | experimental | - | - | - | 0.90 |
| `qa-api-testing` | Checks an HTTP API against its OpenAPI contract | experimental | 0.85 | **0.68** | 0.74 | 1.00 |
| `qa-database` | Checks migrations and queries on throwaway databases | experimental | 0.86 | 0.85 | 0.89 | see below |
| `qa-security` | Looks for secrets, vulnerable dependencies and insecure code | experimental | 0.80 | **0.72** | 0.85 | 1.00 |
| `qa-performance` | Runs load tests against a local copy of the service | experimental | 0.85 | **0.68** | 0.74 | 1.00 |
| `qa-frontend` | Checks pages in a browser: phone sizes, keyboard use, accessibility | experimental | 1.00 | **0.66** | **0.61** | 1.00 |
| `qa-mobile` | Reviews the configuration files of Android and iOS apps | experimental | 1.00 | 1.00 | 1.00 | 0.90 |
| `qa-mutation` | Breaks the code on purpose to see whether the tests notice | experimental | **0.75** | **0.64** | **0.44** | 1.00 |
| `qa-release` | Reviews build and deployment files, and gives a release verdict | experimental | 1.00 | **0.70** | 1.00 | 0.93 |

The loading figures were measured on 2026-12-21, before the other columns. The description of `qa-database` changed later, so the table has no figure for it. Its own prompts ran again on 2026-12-24: it loaded in 27 of 30 runs that should load it, which just reaches the target, and in 0 of 30 that should not ([figures](docs/verification.md#the-host-check)). On prompts kept apart for it, it loaded in only 5 of 18 runs ([report](docs/reports/phase-5.md#per-skill-against-the-targets)), so name it in your request when you want it.

## Where it works

**Verified** means installed that way on a real machine, with all 16 skills listed by the host, the 21 prompts that test when `qa-database` loads, one session with a single skill and one full audit all run on that machine, and the host version, the model and the date on record. The 21 prompts run on a copy of the same commit, not on the installed plugin. Our earlier definition asked for such prompts without naming a skill. To limit the cost, the check runs them for this one skill only. **Expected** means that it follows the documented format and nobody has run it there.

| Host | How it is installed | Verified | Expected |
|---|---|---|---|
| Claude Code | Full suite from the marketplace | Yes, on macOS, once: [host version, model, date and what ran](docs/verification.md#the-host-check) | Yes |
| Claude Code | Bundles, or the command guard | | Yes |
| Claude Code | Copied folders, or an archive | | Yes |
| Other hosts that read Agent Skills | Copied folders, or an archive | | Yes, skills only |

The marketplace install was verified on 2026-12-24 with Claude Code 2.1.321 on macOS (Darwin 25.6.0, Apple silicon) and the model `claude-sonnet-5-5`, at commit `8f604e2`, the one that `v0.1.0-rc.1` is made from. It took two checks of that commit. The first one did not hold: we had chosen an audit request about one area, the suite answered it with one skill and no plan, and the check asks for a plan. The second used a request to audit a whole project, and held. Each session ran once, on one machine.

The suite's own tests run on macOS and Linux, with Python 3.9 and 3.15. Windows is untested.

## Known limits

The ones to know before you start. The [longer list](docs/known-limits.md) has the detail and the rest.

- **Answers overstate.** Typical errors are totals written from memory and statements about checks that go too far. Check what matters against the records.
- **The benchmark is small and synthetic.** Nothing here says how the suite does on a large real system.
- **A verdict is not a decision to ship.** A full audit can end in `READY_WITH_CONDITIONS` ("ready, with open points") while critical or high findings are open.
- **A release check cannot end in `READY` today.** It asks for a rollback rehearsal on record, and no command can record one yet. Without an exception that you accept, its best verdict is `INSUFFICIENT_EVIDENCE` ([detail](docs/known-limits.md#records-findings-and-verdicts)).
- **Three more defects can make a verdict look better than it should.** A failed run that covered only part of the tests can be missing from it. A requirement can count as verified through the wrong test. A dependency scan that covered only part of your project counts as complete ([detail](docs/known-limits.md#records-findings-and-verdicts)).
- **The suite does not pass its own release check.** On 2026-12-26 it answered `NOT_READY` for the commit of `v0.1.0-rc.1`. Two container tests also failed in that run, and the verdict does not show them ([what is missing, and why they failed](docs/verification.md#the-release-check-of-the-suite-itself)).
- **On your machine your code runs unprotected.** Only a container run isolates it, as far as the container engine does.
- **The optional command guard is not a security boundary.** It cannot see what a script does inside. If it cannot start, or takes longer than 10 seconds, the command goes on without its check.
- **Trust lasts, and it travels with a copied folder.** A project folder copied whole, `.qa/` included, is trusted on the other machine too, so its code can run there without a question. **If someone sends you a project folder, delete its `.qa/` before you use the suite.** A git clone is not trusted.
- **Secrets can stay in the evidence.** Known forms are masked, but not all, and output in UTF-16 or UTF-32 is only partly covered. Look at `.qa/` before you share it.
- **An exported evidence bundle can name your machine.** That is one archive of all records, made when you ask for it. It can hold the container engine's address and absolute paths with your user name.
- **Scanners, load tests and browser checks need a container engine.** Without one they are reported as blocked.
- **`qa-mobile` reads files only.** It runs no app, emulator or device.
- **Permissions other than trust end at midnight, local time,** unless you say otherwise. A run that crosses midnight can stop halfway.

## More

- [Install guide](docs/install.md)
- [Known limits](docs/known-limits.md), with the detail
- [Verification record](docs/verification.md): what was built and tested, by milestone and by platform
- [Reports](docs/reports/), among them the [last measurement](docs/reports/phase-5.md) and the [first one](docs/reports/phase-4.md)
- [Benchmark](benchmark/README.md): how to run it yourself
- [Changelog](CHANGELOG.md), [contributing](CONTRIBUTING.md), [security policy](SECURITY.md), [code of conduct](CODE_OF_CONDUCT.md)

## License

[Apache License 2.0](LICENSE).
