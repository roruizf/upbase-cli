"""HTTP client for Upbase's private web API (stdlib only).

Auth: Upbase's own bearer token pair, stored in ~/.config/upbase/session.json
({"access_token", "refresh_token"}, chmod 600). Refresh rotates both tokens, so this
CLI must own its session (log in from an incognito window, never log that session out).
Tokens are never printed.
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

BASE = os.environ.get("UPBASE_API", "https://api.upbase.io/v1/")


def session_path() -> str:
    """$UPBASE_SESSION, else ~/.config/upbase/session.json, or session-<profile>.json with $UPBASE_PROFILE."""
    if os.environ.get("UPBASE_SESSION"):
        return os.path.expanduser(os.environ["UPBASE_SESSION"])
    prof = os.environ.get("UPBASE_PROFILE")
    return os.path.expanduser(f"~/.config/upbase/session{'-' + prof if prof else ''}.json")

DONE, OPEN = 10, 1
TIMEOUT = float(os.environ.get("UPBASE_TIMEOUT", "120"))  # deleting a Drive-embed note can take >30 s


class UpbaseError(Exception):
    def __init__(self, status: int, body: Any, method: str, path: str):
        self.status, self.body = status, body
        msg = body.get("message") if isinstance(body, dict) else None
        log = body.get("log") if isinstance(body, dict) else None
        super().__init__(f"{method} {path} -> HTTP {status}: {msg or body}{f' ({log})' if log else ''}")


def _load() -> dict:
    path = session_path()
    try:
        with open(path) as f:
            return json.load(f)
    except FileNotFoundError:
        raise SystemExit(f"No session at {path}. Run `upbase login EMAIL` (see README: 'Getting a session').")


def _save(s: dict) -> None:
    path = session_path()
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    tmp = path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(s, f)
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)


def login(email: str, password: str) -> None:
    """Email + password login (POST auth); saves a fresh token pair for this CLI only."""
    code, out = _send("POST", "auth", {"email": email, "password": password})
    d = (out or {}).get("data") or {}
    if code != 200 or not d.get("access_token"):
        out = {k: v for k, v in (out or {}).items() if k != "data"}
        raise UpbaseError(code, out, "POST", "auth")
    _save({"access_token": d["access_token"], "refresh_token": d.get("refresh_token")})


def _parse(raw: bytes) -> Any:
    txt = raw.decode(errors="replace").strip()
    if not txt:
        return {}
    try:
        return json.loads(txt)
    except json.JSONDecodeError:
        # The API sometimes concatenates two JSON objects on errors: keep the first.
        try:
            return json.JSONDecoder().raw_decode(txt)[0]
        except json.JSONDecodeError:
            return {"raw": txt[:500]}


def _send(method: str, path: str, body: Any = None, token: str | None = None, params: dict | None = None):
    url = BASE + path.lstrip("/")
    if params:
        url += ("&" if "?" in url else "?") + urllib.parse.urlencode({k: v for k, v in params.items() if v is not None})
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Content-Type", "application/json")
    req.add_header("Accept", "application/json")
    req.add_header("User-Agent", "upbase-cli/0.1")
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            return r.status, _parse(r.read())
    except urllib.error.HTTPError as e:
        return e.code, _parse(e.read())


def refresh() -> None:
    s = _load()
    code, out = _send("POST", "auth/refresh", {"token": s.get("refresh_token")})
    d = (out or {}).get("data") or {}
    if code != 200 or not d.get("access_token"):
        raise UpbaseError(code, out, "POST", "auth/refresh")
    s["access_token"] = d["access_token"]
    if d.get("refresh_token"):
        s["refresh_token"] = d["refresh_token"]
    _save(s)


def request(method: str, path: str, body: Any = None, params: dict | None = None) -> Any:
    """Return the `data` field of a successful response; refresh once on 401."""
    s = _load()
    code, out = _send(method, path, body, s.get("access_token"), params)
    if code == 401:
        refresh()
        code, out = _send(method, path, body, _load()["access_token"], params)
    if code >= 400 or (isinstance(out, dict) and isinstance(out.get("code"), int) and out["code"] >= 400):
        raise UpbaseError(code, out, method, path)
    return out.get("data") if isinstance(out, dict) else out


class Upbase:
    """Thin domain layer. Projects and folders are both 'lists' in the API."""

    def __init__(self, org: str | None = None):
        self._org = org or os.environ.get("UPBASE_ORG")
        self._lists: list[dict] | None = None

    # --- org / auth
    def profile(self) -> dict:
        return request("GET", "profile")

    @property
    def org(self) -> str:
        if not self._org:
            orgs = request("GET", "organizations")
            if len(orgs) != 1:
                raise SystemExit("Several organizations: set UPBASE_ORG. " + ", ".join(f"{o['id']}={o['title']}" for o in orgs))
            self._org = orgs[0]["id"]
        return self._org

    def o(self, path: str) -> str:
        return f"organizations/{self.org}/{path}"

    # --- projects & folders
    def lists(self, fresh: bool = False) -> list[dict]:
        if self._lists is None or fresh:
            self._lists = request("GET", self.o("lists")) or []
        return self._lists

    def flat_lists(self) -> list[dict]:
        out: list[dict] = []

        def walk(ls, parent=None, depth=0):
            for l in ls:
                out.append({**l, "_parent_title": parent, "_depth": depth})
                walk(l.get("children") or [], l["title"], depth + 1)

        walk(self.lists())
        return out

    def resolve_list(self, ref: str, folder: bool | None = None) -> dict:
        """Find a project/folder by id or by title (case-insensitive, exact, then unique prefix)."""
        items = self.flat_lists()
        if folder is not None:
            items = [l for l in items if bool(l.get("is_folder")) == folder]
        for l in items:
            if l["id"] == ref:
                return l
        low = ref.strip().lower()
        exact = [l for l in items if l["title"].strip().lower() == low]
        hits = exact or [l for l in items if l["title"].strip().lower().startswith(low)]
        kind = "folder" if folder else "project" if folder is False else "project/folder"
        if len(hits) == 1:
            return hits[0]
        if not hits:
            raise SystemExit(f"No {kind} matches '{ref}'.")
        raise SystemExit(f"'{ref}' is ambiguous: " + "; ".join(f"{l['title']} ({l['id']})" for l in hits))

    def create_list(self, title: str, folder: bool = False, parent: str | None = None, description: str = "") -> str:
        body = {
            "title": title,
            "description": description,
            "is_folder": folder,
            "list_type": "allow_guest" if folder else "member_only",
            "list_privacy": "public" if folder else "private",
            "default_task_view": "board" if folder else "list",
        }
        if parent:
            body["parent_id"] = parent
        lid = request("POST", self.o("lists"), body)
        self._lists = None
        return lid

    def update_list(self, list_id: str, **fields) -> None:
        request("PUT", self.o(f"lists/{list_id}"), fields)
        self._lists = None

    def move_list(self, list_id: str, parent_id: str | None) -> None:
        request("PUT", self.o(f"lists/{list_id}/move"), {"parent_id": parent_id or ""})
        self._lists = None

    def delete_list(self, list_id: str) -> None:
        request("DELETE", self.o(f"lists/{list_id}"))
        self._lists = None

    # --- tasks
    def open_tasks(self) -> list[dict]:
        return request("GET", self.o("tasks"), params={"v": 2}) or []

    def task(self, task_id: str) -> dict:
        return request("GET", self.o(f"tasks/{task_id}"))

    def create_task(self, title: str, list_ids: list[str], **fields) -> str:
        return request("POST", self.o("tasks"), {"title": title, "lists": list_ids, **fields})

    def update_task(self, task_id: str, **fields) -> None:
        request("PUT", self.o(f"tasks/{task_id}"), fields)

    def members(self) -> list[dict]:
        """Organization members: [{id (user id), email, name, role}]."""
        out = []
        for m in request("GET", self.o("users")) or []:
            u = m.get("user") or {}
            out.append({"id": u.get("id"), "email": m.get("email") or u.get("email"),
                        "name": f"{u.get('first_name', '')} {u.get('last_name', '')}".strip(), "role": m.get("org_role")})
        return out

    def assign(self, task_id: str, user_id: str) -> None:
        request("POST", self.o(f"tasks/{task_id}/assign/{user_id}"))

    def unassign(self, task_id: str, user_id: str) -> None:
        request("DELETE", self.o(f"tasks/{task_id}/unassign/{user_id}"))

    def delete_task(self, task_id: str) -> None:
        request("DELETE", self.o(f"tasks/{task_id}"))

    def comments(self, task_id: str) -> list[dict]:
        return request("GET", self.o(f"tasks/{task_id}/comments")) or []

    def add_comment(self, task_id: str, html: str) -> None:
        request("POST", self.o(f"tasks/{task_id}/comments"), {"content": html, "tagged_users": []})

    # --- docs (notes); body is HTML in `description`
    def docs(self, list_id: str) -> list[dict]:
        return request("GET", self.o(f"lists/{list_id}/docs"), params={"view": "sidebar"}) or []

    def doc(self, list_id: str, doc_id: str) -> dict:
        return request("GET", self.o(f"lists/{list_id}/docs/{doc_id}"))

    def create_doc(self, list_id: str, title: str, html: str) -> str:
        return request("POST", self.o(f"lists/{list_id}/docs"), {"title": title, "description": html})

    def update_doc(self, list_id: str, doc_id: str, **fields) -> None:
        request("PUT", self.o(f"lists/{list_id}/docs/{doc_id}"), fields)

    def delete_doc(self, list_id: str, doc_id: str) -> None:
        request("DELETE", self.o(f"lists/{list_id}/docs/{doc_id}"))

    # --- links (Links module; grouped, new ones land in the default group)
    def links(self, list_id: str) -> list[dict]:
        out = []
        for g in request("GET", self.o(f"lists/{list_id}/links")) or []:
            for c in g.get("children") or []:
                out.append({"id": c["id"], "title": c.get("title"), "url": c.get("url"), "group": g.get("title")})
        return out

    def add_link(self, list_id: str, title: str, url: str) -> str:
        return request("POST", self.o(f"lists/{list_id}/links"), {"title": title, "url": url})

    def delete_link(self, list_id: str, link_id: str) -> None:
        request("DELETE", self.o(f"lists/{list_id}/links/{link_id}"))

    # --- sections (stages)
    def create_section(self, list_id: str, title: str) -> str:
        return request("POST", f"/organizations/{self.org}/lists/{list_id}/stages", {"title": title})

    def delete_section(self, stage_id: str) -> None:
        request("DELETE", f"/organizations/{self.org}/stages/{stage_id}")

    # --- trash
    def trash(self) -> list[dict]:
        return request("GET", self.o("trash-items")) or []

    def purge(self, trash_id: str) -> None:
        request("DELETE", self.o(f"trash-items/{trash_id}"))
