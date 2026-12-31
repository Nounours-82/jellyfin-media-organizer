"""Series directory transactions. Only server-derived sibling names are accepted."""
import os
import re
import time
import uuid
from collections import Counter, defaultdict
from pathlib import Path

import batches as b
import workflows as w

require = b.require


def folder_id(path):
    require(path.is_dir() and path.resolve()==path, "Dossier invalide")
    s = path.stat()
    return [s.st_dev, s.st_ino]


def plan(show, episodes):
    old = Path(show["path"])
    year = show.get("year")
    ref = str(show["providers"].get("Tmdb") or "")
    require(old.parent==b.ROOT/"Serie" and old.resolve()==old and
            not old.name.startswith((".", "@", "#")), "Chemin non pris en charge")
    require(ref.isdecimal() and len(str(year))==4 and str(year).isdecimal(), "Année ou TMDb manquant")
    require(not show.get("locked"), "Série verrouillée")
    require(all(v==ref for v in re.findall(r"(?i)\[tmdbid-(\d+)\]",old.name)), "Identifiant du dossier différent")
    title = w.safe_title(re.sub(r"\s+", " ", show["name"])).removesuffix(f" ({year})")
    new = old.parent/f"{title} ({year}) [tmdbid-{ref}]"
    folders, siblings, numbers, rows, changes = {}, {}, set(), [], []
    def change(a,z,sig):
        if a==z:
            return
        require(a.parent==z.parent and len(os.fsencode(z.name))<=250, "Nom cible invalide")
        require(not os.path.lexists(z), "Destination occupée : "+z.name)
        changes.append([str(a),str(z),sig])
    for item in sorted(episodes,key=lambda i:i["Path"]):
        p = Path(item["Path"])
        season, number = item.get("ParentIndexNumber"), item.get("IndexNumber")
        require(p.parent.parent==old and p.parent.name.lower() not in ("trailers","extras","bonus")
                and not p.parent.name.startswith((".", "@", "#")), "Épisode hors saison : "+p.name)
        span = w.episode_span(p.stem)
        require(isinstance(season,int) and season>=0 and isinstance(number,int) and number>0
                and span and span[:2]==(season,number), "Numérotation à confirmer : "+p.name)
        last = span[2]
        require((item.get("IndexNumberEnd") or number)==last, "Numérotation à confirmer : "+p.name)
        covered = {(season,n) for n in range(number,last+1)}
        require(not item.get("LockData") and not item.get("LockedFields")
                and not covered & numbers, "Épisode verrouillé ou en double")
        numbers |= covered
        ids = item.get("ProviderIds") or {}
        require(any(ids.get(k) for k in ("Tmdb","Tvdb","Imdb")), "Épisode sans référence : "+p.name)
        require(p.suffix.lower() in w.org.VIDEO_EXTENSIONS, "Format non pris en charge")
        require(folders.setdefault(p.parent,season)==season, "Plusieurs saisons dans un dossier")
        if p.parent not in siblings:
            siblings[p.parent] = sorted(p.parent.iterdir())
        dest = new/f"Saison {season:02d}"
        stem = f"{title} - S{season:02d}E{number:02d}"+(f"-E{last:02d}" if last>number else "")
        row = dict(source=str(p), library="Serie", item=item["Id"], episode=True,
                   season=season, number=number, label=stem, providers=ids, before=ids,
                   scope=show["id"], workflow="tree", seriesProviders=show["providers"])
        if last>number:
            row["number_end"] = last
        w.attach(row,p,dest,siblings[p.parent])
        row["filename"] = stem+p.suffix
        row["renames"] = {}
        for name, sig in row["files"]:
            target = stem+name[len(p.stem):]
            change(p.parent/name,p.parent/target,sig)
            row["renames"][name] = target
        rows.append(row)
    require(rows, "Aucun épisode indexé")
    require(len(set(folders.values()))==len(folders), "Plusieurs dossiers pour une saison")
    indexed = {r["source"] for r in rows}
    def fail(err):
        raise err
    for base,dirs,files in os.walk(old,onerror=fail):
        for name in dirs+files:
            path = Path(base)/name
            require(not path.is_symlink(), "Lien symbolique : "+name)
            if path.suffix.lower() in w.org.VIDEO_EXTENSIONS:
                require(str(path) in indexed, "Vidéo non indexée : "+name)
        dirs[:] = [n for n in dirs if n.lower() not in ("trailers","extras","bonus","@eadir")
                   and not n.lower().endswith(".trickplay")]
    for folder, season in folders.items():
        change(folder,old/f"Saison {season:02d}",folder_id(folder))
    change(old,new,folder_id(old))
    require(changes, "Déjà rangé")
    # A case-only change is safe when change() found the destination absent.
    # A separate rename must never claim either spelling of that path.
    names = [key for a,z,_ in changes for key in {a.casefold(),z.casefold()}]
    require(len(names)==len(set(names)), "Chemins en collision")
    result = dict(rows=rows, tree=changes, source=str(old), target=str(new), series=show)
    result["token"] = b.identity(result)
    return result


def collect():
    shows = w.shows()
    import diagnostics
    refs = defaultdict(list)
    for show in shows:
        refs[show["providers"].get("Tmdb")].append(show)
    seen=set()
    groups = defaultdict(list)
    for i in w.episodes():
        if i.get("Path"):
            groups[i.get("SeriesId")].append(i)
    for n,s in enumerate(shows):
        b.progress("treePreview",n,len(shows),s["name"])
        try:
            ref=s["providers"].get("Tmdb")
            require(ref,"Référence TMDb manquante")
            if len(refs[ref])>1:
                if ref in seen:
                    continue
                seen.add(ref)
                result=diagnostics.compare(refs[ref], [e for x in refs[ref] for e in groups[x["id"]]])
                yield dict(source=result.get("keep",s["path"]),reason="Plusieurs séries avec la même référence",
                           ref=ref,**result)
                continue
            yield plan(s,groups[s["id"]])
        except (RuntimeError,OSError) as exc:
            problem=dict(source=s["path"],reason=str(exc),showId=s["id"])
            if str(exc).startswith("Numérotation à confirmer"):
                try:
                    repair=diagnostics.compact(s,groups[s["id"]])
                    problem.update(repair=repair,numberToken=b.identity(repair),
                                   proposals=[[Path(a).name,Path(z).name] for a,z,_ in repair["tree"]])
                except (RuntimeError,OSError) as error:
                    problem["repairError"]=str(error)
            yield problem


def rename(a,z,sig):
    a,z = Path(a),Path(z)
    require(a.parent==z.parent and a.is_relative_to(b.ROOT/"Serie") and
            a.resolve()==a and z.resolve()==z and not os.path.lexists(z), "Chemin modifié")
    if len(sig)!=2:
        b.relocate(a,z,sig)
        return
    require(folder_id(a)==sig, "Dossier remplacé")
    z.mkdir()
    identity = folder_id(z)
    try:
        require(folder_id(z)==identity and folder_id(a)==sig, "Dossier remplacé")
        a.rename(z)
    except Exception:
        if folder_id(z)==identity:
            z.rmdir()
        raise


def restore(job):
    job["state"]="restoring"
    b.save(job)
    for a,z,sig in reversed(job["tree"]):
        if os.path.lexists(a):
            p = Path(a)
            require(not os.path.lexists(z) and (folder_id(p) if len(sig)==2 else b.stamp(p))==sig,
                    "Conflit de restauration : "+a)
        else:
            rename(z,a,sig)
    job["state"]="restored"
    b.save(job)


def apply(group):
    rows = group["rows"]
    snaps = w.snapshot(rows)
    meta = w.capture(rows)
    parent = dict(item=group["series"]["id"],label=group["series"]["name"],episode=False)
    saved, = w.snapshot([parent])
    b.idle()
    job = dict(group,id=uuid.uuid4().hex,date=time.time(),state="moving",snapshots=snaps,
               metadata=meta,seriesSnapshot=saved)
    for a,_,sig in b.steps(job):
        require(b.stamp(a)==sig,"Source modifiée")
    b.save(job)
    try:
        for i,(a,z,sig) in enumerate(job["tree"],1):
            rename(a,z,sig)
            b.progress("treeRun",i,len(job["tree"]),Path(z).name)
    except Exception:
        restore(job)
        raise
    job["state"]="pending"
    b.save(job)
    return job


def parent_id(job,reverse,parents=None):
    folder = job["source" if reverse else "target"]
    ref = job["series"]["providers"]["Tmdb"]
    matches = [s for s in (w.shows() if parents is None else parents)
               if s["path"]==folder and s["providers"].get("Tmdb")==ref]
    require(len(matches)==1, "Identité de la série à vérifier")
    return matches[0]["id"]


def handle(action,ids,jobs):
    if action=="treePreview":
        result=[]
        for group in collect():
            if "reason" in group:
                result.append({k:v for k,v in group.items() if k not in ("repair","residualStamp","keepSignature","keepVideos","oldId")})
                continue
            result.append(dict(source=group["source"],target=group["target"],token=group["token"],
                               count=len(group["rows"]),changes=len(group["tree"]),
                               examples=[[r["source"],str(b.destination(r))] for r in group["rows"]]))
        return dict(groups=result, pending=any(j["state"] in
            ("pending","moving","returning","restoring","isolating") for j in jobs))
    require(not any(j["state"] in ("pending","moving","returning","restoring","isolating")
                    for j in jobs), "Terminez la vérification des lots précédents")
    require(0<len(ids)<=500 and len(set(ids))==len(ids), "Sélection invalide")
    selected = [g for g in collect() if g.get("token") in ids]
    require(len(selected)==len(ids), "Simulation périmée, actualisez la liste")
    b.idle()
    completed=[]
    try:
        for group in selected:
            b.idle()
            completed.append(apply(group))
    finally:
        if completed:
            message = b.refresh(completed[0])
    return {"message":f"{len(completed)} série(s) renommée(s). "+message+" Vérifiez chaque lot dans le journal."}
