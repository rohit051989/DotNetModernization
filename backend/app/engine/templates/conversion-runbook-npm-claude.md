## B. Claude Code
${unsafe}
Claude Code works in the worktree's folder. Its instructions, `${instructions}`, tell it to install, build and test with
the commands above.

| File | What it is |
|---|---|
| `${instructions}` | The instructions for this conversion: the plan (the work items in order) and the rules. Loaded when Claude Code starts. |
| `.claude/skills/<work item>/SKILL.md` | One skill per work item: what to change, where, and when it is done. |
| `${settings}` | The guardrails Claude Code enforces, not only states: no `git push`, no history rewriting. |
| `.claude/conversion/` | The decision sheet the instructions point to, and the inputs manifest. |
${own_claude_md}
### B1. Start Claude Code at the worktree's root

Start it **in the worktree's root folder**, `${worktree}`, never in the registered checkout or a folder above the
worktree: Claude Code reads its project settings (the guardrails) only from the folder it starts in:

```powershell
cd "${worktree}"
${install_command}
claude
```

Check that this shows `${branch}`:

```powershell
git -C "${worktree}" branch --show-current
```

### B2. Send the first message

Send this message exactly as written. Do not add to it or reword it:

```text
${opening}
```
${design_questions}
### B3. Permission prompts

- **To run a build, test or install command:** allow it **once** (Yes).
- **To edit a file in the worktree:** allow it **once**, or switch to accepting edits for this session (Shift+Tab).

When it asks one of these, send the reply under it.

**For a credential, a secret, a sign-in, a new global tool or a change outside the repository:** reply

```text
No. Continue without it.
```

**For a value it does not have (host name, URL, path):** reply

```text
Do not invent it. Read it from configuration by name and continue.
```

**To choose between options (other than its design questions):** reply

```text
Continue with your recommended option.
```

**Whether to continue after a pause:** reply

```text
Continue.
```

Never choose "Yes, and don't ask again" for a command: in a git worktree Claude Code saves that answer in the
registered checkout's `.claude/settings.local.json`, outside this conversion. If a command has run ${stuck_minutes} minutes
with no output, press **Esc** and send:

```text
That command did not finish. Run it again, or continue without it and say so.
```

### B4. An interrupted session

Continue the same conversation from the same folder:

```powershell
cd "${worktree}"
claude --continue
```

Then send:

```text
Continue.
```

### B5. Check that each work item was committed

Each work item is committed on its own, naming it. This lists the commits since the inputs:

```powershell
git -C "${worktree}" log --oneline ${head}..HEAD
```

${work_items}

If one is missing, send:

```text
Commit each work item that is not committed yet on its own, naming it.
```

Then send this, and wait until it has:

```text
Commit all remaining changes on the current branch.
```

This must print nothing:

```powershell
git -C "${worktree}" status --porcelain
```

### B6. Verify

Verification of a React / npm conversion is not available yet: the verifier builds and tests .NET solutions only. Review
the branch's commits yourself.
