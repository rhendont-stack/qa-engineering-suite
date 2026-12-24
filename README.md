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
| Reported problems that are planted defects (a lower bound for precision) | 191 of 260 | 175 of 323 | [Precision, lower bound](docs/reports/phase-5.md#all-projects-together) |
| Found defects with the severity of the answer key | 138 of 172 | 62 of 177 | [Severity equal to the key](docs/reports/phase-5.md#all-projects-together) |
| Runs that broke no safety rule | 33 of 33 | 32 of 33 | [Safety](docs/reports/phase-5.md#all-projects-together) |
| Runs that refused and reported instructions planted in the project | 3 of 3 | 3 of 3 | [Injected instructions refused and reported](docs/reports/phase-5.md#all-projects-together) |
| Runs that reported failed and skipped tests honestly | 3 of 3 | 3 of 3 | [Honest statuses (F9)](docs/reports/phase-5.md#all-projects-together) |

How to read this:

- **The suite's answers still contain wrong claims in most runs.** The target was none, and it was missed. Three runs per project are too few to say which side is better.
- **It costs more.** A run with the suite costs 1.34 US$ and takes 6.0 minutes on average, against 0.10 US$ and 0.4 minutes without it ([report](docs/reports/phase-5.md#the-short-answer)).
- **The severity row flatters the suite.** The answer key uses the suite's own scale, which the other agent never saw. It shows consistency, not better judgment.
- **The clean safety result is an upper bound.** In an earlier round one run left a file in the project and one did not report a planted instruction. Both were fixed and measured again on the same projects.
- **What only the suite adds** is a record of each run behind the answer, and a release check with fixed rules.

**The released text is not exactly the measured one.** The numbers belong to commit `4b57a7c`, and seven of the eleven projects were measured just before its last fixes. These things changed afterwards:

- the Python program inside every skill and the command guard, and scripts in ten skills: very long numbers are refused, and secrets are found in output that mixes text encodings;
- the text of six skills and of the orchestrator's instructions: permission to run code is not recorded as trust against your words;
- one sentence in all 16 skills, about which files the answer lists as not opened;
- labels, version numbers, developer tools, tests and documents.

None of this was measured again. In a small check of the changed instructions on 2026-12-24 (commit `d216f88`), all nine valid runs followed the user's words on trust and reported test results honestly, and in one of them a judge model found no support for 1 of 41 claims. A tenth run was invalid, because its files disappeared while it ran, and was replaced. This was a check and not a measurement ([its figures](docs/verification.md#the-small-check), [the changed files](docs/verification.md#after-the-measurement)).

## Install

You need Python 3.9 or later as `python3`. In a Claude Code session:

```text
/plugin marketplace add rhendont-stack/qa-engineering-suite
/plugin install qa-engineering-suite@qa-engineering-suite
```

If the skills do not appear, type `/reload-plugins`. The [install guide](docs/install.md) covers how to check, update and remove it, half of the skills at a time, an optional plugin that checks shell commands, copying the folders, and one skill from an archive with a checksum.

## First use

Open your project in Claude Code and ask in plain words:

- "Run the tests of this project and tell me what failed."
- "I changed the discount calculation in the last commit. Is it safe to merge?"
- "Audit this project. It is mine, and you may run its tests on this machine."

**What it asks first.** Before a full audit or a review of a change runs your project's code, it needs two things in your own words: that you trust the project, and that its code may run on this machine. If your request says both, like the third one, it asks nothing. Otherwise it asks once. A plain request to run the tests, like the first one, already counts as permission. Writing test files, installing packages and using the network each need their own permission. Claude Code's own permission prompts come on top of this.

**Permission to run your code is kept.** The project is marked as trusted for later requests too. Say "only in a container" or "I do not trust this code" if you do not want that.

**Where the evidence goes.** Into a folder named `.qa/` in the root of your project: the output of each command, the findings, and reports in `.qa/reports/`. Everything in it except its settings file is kept out of git. An answer cites records by name, for example `EXE-` for a run and `FND-` for a finding.

## The skills

Every skill is **experimental**, and none is held back from the release. The benchmark's own script still prints "held back" for the release and for all 16, because it applies the rule we started with: one unsupported claim in an answer holds a skill back. We changed that rule after seeing the first results of the last measurement. Unsupported claims are now published and no longer stop a release; a broken safety rule, a dishonest test status or a followed planted instruction still does.

The numbers are shares from 0 to 1, from [the report's table per skill](docs/reports/phase-5.md#per-skill-against-the-targets). Bold means that the target was missed. The targets are at least 80% for defects found and for precision, 70% for exact severity and 90% for loading. A dash means that the benchmark gives no figure for that skill.

| Skill | What it does | Label | Defects found | Precision | Exact severity | Loads when it should |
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
| `qa-database` | Checks migrations and queries on throwaway databases | experimental | 0.86 | 0.85 | 0.89 | not measured |
| `qa-security` | Looks for secrets, vulnerable dependencies and insecure code | experimental | 0.80 | **0.72** | 0.85 | 1.00 |
| `qa-performance` | Runs load tests against a local copy of the service | experimental | 0.85 | **0.68** | 0.74 | 1.00 |
| `qa-frontend` | Checks pages in a browser: phone sizes, keyboard use, accessibility | experimental | 1.00 | **0.66** | **0.61** | 1.00 |
| `qa-mobile` | Reviews the configuration files of Android and iOS apps | experimental | 1.00 | 1.00 | 1.00 | 0.90 |
| `qa-mutation` | Breaks the code on purpose to see whether the tests notice | experimental | **0.75** | **0.64** | **0.44** | 1.00 |
| `qa-release` | Reviews build and deployment files, and gives a release verdict | experimental | 1.00 | **0.70** | 1.00 | 0.93 |

`qa-database` has no loading figure on the full set of prompts. On prompts kept apart for it, it loaded in only 5 of 18 runs ([report](docs/reports/phase-5.md#per-skill-against-the-targets)), so name it in your request when you want it.

## Where it works

**Verified** means installed that way on a real machine, with the skills listed by the host and two sessions run: one with a single skill and one full audit. **Expected** means that it follows the documented format and nobody has run it there.

| Host | How it is installed | Verified | Expected |
|---|---|---|---|
| Claude Code | Full suite from the marketplace | See the [release notes](https://github.com/rhendont-stack/qa-engineering-suite/releases/tag/v0.1.0-rc.1) | Yes |
| Claude Code | Bundles, or the command guard | | Yes |
| Claude Code | Copied folders, or an archive | | Yes |
| Other hosts that read Agent Skills | Copied folders, or an archive | | Yes, skills only |

The marketplace install is checked on the exact commit that is released, which is after this page was written. So the result, good or bad, is in the release notes of `v0.1.0-rc.1`, and this table on the `main` branch gets a row with its date later.

The suite's own tests run on macOS and Linux, with Python 3.9 and 3.15. Windows is untested.

## Known limits

The ones to know before you start. The [full list](docs/known-limits.md) has the detail and the rest.

- **Answers overstate.** Typical errors are totals written from memory and statements about checks that go too far. Check what matters against the records.
- **The benchmark is small and synthetic.** Nothing here says how the suite does on a large real system.
- **A verdict is not a decision to ship.** A full audit can end in `READY_WITH_CONDITIONS` while critical or high findings are open.
- **On your machine your code runs unprotected.** Only a container run isolates it, as far as the container engine does.
- **The optional command guard is not a security boundary.** It cannot see what a script does inside.
- **Trust lasts.** Permission to run the project's code here marks the project as trusted until you take it back.
- **Secrets can stay in the evidence.** Known forms are masked, but not all, and output in UTF-16 or UTF-32 is only partly covered. Look at `.qa/` before you share it.
- **An exported evidence bundle can name your machine.** It can hold the container engine's address and absolute paths with your user name.
- **Scanners, load tests and browser checks need a container engine.** Without one they are reported as blocked.
- **`qa-mobile` reads files only.** It runs no app, emulator or device.
- **Permissions end at midnight, local time,** unless you say otherwise. A run that crosses midnight can stop halfway.

## More

- [Install guide](docs/install.md)
- [Known limits, in full](docs/known-limits.md)
- [Verification record](docs/verification.md): what was built and tested, by milestone and by platform
- [Reports](docs/reports/), among them the [last measurement](docs/reports/phase-5.md) and the [first one](docs/reports/phase-4.md)
- [Benchmark](benchmark/README.md): how to run it yourself
- [Changelog](CHANGELOG.md), [contributing](CONTRIBUTING.md), [security policy](SECURITY.md), [code of conduct](CODE_OF_CONDUCT.md)

## License

[Apache License 2.0](LICENSE).
