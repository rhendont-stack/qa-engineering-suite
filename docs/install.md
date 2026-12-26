# Install

This page installs the suite, checks it, updates it and removes it. Its release is `v0.1.0-rc.1`; the marketplace gives you the newer `main` branch unless you [name the release](#the-full-suite-from-the-marketplace). The suite is experimental: [README](../README.md) says what was measured and what to expect.

**What has been tried.** On 2026-12-24, with Claude Code 2.1.321 on macOS and before the release existed, we ran the plugin commands of this page in a terminal, from GitHub. We added the marketplace with and without a `#` reference, installed the full suite, each bundle and the guard, listed them, asked for updates when there was no newer version, uninstalled, and removed the marketplace. All of it worked as this page says. Later that day we also tried two more things:

- **An update to a newer version**, from `0.1.0-dev.1` to `0.1.0-rc.1`, with the two commands under Update. `claude plugin list` then showed the new version, and the installed files were those of the new commit. For this, GitHub's address pointed to a local copy of the repository, so an update from GitHub itself is still untried.
- **Sessions with the full suite installed from GitHub**, three of them, started from the command line and not typed in an open session. They are part of the [host check](verification.md#the-host-check).

**Not tried:** the `/plugin` lines inside a session, the one-line install, automatic updates, an update from GitHub itself, and any session with a bundle or the guard installed this way. For those, the page follows Claude Code's documentation as it was on 2026-12-24 ([installing plugins](https://code.claude.com/docs/en/plugins/install), [command reference](https://code.claude.com/docs/en/plugins/cli-reference), [skills](https://code.claude.com/docs/en/skills)). When we typed the commands by hand, Claude Code downloaded over SSH. In the host check it downloaded over HTTPS, because our tool sets `CLAUDE_CODE_PLUGIN_PREFER_HTTPS=1`. We did not try a machine without SSH access to GitHub and without that setting. The shell commands for [copying the folders](#copy-the-skill-folders) and for [an archive](#one-skill-from-an-archive) are run by the project's tests, except the downloads.

## What you need

- Python 3.9 or later, reachable as `python3`. It needs no packages. `python3 --version` shows yours.
- git. Claude Code uses it to fetch the marketplace, and the copied folders come from a clone. Only the archive installs without it. Without git the skills still run, but they cannot tell which commit a result belongs to.
- Claude Code for the plugin commands. `claude --version` shows yours. Other hosts that read [Agent Skills](https://agentskills.io) can use the copied folders.
- Optional: a container engine such as Docker. The scanners, the load test and the browser checks run only in containers. Without an engine those steps are reported as blocked, not as passed.

macOS and Linux are where the suite's own tests run. **Windows** is best effort: nobody has tried it, and every skill calls `python3` by that name, which a Windows installation of Python may not provide. The Windows Subsystem for Linux is the better bet there; it is untested too.

## Which way to install

| You want | Use |
|---|---|
| All 16 skills and the 3 subagents (helper agents that run one step each with a fresh context) | [The full suite](#the-full-suite-from-the-marketplace) |
| Half of the skills | [A bundle](#a-bundle) |
| A check on each Bash command the agent runs in a project that has a `.qa/` folder | [The command guard](#the-command-guard), beside any of the others |
| No plugin, or a host other than Claude Code | [Copy the skill folders](#copy-the-skill-folders) |
| One skill, with a checksum | [An archive](#one-skill-from-an-archive) |

Choose one way for the skills. Two ways at once put the same skill under two names.

Lines that start with `/` are typed inside a Claude Code session. All other commands go in a terminal, in the root of your own project.

## The full suite, from the marketplace

A marketplace is a list of plugins that Claude Code can install from. This repository is one.

**Install.**

```text
/plugin marketplace add rhendont-stack/qa-engineering-suite
/plugin install qa-engineering-suite@qa-engineering-suite
```

From Claude Code 2.1.339 on, the second line installs for your user, in all your projects. An earlier version may open a panel first: choose the install for you (user scope). If the skills do not appear, type `/reload-plugins`.

The first line follows the `main` branch, the only one that gets fixes. To stay on the release, name its tag in the first line instead. You then get no fixes until you change the tag:

```text
/plugin marketplace add rhendont-stack/qa-engineering-suite#v0.1.0-rc.1
```

From Claude Code 2.1.275 on, one line does both steps. The tag can go at its end in the same way:

```text
/plugin install qa-engineering-suite --marketplace rhendont-stack/qa-engineering-suite
```

The plugin is a copy of the whole repository, about 28 MB, tests and synthetic projects included.

**Check.** Type `/` and look for names that start with `qa-engineering-suite:qa-`. Or list what the plugin holds, in a terminal; expect 16 skills and 3 agents:

<!-- not run here: it needs the `claude` command and an installed plugin -->
```bash
claude plugin details qa-engineering-suite@qa-engineering-suite
```

This counts the skills and does not run them. To see that they work on your machine, ask "Run the doctor check of the QA suite" in a session (we have not tried this request); the answer should name your Python version and the tools it found. `claude plugin list` shows the installed version.

**Update.** Claude Code does not update plugins of this marketplace by itself. You can turn that on in `/plugin`, on the Marketplaces tab. To update by hand, in a terminal:

<!-- not run here: it needs the `claude` command and the network -->
```bash
claude plugin marketplace update qa-engineering-suite
claude plugin update qa-engineering-suite@qa-engineering-suite
```

Then start a new session, or type `/reload-plugins`. `claude plugin list` shows the version you now have. The copy changes only when the version number changes, so later commits with the same version do not reach you.

If you added the marketplace with a tag, an update stays on that tag. To move to another one, remove the marketplace, add it with the new tag in place of this one, and install again:

<!-- not run here: it needs the `claude` command and the network -->
```bash
claude plugin marketplace remove qa-engineering-suite
claude plugin marketplace add rhendont-stack/qa-engineering-suite#v0.1.0-rc.1
claude plugin install qa-engineering-suite@qa-engineering-suite
```

The first of these lines uninstalls every plugin that came from this marketplace, and lists them. Install each one again, the command guard included.

**Remove.**

<!-- not run here: it needs the `claude` command and an installed plugin -->
```bash
claude plugin uninstall qa-engineering-suite@qa-engineering-suite
claude plugin marketplace remove qa-engineering-suite
```

The second line also uninstalls every other plugin you installed from this marketplace. Leave it out to keep them. Afterwards `claude plugin list` no longer names the plugin. The records in your projects stay: see [What stays in your project](#what-stays-in-your-project).

## A bundle

Each bundle holds 8 of the 16 skills, and the two share none. Both also load the 3 subagents, so with both installed each subagent appears twice. Do not add a bundle to the full suite.

- `qa-core`: the orchestrator (the skill that plans a full audit), requirements, codebase map, test strategy, test writing, test execution, regression checks and reports.
- `qa-specialists`: API, database, security, performance, front end, mobile, mutation testing and release checks.

A bundle is not smaller on disk: each one is the same copy of the repository, with fewer skills loaded.

**Install** one of them. For the first:

```text
/plugin marketplace add rhendont-stack/qa-engineering-suite
/plugin install qa-core@qa-engineering-suite
```

For the second:

```text
/plugin marketplace add rhendont-stack/qa-engineering-suite
/plugin install qa-specialists@qa-engineering-suite
```

**Check, update and remove** as for the full suite, with the bundle's name in place of the first `qa-engineering-suite`, for example `claude plugin update qa-core@qa-engineering-suite`. The check shows 8 skills and 3 agents.

## The command guard

`qa-command-guard` is a separate plugin with no skills. It checks each Bash command that Claude Code is about to run, but only in a project where the suite has created its `.qa/` folder (its README calls that a QA workspace). It never checks other tools, such as file edits. It blocks or asks; it never allows by itself. It is one layer of protection and not a sandbox. If the check cannot start, or takes longer than the 10 seconds it is given, the command goes on with Claude Code's normal permissions and only a notice in the transcript. That is what Claude Code's documentation says; we have not tried it. The suite's `doctor` command reports one cause, a `python3` that is not found. Its [README](../plugins/qa-command-guard/README.md) gives the rules and limits.

**Install.**

```text
/plugin marketplace add rhendont-stack/qa-engineering-suite
/plugin install qa-command-guard@qa-engineering-suite
```

**Check.** Expect no skills and one hook (a command that Claude Code runs before a tool call):

<!-- not run here: it needs the `claude` command and an installed plugin -->
```bash
claude plugin details qa-command-guard@qa-engineering-suite
```

**Update** it together with the skills. With different versions it asks about the suite's own commands too. If you use a bundle, put its name in the second line; if you copied the skills, update those folders at the same time:

<!-- not run here: it needs the `claude` command and the network -->
```bash
claude plugin marketplace update qa-engineering-suite
claude plugin update qa-engineering-suite@qa-engineering-suite
claude plugin update qa-command-guard@qa-engineering-suite
```

**Remove.**

<!-- not run here: it needs the `claude` command and an installed plugin -->
```bash
claude plugin uninstall qa-command-guard@qa-engineering-suite
```

## Copy the skill folders

This installs the 16 skills without the plugin system and without the 3 subagents. The orchestrator then runs its steps itself instead of handing them to a fresh context.

**Install.** Clone the release beside your project:

<!-- not run here: it needs the network -->
```bash
git clone --branch v0.1.0-rc.1 https://github.com/rhendont-stack/qa-engineering-suite ../qa-engineering-suite
```

Copy the skills for all your projects:

```bash
mkdir -p ~/.claude/skills
cp -R ../qa-engineering-suite/skills/qa-* ~/.claude/skills/
```

For one project only, use `.claude/skills` in its root in place of `~/.claude/skills`, here and in the commands below. For another host, use the skills folder that the host documents, for example `.agents/skills/`. No host but Claude Code has been tried.

**Check.** In Claude Code, `/skills` lists them. A session that is already open should find them too; if not, type `/reload-skills`. In a terminal:

```bash
python3 ~/.claude/skills/qa-orchestrator/scripts/qa.py init
python3 ~/.claude/skills/qa-orchestrator/scripts/qa.py doctor
python3 ~/.claude/skills/qa-orchestrator/scripts/qa.py catalog list
```

Each line prints one JSON object with `"ok":true`. `init` creates the folder `.qa/` in your project, `doctor` names the tools it found on your machine, and `catalog list` names the installed skills.

**Update.** First run the commands under Remove, while the clone still holds the old release. Do not copy over the old folders: files that the new release no longer has would stay. Then get the new release into the clone, with its tag in place of this one:

<!-- not run here: it needs the network -->
```bash
git -C ../qa-engineering-suite fetch --tags
git -C ../qa-engineering-suite checkout v0.1.0-rc.1
```

Then copy the skills again, as under Install.

**Remove.** This deletes the folders whose names are in the clone, and no other skill of yours:

```bash
for skill in ../qa-engineering-suite/skills/qa-*; do
  rm -r ~/.claude/skills/"$(basename "$skill")"
done
```

### The scripts without an agent

Every skill carries the same Python program, the *kernel*, which runs commands and records their results. You can try it from the clone, without installing anything:

```bash
python3 ../qa-engineering-suite/shared/launcher/qa.py init
python3 ../qa-engineering-suite/shared/launcher/qa.py doctor
```

A new project starts as `untrusted`. In that state the program's `run` command does not start anything on your machine: it records the command as not authorized. `run --container IMAGE@DIGEST` runs it instead in a container with no network, on a copy of the project, from an image that is already on the engine. The output of `run` says how to do either, and `run --help` lists every option.

## One skill from an archive

Each release has one zip file per skill, and `SHA256SUMS`, the list of their checksums. Each skill works alone. `qa-orchestrator` is the exception in practice: it hands its steps to the other skills, and reports the steps of a missing skill as blocked.

The example uses `qa-security`. For another skill, change the name in every command. All files are on the [release page](https://github.com/rhendont-stack/qa-engineering-suite/releases/tag/v0.1.0-rc.1).

**Install.** Download the archive and the checksums into a folder beside your project. You stay in your project:

```bash
mkdir -p ../qa-download
```

<!-- not run here: it needs the network -->
```bash
curl -fL -o ../qa-download/qa-security-0.1.0-rc.1.zip https://github.com/rhendont-stack/qa-engineering-suite/releases/download/v0.1.0-rc.1/qa-security-0.1.0-rc.1.zip
curl -fL -o ../qa-download/SHA256SUMS https://github.com/rhendont-stack/qa-engineering-suite/releases/download/v0.1.0-rc.1/SHA256SUMS
```

Compare the checksum. On macOS:

```bash
(cd ../qa-download && grep qa-security-0.1.0-rc.1.zip SHA256SUMS | shasum -a 256 -c)
```

On Linux:

```bash
(cd ../qa-download && grep qa-security-0.1.0-rc.1.zip SHA256SUMS | sha256sum -c)
```

Go on only if it prints `qa-security-0.1.0-rc.1.zip: OK`. Otherwise download both files again, and do not use the archive if the check fails a second time. This finds a damaged download. It does not prove who made the file, because the list comes from the same page.

Unpack it into your skills folder. The archive holds one folder, `qa-security`, with the skill and the license. Any zip tool opens it; this uses the Python you already have:

```bash
mkdir -p ~/.claude/skills
python3 -m zipfile -e ../qa-download/qa-security-0.1.0-rc.1.zip ~/.claude/skills/
```

**Check.** In Claude Code, `/skills` lists `qa-security`. A session that is already open should find it too; if not, type `/reload-skills`. In a terminal, this prints the commands of the skill's program:

```bash
python3 ~/.claude/skills/qa-security/scripts/qa.py --help
```

The scanners of `qa-security` need a container engine; without one it only reads the code.

**Update.** Download and check the new archive with the commands above, with the new version in place of `0.1.0-rc.1` everywhere. The new `SHA256SUMS` replaces the old one. Then put the new folder in place of the old one, again with the new version in the name:

```bash
rm -r ~/.claude/skills/qa-security
python3 -m zipfile -e ../qa-download/qa-security-0.1.0-rc.1.zip ~/.claude/skills/
```

**Remove.**

```bash
rm -r ~/.claude/skills/qa-security ../qa-download
```

## Records, trust and permissions

This section uses the suite's program from a clone beside your project, as in [Copy the skill folders](#copy-the-skill-folders). If you copied the folders or unpacked an archive, the same program is `~/.claude/skills/<skill>/scripts/qa.py`. If you installed the full suite or a bundle, it is `shared/launcher/qa.py` inside the plugin's folder, which `claude plugin list --json` gives as `installPath` (we have not run it from there).

### Open a record

An answer cites a run as `EXE-` and a problem it found as `FND-`, each with a longer ID. What a run printed is in plain files, in the folder `.qa/evidence/` under the run's ID: `stdout.log`, `stderr.log`, and `command.json` with the exact command. A run that was refused has a record but no folder.

```bash
python3 ../qa-engineering-suite/shared/launcher/qa.py state show executions
python3 ../qa-engineering-suite/shared/launcher/qa.py state show findings
python3 ../qa-engineering-suite/shared/launcher/qa.py ledger verify
```

The first line lists every run with its command, its status and the reason for it. The second lists every finding. To check an answer, compare its status words with these. The third finds records and output files that were damaged or edited; when it finds none it says `"problems":[]`. It can miss records that were deleted from the end and a deleted record file, and it cannot find a careful rewrite by someone who can write to `.qa/`, and the agent can ([when it misses them](known-limits.md#safety-and-privacy)). So a clean result means that the records fit together, not that they are complete or true.

A plain test run writes no report. A full audit or a review of a change writes one into `.qa/reports/`, and you can ask for one at any time.

### Trust and permissions are two things

- **Trust** is a setting of the project. `trusted` means that its code may run on this machine, outside a container. The suite sets it when you let it run the code, and it stays until you change it. Midnight does not end it.
- **A permission** is for one kind of action, such as writing test files or installing packages. The records call it a *grant*. It ends at midnight, local time, unless you gave it another end.

To take trust back, say in a session "Set the trust of this project back to untrusted". That request was not tried in a measured run. The command behind it is run by the project's tests:

```bash
python3 ../qa-engineering-suite/shared/launcher/qa.py config set project.trust untrusted --approval "I take my trust back"
python3 ../qa-engineering-suite/shared/launcher/qa.py config show
```

The second line should show `"trust":"untrusted"`. From then on the suite's program refuses to run the project's code on this machine and records the attempt as `blocked`.

### The settings file and other people

Git sees two files of `.qa/`: `.gitignore` and the settings file, `config.json`, which holds the trust. What happens when someone else gets it:

- **By git.** In a colleague's clone the file still says `trusted`, but it does not count there. The program refuses to run the project's code, with the reason `config_drift`, until that person accepts the settings in their own words. Accepting them accepts the trust too. To start as `untrusted` instead, delete `.qa/config.json` and run `init`. The same refusal appears on your machine when a `git pull` changes the file.
- **By copying the whole folder** (a zip file, a backup, `rsync`). The copy brings the approvals with it, so the project is trusted on the other machine at once. **If you receive a project this way and did not make the copy yourself, delete its `.qa/` folder before you use the suite.**

If you do not want to share the settings, do not commit `.qa/config.json`.

## What stays in your project

Removing the skills removes nothing from your projects. The suite may have left:

- **`.qa/`**, with the evidence behind every report and the settings you approved.
- **Test files** it wrote with your permission. They are ordinary files of your project. The command below lists them; run it before you delete `.qa/`.
- **Files your own tests leave** when they run, such as caches.
- **Worktrees** (second checkouts of a commit) in `.qa/work/`. They go with the folder, but git keeps a note of each one until you prune it.
- **The settings file in git**, if you committed it. After you delete `.qa/`, git shows it as deleted; commit that.

Run it before you remove the plugin or the copied folders, or use a clone. Without a clone, the program is where [the section above](#records-trust-and-permissions) says:

```bash
python3 ../qa-engineering-suite/shared/launcher/qa.py changes list
```

This deletes the evidence for good:

```bash
rm -r .qa
git worktree prune
```

If you made a clone for this page, delete it last:

```bash
rm -rf ../qa-engineering-suite
```
