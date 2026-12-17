# Conversion runbook — ${repository}, ${branch}

**${follow_line}**

> Written by `python -m app.engine.convert prepare` from `backend/app/engine/templates/conversion-runbook*.md`.
> Do not edit it: change the templates or the inputs, and prepare again.

Worktree `${worktree}`, branch `${branch}`, from baseline `${base}`. Prepared with ${platform}.

This is a React / npm conversion. ${prepared_for} Node and npm must be installed
(the repository's page says whether this machine has what its projects ask for). The conversion installs, builds and
tests with these commands, in this order (install, build, test):

```powershell
${install_command}
${build_command}
${test_command}
```
