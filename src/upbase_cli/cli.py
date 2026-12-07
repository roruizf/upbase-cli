"""upbase — command line for Upbase, for humans and agents.

JSON on stdout by default (agents); --human for compact text. Errors go to stderr, exit 1.
"""
from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import re
import os
import sys
from zoneinfo import ZoneInfo

from .client import DONE, OPEN, Upbase, UpbaseError, login, session_path

APP = "https://app.upbase.io"
def _system_tz() -> str:
    """IANA name of the machine's time zone (needed for repeat rules), else UTC."""
    try:
        return open("/etc/timezone").read().strip() or "UTC"
    except OSError:
        target = os.path.realpath("/etc/localtime")
        return target.split("zoneinfo/", 1)[1] if "zoneinfo/" in target else "UTC"


TZ = os.environ.get("UPBASE_TZ") or _system_tz()  # dates are local days, like the app


# ---------- helpers
def today() -> str:
    return dt.datetime.now(ZoneInfo(TZ)).date().isoformat()


def local_day(iso: str | None) -> str | None:
    """API timestamp (UTC) -> local YYYY-MM-DD."""
    if not iso:
        return None
    t = dt.datetime.fromisoformat(iso.replace("Z", "+00:00"))
    return t.astimezone(ZoneInfo(TZ)).date().isoformat()


def recur_rule(every: str, due_day: str) -> str:
    """'15d' | '2w' | '1m' | '1y' -> the DTSTART+RRULE string the Upbase app writes."""
    m = re.fullmatch(r"(\d+)([dwmy])", every)
    if not m:
        raise SystemExit("--every must look like 15d, 2w, 1m or 1y")
    freq = {"d": "DAILY", "w": "WEEKLY", "m": "MONTHLY", "y": "YEARLY"}[m[2]]
    return f"DTSTART;TZID={TZ}:{due_day.replace('-', '')}T000000\nRRULE:FREQ={freq};INTERVAL={m[1]}"


def to_due(s: str | None) -> str | None:
    if s is None:
        return None
    if s in ("", "none", "null"):
        raise SystemExit("Clearing a date is not supported over HTTP yet (Upbase does it via WebSocket); set it in the app.")
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
        local = dt.datetime.fromisoformat(s).replace(tzinfo=ZoneInfo(TZ))  # local midnight, as the app does
        return local.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return s


def text_to_html(t: str) -> str:
    return "".join(f"<p>{html.escape(p)}</p>" for p in t.split("\n\n") if p.strip())


def html_to_text(h: str | None) -> str:
    if not h:
        return ""
    h = re.sub(r"<br\s*/?>|</(p|h\d|li|div)>", "\n", h)
    h = re.sub(r"<li[^>]*>", "- ", h)
    return html.unescape(re.sub(r"<[^>]+>", "", h)).strip()


def slim_task(t: dict, org: str) -> dict:
    lists = t.get("lists") or []
    return {
        "id": t["id"],
        "title": t.get("title"),
        "projects": [l.get("title") or l.get("list_id") or l.get("id") for l in lists],
        "project_ids": [l.get("id") or l.get("list_id") for l in lists],
        "due": local_day(t.get("due_date")),
        "start": local_day(t.get("start_date")),
        "repeat": (t.get("recur_opt") or "").split("RRULE:")[-1] or None,
        "status": "done" if t.get("status") == DONE else "open",
        "assignees": [f"{x.get('first_name', '')} {x.get('last_name', '')}".strip() for x in t.get("users") or [] if x.get("is_assignee")],
        "priority": t.get("priority") or None,
        "subtasks": f"{t.get('sub_task_completed_count', 0)}/{t.get('sub_task_count', 0)}" if t.get("sub_task_count") else None,
        "url": f"{APP}/{org}/schedule/day?t={t['id']}",
    }


def out(args, data, human_fn=None):
    if args.human and human_fn:
        human_fn(data)
    else:
        json.dump(data, sys.stdout, ensure_ascii=False, indent=1)
        sys.stdout.write("\n")


def project_ids(ub: Upbase, refs: list[str] | None) -> list[str]:
    return [ub.resolve_list(r, folder=False)["id"] for r in (refs or [])]


# ---------- commands
def cmd_whoami(ub, a):
    p = ub.profile()
    out(a, {"user": f"{p.get('first_name')} {p.get('last_name')}".strip(), "email": p.get("email"), "org": ub.org})


def cmd_projects(ub, a):
    rows = [
        {"id": l["id"], "title": l["title"], "folder": bool(l.get("is_folder")), "parent": l["_parent_title"], "depth": l["_depth"]}
        for l in ub.flat_lists()
        if not (a.folders and not l.get("is_folder"))
    ]
    if a.counts:
        cnt: dict[str, int] = {}
        for t in ub.open_tasks():
            for l in t.get("lists") or []:
                k = l.get("list_id") or l.get("id")
                cnt[k] = cnt.get(k, 0) + 1
        for r in rows:
            r["open_tasks"] = cnt.get(r["id"], 0)

    def human(rs):
        for r in rs:
            n = f"  ({r['open_tasks']})" if r.get("open_tasks") else ""
            print("  " * r["depth"] + ("📁 " if r["folder"] else "• ") + r["title"] + n + f"   [{r['id']}]")

    out(a, rows, human)


def cmd_project_create(ub, a):
    parent = ub.resolve_list(a.folder, folder=True)["id"] if a.folder else None
    lid = ub.create_list(a.title, folder=a.is_folder, parent=parent, description=a.description or "")
    out(a, {"id": lid, "title": a.title, "folder": a.is_folder, "parent": parent})


def cmd_project_rename(ub, a):
    l = ub.resolve_list(a.project)
    ub.update_list(l["id"], title=a.title)
    out(a, {"id": l["id"], "title": a.title})


def cmd_project_move(ub, a):
    l = ub.resolve_list(a.project)
    parent = None if a.to.lower() == "root" else ub.resolve_list(a.to, folder=True)["id"]
    if parent == l["id"]:
        raise SystemExit("Cannot move a folder into itself.")
    ub.move_list(l["id"], parent)
    out(a, {"id": l["id"], "title": l["title"], "parent": parent})


def cmd_project_delete(ub, a):
    l = ub.resolve_list(a.project)
    if l.get("children") and not a.force:
        raise SystemExit(f"'{l['title']}' has {len(l['children'])} children; move them first or pass --force.")
    if not a.yes:
        raise SystemExit(f"Refusing to delete '{l['title']}' ({l['id']}) without --yes.")
    ub.delete_list(l["id"])
    out(a, {"deleted": l["id"], "title": l["title"], "note": "moved to Upbase trash"})


def cmd_tasks(ub, a):
    tasks = ub.open_tasks()
    if a.project:
        ids = {ub.resolve_list(p)["id"] for p in a.project}
        # include projects inside a referenced folder
        for l in ub.flat_lists():
            if l.get("parent_id") in ids:
                ids.add(l["id"])
        tasks = [t for t in tasks if any((l.get("list_id") or l.get("id")) in ids for l in t.get("lists") or [])]
    rows = [slim_task(t, ub.org) for t in tasks]
    name = {l["id"]: l["title"] for l in ub.flat_lists()}
    for r in rows:
        r["projects"] = [name.get(i, i) for i in r["project_ids"]]
    t0 = today()
    if a.overdue:
        rows = [r for r in rows if r["due"] and r["due"] < t0]
    if a.due_before:
        rows = [r for r in rows if r["due"] and r["due"] <= a.due_before]
    if a.no_date:
        rows = [r for r in rows if not r["due"]]
    if a.search:
        q = a.search.lower()
        rows = [r for r in rows if q in (r["title"] or "").lower()]
    rows.sort(key=lambda r: (r["due"] is None, r["due"] or "", r["title"] or ""))

    def human(rs):
        for r in rs:
            flag = "⚠ " if r["due"] and r["due"] < t0 else "  "
            print(f"{flag}{r['due'] or '----------'}  {r['title']}  · {', '.join(r['projects']) or '(sin proyecto)'}  [{r['id']}]")
        print(f"-- {len(rs)} tareas abiertas")

    out(a, rows, human)


def cmd_task_get(ub, a):
    t = ub.task(a.id)
    r = slim_task(t, ub.org)
    r["description"] = html_to_text(t.get("description"))
    if a.comments:
        r["comments"] = [{"at": c.get("created_at"), "text": html_to_text(c.get("content"))} for c in ub.comments(a.id)]
    out(a, r)


def _task_fields(a) -> dict:
    f: dict = {}
    if getattr(a, "title", None):
        f["title"] = a.title
    if a.due is not None:
        f["due_date"] = to_due(a.due)
    if a.start is not None:
        f["start_date"] = to_due(a.start)
    if a.desc is not None:
        f["description"] = text_to_html(a.desc)
    if a.html is not None:
        f["description"] = a.html
    if a.priority is not None:
        f["priority"] = a.priority
    if getattr(a, "every", None):
        if not a.due:
            raise SystemExit("--every needs --due (first occurrence)")
        f["recur_opt"] = recur_rule(a.every, a.due)
    if getattr(a, "no_repeat", False):
        f["recur_opt"] = ""
    for kv in a.field or []:
        k, _, v = kv.partition("=")
        try:
            f[k] = json.loads(v)
        except json.JSONDecodeError:
            f[k] = v
    return f


def _user_id(ub, who: str) -> str:
    """'me', an email or a user id -> user id."""
    if who == "me":
        return ub.profile()["id"]
    for m in ub.members():
        if who in (m["id"], m["email"]):
            return m["id"]
    raise SystemExit(f"Unknown member: {who}. Members: " + ", ".join(m["email"] or "?" for m in ub.members()))


def _assign(ub, tid: str, who: list[str] | None) -> None:
    for w in who or []:
        ub.assign(tid, _user_id(ub, w))


def cmd_task_add(ub, a):
    ids = project_ids(ub, a.project)
    fields = _task_fields(a)
    fields.pop("title", None)
    tid = ub.create_task(a.title, ids, **fields)
    _assign(ub, tid, a.assign)
    out(a, slim_task(ub.task(tid), ub.org))


def cmd_task_update(ub, a):
    f = _task_fields(a)
    if a.project:
        f["lists"] = project_ids(ub, a.project)
    if not f and not a.assign:
        raise SystemExit("Nothing to update.")
    if f:
        ub.update_task(a.id, **f)
    _assign(ub, a.id, a.assign)
    out(a, slim_task(ub.task(a.id), ub.org))


def cmd_task_done(ub, a):
    for i in a.ids:
        if a.end:  # a recurring task only advances to its next date unless its rule is removed first
            ub.update_task(i, recur_opt="")
        ub.update_task(i, status=DONE)
    out(a, {"done": a.ids})


def cmd_task_reopen(ub, a):
    for i in a.ids:
        ub.update_task(i, status=OPEN)
    out(a, {"reopened": a.ids})


def cmd_task_delete(ub, a):
    if not a.yes:
        raise SystemExit("Refusing to delete without --yes.")
    for i in a.ids:
        ub.delete_task(i)
    out(a, {"deleted": a.ids, "note": "moved to Upbase trash"})


def cmd_comment(ub, a):
    ub.add_comment(a.id, text_to_html(a.text))
    out(a, {"task": a.id, "commented": True})


def cmd_docs(ub, a):
    l = ub.resolve_list(a.project, folder=False)
    out(a, [{"id": d["id"], "title": d.get("title"), "folder": d.get("is_folder")} for d in ub.docs(l["id"])])


def cmd_doc_get(ub, a):
    l = ub.resolve_list(a.project, folder=False)
    d = ub.doc(l["id"], a.id)
    body = d.get("description") if a.raw else html_to_text(d.get("description"))
    out(a, {"id": d["id"], "title": d.get("title"), "updated": d.get("updated_at"), "body": body})


def cmd_doc_add(ub, a):
    l = ub.resolve_list(a.project, folder=False)
    h = a.html if a.html is not None else text_to_html(a.text or "")
    did = ub.create_doc(l["id"], a.title, h)
    out(a, {"id": did, "title": a.title, "project": l["title"]})


def cmd_doc_update(ub, a):
    l = ub.resolve_list(a.project, folder=False)
    f: dict = {}
    if a.title:
        f["title"] = a.title
    if a.text is not None:
        f["description"] = text_to_html(a.text)
    if a.html is not None:
        f["description"] = a.html
    ub.update_doc(l["id"], a.id, **f)
    out(a, {"id": a.id, "updated": list(f)})


def cmd_doc_delete(ub, a):
    if not a.yes:
        raise SystemExit("Refusing to delete without --yes.")
    l = ub.resolve_list(a.project, folder=False)
    ub.delete_doc(l["id"], a.id)
    out(a, {"deleted": a.id, "note": "moved to Upbase trash"})


def cmd_links(ub, a):
    l = ub.resolve_list(a.project, folder=False)
    out(a, ub.links(l["id"]))


def cmd_link_add(ub, a):
    l = ub.resolve_list(a.project, folder=False)
    out(a, {"id": ub.add_link(l["id"], a.title, a.url), "title": a.title, "project": l["title"]})


def cmd_link_delete(ub, a):
    if not a.yes:
        raise SystemExit("Refusing to delete without --yes.")
    l = ub.resolve_list(a.project, folder=False)
    ub.delete_link(l["id"], a.id)
    out(a, {"deleted": a.id})


def cmd_section_add(ub, a):
    l = ub.resolve_list(a.project, folder=False)
    out(a, {"id": ub.create_section(l["id"], a.title), "title": a.title, "project": l["title"]})


def cmd_section_delete(ub, a):
    if not a.yes:
        raise SystemExit("Refusing to delete without --yes.")
    ub.delete_section(a.id)
    out(a, {"deleted": a.id})


def cmd_trash(ub, a):
    out(a, [{"id": t["id"], "type": t.get("model_type"), "title": t.get("title"), "at": t.get("created_at")} for t in ub.trash()])


def cmd_trash_purge(ub, a):
    if not a.yes:
        raise SystemExit("Refusing to purge without --yes.")
    for i in a.ids:
        ub.purge(i)
    out(a, {"purged": a.ids})


def cmd_login(ub, a):
    import getpass
    pw = getpass.getpass(f"Upbase password for {a.email}: ")
    login(a.email, pw)
    me = ub.profile()
    out(a, {"logged_in": me.get("email"), "session": session_path()})


# ---------- parser
def build() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="upbase", description="Unofficial Upbase CLI (private web API).")
    p.add_argument("--human", action="store_true", help="compact text instead of JSON")
    p.add_argument("--org", help="organization id (default: the only one, or $UPBASE_ORG)")
    p.add_argument("--profile", help="session profile, e.g. 'agent' -> ~/.config/upbase/session-agent.json (or $UPBASE_PROFILE)")
    sp = p.add_subparsers(dest="cmd", required=True)

    def add(name, fn, help_):
        s = sp.add_parser(name, help=help_)
        s.set_defaults(fn=fn)
        s.add_argument("--human", action="store_true", default=argparse.SUPPRESS)
        return s

    def task_opts(s):
        s.add_argument("--due", help="YYYY-MM-DD")
        s.add_argument("--start", help="YYYY-MM-DD")
        s.add_argument("--desc", help="plain-text description (paragraphs split by blank lines)")
        s.add_argument("--html", help="HTML description (overrides --desc)")
        s.add_argument("--priority", help="raw priority value")
        s.add_argument("--every", help="repeat: 15d, 2w, 1m, 1y (needs --due)")
        s.add_argument("--no-repeat", action="store_true", help="remove the repeat rule")
        s.add_argument("--field", action="append", metavar="K=V", help="extra raw field (JSON value allowed)")
        s.add_argument("--assign", action="append", metavar="WHO", help="assign to a member: email, user id or 'me' (repeatable)")

    add("whoami", cmd_whoami, "check the session")
    add("members", lambda ub, a: out(a, ub.members()), "list organization members")
    s = add("login", cmd_login, "log in with email + password (asks the password; never prints tokens)"); s.add_argument("email")

    s = add("projects", cmd_projects, "list projects and folders as a tree")
    s.add_argument("--folders", action="store_true", help="folders only")
    s.add_argument("--counts", action="store_true", help="add open task counts")

    s = add("project-create", cmd_project_create, "create a project (or a folder with --is-folder)")
    s.add_argument("title")
    s.add_argument("--folder", help="parent folder (name or id)")
    s.add_argument("--is-folder", action="store_true", help="create a folder instead of a project")
    s.add_argument("--description")

    s = add("project-rename", cmd_project_rename, "rename a project or folder")
    s.add_argument("project"); s.add_argument("title")

    s = add("project-move", cmd_project_move, "move a project/folder into a folder, or to 'root'")
    s.add_argument("project"); s.add_argument("--to", required=True)

    s = add("project-delete", cmd_project_delete, "delete a project/folder (to trash)")
    s.add_argument("project"); s.add_argument("--yes", action="store_true"); s.add_argument("--force", action="store_true")

    s = add("tasks", cmd_tasks, "list open tasks")
    s.add_argument("--project", action="append", help="project or folder (repeatable)")
    s.add_argument("--overdue", action="store_true")
    s.add_argument("--due-before", metavar="YYYY-MM-DD")
    s.add_argument("--no-date", action="store_true")
    s.add_argument("--search")

    s = add("task", cmd_task_get, "show one task")
    s.add_argument("id"); s.add_argument("--comments", action="store_true")

    s = add("task-add", cmd_task_add, "create a task")
    s.add_argument("title"); s.add_argument("--project", action="append", help="project (repeatable); none = My Tasks")
    task_opts(s)

    s = add("task-update", cmd_task_update, "update a task")
    s.add_argument("id"); s.add_argument("--title"); s.add_argument("--project", action="append", help="replace projects")
    task_opts(s)

    s = add("task-done", cmd_task_done, "complete tasks (a recurring one moves to its next date)"); s.add_argument("ids", nargs="+")
    s.add_argument("--end", action="store_true", help="remove the repeat rule first, so a recurring task closes for good")
    s = add("task-reopen", cmd_task_reopen, "reopen tasks"); s.add_argument("ids", nargs="+")
    s = add("task-delete", cmd_task_delete, "delete tasks (to trash)"); s.add_argument("ids", nargs="+"); s.add_argument("--yes", action="store_true")

    s = add("comment", cmd_comment, "comment on a task"); s.add_argument("id"); s.add_argument("text")

    s = add("docs", cmd_docs, "list notes (docs) of a project"); s.add_argument("project")
    s = add("doc", cmd_doc_get, "read a note"); s.add_argument("project"); s.add_argument("id"); s.add_argument("--raw", action="store_true", help="HTML")
    s = add("doc-add", cmd_doc_add, "create a note"); s.add_argument("project"); s.add_argument("title"); s.add_argument("--text"); s.add_argument("--html")
    s = add("doc-update", cmd_doc_update, "update a note"); s.add_argument("project"); s.add_argument("id"); s.add_argument("--title"); s.add_argument("--text"); s.add_argument("--html")
    s = add("doc-delete", cmd_doc_delete, "delete a note (to trash)"); s.add_argument("project"); s.add_argument("id"); s.add_argument("--yes", action="store_true")

    s = add("links", cmd_links, "list links of a project"); s.add_argument("project")
    s = add("link-add", cmd_link_add, "add a link (Drive, Docs, GitHub…) to a project"); s.add_argument("project"); s.add_argument("title"); s.add_argument("url")
    s = add("link-delete", cmd_link_delete, "delete a link"); s.add_argument("project"); s.add_argument("id"); s.add_argument("--yes", action="store_true")
    s = add("section-add", cmd_section_add, "add a section (stage) to a project"); s.add_argument("project"); s.add_argument("title")
    s = add("section-delete", cmd_section_delete, "delete a section"); s.add_argument("id"); s.add_argument("--yes", action="store_true")

    add("trash", cmd_trash, "list trash")
    s = add("trash-purge", cmd_trash_purge, "permanently delete trash items"); s.add_argument("ids", nargs="+"); s.add_argument("--yes", action="store_true")
    return p


def main(argv: list[str] | None = None) -> int:
    a = build().parse_args(argv)
    if a.profile:
        os.environ["UPBASE_PROFILE"] = a.profile
    try:
        a.fn(Upbase(a.org), a)
    except UpbaseError as e:
        print(f"upbase: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
