# Upbase private API — reverse-engineered notes

Unofficial. Derived from the public web bundle of app.upbase.io (2026-12-07) and verified
against a real account. No public docs exist; Upbase lists a public API on its roadmap.

## Base and auth
- Base: `https://api.upbase.io/v1/` (time tracking: `/v1.0/time-tracking`).
- Header: `Authorization: Bearer <access_token>`; JSON in/out; responses `{code, data, paging?}`.
- Tokens: Upbase's own (not Firebase). Web stores them in localStorage `access_token` / `refresh_token`.
- Refresh: `POST auth/refresh {"token": refresh_token}` -> `data.access_token`, `data.refresh_token`
  (rotates: the CLI needs its own session, separate from the browser's).
- Login alternatives in the bundle: `POST auth {email,password}`, `POST auth/gmail {gmail_token}`.
- Local session file: `~/.config/upbase/session.json` (chmod 600, never in the repo).

## Verified (2026-12-07)
| Op | Call | Notes |
|---|---|---|
| profile | `GET profile` | |
| orgs | `GET organizations` | one org |
| projects + folders | `GET organizations/{org}/lists` | tree; folders have `is_folder: true` and `children` |
| project | `GET organizations/{org}/lists/{list}` | |
| open tasks | `GET organizations/{org}/tasks?v=2` | completed tasks (status 10) not included |
| task | `GET organizations/{org}/tasks/{id}` | 500 after delete |
| create task | `POST organizations/{org}/tasks {"title","lists":[list_id],"due_date"?}` | `lists` = array of id strings; returns id in `data` |
| update | `PUT organizations/{org}/tasks/{id} {partial fields}` | |
| complete | `PUT organizations/{org}/tasks/{id} {"status":10}` | recurring tasks: `PUT .../tasks/{id}/done` |
| delete | `DELETE organizations/{org}/tasks/{id}` | goes to trash |
| trash | `GET organizations/{org}/trash-items`, `DELETE .../trash-items/{id}` | purge |

Task status: 1 open, 10 done. Task `lists` read back as objects `{id, title, stage{id,title}}`.

## Verified in stage 2 (2026-12-07)
| Op | Call | Notes |
|---|---|---|
| create project/folder | `POST organizations/{org}/lists` | needs `is_folder`, `list_type` (`member_only` project / `allow_guest` folder), `list_privacy`, `default_task_view` (`list`/`board`), optional `parent_id` |
| rename | `PUT organizations/{org}/lists/{id} {"title"}` | |
| move | `PUT organizations/{org}/lists/{id}/move {"parent_id": id or ""}` | `""` = root |
| delete project | `DELETE organizations/{org}/lists/{id}` | to trash |
| docs | `GET .../lists/{l}/docs?view=sidebar`, `GET/PUT/DELETE .../docs/{id}`, `POST .../docs {"title","description"}` | body is HTML in `description` (web also stores TipTap JSON in `description_json`; HTML alone renders) |
| task comments | `POST /organizations/{org}/tasks/{id}/comments {"content": html, "tagged_users": []}`, `GET` same | |
| sections | `POST /organizations/{org}/lists/{l}/stages {"title"}`, `DELETE /organizations/{org}/stages/{id}` | assigning a task to a section over HTTP did not work (web uses WebSocket `stage_task`) |
| due date | `due_date` accepts ISO string or unix seconds | clearing it over HTTP not found (null ignored, "" / 0 rejected) |
| plan | `GET /organizations/{org}/subscriptions/current-plan` | PREMIUM, `upper_limit` 5 |

## Verified in stage 3 (2026-12-07)
| Op | Call | Notes |
|---|---|---|
| login | `POST auth {"email","password"}` | `data.access_token` + `data.refresh_token`; used by `upbase login` |
| upload | `POST organizations/{org}/upload-file` (multipart, field `file`) | returns an image object `{type,url,org_url,org_width,org_height,file_name,cloud_name,cloud_id,file_size}` |
| members | `GET organizations/{org}/users` | `[{email, org_role, user{id,…}}]` |
| assign | `POST organizations/{org}/tasks/{id}/assign/{user_id}` | task `users[].is_assignee`; unassign `DELETE …/unassign/{user_id}` (not tested) |
| avatar | `PUT profile {"avatar": <image object from upload-file>}` | a plain URL string is rejected (`sdkcm.Image`) |

Project module switches are booleans on the list: `tasks`, `docs`, `files`, `links`, `calendar`,
`messages`, `chat`, `profit` (plus `list_status`, `allow_guest`, `default_task_view`, `close_flag`,
`company_id`, `start_date`, `due_date`).

## Seen in the bundle, not yet tested
Docs `organizations/{org}/lists/{list}/docs[/{id}]`, comments, tags, stages (sections),
messages, list create/delete (`POST organizations/{org}/lists`?, `DELETE .../lists/{id}`),
`tasks/filter`, assign/follow. Full list: `spike/endpoints-from-bundle.txt`.
