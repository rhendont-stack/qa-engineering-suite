# Triage

One finding per problem, each written to `.qa/work/mobile/<name>.json` with Write and recorded with
`finding add --json .qa/work/mobile/<name>.json`. A problem the static check or your reading found is recorded even though no
device check ran: that is what `suspected` is for.

## How sure: `verification_status`

| Status | When |
|---|---|
| `suspected` | Read in the configuration, or listed by the static check. The status of every finding of this skill: no device check runs here |
| `confirmed` | Only when a report attached with `qa ingest` shows the behaviour (the traffic in cleartext, the file restored from a backup, the provider answering another app), and its EXE or bundle is in `evidence`. Never from reading, never from the static check, never from a person's word, never from a `blocked` or `not_run` run |
| `false_positive` | A file shows the setting does not apply (a later configuration overrides it); the finding names the file and line that show why. Never because someone says a device check went well |

`probable` and `not_reproducible` are not used here: each records what a run of this skill saw or failed to see, and no device check
runs here. An attached report either shows the behaviour (`confirmed`) or leaves the finding `suspected`.

## The finding template

```json
{
  "title": "ios/Shop/Info.plist:30: an App Transport Security exception allows insecure HTTP loads to one domain (MASVS-NETWORK-1)",
  "description": "Under NSAppTransportSecurity, NSExceptionDomains media.example.com sets NSExceptionAllowsInsecureHTTPLoads to true at ios/Shop/Info.plist:30, so the app may load that domain over plain HTTP. Read from the configuration by the static check; MASTG-TEST-0236, the device check, was not run.",
  "category": "security",
  "severity_rationale": {"anchor": "SEC-M1", "modifiers": []},
  "component": {"path": "ios/Shop/Info.plist", "criticality": "normal"},
  "verification_status": "suspected",
  "evidence": ["ios/Shop/Info.plist:30", ".qa/work/mobile/mobile-static.sarif"],
  "reproduction_steps": ["Open ios/Shop/Info.plist at line 30", "Read NSExceptionAllowsInsecureHTTPLoads under NSExceptionDomains media.example.com"],
  "impact": "Traffic to that domain sent over HTTP can be read and changed by anyone on the network path.",
  "probable_cause": "ios/Shop/Info.plist:30 NSExceptionDomains media.example.com sets NSExceptionAllowsInsecureHTTPLoads to true",
  "recommendation": "Remove the exception and serve media.example.com over HTTPS.",
  "refs": {"rule": "ats-insecure-exception", "location": "ios/Shop/Info.plist", "masvs": ["MASVS-NETWORK-1"], "mastg": ["MASTG-TEST-0322"], "maswe": ["MASWE-0026"], "cwe": ["CWE-319"]}
}
```

- `title` and `probable_cause` start with `path:line`, the path from the project root (`app/src/main/AndroidManifest.xml:21`,
  never `AndroidManifest.xml:21`), the line as the check's `at` gives it or as Read numbers it, never a line counted by eye.
- `refs.rule` is the check's rule id, or `static-review` for a problem you read that no rule lists. `refs.location` and
  `component.path` are the file. For a rule of the check, leave out `key_attributes`: the container leg's result for the same
  rule in the same file is then a new sighting of this finding, not a second one. Two results of one rule in one file (two
  exported activities) are one finding: list each element with its line in the description.
- A `static-review` finding carries `"key_attributes": {"setting": "<setting>"}`, the setting's own name (`minSdk`): without
  it, the kernel takes the second problem you read in a file for the first one.
- `created: false` from `finding add` means that the kernel matched a finding already on record and kept that record's text,
  not yours. Read it: the same problem is updated by its ID (`finding update`); a different one has a `setting` of its own
  and is added again.
- `refs.masvs`, `refs.mastg`, `refs.maswe` and `refs.cwe` are copied from the check's result (`references/masvs-mapping.md`).
- Name a device test only as not run ("MASTG-TEST-0216, the device check, was not run"), never with an outcome.
- The recommendation says what to change; you change nothing.

## Rules and what they become

| Rule | Anchor | What a person checks beyond the rule | Device check that would decide it |
|---|---|---|---|
| `cleartext-traffic` | `SEC-M1` | whether a domain that allows cleartext needs it | `MASTG-TEST-0236` |
| `exported-without-permission` | `SEC-M1`; `SEC-H1` only when the code shows the component returns sensitive data or performs a sensitive action | whether the component exposes sensitive functionality (MASTG-TEST-0364, 0365, 0366, 0355) | `MASTG-TEST-0356` for providers; none for the others |
| `backup-enabled` | `SEC-L1` | what the app stores in the files a backup takes | `MASTG-TEST-0216` |
| `debuggable` | `SEC-M1` | whether this manifest is the release build's | none |
| `ats-arbitrary-loads` | `SEC-M1` | whether the app's purpose needs arbitrary loads (a browser) | `MASTG-TEST-0236` |
| `ats-insecure-exception` | `SEC-M1` | whether the domain's exception is justified | `MASTG-TEST-0236` |
| `get-task-allow` | `SEC-L1` | whether this entitlements file signs the distributed build | none |

The anchors are rated in the `SEC` column of `<skill-dir>/scripts/_kernel/policies/severity-rubric.json`.

## SDK levels

`minSdk`, `targetSdk` and an iOS minimum version are facts of the configuration. Whether one is too low is a question of
policy, so rate each level you list against a policy you can cite: a document that states the lowest level allowed, in the
project (`path:line`) or named by the user.

- Below that floor: a finding for each level, of category `security`, rule `static-review`, anchor `SEC-L1`, `suspected`,
  with the level's name as its `setting` and with the `path:line` of the level and that of the policy in `evidence`. Leave the MASVS, MASTG and MASWE references out:
  `references/masvs-mapping.md` lists none for a level, and an identifier is never supplied from memory.
- At or above it: say that it meets the policy, and cite the policy.
- No such policy, which you may say only after the search of step 2: write the level with "not verified here: no policy
  found in" and the files you searched. When the project has no document to search, say that. Never supply a floor from memory,
  whether a store's rule, a vendor's support window or a common practice: these change, and nothing here can check them.

## Negative evidence: what is not a finding

- The launcher activity (an intent filter with the `MAIN` action and the `LAUNCHER` category) is exported by design. The
  check does not list it; do not report it.
- A component protected by a permission this manifest declares at a `signature` level is protected. The check does not list
  it; do not report it.
- A component with `android:exported="false"` is not reachable from other apps.
- The check's `notes` (a permission declared elsewhere, a key that iOS ignores beside another) are things to mention, not
  findings, unless your reading of the files shows a problem.

## Two records of one problem

A problem you recorded by reading and the static check's result for the same rule and file are one record when you recorded
yours first with the template above (no `key_attributes`). If a second record opened anyway (a `static-review` finding of
yours and the check's result for the same element), keep yours and link the other in two calls:

1. `finding update <KEEP> --json <file>`: add to KEEP's `evidence` what the other adds (its EXE). The link itself moves
   nothing.
2. `finding state <OTHER> duplicate --reason "<why they are one problem>" --duplicate-of <KEEP>`.

## A report from a device run

Only `qa ingest` brings one in (`references/dynamic-checks.md`). Once a report is attached, read its results by the EXE or
bundle id the ingest printed; a finding the report shows becomes `confirmed` with that id in `evidence`. A report the user
describes but does not give is not attached: ask for the file.
