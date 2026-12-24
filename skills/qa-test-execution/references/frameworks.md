# Report flags and re-run selection per framework

Read the row for the framework in use. Flags are the ones the kernel's `detect tests` reports for the framework. For Jest and Playwright the row also sets what moves the report, variables that `detect tests` does not print. Confirm a flag with the tool's own `--help` before relying on it, because versions differ. `{evidence}` in a path is replaced by the execution's evidence directory. A report path that does not use `{evidence}` is relative to the directory `run` is started in, and is only for a runner that cannot write anywhere else (SKILL.md, step 3).

A framework-level retry (a retry count in the configuration of the tool) can hide a failure that happened before a pass. Do not turn one on. If the project already has one on, the report may list the test as passed after a retry: report that test as flaky.

## Report flags

| Framework | Command shape | Report to declare with `--report` | Notes |
|---|---|---|---|
| pytest | `python3 -m pytest --junitxml={evidence}/junit.xml` | `junit:{evidence}/junit.xml` | Do not add plugins that rerun failures (for example `--reruns`): they hide flakiness. |
| Jest | `--shell -- 'JEST_JUNIT_OUTPUT_DIR={evidence} JEST_JUNIT_OUTPUT_NAME=junit.xml JEST_JUNIT_OUTPUT_FILE={evidence}/junit.xml npx jest --reporters=default --reporters=jest-junit'` | `junit:{evidence}/junit.xml` | Needs the `jest-junit` package already installed; without the variables it writes where the project's configuration says, or `junit.xml` in the working directory. The variables override any path, directory or name the project configured. Set the three together: `jest-junit` knows the one for the whole file from 12.1.0, and an older one uses the directory and the name. `--reporters` takes a list: put a test path before it, never right after it. If the package is absent, report `blocked`; do not install it. |
| Vitest | `npx vitest run --reporter=junit --outputFile.junit={evidence}/junit.xml` | `junit:{evidence}/junit.xml` | Use `run`, never watch mode. |
| Playwright | `--shell -- 'PLAYWRIGHT_JUNIT_OUTPUT_FILE={evidence}/junit.xml npx playwright test --reporter=junit'` | `junit:{evidence}/junit.xml` | The JUnit reporter writes to the file that environment variable names, or to stdout otherwise. A test that passed after a configured retry is listed as flaky in Playwright's own report: surface it. |
| Cypress | `npx cypress run --reporter junit --reporter-options mochaFile={evidence}/junit.xml` | `junit:{evidence}/junit.xml` | Cypress needs its binary already cached; a missing one is `blocked`. |
| Gradle | `./gradlew test` | `junit:build/test-results/test/*.xml` (per module for a multi-module build) | JUnit XML is written by default, in the build's own directory: declare that path. Gradle skips a test task it considers up to date, which would give a stale report: run `./gradlew cleanTest test`. The wrapper may try to download a Gradle distribution; with no network that is `blocked`, not something to work around. |
| Maven | `mvn test` | `junit:target/surefire-reports/TEST-*.xml` | Surefire writes these by default, in the build's own directory: declare that path. Add `-o` (offline) when the network is not allowed. Do not add `-DfailIfNoTests=false` or `-Dsurefire.failIfNoSpecifiedTests=false`: they turn an empty selection into a pass. |
| go test | `go test -json ./...` | none built in | No JUnit output without a converter (`references/tools.md`). Without a report the result has only the exit code as evidence and is recorded with that weaker strength; say so. Add `-count=1` so the build cache does not replay an old result. |
| cargo test | `cargo test` | none built in | No JUnit output without `cargo-nextest` (`references/tools.md`). Same limitation as go test. |

## A suite below the project root

The kernel's `run` starts the command in the project root. `detect tests` reads manifests only there, so a suite in a subdirectory may come to you with no command. Use the runner's own option for its directory:

| Framework | Command from the root | Report to declare |
|---|---|---|
| pytest | `python3 -m pytest <dir> --junitxml={evidence}/junit.xml`, when the tests import and open nothing relative to `<dir>` | `junit:{evidence}/junit.xml` |
| npm script | `npm --prefix <dir> test` | under `{evidence}`, set by the option or the variable of the runner the script calls (Report flags, above); a path in `<dir>/` only when that runner has neither |
| Gradle | `./gradlew -p <dir> cleanTest test` | `junit:<dir>/build/test-results/test/*.xml` |
| Maven | `mvn -f <dir>/pom.xml test` | `junit:<dir>/target/surefire-reports/TEST-*.xml` |
| go test | `go test -C <dir> -json ./...` (Go 1.20 or later) | none built in |
| cargo test | `cargo test --manifest-path <dir>/Cargo.toml` | none built in |
| Any other, and any suite that needs `<dir>` as its working directory | `--shell -- 'cd <dir> && <command>'` (SKILL.md, step 4) | under `{evidence}`; with `<dir>/` before the path only when the runner cannot write anywhere else |

`{evidence}` is an absolute path, so it reads the same after the `cd`. A report path without it is read from the root, whatever directory the runner writes from. A shell text that ends in anything but the runner's own command (`|| true`, a second command after it) hides the runner's exit code: end it with the runner.

## Selecting one test to re-run in isolation (flaky protocol)

The re-run must see the same commit, the same environment and the same isolation as the run it repeats. Select the failed test by the narrowest name the framework supports, keep the report flags or variables, and the `--shell` form where Report flags gives one, and add `--attempt-of <EXE>` to `run`.

| Framework | Select one test | Notes |
|---|---|---|
| pytest | `python3 -m pytest "tests/test_sync.py::test_sync_settles"` (node ID, with `::Class::method` for a class) | `--lf` reruns the last failures from pytest's cache and falls back to everything when nothing failed: prefer the node ID. |
| Jest | `--shell -- 'JEST_JUNIT_OUTPUT_DIR={evidence} JEST_JUNIT_OUTPUT_NAME=junit.xml JEST_JUNIT_OUTPUT_FILE={evidence}/junit.xml npx jest path/to/file.test.js -t "exact test name" --reporters=default --reporters=jest-junit'` | `-t` is a regular expression: anchor it, escape special characters. |
| Vitest | `npx vitest run path/to/file.test.ts -t "exact test name"` | |
| Playwright | `--shell -- 'PLAYWRIGHT_JUNIT_OUTPUT_FILE={evidence}/junit.xml npx playwright test path/to/file.spec.ts:LINE --reporter=junit'`, or `-g "title"` in place of the line; `--last-failed` after a failed run | `--last-failed` needs a recent Playwright; if the flag is unknown, use the file and title. |
| Cypress | `npx cypress run --spec path/to/spec.cy.js` | Selection is by spec file; a single test inside a spec needs `.only`, which edits the test: do not. Re-run the whole spec instead. |
| Gradle | `./gradlew cleanTest test --tests "pkg.ClassName.methodName"` | `cleanTest` forces the run. |
| Maven | `mvn test -Dtest='ClassName#methodName'` | Quote the argument. |
| go test | `go test -run '^TestName$' -count=1 ./pkg/...` | Anchored so a prefix does not select several tests. |
| cargo test | `cargo test test_name -- --exact` | |

## Tests that are never retried automatically

Destructive tests (they delete or mutate data), tests that use a shared environment, and load tests. Report them `failed`, state that they were not retried, and leave the decision to the user.
