# Optional analyzers and how they are cited

None of these is required, and none is installed by this skill. Check for one with `command -v <tool>` (or `<tool> --version`); a missing tool is stated in the answer, and the bundled scripts are used instead. Where a row says "Not checked", look at the tool's own documentation or at the working tree after the run, and remove nothing that was there before.

| Need | Tool | Check | Use |
|---|---|---|---|
| Complexity per function | lizard | `lizard --version` | `python3 <skill-dir>/scripts/qa.py --role auditor --skill qa-codebase-intelligence run -- lizard <dir> --csv` gives a recorded execution; use it to replace the script's decision-point count in `hotspots[].complexity` and cite the `EXE` in `evidence`. Not checked: whether it writes a file by default. |
| JS or TS dependency graph | madge or dependency-cruiser | `madge --version` | `python3 <skill-dir>/scripts/qa.py --role auditor --skill qa-codebase-intelligence run -- madge --json <dir>` records the graph; use it to correct `modules[].imports` and set `approximate` to false for those modules. Not checked: whether either writes a file by default. |
| Python import graph | pydeps | none | Not needed, and not run by this skill: the bundled reader uses `ast` and is exact for Python. |
| Python import contracts | import-linter | none | Not needed, and not run by this skill, for the same reason. |
| Go, Rust, Java graphs | `go list -deps`, `cargo metadata --locked`, `jdeps` | `go version`, `cargo --version`, `jdeps --version` | Run through the kernel's `run` where the project is authorized to run its toolchain; otherwise leave those modules approximate. `--locked` makes cargo stop rather than change `Cargo.lock` (read in its documentation, not run). Not checked: whether `go list` or `jdeps` writes a file by default. |
| Duplicated code | jscpd | `jscpd --version` | `python3 <skill-dir>/scripts/qa.py --role auditor --skill qa-codebase-intelligence run -- jscpd <dir> --reporters json --output .qa/work/jscpd`; without `--output` it writes into the project (read in the documentation of version 5, not run). When the run ends, read its report at `.qa/work/jscpd/jscpd-report.json`; report as candidates, and cite the execution on each module it names. |
| Dead code | knip (JS), vulture (Python) | `vulture --version` | Report as candidates, cited by execution; a name used only through reflection or a framework can be a false positive. Not checked: whether either writes a file by default. |

The kernel's `run` needs the project to be trusted for running its own tools; mapping itself needs no run. If trust is not granted, skip the analyzers and say so under `unknowns`.

Without an analyzer, for a language the bundled reader does not cover (Ruby, PHP, C#, Rust, Kotlin), list its files as modules with empty `imports` and `approximate: true`, and put "dependency graph for <language>" under `unknowns`.
