## A. GitHub Copilot
${unsafe}
### A1. Open the worktree in VS Code

Open the folder `${worktree}` in VS Code (**File > Open Folder**): this conversion's own folder, never the registered
checkout. Check that the Git branch shown is `${branch}`. Run this in a terminal there first, so the build and the
tests can run:

```powershell
${install_command}
```

### A2. Open Copilot Chat in agent mode and send the first message

Open **Copilot Chat**, choose **Agent** mode, and start a **new** chat. Send this message exactly as written. Do not add to
it or reword it:

```text
${opening}
```
${design_questions}
### A3. Standard replies

- **To run a build, test or install command:** allow it **once**.

When the agent asks one of these, send the reply under it.

**Branch, Git strategy, commits:** reply

```text
Work on the current branch and do not create another branch. Commit each instruction on its own once it builds, naming it in the commit message.
```

**Whether to plan, or to execute the plan:** reply

```text
Proceed.
```

**To choose between options (other than its design questions):** reply

```text
Continue with your recommended option.
```

**For a credential, a secret, a sign-in, a new global tool or a change outside the repository:** reply

```text
No. Continue without it.
```

**For a value it does not have (host name, URL, path):** reply

```text
Do not invent it. Read it from configuration by name and continue.
```

**Whether to continue after a pause:** reply

```text
Continue.
```

Anything else: decide for yourself, and note what you sent.

### A4. A stuck command

If a command has run ${stuck_minutes} minutes with no output, stop it (**Ctrl+C** in its terminal) and send:

```text
That command did not finish. Run it again, or continue without it and say so.
```

### A5. When the agent stops or reports done

If the agent stops without its done report (the three results from the first message), send:

```text
Continue.
```

When it reports done, check that its report gives all three results (build, tests, configuration files), each with
the command it ran. If one is missing, send:

```text
Report done only after every check in my first message, each with the command you ran and its result.
```

Then send this, and wait until it has:

```text
Commit all remaining changes on the current branch.
```

This must print nothing:

```powershell
git -C "${worktree}" status --porcelain
```

### A6. Verify

Verification of a React / npm conversion is not available yet: the verifier builds and tests .NET solutions only. Review
the branch's commits yourself:

```powershell
git -C "${worktree}" log --oneline ${head}..HEAD
```
