"""Manual purge of journalled quarantine entries. Never traverse unrelated folders."""
import json
import re
import time
from pathlib import Path

import batches as b
import maintenance as m
import workflows as w


def retained_trailer(src, isolated, job):
    b.require(src.suffix.lower() in b.org.VIDEO_EXTENSIONS and src.parent.name.lower()=="trailers", "Vidéo à vérifier dans le journal")
    candidates = [Path(name) for name,_ in job.get("kept",[]) if Path(name).name==src.name]
    if not any(path.is_file() for path in candidates):
        for lib in b.LIBS:
            root = b.ROOT/lib
            if root.is_dir() and root.resolve()==root:
                candidates.extend(folder/"trailers"/src.name for folder in root.iterdir()
                                  if not folder.name.startswith((".","@","#")) and folder.suffix.lower() not in b.org.VIDEO_EXTENSIONS)
        titles = [Path(name).parent.parent.name.split(" [tmdbid-")[0] for name,_ in job.get("kept",[])
                  if Path(name).name==src.name]
        candidates.sort(key=lambda p: p.parent.parent.name.split(" [tmdbid-")[0] not in titles)
    digest = b.org.video_digest(isolated,b.org.video_stamp(isolated.lstat()))
    for path in candidates:
        if (path==b.ROOT or not path.is_relative_to(b.ROOT) or path.relative_to(b.ROOT).parts[0] not in b.LIBS
                or path.parent.name.lower()!="trailers" or path.resolve()!=path or not path.is_file()
                or path.stat().st_size!=isolated.stat().st_size or path.samefile(isolated)):
            continue
        if b.org.video_digest(path,b.org.video_stamp(path.lstat()))==digest:
            return [str(path),b.stamp(path)]
    raise RuntimeError("Aucune autre bande-annonce identique vérifiée")


def checked(job, maintenance):
    key = job["id"]
    b.require(re.fullmatch("[a-f0-9]{32}",key), "Identifiant incorrect")
    folder = b.QUARANTINE/key
    b.require(folder.resolve()==folder and folder.is_dir(), "Dossier absent ou lien interdit")
    b.require(job["state"]=="isolated","Lot incomplet · vérifier le journal")
    records = []
    if maintenance:
        b.require(not job["archive"], "Archives protégées")
        for i,(name,mark) in enumerate(job["entries"]):
            src = Path(name)
            path = folder/(str(i)+src.suffix)
            b.require(src.is_relative_to(b.ROOT) and m.signature(path)==mark,"Élément déplacé ou modifié")
            allowed = (src.name.lower() in ("thumbs.db",".ds_store","ehthumbs.db") or
                       src.suffix.lower() in (".trickplay",".jpg",".jpeg",".png",".webp",".part",".crdownload"))
            keep = None if allowed else retained_trailer(src,path,job)
            records.append((src,path,keep))
    else:
        b.require(job.get("kind")=="duplicate","Version de film · confirmation individuelle dans le Journal")
        b.require(time.time()-job["date"]>=b.RETENTION,"Doublon · délai de 30 jours")
        row, = job["rows"]
        src, keep = Path(row["source"]),Path(row["keep"])
        target = folder/src.name
        b.require(keep.relative_to(b.ROOT).parts[0] in b.LIBS and target.resolve()==target,
                  "Copie conservée hors bibliothèque")
        b.exact(target,row["digest"])
        b.exact(keep,row["digest"])
        b.require(not target.samefile(keep) and b.stamp(target)==job["signature"],"Copie modifiée")
        for name,stamp in row["files"]:
            path = folder/name
            b.require(path.parent==folder and path.resolve()==path and b.stamp(path)==stamp,"Annexe modifiée")
            records.append((src.parent/name,path,[str(keep),b.stamp(keep)]))
    b.require(records and {p for _,p,_ in records}==set(folder.iterdir()),"Contenu imprévu dans le lot")
    items = []
    for src,path,keep in records:
        mark = m.signature(path)
        size = sum(x.stat().st_size for x in path.rglob("*") if x.is_file()) if path.is_dir() else path.stat().st_size
        items.append(dict(source=str(src),name=path.name,mark=mark,size=size,keep=keep))
    return items


def preview():
    groups, blocked = [], []
    for maintenance,logs in ((True,m.ledger()),(False,sorted(b.STATE.glob("lot-*.json")))):
        for log in logs:
            if log.is_symlink():
                continue
            job = json.loads(log.read_text())
            if job.get("archive") or job["state"] in ("restored","purged"):
                continue
            if not maintenance and job.get("kind") not in ("duplicate","quality"):
                continue
            key = job["id"]
            try:
                b.require(log.stem==("maintenance-" if maintenance else "lot-")+key,"Journal incohérent")
                items = checked(job,maintenance)
                groups.append(dict(id=key,maintenance=maintenance,items=items))
            except (OSError,ValueError,RuntimeError,KeyError) as err:
                blocked.append(dict(id=key,reason=str(err)))
    return dict(token=b.identity(groups),groups=groups,blocked=blocked,
                count=sum(len(g["items"]) for g in groups),
                size=sum(i["size"] for g in groups for i in g["items"]))


def remove_entry(path, mark):
    b.require(m.signature(path)==mark,"Élément modifié depuis l’aperçu")
    if path.is_dir():
        # Only the image tree validated by maintenance.signature is allowed.
        for child in sorted(path.rglob("*"),key=lambda p:len(p.parts),reverse=True):
            b.require(child.resolve()==child and not child.is_symlink(),"Lien interdit")
            if child.is_dir():
                child.rmdir()
            else:
                b.require(child.suffix.lower() in (".jpg",".jpeg",".webp",".png"),"Fichier inattendu")
                b.stamp(child)
                child.unlink()
        path.rmdir()
    else:
        path.unlink()


def handle(action,ids):
    b.require(len(ids)==(0 if action=="previewPurge" else 1),"Confirmation absente")
    plan = preview()
    if action=="previewPurge":
        return plan
    b.require(action=="emptyQuarantine" and plan["count"] and ids==[plan["token"]],
              "Quarantaine modifiée ou vide · relancez l’aperçu")
    b.idle()
    done = 0
    for group in plan["groups"]:
        key = group["id"]
        log = b.STATE/(("maintenance-" if group["maintenance"] else "lot-")+key+".json")
        job = json.loads(log.read_text())
        folder = b.QUARANTINE/key
        b.require(job["id"]==key and not log.is_symlink() and job["state"]=="isolated" and
                  folder.resolve()==folder,"Lot modifié")
        for item in group["items"]:
            if item["keep"]:
                name,stamp = item["keep"]
                b.require(Path(name).resolve()==Path(name) and b.stamp(Path(name))==stamp,
                          "Copie conservée modifiée")
        job["state"]="purging"
        w.private_write(log,job)
        for item in group["items"]:
            remove_entry(folder/item["name"],item["mark"])
            done += 1
            b.progress("emptyQuarantine",done,plan["count"])
        folder.rmdir()
        job.update(state="purged",purgedAt=time.time())
        w.private_write(log,job)
    return dict(message=f"{done} élément(s) supprimé(s) définitivement · {len(plan['blocked'])} lot(s) protégé(s).")
