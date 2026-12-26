"""On-demand, read-only media tracking. Cache samples outside the transaction lock."""
import collections
import fcntl
import json
import os
import re
import time

import batches as b
import workflows as w

REFRESH = 60


def read(path):
    b.require(not path.is_symlink() and path.parent == b.STATE, "Journal invalide")
    return json.loads(path.read_text())


def current():
    paths = [p for p in (b.STATE/"series-batch.json", b.STATE/"films-batch.json",
                         *b.STATE.glob("series-run-*.json"))
             if p.is_file() and not p.is_symlink() and not p.name.endswith(".empty.json")]
    if not paths:
        return None
    path = max(paths, key=lambda p:p.stat().st_mtime)
    data = read(path)
    phase = data["phase"]
    film = path.name == "films-batch.json"
    if film:
        total = len(data["changes"])
        verified = total if phase=="finished" else 0
        moved = 0 if phase=="restored" else total
        jobs = [data["job"]] if moved and not verified else []
    else:
        total = data["total"]
        verified = data.get("done", data.get("verified",0))
        moved = data["moved"]
        jobs = data.get("queue", [g["job"] for g in data.get("groups",[])
                                  if g.get("job") and not g.get("verified")])
    result = dict(run=b.identity([path.name,data.get("started",data.get("run",data.get("job")))]),
                  library="Films" if film else "Séries", phase=phase, total=total,
                  verified=verified, moved=moved, pending=len(jobs), series=data.get("series",""),
                  updated=data.get("updated",path.stat().st_mtime), error=data.get("error",""))
    result["missingPreviews"] = data.get("missingPreviews",0)
    if phase=="finished":
        removed = data.get("removed")
        log = path.with_suffix(".empty.json")
        if log.exists():
            removed = read(log)
        result["removed"] = len(removed) if removed is not None else None
    return result, jobs


def classify(row, index):
    items = index.get(str(b.destination(row)), [])
    if len(items)!=1 or index.get(row["source"]):
        return "paths"
    item = items[0]
    if row.get("episode") and (item.get("SeriesId") not in (None,row["scope"])
            or item.get("ParentIndexNumber") not in (None,row["season"])
            or item.get("IndexNumber") not in (None,row["number"])):
        return "conflicts"
    ids = item.get("ProviderIds") or {}
    fields = ("Tmdb","Imdb","Tvdb") if row.get("episode") else ("Tmdb","Imdb")
    if any(ids.get(k) and v and k in fields and ids[k]!=v for k,v in row["providers"].items()):
        return "conflicts"
    if ((not ids and not row.get("episode")) or
            (row.get("episode") and any(item.get(k) is None for k in
                    ("SeriesId","ParentIndexNumber","IndexNumber")))):
        return "incomplete"
    try:
        w.resolve({"rows":[dict(row)]},False,index)
        return "ready"
    except RuntimeError as err:
        return "incomplete" if str(err).startswith("En attente") else "conflicts"


def sample(result, jobs):
    counts = collections.Counter(dict(ready=0, incomplete=0, conflicts=0, paths=0))
    groups = []
    index = None
    for key in jobs:
        b.require(re.fullmatch("[0-9a-f]{32}", key), "Lot invalide")
        job = read(b.STATE/("lot-"+key+".json"))
        if index is None:
            index = w.lookup_index(job)
        rows = job["rows"]
        stats = collections.Counter(classify(r,index) for r in rows)
        counts.update(stats)
        name = rows[0]["label"].split(" · ")[0] if rows[0].get("episode") else "Films"
        groups.append(dict(name=name,total=len(rows),ready=stats["ready"],
                           issues=stats["paths"]+stats["conflicts"]))
    b.require(sum(counts.values())==result["moved"]-result["verified"], "Lot en transition")
    return dict(counts,groups=groups)


def trend(points, now, known, remaining):
    points = [p for p in points if 0 <= now-p[0] <= 600]
    if points and known < points[-1][1]:
        points = []
    points.append([now,known])
    elapsed = now-points[0][0]
    gain = known-points[0][1]
    rate = gain*60/elapsed if elapsed>=50 and gain>0 else None
    return points, rate, round(remaining*60/rate) if rate and remaining else None


def dashboard():
    with (b.STATE/"monitor.lock").open("a") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        data = current()
        if not data:
            return dict(phase="empty")
        result,jobs = data
        result.update(load=round(os.getloadavg()[0],2),cores=os.cpu_count())
        if not jobs or result["phase"] in ("moving","snapshot","moved","refresh"):
            return result
        path = b.STATE/"monitor-cache.json"
        cache = read(path) if path.exists() else {}
        if cache.get("run")!=result["run"]:
            cache = {}
        if time.time()-cache.get("at",0)>=REFRESH:
            try:
                detail = sample(result,jobs)
                now = time.time()
                points,rate,eta = trend(cache.get("points",[]), now,
                    result["verified"]+detail["ready"],detail["incomplete"])
                cache = dict(run=result["run"], at=now, points=points, detail=detail,
                             rate=rate,eta=eta,signature=b.identity(jobs))
            except Exception:
                cache.update(run=result["run"],at=time.time(),unavailable=True)
            w.private_write(path,cache)
        if cache.get("unavailable") or cache.get("signature")!=b.identity(jobs):
            result["retry"] = True
        else:
            result.update(cache["detail"],rate=cache["rate"] if result["phase"]=="indexing" else None,
                          eta=cache["eta"] if result["phase"]=="indexing" else None,sampled=cache["at"])
        return result
