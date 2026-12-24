"""One reviewed operation for the Films library, using the normal rollback journal."""
import json
import time
from pathlib import Path

import batches as b
import normalize
import bulk_scan
import workflows as w


def state_path():
    return b.STATE/"films-batch.json"


def preview():
    b.progress("filmsPreview")
    excluded = []
    rows = normalize.plan(b.catalog(), excluded)
    paths = set()
    for source, target, _ in b.steps({"rows":rows}):
        for p in (source, target):
            key = str(p).casefold()
            b.require(key not in paths, "Annexe ou chemin partagé entre films : "+p.name)
            paths.add(key)
    state = dict(phase="preview", token=b.identity([r["id"] for r in rows]),
                 changes=[dict(source=r["source"], target=str(b.destination(r))) for r in rows],
                 excluded=excluded, removed=[], verified=0, issue="")
    return state, rows


def complete(state, job):
    b.require(job["state"]=="verified", "Lot non vérifié")
    folders = {Path(r["source"]).parent for r in job["rows"]}
    targets = {Path(r["target"]) for r in job["rows"]}
    for p in sorted(folders-targets):
        if p.parent!=normalize.ROOT or p.resolve()!=p or p.name.startswith((".", "@", "#")):
            continue
        try:
            p.rmdir()
        except OSError:
            continue
        state["removed"].append(str(p))
    state["missingPreviews"] = len(job.get("deferredTrickplay", []))
    state.update(phase="finished", verified=len(job["rows"]), issue="")
    w.private_write(state_path(), state)
    return state


def verify(state, job):
    b.idle()
    with bulk_scan.lightweight(normalize.ROOT):
        result = check(state, job)
    return bulk_scan.complete(result, state_path())


def check(state, job):
    if job["state"]=="verified":
        return complete(state, job)
    b.require(job["state"]=="pending", "Consultez le journal pour ce lot")
    b.idle()
    if state["phase"]=="refresh":
        lib, = [v for v in b.api("/Library/VirtualFolders")
                if str(normalize.ROOT) in (v.get("Locations") or [])]
        b.api("/Items/"+lib["ItemId"]+"/Refresh?Recursive=true", "POST")
        state["phase"]="indexing"
        w.private_write(state_path(),state)
    for attempt in range(60):
        b.idle()
        w.recover_missing(job)
        index = w.lookup_index(job)
        issues = []
        for row in job["rows"]:
            try:
                w.resolve({"rows":[row]},False,index)
            except RuntimeError as err:
                issues.append(str(err))
        count = len(job["rows"])
        state.update(verified=count-len(issues), issue=issues[0] if issues else "")
        w.private_write(state_path(),state)
        b.progress("filmsVerify", state["verified"], count, state["issue"])
        if not issues:
            bulk_scan.verify(job, index)
            return complete(state,job)
        if attempt<59:
            time.sleep(10)
    return state


def handle(action, ids, jobs):
    path = state_path()
    state = json.loads(path.read_text()) if path.exists() else None
    job = next((j for j in jobs if state and j["id"]==state.get("job")), None)
    if state and job and job["state"]=="restored":
        state["phase"]="restored"
    if action=="filmsStatus":
        return state or dict(phase="empty")
    if state and state["phase"] not in ("finished","restored"):
        if action=="filmsPreview":
            return state
        b.require(job and ids==[state["job"]], "Lot modifié, consultez le bilan")
        return verify(state,job)
    plan, rows = preview()
    if action=="filmsPreview":
        return plan
    b.require(action=="filmsRun" and rows and ids==[plan["token"]], "Plan modifié, actualisez la simulation")
    b.require(not any(j["state"] in ("pending","moving","restoring","returning","isolating")
                      for j in jobs), "Terminez le lot précédent")
    b.idle()
    snapshots = w.snapshot(rows)
    metadata = w.capture(rows)
    b.idle()
    def register(j):
        plan.update(phase="refresh",job=j["id"])
        w.private_write(path,plan)
    job = b.execute(rows,snapshots,metadata,registered=register)
    return verify(plan,job)
