# Contributing

Thanks for helping! Small, focused pull requests are easiest to review.

1. Fork, create a branch, make your change.
2. Run the tests: `cd stack/app && pip install -r requirements.txt -r requirements-dev.txt && DATA_DIR=/tmp/cc pytest -q tests`
   No Python on your computer? Run them in Docker from the repo folder (works in PowerShell too):
   `docker run --rm -v "${PWD}:/src" -w /src/stack/app python:3.12-slim sh -c "pip install -q -r requirements.txt -r requirements-dev.txt && DATA_DIR=/tmp/cc python -m pytest -q tests"`
   (`docker compose build` also runs every test while building the image.)
3. Never commit real phone numbers, SIP details, API keys or personal data. CI runs gitleaks on every PR.
4. Open a pull request against `main`. CI must pass and a maintainer must approve.

Out of scope: bulk / list dialling, caller ID spoofing, removing the AI disclosure. PRs adding these will be closed.
