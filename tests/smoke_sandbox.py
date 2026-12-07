"""End-to-end smoke test against the real account, confined to the 'Sandbox' project.

Run: .venv/bin/python tests/smoke_sandbox.py
Creates only items prefixed 'ZZ-smoke', checks each by reading it back, then deletes and
purges them from trash (also on failure). Exit 0 = all checks passed.
"""
import contextlib
import io
import json
import sys

from upbase_cli.cli import TZ, main, to_due
from upbase_cli.client import Upbase

PFX = "ZZ-smoke"
checks: list[tuple[str, bool]] = []


def run(*argv):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = main(list(argv))
    if rc != 0:
        raise RuntimeError(f"upbase {' '.join(argv)} -> rc {rc}")
    return json.loads(buf.getvalue())


def check(name, cond):
    checks.append((name, bool(cond)))
    print(("PASS " if cond else "FAIL ") + name)


def cleanup():
    ub = Upbase()
    for l in ub.flat_lists():
        if l["title"].startswith(PFX) and not l.get("children"):
            ub.delete_list(l["id"])
    for l in Upbase().flat_lists():
        if l["title"].startswith(PFX):
            ub.delete_list(l["id"])
    for t in ub.open_tasks():
        if (t.get("title") or "").startswith(PFX):
            ub.delete_task(t["id"])
    for t in ub.trash():
        if (t.get("title") or "").startswith(PFX):
            ub.purge(t["id"])


try:
    check("whoami", run("whoami")["org"])
    sb = [p for p in run("projects") if p["title"] == "Sandbox"]
    check("Sandbox exists", len(sb) == 1)

    t = run("task-add", f"{PFX} task", "--project", "Sandbox", "--due", "2026-12-31", "--desc", "hola\n\nsegundo párrafo")
    check("task-add: project + due", t["projects"] == ["Sandbox"] and t["due"] == "2026-12-31")
    tid = t["id"]
    check("tasks --project lists it", any(x["id"] == tid for x in run("tasks", "--project", "Sandbox")))
    check("tasks --due-before filter", any(x["id"] == tid for x in run("tasks", "--due-before", "2026-12-31")))
    u = run("task-update", tid, "--title", f"{PFX} task v2", "--due", "2027-01-15")
    check("task-update: title + due", u["title"] == f"{PFX} task v2" and u["due"] == "2027-01-15")
    run("comment", tid, "comentario de prueba")
    g = run("task", tid, "--comments")
    check("task get: description + comment", "segundo párrafo" in g["description"] and any("comentario" in c["text"] for c in g["comments"]))
    run("task-done", tid)
    check("task-done hides it from open", not any(x["id"] == tid for x in run("tasks", "--project", "Sandbox")))
    run("task-reopen", tid)
    check("task-reopen shows it again", any(x["id"] == tid for x in run("tasks", "--project", "Sandbox")))
    run("task-delete", tid, "--yes")
    check("task-delete moves to trash", any(x["title"] == f"{PFX} task v2" for x in run("trash")))

    r = run("task-add", f"{PFX} recurring", "--project", "Sandbox", "--due", "2026-12-10", "--every", "15d")
    full = Upbase().task(r["id"])
    check("recurrence same format as app", r["due"] == "2026-12-10" and full["recur_opt"] == f"DTSTART;TZID={TZ}:20261210T000000\nRRULE:FREQ=DAILY;INTERVAL=15" and full["due_date"] == to_due("2026-12-10"))

    d = run("doc-add", "Sandbox", f"{PFX} doc", "--text", "cuerpo inicial")
    run("doc-update", "Sandbox", d["id"], "--text", "cuerpo editado")
    check("doc add/update/read", run("doc", "Sandbox", d["id"])["body"] == "cuerpo editado")
    run("doc-delete", "Sandbox", d["id"], "--yes")

    f = run("project-create", f"{PFX} folder", "--is-folder")
    check("folder created once", sum(1 for x in Upbase().flat_lists() if x["title"] == f"{PFX} folder") == 1)
    p = run("project-create", f"{PFX} project", "--folder", f["id"])
    rows = {r["id"]: r for r in run("projects")}
    check("folder + project inside it", rows[f["id"]]["folder"] and not rows[p["id"]]["folder"] and rows[p["id"]]["parent"] == f"{PFX} folder")
    run("project-move", p["id"], "--to", "root")
    check("project-move to root", Upbase().resolve_list(p["id"]).get("parent_id") in (None, ""))
    run("project-move", p["id"], "--to", f["id"])
    check("project-move into folder", Upbase().resolve_list(p["id"]).get("parent_id") == f["id"])
    run("project-rename", p["id"], f"{PFX} project v2")
    check("project-rename", Upbase().resolve_list(p["id"])["title"] == f"{PFX} project v2")
finally:
    cleanup()
    left = [x for x in Upbase().flat_lists() if x["title"].startswith(PFX)] + [x for x in Upbase().trash() if (x.get("title") or "").startswith(PFX)]
    check("cleanup left nothing", not left)

failed = [n for n, ok in checks if not ok]
print(f"\n{len(checks) - len(failed)}/{len(checks)} passed")
sys.exit(1 if failed else 0)
