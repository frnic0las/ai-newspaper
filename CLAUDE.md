# Instructions for Claude Code

## Git workflow — MANDATORY, NO EXCEPTIONS

- NEVER commit directly to main — not even for typos, chore, or 1-line fixes
- ALWAYS create a branch before any work: `git checkout -b feat/issue-N`
  or `git checkout -b fix/short-description` for untracked fixes
- ALWAYS open a PR when done: `gh pr create` with a clear description
- NEVER merge the PR yourself — wait for review
- NEVER use `git push --force`
- The only commits allowed on main are merge commits from approved PRs

## Python environment
- ALWAYS use the existing .venv: `source .venv/bin/activate`
- NEVER create a new venv
- ALWAYS verify .gitignore is complete before first commit on a branch
- NEVER commit: .venv/, output/, logs/, .env, __pycache__/, *.pyc,
  *.pdf, .coverage, htmlcov/

## Code quality
- ALWAYS run `pytest tests/` before opening a PR
- ALWAYS update requirements.txt if new packages are added
- NEVER leave debug print() statements in production code
- Use type hints on all function signatures
- Use logging (not print) for runtime messages

## Security
- NEVER hardcode credentials, API keys or passwords
- ALL secrets come from environment variables via python-dotenv
- config.yaml is gitignored — only config.example.yaml is committed

## PR checklist — verify before every gh pr create
- [ ] Branch name is feat/issue-N
- [ ] .gitignore is complete
- [ ] No secrets in committed code
- [ ] All tests pass: pytest tests/ -v
- [ ] requirements.txt is up to date
- [ ] PR description references the GitHub issue number
