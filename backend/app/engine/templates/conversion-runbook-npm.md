# Conversion runbook — ${repository}, ${branch}

**GitHub Copilot users: follow section A. Claude Code users: follow section B.**

> Written by `python -m app.engine.convert prepare` from `backend/app/engine/templates/conversion-runbook*.md`.
> Do not edit it: change the templates or the inputs, and prepare again.

Worktree `${worktree}`, branch `${branch}`, from baseline `${base}`. Prepared with ${platform}.

This is a React / npm conversion. It is prepared for both assistants: GitHub Copilot (section A) and Claude Code
(section B). Use whichever is installed on this machine, and follow only its section. Node and npm must be installed
(the repository's page says whether this machine has what its projects ask for). The conversion installs, builds and
tests with:

- install: `${install_command}`
- build: `${build_command}`
- test: `${test_command}`
