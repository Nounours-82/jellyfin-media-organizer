"""One journal per series, one refresh after all moves. Called under operation.lock."""
import json
import time
import urllib.error
import uuid
from collections import Counter

import batches as b
import cleanup_series
import bulk_scan
import workflows as w

ACTIONS = ("seriesPreview", "seriesRun", "seriesStatus")
ACTIVE = {"moving", "pending", "restoring", "returning", "isolating"}


def checkpoint(state):
    w.private_write(b.STATE/"series-batch.json", state)


def load():
    path = b.STATE/"series-batch.json"
    return json.loads(path.read_text()) if path.exists() else None


def preview(scopes=None):
    groups, excluded = [], []
    shows = w.shows()
    if scopes is not None:
        wanted = set(scopes)
        b.require(len(wanted) == len(scopes) and all(isinstance(x, str) and x for x in scopes),
                  "Sélection de séries incorrecte")
        shows = [show for show in shows if show["id"] in wanted]
        b.require(len(shows) == len(wanted), "Une série a changé, actualisez le rapport.")
    for pos, show in enumerate(shows):
        b.progress("seriesPreview", pos, len(shows), show["name"])
        rows = w.season_plan(show["id"])
        ids = sorted(r["id"] for r in rows if not r["reason"])
        excluded.extend(dict(path=r["source"], reason=r["reason"]) for r in rows if r["reason"])
        if ids:
            groups.append(dict(scope=show["id"], name=show["name"], ids=ids))
    groups.sort(key=lambda g:g["scope"])
    return dict(token=b.identity(groups), scopes=list(scopes) if scopes is not None else None,
                groups=groups, excluded=excluded, jobs=[],
                total=sum(len(g["ids"]) for g in groups), moved=0, verified=0,
                phase="preview", issues=[], removed=[])


def summary(state):
    return dict(missingPreviews=sum(g.get("missingPreviews", 0) for g in state["groups"]),
                previewMessage=state.get("previewMessage", ""), phase=state["phase"], total=state["total"], moved=state["moved"],
                verified=state["verified"], token=state["token"], issues=state["issues"],
                removed=len(state["removed"]), excluded=Counter(x["reason"] for x in state["excluded"]),
                groups=[dict(name=g["name"], count=len(g["ids"]), job=g.get("job"),
                             verified=g.get("verified", False)) for g in state["groups"]])


def journal(key):
    return json.loads((b.STATE/("lot-"+key+".json")).read_text())


def reconcile(state, jobs):
    owned = {g.get("job") for g in state["groups"]}
    b.require(not any(j["state"] in ACTIVE and j["id"] not in owned for j in jobs),
              "Terminez le lot indépendant dans le journal.")
    for g in state["groups"]:
        if not g.get("job"):
            continue
        j = journal(g["job"])
        b.require(sorted(r["id"] for r in j["rows"]) == g["ids"], "Journal incohérent")
        b.require(j["state"] in ("pending", "verified"), "Lot interrompu ou annulé. Consultez le journal.")
        g["missingPreviews"] = len(j.get("deferredTrickplay", []))
        g["verified"] = j["state"] == "verified"
    recount(state)


def recount(state):
    state["jobs"] = [g["job"] for g in state["groups"] if g.get("job")]
    state["moved"] = sum(len(g["ids"]) for g in state["groups"] if g.get("job"))
    state["verified"] = sum(len(g["ids"]) for g in state["groups"] if g.get("verified"))
    checkpoint(state)


def move(state):
    for group in state["groups"]:
        if group.get("job"):
            continue
        b.idle()
        rows = [r for r in w.season_plan(group["scope"]) if not r["reason"]]
        b.require(sorted(r["id"] for r in rows)==group["ids"],
                  "Plan modifié pour "+group["name"]+". Vérifiez le journal.")
        snaps, meta = w.snapshot(rows), w.capture(rows)
        for row, info in zip(rows, meta, strict=True):
            row["before"] = info.get("ProviderIds", {})
        b.idle()
        # Persist the owner before the transaction can move its first file.
        def registered(job):
            group["job"] = job["id"]
            checkpoint(state)
        b.execute(rows, snaps, meta, registered=registered)
        recount(state)
    state["phase"] = "refresh"
    checkpoint(state)


def verify(state):
    pending = [g for g in state["groups"] if not g.get("verified")]
    issues = []
    if pending:
        index = w.lookup_index(journal(pending[0]["job"]))
        for group in pending:
            job = journal(group["job"])
            try:
                w.resolve(job, False, index)
            except RuntimeError as err:
                issues.append(str(err))
                continue
            b.idle()
            bulk_scan.verify(job, index)
            group["missingPreviews"] = len(job.get("deferredTrickplay", []))
            group["verified"] = True
            recount(state)
    state["issues"] = issues
    checkpoint(state)
    if state["verified"] == state["total"]:
        b.idle()
        state["removed"] = cleanup_series.cleanup(dict(phase="finished", jobs=state["jobs"]))
        state["phase"] = "finished"
        checkpoint(state)
        w.private_write(b.STATE/("series-summary-"+state["run"]+".json"), state)


def execute(state):
    if state["phase"] == "moving":
        move(state)
    if state["phase"] == "refresh":
        b.idle()
        scopes = sorted({g["scope"] for g in state["groups"] if g.get("job") and g.get("scope")})
        if scopes:
            done = set(state.get("refreshedScopes") or [])
            for scope in (s for s in scopes if s not in done):
                b.idle()
                b.api("/Items/"+scope+"/Refresh?Recursive=true", "POST")
                done.add(scope)
                state["refreshedScopes"] = sorted(done)
                checkpoint(state)
        else:
            if not state.get("libraryRefreshed"):
                lib, = [v for v in b.api("/Library/VirtualFolders")
                        if str(b.ROOT/"Serie") in (v.get("Locations") or [])]
                b.api("/Items/"+lib["ItemId"]+"/Refresh?Recursive=true", "POST")
                state["libraryRefreshed"] = True
                checkpoint(state)
        state["phase"] = "verifying"
        state.pop("refreshedScopes", None)
        state.pop("libraryRefreshed", None)
        checkpoint(state)
    verify(state)

def handle(action, ids, jobs):
    state = load()
    if action == "seriesStatus":
        return summary(state) if state else {"phase":"empty"}
    if action == "seriesPreview":
        if state and state["phase"] not in ("finished", "preview"):
            return summary(state)
        state = preview(ids if ids else None)
        checkpoint(state)
        return summary(state)
    b.require(len(ids)==1, "Confirmation absente")
    if not state or state["phase"] in ("finished", "preview"):
        scopes = state.get("scopes") if state and state["phase"] == "preview" else None
        state = preview(scopes)
        b.require(state["total"] and ids==[state["token"]], "Plan périmé, relancez la simulation.")
        state.update(phase="moving", run=uuid.uuid4().hex)
        checkpoint(state)
    b.require(ids==[state["token"]], "Traitement différent")
    reconcile(state, jobs)
    b.idle()
    with bulk_scan.lightweight(b.ROOT/"Serie"):
        result = process(state)
    return bulk_scan.complete(result, b.STATE/"series-batch.json")


def process(state):
    original = b.progress
    def global_progress(phase, *args, **kwargs):
        original("seriesRun", state["moved"]+state["verified"], 2*state["total"],
                 f'{state["moved"]} déplacés · {state["verified"]} vérifiés sur {state["total"]}')
    b.progress = global_progress
    try:
        for attempt in range(60):
            global_progress("seriesRun")
            try:
                execute(state)
                if state["phase"]=="finished":
                    break
            except (urllib.error.URLError, TimeoutError, ConnectionError):
                if attempt==59:
                    raise
            if attempt<59:
                time.sleep(20)
        return summary(state)
    finally:
        b.progress = original
