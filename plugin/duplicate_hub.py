"""Duplicate decisions are scoped to a concrete set of files or collection members."""
import json
import os
import re
import time
import uuid
import xml.etree.ElementTree as ET
from collections import defaultdict
from pathlib import Path

import batches as b
import diagnostics as d
import maintenance as m
import series_tree as tree
import workflows as w

COLLECTIONS = Path("/var/lib/jellyfin/data/collections")


def choices():
    path = b.STATE/"duplicate-choices.json"
    return json.loads(path.read_text()) if path.exists() else {}


def file_groups():
    reports = sorted((b.STATE/"reports").glob("cleanup-*.json"))
    if not reports:
        return dict(groups=[], notice="Lancez une analyse pour rechercher les copies.")
    report = m.latest_report()
    blocked = bool(report.get("errors"))
    hidden = m.ignored()
    saved = choices()
    groups = []
    review = {r["path"]:r.get("reviewId") for r in report.get("review",[]) if r.get("comparison")}
    for raw in report["duplicates"]:
        paths = sorted(set(Path(x) for x in raw["paths"]))
        paths = [p for p in paths if p.is_relative_to(b.ROOT) and p.resolve()==p and p.is_file()
                 and p.suffix.lower() in w.org.VIDEO_EXTENSIONS]
        if len(paths)<2:
            continue
        trailer = all(p.parent.name.lower()=="trailers" for p in paths)
        digest = raw["sha256"]
        files = [dict(path=str(p),size=p.stat().st_size) for p in paths]
        try:
            token = m.group_id(paths,digest)
        except (RuntimeError,OSError) as exc:
            groups.append(dict(files=files,trailer=trailer,reason=str(exc),potential=0))
            continue
        prior = review.get("\n".join(raw["paths"]))
        state = saved.get(token, "ignored" if prior in hidden else "open")
        reason = ""
        if blocked or any(f["size"]!=raw["bytes_each"] for f in files):
            reason="Rapport incomplet ou fichier modifié. Relancez l’analyse."
        elif any(p.parent.name.lower()=="trailers" for p in paths) and not trailer:
            reason="Groupe mixte à contrôler manuellement."
        elif any(p.relative_to(b.ROOT).parts[0] not in b.LIBS+("Serie","Trailers") for p in paths):
            reason="Bibliothèque hors périmètre"
        groups.append(dict(token=token,files=files,trailer=trailer,decision=state,reason=reason,
                           potential=0 if reason else (len(paths)-1)*raw["bytes_each"],digest=digest))
    return dict(groups=groups,report=reports[-1].name)


def find_group(key):
    found=[g for g in file_groups()["groups"] if g.get("token")==key]
    b.require(len(found)==1,"Comparaison périmée. Actualisez les doublons.")
    return found[0]


def compare(g):
    b.require(not g["reason"],g["reason"])
    candidates={} if g["trailer"] else {r["source"]:r for r in b.copies(b.catalog())
                                        if r["digest"]==g["digest"]}
    for item in g["files"]:
        path=Path(item["path"])
        if g["trailer"]:
            b.exact(path,g["digest"])
        item["technical"]=w.technical(path)
        if g["trailer"]:
            item["choice"]=b.identity(str(path))
            item["annexes"]=sorted(p.name for p in path.parent.iterdir()
                                    if p!=path and p.name.lower().startswith(path.stem.lower()))
        else:
            row=candidates.get(str(path))
            if row and not row["reason"] and any(f["path"]==row["keep"] for f in g["files"]):
                item.update(choice=row["id"],keep=row["keep"],annexes=[n for n,_ in row["files"] if n!=path.name])
            else:
                item["reason"]=(row or {}).get("reason") or "Copie protégée"
    return g


def isolate(g, choice, jobs):
    b.require(g["decision"]=="open" and not g["reason"],"Réactivez ce groupe avant de l’isoler.")
    b.require(not any(j["state"] in ("pending","returning","moving","isolating","restoring")
                      for j in jobs),"Terminez les lots en attente dans le Journal.")
    b.idle()
    if not g["trailer"]:
        b.require(any(f.get("choice")==choice for f in compare(g)["files"]), "Copie protégée")
        return b.quarantine("isolate",[choice],jobs)
    paths=[Path(f["path"]) for f in g["files"]]
    entries=m.trailer_entries(paths,g["digest"],choice)
    src=Path(entries[0][0])
    keep=next(p for p in paths if p!=src)
    b.require(m.group_id(paths,g["digest"])==g["token"],"Fichiers modifiés")
    files=[]
    for name,mark in entries:
        p=Path(name)
        b.require(m.signature(p)==mark,"Annexe modifiée")
        files.append([p.name,b.stamp(p)])
    row=dict(source=str(src),keep=str(keep),digest=g["digest"],files=files,
             label="Bande-annonce · "+src.parent.parent.name+" / "+src.name)
    b.quarantine("isolate",[],jobs,prepared=row)
    return dict(message="Bande-annonce en quarantaine. Restauration disponible dans le Journal. "+
                b.refresh({"rows":[{"library":src.relative_to(b.ROOT).parts[0]}]}))


def isolate_batch(ids, jobs):
    b.require(2 <= len(ids) <= 1000 and len(ids) % 2 == 0,
              "Sélectionnez entre 1 et 500 copies à isoler.")
    b.require(not any(j["state"] in ("pending", "returning", "moving", "isolating", "restoring")
                      for j in jobs), "Terminez les lots en attente dans le Journal.")
    pairs = list(zip(ids[::2], ids[1::2], strict=True))
    b.require(len(set(pairs)) == len(pairs), "Copie sélectionnée plusieurs fois.")
    b.require(len({token for token, _ in pairs}) == len(pairs),
              "Choisissez une seule copie par groupe.")
    groups = {g.get("token"): g for g in file_groups()["groups"] if g.get("token")}
    rows_by_id = {r["id"]: r for r in b.copies(b.catalog())}
    planned = []
    sources = set()
    for token, choice in pairs:
        g = groups.get(token)
        b.require(g and g["decision"] == "open" and not g["reason"],
                  "Groupe modifié ou protégé. Actualisez les doublons.")
        paths = {f["path"] for f in g["files"]}
        if g["trailer"]:
            match = next((Path(f["path"]) for f in g["files"]
                          if b.identity(str(Path(f["path"]))) == choice), None)
            b.require(match is not None, "Bande-annonce sélectionnée introuvable.")
            entries = m.trailer_entries([Path(p) for p in paths], g["digest"], choice)
            src = Path(entries[0][0])
            keep = next(Path(p) for p in paths if Path(p) != src)
            files = [[Path(name).name, b.stamp(Path(name))] for name, _ in entries]
            row = dict(source=str(src), keep=str(keep), digest=g["digest"], files=files,
                       label="Bande-annonce · "+src.parent.parent.name+" / "+src.name)
        else:
            row = rows_by_id.get(choice)
            b.require(row and not row["reason"] and row["source"] in paths and row["keep"] in paths,
                      "Copie modifiée ou protégée. Actualisez les doublons.")
        b.require(row["source"] not in sources, "Une copie ne peut être isolée qu’une fois par lot.")
        sources.add(row["source"])
        planned.append((token, row))

    done, libraries = [], set()
    for token, row in planned:
        try:
            b.quarantine("isolate", [], jobs, prepared=row)
        except Exception as exc:
            if done:
                saved = choices()
                for completed in done:
                    saved[completed] = "isolated"
                w.private_write(b.STATE/"duplicate-choices.json", saved)
                status = b.refresh({"rows":[{"library":name} for name in sorted(libraries)]})
                return dict(error=f"{len(done)}/{len(planned)} copies isolées. {status} Vérifiez le Journal. {exc}",
                            completed=done)
            raise
        done.append(token)
        libraries.add(Path(row["source"]).relative_to(b.ROOT).parts[0])

    saved = choices()
    for token in done:
        saved[token] = "isolated"
    w.private_write(b.STATE/"duplicate-choices.json", saved)
    return dict(message=f"{len(done)} copie(s) isolée(s) en un lot. Restauration disponible dans le Journal. "+
                b.refresh({"rows":[{"library":name} for name in sorted(libraries)]}))


def box_signature(folder, ref, paths):
    b.require(folder.parent==COLLECTIONS and folder.name.endswith("[boxset]"),"Emplacement non pris en charge")
    sig=tree.folder_id(folder)
    files=[]
    for p in sorted(folder.iterdir()):
        b.require(p.name=="collection.xml" or p.suffix.lower() in (".jpg",".jpeg",".png",".webp"),
                  "Contenu supplémentaire dans le coffret")
        files.append([p.name,b.stamp(p)])
    xml=folder/"collection.xml"
    b.require(xml.stat().st_size<4000000,"Fiche trop volumineuse")
    root=ET.parse(xml)
    members=[n.text for n in root.iter("Path")]
    b.require(root.findtext("TmdbId")==ref and root.findtext("LockData","").lower()=="false"
              and len(members)==len(paths) and set(members)==paths, "Fiche ou contenu différent")
    return [sig,files]


def boxes():
    grouped=defaultdict(list)
    for box in b.items("/Items?Recursive=true&IncludeItemTypes=BoxSet&Fields=Path,ProviderIds,LockedFields&Limit=10000"):
        ref=(box.get("ProviderIds") or {}).get("Tmdb")
        if ref:
            grouped[ref].append(box)
    uid=w.accounts()[0]
    result=[]
    for ref,group in grouped.items():
        if len(group)<2:
            continue
        entries=[]
        for box in sorted(group,key=lambda x:x["Id"]):
            items=b.items("/Users/"+uid+"/Items?ParentId="+box["Id"]+"&Fields=Path&Limit=10000")
            entries.append(dict(id=box["Id"],name=box["Name"],path=box.get("Path"),
                                titles=sorted(i["Name"] for i in items),
                                members=sorted((i["Id"],i.get("Path")) for i in items)))
        identical=bool(entries[0]["members"]) and all(e["members"]==entries[0]["members"] for e in entries)
        row=dict(ref=ref,boxes=entries,identical=identical)
        try:
            b.require(identical and len(entries)==2,"Fusion réservée à deux collections de contenu identique.")
            b.require(not any(x.get("LockData") or x.get("LockedFields") for x in group),"Collection verrouillée")
            paths={p for _,p in entries[0]["members"]}
            b.require(None not in paths and all(Path(p).is_file() for p in paths),"Films indisponibles")
            b.require(all(e["path"] for e in entries) and entries[0]["path"]!=entries[1]["path"],"Dossiers ambigus")
            for e in entries:
                e["signature"]=box_signature(Path(e["path"]),ref,paths)
            row["token"]=b.identity([ref,entries])
        except (OSError,ValueError,RuntimeError,ET.ParseError) as exc:
            row["reason"]=str(exc)
        result.append(row)
    return dict(groups=result)


def box_refresh():
    try:
        lib,=[x for x in b.api("/Library/VirtualFolders") if str(COLLECTIONS) in (x.get("Locations") or [])]
        b.api("/Items/"+lib["ItemId"]+"/Refresh?Recursive=true","POST")
        return "Réindexation des collections demandée."
    except Exception:
        return "Relancez l’analyse de la bibliothèque Collections."


def box_action(action,ids,jobs,refresh=True):
    b.idle()
    base=b.STATE/"collection-backups"
    b.require(base.resolve()==base,"Dossier de sauvegarde invalide")
    if action=="boxMerge":
        b.require(len(ids)==2 and not any(j["state"] in ("pending","returning","moving","isolating","restoring")
                  for j in jobs),"Terminez les lots en attente")
        group=next((x for x in boxes()["groups"] if x.get("token")==ids[0]),None)
        b.require(group and ids[1] in [e["id"] for e in group["boxes"]],"Comparaison périmée")
        keep,old=sorted(group["boxes"],key=lambda e:e["id"]!=ids[1])
        snap,=w.snapshot([dict(item=old["id"],label=old["name"])])
        b.require(not snap["groups"] and not any(w.useful(v) for v in snap["users"].values()),
                  "Favori, historique ou appartenance à préserver. Conservez les deux collections.")
        source=Path(old["path"])
        job=dict(id=uuid.uuid4().hex,kind="collection",state="isolating",date=time.time(),
                 rows=[dict(source=str(source),label="Collection · "+old["name"]+" · conservée : "+keep["name"])],
                 signature=old["signature"][0],backup=snap,ref=group["ref"])
        dest=base/job["id"]
        base.mkdir(mode=0o700,exist_ok=True)
        b.idle()
        paths={p for _,p in keep["members"]}
        for e in (keep,old):
            b.require(box_signature(Path(e["path"]),group["ref"],paths)==e["signature"],"Collection modifiée")
        b.save(job)
        d.move_folder(source,dest,job["signature"])
        job["state"]="isolated"
        message="Seule la fiche en double a été archivée avec ses images. "
    else:
        job=next((j for j in jobs if [j["id"]]==ids and j.get("kind")=="collection"
                  and j["state"] in ("isolated","isolating","restoring")),None)
        b.require(job and re.fullmatch("[a-f0-9]{32}",job["id"]),"Sauvegarde introuvable")
        dest=base/job["id"]
        source=Path(job["rows"][0]["source"])
        b.require(source.parent==COLLECTIONS and source.name.endswith("[boxset]"),"Chemin invalide")
        if os.path.lexists(source):
            b.require(not os.path.lexists(dest) and tree.folder_id(source)==job["signature"],"Dossier déjà occupé")
        else:
            job["state"]="restoring"
            b.save(job)
            d.move_folder(dest,source,job["signature"])
        job["state"]="restored"
        message="Fiche de collection restaurée. "
    b.save(job)
    return dict(message=message+(box_refresh() if refresh else ""))


def box_batch(ids, jobs):
    b.require(2 <= len(ids) <= 1000 and len(ids) % 2 == 0,
              "Sélectionnez entre 1 et 500 collections à fusionner.")
    pairs = list(zip(ids[::2], ids[1::2], strict=True))
    b.require(len({token for token, _ in pairs}) == len(pairs),
              "Choisissez une seule collection à conserver par groupe.")
    done = []
    for token, keep in pairs:
        try:
            box_action("boxMerge", [token, keep], jobs, refresh=False)
        except Exception as exc:
            if done:
                return dict(error=f"{len(done)}/{len(pairs)} groupes fusionnés. {box_refresh()} Vérifiez le Journal. {exc}",
                            completed=done)
            raise
        done.append(token)
    return dict(message=f"{len(done)} groupe(s) de collections traité(s). "+box_refresh())


def handle(action,ids,jobs):
    if action=="boxBatch":
        return box_batch(ids,jobs)
    if action in ("boxMerge","boxRestore"):
        return box_action(action,ids,jobs)
    if action=="copies":
        return file_groups()
    if action=="copyBatch":
        return isolate_batch(ids,jobs)
    b.require(ids,"Groupe manquant")
    group=find_group(ids[0])
    if action=="copyCompare":
        return compare(group)
    b.require(len(ids)==2,"Choix incomplet")
    if action=="copyIsolate":
        return isolate(group,ids[1],jobs)
    states=("open","kept","ignored")
    b.require(ids[1] in states,"Choix inconnu")
    saved=choices()
    saved[ids[0]]=ids[1]
    w.private_write(b.STATE/"duplicate-choices.json",saved)
    return file_groups()
