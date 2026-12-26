"""Temporary scan options and progress. Run under the Organizer operation lock."""
import json
import re
import time

import batches as b
import bulk_scan
import workflows as w


def folders():
    return [v for v in b.api("/Library/VirtualFolders")
            if v.get("CollectionType") in ("movies","tvshows")
            and v.get("LibraryOptions",{}).get("Enabled") is not False
            and re.fullmatch("[a-f0-9]{32}",v.get("ItemId",""))
            and v.get("Locations")]


def status():
    path = b.STATE/"fast-scan.json"
    data = json.loads(path.read_text()) if path.exists() else {}
    data["libraries"] = [dict(id=f["ItemId"],name=f["Name"]) for f in folders()]
    data["pendingRestore"] = (b.STATE/"fast-restore.json").exists()
    return data


def task():
    return next(t for t in b.api("/ScheduledTasks") if t["Key"]=="RefreshLibrary")


def apply(key,values):
    current = next((v for v in b.api("/Library/VirtualFolders") if v["ItemId"]==key),None)
    if current is None:
        raise RuntimeError("Bibliothèque introuvable pendant la restauration")
    options = current["LibraryOptions"]
    if all(options.get(k)==v for k,v in values.items()):
        return
    b.api("/Library/VirtualFolders/LibraryOptions","POST",
          dict(Id=key,LibraryOptions={**options,**values}))
    saved = next(v for v in b.api("/Library/VirtualFolders") if v["ItemId"]==key)
    b.require(all(saved["LibraryOptions"].get(k)==v for k,v in values.items()),
              "Réglages refusés par Jellyfin")


def restore():
    path = b.STATE/"fast-restore.json"
    if not path.exists():
        return
    remaining = json.loads(path.read_text())
    for key,values in list(remaining.items()):
        try:
            apply(key,values)
        except (OSError,RuntimeError,StopIteration,KeyError):
            continue
        del remaining[key]
        w.private_write(path,remaining)
    b.require(not remaining,"Restauration incomplète · réessayez dans Suivi")
    path.unlink()


def recover():
    restore()
    path = b.STATE/"fast-scan.json"
    if path.exists():
        data = json.loads(path.read_text())
        if data.get("phase") in ("starting","running","restoring","restoreFailed"):
            data.update(phase="interrupted",eta=None,updated=time.time())
            w.private_write(path,data)
    return dict(message="Réglages restaurés")


def observe(key,previous,report):
    start = time.monotonic()
    seen = False
    idle = 0
    while time.monotonic()-start < 24*3600:
        if key:
            lib = next(v for v in folders() if v["ItemId"]==key)
            state = lib.get("RefreshStatus")
            pct = lib.get("RefreshProgress")
            if state=="Idle":
                idle += 1
                if seen and idle>=3:
                    return "idle"
            else:
                idle = 0
                seen |= state=="Active"
        else:
            info = task()
            last = info.get("LastExecutionResult") or {}
            state = info["State"]
            pct = info.get("CurrentProgressPercentage")
            if state=="Idle" and last.get("EndTimeUtc") and last.get("EndTimeUtc")!=previous:
                return {"Completed":"finished","Cancelled":"cancelled"}.get(last.get("Status"),"failed")
            seen |= state!="Idle"
        if not seen and time.monotonic()-start>45 and state!="Queued":
            return "unconfirmed"
        report(pct)
        time.sleep(3 if seen else 1)
    return "timeout"


def run(ids):
    b.require(len(ids)<=1,"Sélectionnez une seule médiathèque")
    b.idle()
    recover()
    bulk_scan.restore()
    key = ids[0] if ids else None
    available = folders()
    b.require(all(v.get("RefreshStatus")=="Idle" for v in available),"Une bibliothèque est en cours d’analyse")
    selected = [v for v in available if not key or v["ItemId"]==key]
    b.require(selected,"Bibliothèque absente ou désactivée")
    pending = {}
    path = b.STATE/"fast-restore.json"
    data = dict(scope=key,name=selected[0]["Name"] if key else "Toute la médiathèque",
                started=time.time(),phase="starting",percent=None,eta=None)
    def save():
        data["updated"]=time.time()
        w.private_write(b.STATE/"fast-scan.json",data)
    def report(pct):
        elapsed = time.time()-data["started"]
        value = max(0,min(100,round(pct,2))) if isinstance(pct,(int,float)) else None
        eta = round(elapsed*(100-value)/value) if elapsed>=30 and value and value<100 else None
        data.update(phase="running",percent=value,eta=eta)
        save()
        b.progress("fastScan",value or 0,100 if value is not None else 0,data["name"])
    save()
    outcome = "failed"
    try:
        for lib in selected:
            values = {k:True for k in bulk_scan.FLAGS if lib["LibraryOptions"].get(k) is True}
            if values:
                pending[lib["ItemId"]] = values
                w.private_write(path,pending)
                apply(lib["ItemId"],dict.fromkeys(values,False))
        b.idle()
        previous = None
        if key:
            b.api("/Items/"+key+"/Refresh?Recursive=true&MetadataRefreshMode=Default&ImageRefreshMode=Default","POST")
        else:
            info = task()
            previous = (info.get("LastExecutionResult") or {}).get("EndTimeUtc")
            b.api("/ScheduledTasks/Running/"+info["Id"],"POST")
        outcome = observe(key,previous,report)
    finally:
        data.update(phase="restoring",eta=None)
        try:
            save()
        finally:
            for attempt in range(4):
                try:
                    restore()
                    break
                except (RuntimeError,OSError):
                    if attempt==3:
                        data.update(phase="restoreFailed")
                        save()
                        raise
                    time.sleep(3)
        data.update(phase=outcome,elapsed=round(time.time()-data["started"]))
        if outcome=="finished":
            data["percent"]=100
        save()
    return data
