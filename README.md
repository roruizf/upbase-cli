# upbase-cli

Unofficial command line for [Upbase](https://upbase.io), so people and AI agents can read and
write tasks, projects, folders and notes. Upbase has no public API: this uses the private API of
its web app (`api.upbase.io/v1/`). Details and what is verified: [API.md](API.md).

> **Unofficial.** Not affiliated with or endorsed by Upbase. It calls the same endpoints the web app
> uses, with your own session, so it can break whenever Upbase changes them. Use it on your own
> account and at your own risk; check Upbase's terms before relying on it.

## Install
```bash
uv venv --python 3.12 && uv pip install -e .
.venv/bin/upbase --help
```

## Getting a session (once)
The refresh token rotates, so the CLI needs its own login, separate from your browser's.

Email + password accounts: run `upbase login you@example.com` in your own terminal; it asks the
password and stores only the tokens. Several accounts: `upbase --profile NAME login …` keeps a
separate session in `~/.config/upbase/session-NAME.json` (or set `$UPBASE_PROFILE`).

Google sign-in accounts (no password):
1. Open an incognito window, sign in at app.upbase.io.
2. DevTools console:
   `copy(JSON.stringify({access_token: localStorage.access_token, refresh_token: localStorage.refresh_token}))`
3. Close the window **without logging out**.
4. In your own terminal: paste into `~/.config/upbase/session.json` and `chmod 600` it.
The CLI refreshes tokens by itself and never prints them.

## Commands
JSON by default (for agents); `--human` for compact text. Projects and folders accept a name
(exact, or a unique prefix) or an id.

| Command | What |
|---|---|
| `whoami` | check the session |
| `login EMAIL` | email + password login (asks the password) |
| `members` | organization members (id, email, role) |
| `projects [--folders] [--counts]` | project/folder tree |
| `project-create TITLE [--folder F] [--is-folder]` | new project or folder |
| `project-rename P TITLE` · `project-move P --to F\|root` · `project-delete P --yes` | organize |
| `tasks [--project P]... [--overdue] [--due-before D] [--no-date] [--search Q]` | open tasks |
| `task ID [--comments]` | one task |
| `task-add TITLE [--project P]... [--due D] [--start D] [--desc T] [--html H] [--priority low\|medium\|high] [--every 15d] [--assign WHO]...` | create (WHO: email, user id or `me`) |
| `task-update ID [--title] [--due] [--desc] [--project P]... [--every 15d] [--no-repeat]` | edit |
| `task-done ID... [--end]` · `task-reopen ID...` · `task-delete ID... --yes` | status |
| `comment ID TEXT` | comment on a task |
| `links P` · `link-add P TITLE URL` · `link-delete P ID --yes` | project links (Drive, GitHub…) |
| `docs P` · `doc P ID [--raw]` · `doc-add P TITLE --text T` · `doc-update P ID ...` · `doc-delete P ID --yes` | notes |
| `section-add P TITLE` · `section-delete ID --yes` | sections |
| `trash` · `trash-purge ID... --yes` | trash |

Deletes go to Upbase's trash; anything destructive needs `--yes`.

## Dates and repeats
Dates are local days in `$UPBASE_TZ` (default: the machine's time zone), stored like the app does.
`--every 15d|2w|1m|1y` writes the same repeat rule as the app. Completing a repeating task only moves
it to its next date; `task-done --end` removes the rule first so it closes for good.

## Known limits
- Clearing a date, turning an existing task into a subtask and putting a task into a section are
  done by the web app over WebSocket; not supported here yet.
- Once, creating a folder produced two identical folders (not reproduced since); the smoke test
  checks for it.
- Deleting a note that embeds a Google Drive file can take over 30 s; the Drive file is not deleted.
- Completed tasks are not listed (`tasks` = open only).
- Unofficial: if Upbase changes its API, `tests/smoke_sandbox.py` will show what broke.

## Test
`tests/smoke_sandbox.py` runs every command against the real account, only inside a project
called `Sandbox`, and removes everything it created.

## License
MIT — see [LICENSE](LICENSE).
