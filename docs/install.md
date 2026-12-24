# Install

This page installs release `v0.1.0-rc.1` of the suite, checks it, updates it and removes it. The suite is experimental: [README](../README.md) says what was measured and what to expect.

**What has been tried.** Before this page was written, an earlier version of each plugin of the marketplace had been installed with Claude Code 2.1.321 from a local copy of this repository, never from GitHub ([milestone 5a report](reports/milestone-5a.md)). The plugin commands below follow Claude Code's documentation as it was on 2026-12-24 ([installing plugins](https://code.claude.com/docs/en/plugins/install), [command reference](https://code.claude.com/docs/en/plugins/cli-reference), [skills](https://code.claude.com/docs/en/skills)). The steps to update and remove a plugin were not tried with this suite. The check of the marketplace install is in the [release notes](https://github.com/rhendont-stack/qa-engineering-suite/releases/tag/v0.1.0-rc.1). The shell commands for [copying the folders](#copy-the-skill-folders) and for [an archive](#one-skill-from-an-archive) are run by the project's tests, except the downloads.

## What you need

- Python 3.9 or later, reachable as `python3`. It needs no packages. `python3 --version` shows yours.
- git. Without it the suite still runs, but it cannot tell which commit a result belongs to.
- Claude Code for the plugin commands. Other hosts that read [Agent Skills](https://agentskills.io) can use the copied folders.
- Optional: a container engine such as Docker. The scanners, the load test and the browser checks run only in containers. Without an engine those steps are reported as blocked, not as passed.

macOS and Linux are where the suite's own tests run. **Windows** is best effort: nobody has tried it, and every skill calls `python3` by that name, which a Windows installation of Python may not provide. The Windows Subsystem for Linux is the better bet there; it is untested too.

## Which way to install

| You want | Use |
|---|---|
| All 16 skills and the 3 subagents (helper agents that run one step each with a fresh context) | [The full suite](#the-full-suite-from-the-marketplace) |
| Half of the skills | [A bundle](#a-bundle) |
| A check on every shell command the agent runs while a QA workspace is active | [The command guard](#the-command-guard), beside any of the others |
| No plugin, or a host other than Claude Code | [Copy the skill folders](#copy-the-skill-folders) |
| One skill, with a checksum | [An archive](#one-skill-from-an-archive) |

Choose one way for the skills. Two ways at once put the same skill under two names.

Lines that start with `/` are typed inside a Claude Code session. All other commands go in a terminal, in the root of your own project, one after another in the same window.

## The full suite, from the marketplace

A marketplace is a list of plugins that Claude Code can install from. This repository is one.

**Install.**

```text
/plugin marketplace add rhendont-stack/qa-engineering-suite
/plugin install qa-engineering-suite@qa-engineering-suite
```

From Claude Code 2.1.339 on, the second line installs for your user, in all your projects. An earlier version may open a panel first: choose the install for you (user scope). If the skills do not appear, type `/reload-plugins`.

The first line follows the `main` branch. To stay on this release, name its tag instead:

```text
/plugin marketplace add rhendont-stack/qa-engineering-suite#v0.1.0-rc.1
```

From Claude Code 2.1.275 on, one line does both steps:

```text
/plugin install qa-engineering-suite --marketplace rhendont-stack/qa-engineering-suite
```

The plugin is a copy of the whole repository, about 28 MB, tests and synthetic projects included.

**Check.** Type `/` and look for names that start with `qa-engineering-suite:qa-`. Or list what the plugin holds, in a terminal; expect 16 skills and 3 agents:

<!-- not run here: it needs the `claude` command and an installed plugin -->
```bash
claude plugin details qa-engineering-suite@qa-engineering-suite
```

**Update.** Claude Code does not update plugins of this marketplace by itself unless you turn that on. In a terminal:

<!-- not run here: it needs the `claude` command and the network -->
```bash
claude plugin marketplace update qa-engineering-suite
claude plugin update qa-engineering-suite@qa-engineering-suite
```

Then start a new session, or type `/reload-plugins`. The copy changes only when the version number changes, so later commits with the same version do not reach you. If you added the marketplace with a tag, remove it and add it again with the new tag.

**Remove.**

<!-- not run here: it needs the `claude` command and an installed plugin -->
```bash
claude plugin uninstall qa-engineering-suite@qa-engineering-suite
claude plugin marketplace remove qa-engineering-suite
```

The second line also uninstalls every other plugin you installed from this marketplace. Leave it out to keep them. The records in your projects stay: see [What stays in your project](#what-stays-in-your-project).

## A bundle

Each bundle holds 8 of the 16 skills, and the two share none. Both also load the 3 subagents, so with both installed each subagent appears twice. Do not add a bundle to the full suite.

- `qa-core`: the orchestrator (the skill that plans a full audit), requirements, codebase map, test strategy, test writing, test execution, regression checks and reports.
- `qa-specialists`: API, database, security, performance, front end, mobile, mutation testing and release checks.

A bundle is not smaller on disk: each one is the same copy of the repository, with fewer skills loaded.

**Install** one of them:

```text
/plugin marketplace add rhendont-stack/qa-engineering-suite
/plugin install qa-core@qa-engineering-suite
/plugin install qa-specialists@qa-engineering-suite
```

**Check, update and remove** as for the full suite, with the bundle's name in place of the first `qa-engineering-suite`, for example `claude plugin update qa-core@qa-engineering-suite`. The check shows 8 skills and 3 agents.

## The command guard

`qa-command-guard` is a separate plugin with no skills. It checks every shell command that Claude Code is about to run, but only in a project where the suite has created its `.qa/` folder. It blocks or asks; it never allows by itself. It is one layer of protection and not a sandbox. Its [README](../plugins/qa-command-guard/README.md) gives the rules and limits.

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

**Update** it together with the skills, never alone. With different versions it asks about the suite's own commands too:

<!-- not run here: it needs the `claude` command and the network -->
```bash
claude plugin marketplace update qa-engineering-suite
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

For one project only, use `.claude/skills` in its root in place of `~/.claude/skills`. For another host, use the skills folder that the host documents, for example `.agents/skills/`. No host but Claude Code has been tried.

**Check.** In Claude Code, `/skills` lists them. In a terminal:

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

A new project starts as `untrusted`. In that state the program's `run` command does not start anything on your machine: it records the command as not authorized. `run --container IMAGE@DIGEST` runs it instead in a container with no network, on a copy of the project, from an image that is already on the engine. The output of `run` says how to do either.

## One skill from an archive

Each release has one zip file per skill, and `SHA256SUMS`, the list of their checksums. Each skill works alone. `qa-orchestrator` is the exception in practice: it hands its steps to the other skills, and reports the steps of a missing skill as blocked.

The example uses `qa-security`. For another skill, change the name in every command. All files are on the [release page](https://github.com/rhendont-stack/qa-engineering-suite/releases/tag/v0.1.0-rc.1).

**Install.** Download the archive and the checksums into a new folder:

```bash
mkdir ../qa-download
cd ../qa-download
```

<!-- not run here: it needs the network -->
```bash
curl -fLO https://github.com/rhendont-stack/qa-engineering-suite/releases/download/v0.1.0-rc.1/qa-security-0.1.0-rc.1.zip
curl -fLO https://github.com/rhendont-stack/qa-engineering-suite/releases/download/v0.1.0-rc.1/SHA256SUMS
```

Compare the checksum. On macOS:

```bash
grep qa-security-0.1.0-rc.1.zip SHA256SUMS | shasum -a 256 -c
```

On Linux:

```bash
grep qa-security-0.1.0-rc.1.zip SHA256SUMS | sha256sum -c
```

Go on only if it prints `qa-security-0.1.0-rc.1.zip: OK`. This finds a damaged download. It does not prove who made the file, because the list comes from the same page.

Unpack it into your skills folder. The archive holds one folder, `qa-security`, with the skill and the license. It is stored without compression, so any zip tool opens it; this uses the Python you already have:

```bash
mkdir -p ~/.claude/skills
python3 -m zipfile -e qa-security-0.1.0-rc.1.zip ~/.claude/skills/
```

**Check.** In Claude Code, `/skills` lists `qa-security`. In a terminal, this prints the commands of the skill's program:

```bash
python3 ~/.claude/skills/qa-security/scripts/qa.py --help
```

**Update.** Download and check the new archive, remove the old folder, then unpack.

**Remove.**

```bash
rm -r ~/.claude/skills/qa-security
```

## What stays in your project

The suite writes its records into the folder `.qa/` in the root of your project. Removing the skills does not remove that folder. It holds the evidence behind every report, and the settings you approved, in `.qa/config.json`. Delete it when you no longer need the evidence; that cannot be undone. A file inside it keeps everything but the settings out of git.
