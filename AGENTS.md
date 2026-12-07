# upbase-cli — agent notes

- Run the CLI as `.venv/bin/upbase` (Python 3.12+ venv, e.g. `uv venv --python 3.12`).
- Writing to Upbase changes a real account: follow the consent rules of the workspace that calls
  you. Use a project named `Sandbox` for tests.
- Never print, log or commit `~/.config/upbase/session.json` (it grants full account access).
- After changing the client, run `.venv/bin/python tests/smoke_sandbox.py` (all checks must pass).
- API knowledge lives in `API.md`; update it when you verify a new endpoint.
