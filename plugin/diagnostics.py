"""Read-only comparisons and individually confirmed series repairs."""
import os
import re
import time
import uuid
from collections import defaultdict
from pathlib import Path

import batches as b
import series_tree as tree
import workflows as w


def box_audit():
    from duplicate_hub import boxes
    return boxes()


def inventory(path):
    root = Path(path)
    b.require(root.parent == b.ROOT/"Serie" and not root.name.startswith((".", "@", "#")),
              "Dossier hors bibliothèque")
    signature = tree.folder_id(root)
    videos, trailers, extras, unsafe = [], [], [], []
    def fail(err):
        raise err
    for folder, dirs, files in os.walk(root, onerror=fail):
        for name in sorted(dirs+files):
            p = Path(folder)/name
            rel = str(p.relative_to(root))
            parts=p.relative_to(root).parts
            preview=len(parts)>=2 and parts[0]=="trailers" and parts[1].endswith(".trickplay")
            if p.is_symlink():
                unsafe.append(rel)
            elif name in dirs:
                if p != root/"trailers" and not preview:
                    unsafe.append(rel)
            elif p.suffix.lower() in w.org.VIDEO_EXTENSIONS:
                if p.parent == root/"trailers":
                    trailers.append([rel,b.stamp(p)])
                else:
                    videos.append(rel)
            elif (p.parent == root or preview) and p.suffix.lower() in {".jpg",".jpeg",".png",".webp"}:
                extras.append([rel,b.stamp(p)])
            else:
                unsafe.append(rel)
        dirs[:] = sorted(n for n in dirs if Path(folder)==root/"trailers" or not n.lower().endswith(".trickplay"))
    return dict(path=path, signature=signature, videos=sorted(videos), trailers=sorted(trailers),
                extras=sorted(extras), unsafe=sorted(unsafe))


def compare(shows, episodes):
    inventories = [inventory(s["path"]) for s in shows]
    keep = [x for x in inventories if x["videos"]]
    result = dict(folders=[dict(path=x["path"], videos=x["videos"],
                                trailers=[n for n,_ in x["trailers"]], images=len(x["extras"]),
                                other=len(x["unsafe"])) for x in inventories])
    if len(keep) != 1 or len(shows) != 2 or any(s.get("locked") for s in shows):
        return result
    old, = [x for x in inventories if not x["videos"]]
    main = keep[0]
    indexed = {e["Path"] for e in episodes if e.get("Path")}
    if old["unsafe"] or any(Path(p).is_relative_to(old["path"]) for p in indexed):
        return result
    if not any(str(Path(main["path"])/v) in indexed for v in main["videos"]):
        return result
    result.update(oldId=next(s["id"] for s in shows if s["path"]==old["path"]),residual=old["path"], residualStamp=b.identity(old), keep=main["path"],keepSignature=main["signature"],keepVideos=main["videos"],
                  ticket=b.identity([old,main["path"],main["signature"],main["videos"],
                                     sorted(s["id"] for s in shows)]))
    return result


def move_folder(source, target, signature):
    b.require(tree.folder_id(source)==signature and target.parent.resolve()==target.parent,
              "Dossier remplacé")
    target.mkdir()
    reservation = tree.folder_id(target)
    try:
        b.require(tree.folder_id(source)==signature and tree.folder_id(target)==reservation,
                  "Dossier modifié")
        source.rename(target)
    except Exception:
        if target.exists() and tree.folder_id(target)==reservation:
            target.rmdir()
        raise


def residual(action, key, jobs, refresh=True, planned=None):
    base = b.QUARANTINE
    b.require(base.parent==b.ROOT and base.resolve()==base, "Quarantaine invalide")
    if action=="residualMove":
        groups = ([planned] if planned and planned.get("ticket")==key else
                  [g for g in tree.collect() if g.get("ticket")==key])
        b.require(len(groups)==1, "Comparaison périmée. Actualisez les séries.")
        g = groups[0]
        source = Path(g["residual"])
        b.idle()
        backup=w.snapshot([dict(item=g["oldId"],label=source.name)])
        b.idle()
        info = inventory(str(source))
        b.require(Path(g["keep"]).resolve()==Path(g["keep"]) and
                  tree.folder_id(Path(g["keep"]))==g["keepSignature"] and
                  any((Path(g["keep"])/name).is_file() for name in g["keepVideos"]),
                  "Dossier à conserver modifié")
        b.require(not info["videos"] and not info["unsafe"] and
                  b.identity(info)==g["residualStamp"], "Contenu modifié")
        job = dict(id=uuid.uuid4().hex,kind="residual",state="isolating",date=time.time(),
                   signature=info["signature"],seriesBackup=backup,rows=[dict(source=str(source), library="Serie",
                   label="Dossier résiduel · "+source.name)])
        dest = base/job["id"]/"series"
        dest.parent.mkdir(parents=True,mode=0o700)
        b.save(job)
        move_folder(source,dest,job["signature"])
        job["state"]="isolated"
        message="Dossier isolé. Restauration possible dans le Journal. "
    else:
        job = next((j for j in jobs if j["id"]==key and j.get("kind")=="residual"
                    and j["state"] in ("isolated","isolating","restoring")),None)
        b.require(job and re.fullmatch("[a-f0-9]{32}",key), "Dossier indisponible")
        source = Path(job["rows"][0]["source"])
        dest = base/key/"series"
        b.require(source.parent==b.ROOT/"Serie" and source.name not in (".",".."),"Chemin invalide")
        b.idle()
        if os.path.lexists(source):
            b.require(not os.path.lexists(dest) and tree.folder_id(source)==job["signature"],
                      "Chemin d’origine occupé")
        else:
            b.require(tree.folder_id(dest)==job["signature"],"Quarantaine modifiée")
            job["state"]="restoring"
            b.save(job)
            move_folder(dest,source,job["signature"])
        job["state"]="restored"
        message="Dossier restauré. "
    b.save(job)
    return dict(message=message+(b.refresh(job) if refresh else ""), job=job)


def compact(show, episodes):
    root = Path(show["path"])
    b.require(root.parent==b.ROOT/"Serie" and not show.get("locked") and
              show["providers"].get("Tmdb"), "Série à identifier")
    rows, changes, numbers, names = [], [], set(), set()
    for ep in sorted(episodes,key=lambda e:e["Path"]):
        p = Path(ep["Path"])
        match = re.fullmatch(r"(.+?)[ ._-]+[Ss](\d\d)(\d\d)",p.stem)
        suffix = ""
        if match:
            season, number = map(int,match.groups()[1:])
        else:
            # « Titre - 01 - Nom de l'épisode » : la saison vient du dossier.
            match = re.fullmatch(r"(.+?) - (\d{1,3})( - .+)?",p.stem)
            if not match or w.numbering(p.stem):
                continue
            season, number = w.season_folder(p.parent.name), int(match[2])
            suffix = match[3] or ""
            b.require(season, "Dossier de saison non reconnu : "+p.parent.name)
        b.require(p.parent.parent==root and p.suffix.lower() in w.org.VIDEO_EXTENSIONS
                  and w.season_folder(p.parent.name)==season
                  and season and number and not ep.get("IndexNumberEnd") and not ep.get("LockData")
                  and not ep.get("LockedFields") and ep.get("ParentIndexNumber") in (None,season)
                  and ep.get("IndexNumber") in (None,number) and (season,number) not in numbers
                  and not any(e is not ep and (e.get("ParentIndexNumber"),e.get("IndexNumber"))==
                              (season,number) for e in episodes), "Numérotation ambiguë")
        numbers.add((season,number))
        stem = match[1]+" - S%02dE%02d"%(season,number)+suffix
        ids = ep.get("ProviderIds") or {}
        row = dict(source=str(p),library="Serie",item=ep["Id"],episode=True,season=season,
                   number=number,label=stem,providers=ids,before=ids,workflow="tree",
                   compact=True,filename=stem+p.suffix,renames={})
        w.attach(row,p,p.parent,sorted(p.parent.iterdir()))
        for name,sig in row["files"]:
            target=stem+name[len(p.stem):]
            z=p.parent/target
            b.require(not os.path.lexists(z) and str(z).casefold() not in names and
                      len(os.fsencode(target))<=250, "Destination occupée")
            names.add(str(z).casefold())
            changes.append([str(p.parent/name),str(z),sig])
            row["renames"][name]=target
        rows.append(row)
    b.require(rows,"Aucune correction simple")
    return dict(rows=rows,tree=changes,source=str(root),target=str(root),series=show)


def handle(action, ids, jobs):
    if action=="boxAudit":
        return box_audit()
    if action=="residualBatch":
        b.require(0<len(ids)<=500 and len(set(ids))==len(ids), "Sélection invalide")
        b.require(not b.pending_jobs(jobs) and not any(j["state"] in
                  ("moving","restoring","isolating") for j in jobs),
                  "Terminez les lots en attente")
        selected=set(ids)
        groups=[g for g in tree.collect() if g.get("ticket") in selected]
        b.require(len(groups)==len(ids), "Comparaison périmée. Actualisez les séries.")
        by_ticket={g["ticket"]:g for g in groups}
        completed=[]
        errors=[]
        for key in ids:
            try:
                completed.append(residual("residualMove",key,jobs,False,by_ticket[key]))
            except (RuntimeError,OSError) as exc:
                errors.append(str(exc))
        refresh_message=b.refresh(completed[0]["job"]) if completed else ""
        message=f"{len(completed)} dossier(s) isolé(s). Un seul rafraîchissement Jellyfin a été demandé."
        if errors:
            message+=f" {len(errors)} échec(s) : "+" · ".join(errors[:3])
        if refresh_message:
            message+=" "+refresh_message
        return dict(message=message,completed=[x["job"]["id"] for x in completed])
    b.require(len(ids)==1, "Sélection invalide")
    if action!="residualRestore":
        b.require(not b.pending_jobs(jobs) and not any(j["state"] in
                  ("moving","restoring","isolating") for j in jobs),"Terminez les lots en attente")
    if action=="fixNumbers":
        plans=[g["repair"] for g in tree.collect() if g.get("numberToken")==ids[0]]
        b.require(len(plans)==1, "Correction périmée")
        b.idle()
        job=tree.apply(plans[0])
        return dict(message="Numérotation corrigée. "+b.refresh(job))
    return residual(action,ids[0],jobs)
