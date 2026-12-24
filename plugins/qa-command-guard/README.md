# qa-command-guard

An opt-in plugin for the QA Engineering Suite. It adds one hook that checks every Bash command Claude Code is about to run
with the suite's own command guard (the same rules `qa run` applies), but only while a QA workspace is active.

It is not part of the full `qa-engineering-suite` plugin or of the `qa-core` and `qa-specialists` bundles. Install it
separately, and only if you want that check on every Bash command while a QA workspace is active, not only on the
commands a QA run starts.

## When it is active

The hook looks for a `.qa/config.json` in the session's working directory and its parents (the kernel's own workspace
lookup). With none, it says nothing and the host's usual permission flow applies. Tools other than Bash are never checked.

## What it decides

The command is classified with the declared activity `static-analysis`, the least one, so every rule that adds an
activity shows up as a grant.

| Guard answer | Hook decision | Reason shown |
| --- | --- | --- |
| `deny` | `deny` | `qa-command-guard: <rule id>: <reason>` |
| `require_grant` | `ask` | names the activities the command needs a grant for |
| `allow` | no decision | the host's own permission flow applies |

A call of the suite's launcher (`python3 <skill-dir>/scripts/qa.py ...`) with no shell metacharacter gets no decision:
`qa run` applies the same guard to what it runs. Only the launcher the suite ships passes: its bytes match
`scripts/launcher.sha256`; its directory holds no importable file but the skills' helper scripts, byte for byte (listed
in the same file); and the `_kernel/` beside it carries this plugin's kernel manifest, matches it, and holds only
directories and regular files, with no compiled code. Any other call of that shape goes to the guard.

So update this plugin and the suite's skills together. With different versions, or with a `__pycache__` folder left in a
skill's `scripts/` directory, launcher calls go to the guard like any other command, and you may get extra permission
questions that do not name this cause. It fails safe: no call is let through because of it. To end it, bring both to the same version,
or reinstall the skill that holds the folder.

## Limits

The guard's time on a command grows faster than the command's length, and the host gives the hook 10 seconds. Measured
end to end on the two test interpreters, commands made of many short units took about 0.9 s at 4 KiB, 2.7 s at 8 KiB and
10 s or more at 16 KiB, so the hook checks commands of at most 4096 bytes (counted in bytes) and asks for a larger one,
naming its size. Where the platform has `SIGALRM`, the check also runs under a 5 second deadline and asks with the reason
`deadline` when it expires. Where it does not (Windows), the size limit alone applies. If the hook still runs past the
host's 10 seconds, the host stops waiting and the command goes on unchecked, as when the hook cannot start (see
[Install](#install)).

If the hook starts but cannot read its input, the workspace config or the guard's policy, or hits any other error, it asks
(`qa-command-guard could not check this command: <error class>`). When it runs to its end, it always exits 0.

## Install

From the marketplace:

```text
/plugin marketplace add rhendont-stack/qa-engineering-suite
/plugin install qa-command-guard@qa-engineering-suite
```

Python 3.9 or newer, standard library only. The kernel is vendored in `scripts/_kernel/` and kept current by
`tools/vendor_kernel.py`; the hook never imports from anywhere else.

**If the hook cannot start, the command goes through unchecked.** This is so when `python3` is not found, and for any other
cause. Claude Code then continues with its normal permission flow and shows only a notice in the transcript. The same
holds when the hook runs out of the host's time. This is what Claude Code's hook documentation says; we have not tried it.
The suite's `qa doctor` reports a `python3` that is not found.

On 2026-12-24 the guard was installed from GitHub with Claude Code 2.1.321 on macOS, from the terminal, and the CLI listed
its one hook. No session ran with it installed that way.
