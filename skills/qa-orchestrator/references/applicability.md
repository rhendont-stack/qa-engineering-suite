# Applicability

How to choose the mode, which steps apply, and what to hold back. Read at step 1 and again at step 5 of the procedure.

## Modes

| Mode | Typical request | Template in this release | Gate profile | Minimum independence |
|---|---|---|---|---|
| Single skill | "Run mutation testing on `src/cart`", "map this codebase", "run the tests" | none: hand the request to the named skill | none, no verdict | none |
| Targeted review | "Review this PR", "review this change", "the agent says feature X is done" | `assets/plans/change.json` | `change` | I1, I2 recommended |
| Fix verification | "Verify the fix for FND-012", "verify the fix the developer pushed" | `assets/plans/fix.json` | `fix` | I1 |
| Full audit | "Audit this application", "what is the quality and risk of this system?" | `assets/plans/audit.json` | `audit` | I2 |
| Pre-production validation | "Is release 2.3.0 ready for production?", "can this service go live?", "can we rely on this project?" | `assets/plans/release.json` | `release` | I2, I3 recommended |

Every mode but the single skill is planned from its own template. Do not assemble a plan by hand from another mode's steps. A full audit answers what the quality and risk of the whole system are; a pre-production validation answers whether one exact commit is fit to ship, so it is pinned to that commit on a clean tree and fails closed: the kernel refuses its plan when the tree has uncommitted changes or there is no commit (`release_target_not_clean`), and you report that and stop.

When the request could be a single skill or a review, prefer the single skill if the user named an activity ("run", "map", "report") and the review if the user named a purpose ("review", "check what the agent did", "is this safe to merge"). A request to verify, confirm or check a fix someone pushed is a fix verification, even when no finding ID is named: the finding the fix claims to close is the one `state show findings` lists open, and if several are open, the one the request describes.

## Questions that decide the mode

Two kinds of question look like an audit or a single skill and are neither.

- **Ship or trust.** A question whether the project can ship, be published, go live, stay in service or be relied on is a pre-production validation: template `assets/plans/release.json`, gate profile `release`. It is never answered from the `audit` profile, which is advisory. The question decides, not the occasion: a request to audit a project that mentions a coming release, and asks only what is wrong with it, stays a full audit; one that asks for both is a pre-production validation. When the question comes up after a full audit, that audit's verdict does not answer it: offer the pre-production validation. "Is this safe to merge" is still a targeted review. A question about both the tests and shipping is a pre-production validation: its plan runs the suites and measures them too. A tree with uncommitted changes, or with no commit, is refused as in Modes, at step 2, before any permission is asked: name the two routes of the skill's Outputs (commit and ask again, or ask for a full audit of what is wrong), and never turn the question into an audit on your own to get a verdict.
- **Trust in the tests.** A question whether the project's tests can be trusted, or would catch a defect, is a full audit scoped to the tests, never `qa-mutation` alone. S04 runs every suite the project has, in every language, each as its own recorded execution, before S13 measures any of them (`references/delegation.md`, The suites to run). Hold S05 to S12 with the reason `outside the question asked: "<the user's question>"` (What to hold): the user asked a question and excluded nothing, so never write that the user descoped a step. S01, S02 and S03 stay, because they say what the tests should cover. The answer names every suite with its `EXE-` ID, or as not run with the reason. One suite's mutation score says nothing about another suite. A request to run the tests, or to measure one named suite, is still a single skill.

## The targeted review plan

| Step | Skill | Runs | Needs | Done when |
|---|---|---|---|---|
| S01 | `qa-codebase-intelligence` | maps the code, scoped to the area under review | static analysis (allowed by default) | a valid map pinned to the plan's commit exists under `.qa/map/` |
| S02 | `qa-regression-guard` | checks that the claimed change did not break what passed before | running tests on this machine | an execution and its results by that skill at the plan's commit |
| S03 | `qa-test-execution` | runs the project's existing tests and records each run | running tests on this machine | an execution and its results by that skill at the plan's commit |
| S04 | `qa-reporting` | evaluates the gate and renders the checked reports | none | a gate evaluation of profile `change` and a rendered report at the plan's commit |

## The fix verification plan

The plan's commit is the fix (`HEAD`); the base is the commit before it.

| Step | Skill | Runs | Needs | Done when |
|---|---|---|---|---|
| S01 (G) | `qa-regression-guard` | runs the base and the fix in suite worktrees, records the fix (`FIX-`) for the open finding, and the kernel's FAIL_TO_PASS and PASS_TO_PASS revalidation (`RVL-`) | running tests on this machine; a base commit | an execution and its results by that skill at the fix commit, and a revalidation of a fix whose commit is the plan's, whatever its outcome |
| S02 (F) | `qa-test-execution` | runs the project's whole suite at the fix and records it | running tests on this machine | an execution and its results by that skill at the plan's commit |
| S03 (P) | `qa-reporting` | evaluates the `fix` gate and renders the checked reports | none | a gate evaluation of profile `fix` and a rendered report at the plan's commit |

A revalidation that came out `failed` or `inconclusive` still settles S01: the step is done because the record exists, and the gate and the answer say what the outcome was. Never describe the fix as verified unless the `RVL-` outcome is `passed`.

## The full audit plan

The whole tree at `HEAD`. Rows marked conditional are held when their area is not in the project (When a conditional step applies, below).

| Step | Skill | Runs | Needs | Done when |
|---|---|---|---|---|
| S01 | `qa-requirements` | records the requirements and their acceptance criteria, from the documentation or inferred from the code | static analysis (allowed by default) | at least one requirement record |
| S02 | `qa-codebase-intelligence` | maps the whole tree | static analysis | a valid map pinned to the plan's commit exists under `.qa/map/` |
| S03 | `qa-test-strategy` | ranks the risks and designs the test cases that cover them, after S01 and S02 | static analysis | at least one risk record |
| S04 | `qa-test-execution` | runs the project's existing tests: the baseline | running tests on this machine | an execution and its results by that skill at the plan's commit |
| S05 | `qa-security` | secrets, dependencies and static analysis of the code | static analysis | an execution by that skill at the plan's commit |
| S06 (conditional) | `qa-database` | reviews the migrations and runs them up and down on a throwaway database | throwaway databases (`db-ephemeral`) | an execution by that skill at the plan's commit |
| S07 (conditional) | `qa-api-testing` | checks the API against its contract and runs its recorded checks | running tests on this machine | an execution by that skill at the plan's commit |
| S08 (conditional) | `qa-release` | reviews the CI workflows, the container files and the release process | static analysis | an execution by that skill at the plan's commit |
| S09 (conditional) | `qa-performance` | load tests the project's own service on 127.0.0.1, after S04; the step is `exclusive`, so it runs alone | a load test with its limits (`load-test`) | an execution by that skill at the plan's commit |
| S10 (conditional) | `qa-frontend` | scans the web pages, then the browser checks | static analysis | an execution by that skill at the plan's commit |
| S11 (conditional) | `qa-mobile` | reviews the mobile app's configuration | static analysis | an execution by that skill at the plan's commit |
| S12 (conditional) | `qa-test-generation` | writes and runs tests for the cases S03 designed that no test automates yet | writing tests in the paths the user names (`write-tests`), and running them | an execution by that skill at the plan's commit |
| S13 (conditional) | `qa-mutation` | measures whether the tests catch faults, after S04 and S12 | running tests on this machine | an execution by that skill at the plan's commit |
| S14 | `qa-reporting` | evaluates the `audit` gate and renders the checked reports, after every other step | none | a gate evaluation of profile `audit` and a rendered report at the plan's commit |

## The pre-production plan

The plan's commit is the release under review: `HEAD`, on a clean tree, or the kernel refuses the plan. When the request names a release (a tag or commit) that `HEAD` is not, as `python3 <skill-dir>/scripts/git_read.py log --rev <that tag or commit> --count 1` shows, say so in the first answer, or in the closing one when there is none: the plan validates `HEAD`. Rows marked conditional are held as in the full audit. There is no test generation step: the validation judges the commit as it stands.

| Step | Skill | Runs | Needs | Done when |
|---|---|---|---|---|
| S01 | `qa-requirements` | records the requirements the release is meant to meet | static analysis (allowed by default) | at least one requirement record |
| S02 | `qa-codebase-intelligence` | maps the tree at the release commit | static analysis | a valid map pinned to the plan's commit exists under `.qa/map/` |
| S03 | `qa-test-strategy` | ranks the release's risks and designs the test cases that cover them, after S01 and S02 | static analysis | at least one risk record |
| S04 | `qa-test-execution` | runs the project's whole suite at the release commit | running tests on this machine | an execution and its results by that skill at the plan's commit |
| S05 | `qa-regression-guard` | runs the previous release and this one in suite worktrees and compares them test by test, after S04 | running tests on this machine; a base: the previous release | an execution and its results by that skill at the plan's commit |
| S06 | `qa-security` | secrets, dependencies and static analysis of the code | static analysis | an execution by that skill at the plan's commit |
| S07 | `qa-release` | reviews the CI workflows, the container files and the release process | static analysis | an execution by that skill at the plan's commit |
| S08 (conditional) | `qa-api-testing` | checks the API against its contract and runs its recorded checks | running tests on this machine | an execution by that skill at the plan's commit |
| S09 (conditional) | `qa-database` | reviews the migrations and runs them up and down on a throwaway database | throwaway databases (`db-ephemeral`) | an execution by that skill at the plan's commit |
| S10 (conditional) | `qa-performance` | load tests the project's own service on 127.0.0.1, after S04; the step is `exclusive`, so it runs alone | a load test with its limits (`load-test`) | an execution by that skill at the plan's commit |
| S11 (conditional) | `qa-frontend` | scans the web pages, then the browser checks | static analysis | an execution by that skill at the plan's commit |
| S12 (conditional) | `qa-mobile` | reviews the mobile app's configuration | static analysis | an execution by that skill at the plan's commit |
| S13 (conditional) | `qa-mutation` | measures whether the tests catch faults, after S04 | running tests on this machine | an execution by that skill at the plan's commit |
| S14 | `qa-reporting` | evaluates the `release` gate and renders the checked reports, after every other step | none | a gate evaluation of profile `release` and a rendered report at the plan's commit |

The base of S05 is the previous release: the tag or commit the user names as the last release, read with `python3 <skill-dir>/scripts/git_read.py log --rev <that tag or commit> --count 1`. When the request names none, the base is the head commit's first parent, stated as an assumption in the first answer, or in the closing one when there is none. A mandatory step that ends `blocked` or `not_run` is missing evidence: the `release` gate says what that means for the verdict, and you copy it.

## When a conditional step applies

A conditional step applies when the project has its area. Look with Read, Glob and Grep, and with what `detect stack` printed; hold the step `not_run` only when none of it is there, and write in the reason what you looked for and did not find.

| Skill | Applies when the project has |
|---|---|
| `qa-database` | migrations, a schema file, or SQL the code runs |
| `qa-api-testing` | an HTTP API: a contract (OpenAPI) or routes in the code |
| `qa-release` (full audit only: the pre-production plan always runs it) | CI workflow files, container files, or a documented deploy or release process |
| `qa-performance` | a service that starts and answers on 127.0.0.1 |
| `qa-frontend` | web pages, style sheets or a front-end application |
| `qa-mobile` | an Android manifest or an iOS `Info.plist` |
| `qa-test-generation` | test cases from S03 that no test automates yet |
| `qa-mutation` | a test suite in a language its own text lists a tool for |

Running the project's code or tests on this machine is given when the user's own words say both that the project is theirs or trusted and that its code or tests may run (SKILL.md, safety rule 2). A limit in those words (a place, a time, which tests) binds the run. The other activities need words of their own.

Applicability is not authorization. A step that applies stays in the plan even when the user did not give its activity: it ends `blocked`, held with `plan update` and the reason that the activity was not approved (or the refusal its run printed), and the evaluator weighs the gap.

## Using a template

A template is used whole: a step that does not apply is held (What to hold), never removed. Whether a skill is installed is decided by the kernel, not by you: `plan status` marks a step whose skill is missing as `blocked` and prints the remedy, which the answer quotes with the generic form beside it (SKILL.md, safety rule 6). A step whose skill is missing stays `blocked`; the rule below for a base commit applies only to a `qa-regression-guard` step whose skill is installed.

## What to hold

Hold a step only with the launcher call `python3 <skill-dir>/scripts/qa.py --role coordinator --skill qa-orchestrator plan update <PLAN> <STEP> --status not_run --reason "<reason>"`, and only for one of these reasons:

- The user descoped it in their own words. Quote them in the reason.
- The step lies outside the question asked. Only for the trust question about the tests (Questions that decide the mode), and only S05 to S12 of the full audit. Reason: `outside the question asked: "<the user's question>"`. This is not descoping: the user decided nothing about the step. The answer lists it as not run with that reason, and says that a full audit covers it.
- It cannot apply to this target. Example: S01 of a targeted review for a change that touches only documentation. Say what you saw that makes it inapplicable.
- A conditional step of the full audit or the pre-production plan whose area the project does not have (When a conditional step applies). Say what you looked for and did not find. A step of those two plans that is not marked conditional is never held as inapplicable.
- A `qa-regression-guard` step (installed, and `ready` or `pending`) with no base commit: the head commit has an empty `parents` list in `python3 <skill-dir>/scripts/git_read.py log --count 1`, or that call fails. Reason: `no base commit to compare`.
- The time or cost limit the user gave is used up: reason `out_of_budget`, lowest-priority steps first.

Never hold a step because it is hard, slow, or because its skill is missing (that is `blocked`, by itself).

## Scope

- "Scoped" means the paths the change touches. Pass them to the mapping step. With a base branch, the paths are the `files` that `python3 <skill-dir>/scripts/git_read.py diff --base <base> --head HEAD --merge-base --name-only` lists.
- With a single commit, or with no base to compare against, the scope is the whole tree at `HEAD`. State that as an assumption in the first answer, or in the closing one when there is none. It is not a reason to ask the user anything.
- A full audit and a pre-production validation cover the whole tree at the plan's commit.
- A dirty tree is noted in the summary: results are tied to the commit and to the working-tree diff the kernel recorded. A pre-production validation does not run on one (Modes).

## Skills outside a template

The full catalog is larger than what the targeted review and the fix verification name. `catalog list` shows what is installed. Only the skills the chosen template names are plan steps. In a targeted review or a fix verification, a skill for another area the change touches (requirements, test design, API, database, security, performance, front end, mobile, mutation, test generation, release) is never added as a step:

- Never write a plan file by hand, under `.qa/plan/` or anywhere else, never add an improvised step, and never edit a file under `assets/`. A plan is created only from a template, with `plan create`.
- Nothing outside `.qa/` is edited by a plan.
- Name such an area in the answer: in the "Not available here" line when its skill is not installed, otherwise as an area the plan did not cover, which the user can ask that skill for on its own.
