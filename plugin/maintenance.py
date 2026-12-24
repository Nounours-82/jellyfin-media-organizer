"""Reversible maintenance based on a fresh server-side inventory."""
import json
import fcntl
from contextlib import ExitStack
import os
import re
import time
import uuid
from pathlib import Path

import batches as b
import workflows as w

ACTIONS = ("previewPurge", "emptyQuarantine", "reportChoices", "reportBatch", "inspectMedia", "isolateMedia", "maintenanceLog", "recoverMedia", "archiveReports",
           "compareMedia", "isolateTrailer", "ignoreMedia", "unignoreMedia", "preferMedia", "duplicateMedia")
REPORT = re.compile(r"(scan|dry-run|cleanup|api-check)-[0-9]{8}T[0-9]{6}Z\.json")
DAY = 86400


def signature(p):
    b.require(p.resolve() == p, "Lien interdit")
    data = b.stamp(p)
    if p.is_dir():
        children = []
        for x in sorted(p.rglob("*")):
            b.require(not x.is_symlink() and x.resolve() == x, "Lien dans les aperçus")
            if x.is_dir():
                continue
            b.require(x.suffix.lower() in (".jpg", ".jpeg", ".webp", ".png"),
                      "Contenu non reconnu dans les aperçus")
            children.append([str(x.relative_to(p)), b.stamp(x)])
        data = [data, children]
    return b.identity(data)


def ignored():
    path = b.STATE/"ignored-media.json"
    return set(json.loads(path.read_text())) if path.exists() else set()


def partial(p):
    complete = p.with_suffix("")
    b.require(time.time()-p.lstat().st_mtime >= 7*DAY, "Téléchargement récent · attendre 7 jours sans modification")
    b.require(complete.suffix.lower() in b.org.VIDEO_EXTENSIONS and complete.is_file()
              and complete.resolve()==complete and complete.stat().st_size >= max(1,p.stat().st_size),
              "Aucune vidéo finale de taille suffisante à côté du téléchargement")
    return signature(complete)


def group_id(paths, digest):
    return b.identity([digest, [[str(x),signature(x)] for x in paths]])


def inventory():
    b.progress("inspectMedia")
    libs = [name for name in (*b.LIBS, "Serie", "Trailers") if (b.ROOT/name).is_dir()]
    b.require("Films" in libs, "Montage incomplet")
    result = b.org.cleanup_report(str(b.ROOT), libs)
    valid = {}
    groups = {"\n".join(g["paths"]):(g["paths"],g["sha256"]) for g in result["duplicates"]}
    groups.update({"\n".join(paths):(paths,None) for paths in result["versions"]})
    for row in result["review"]:
        name = row["path"]
        if "\n" in name:
            if name in groups:
                paths,digest = groups[name]
                try:
                    row["reviewId"] = group_id([Path(x) for x in paths],digest)
                    row["comparison"] = "duplicate" if digest else "versions"
                except (OSError, RuntimeError) as err:
                    row["protected"] = str(err)
            continue
        p = Path(name)
        cache = p.name.casefold() in ("thumbs.db", ".ds_store", "ehthumbs.db")
        art = p.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp")
        preview = p.suffix.lower() == ".trickplay"
        part = p.suffix.lower() in (".part",".crdownload")
        try:
            mark = signature(p)
            row["reviewId"] = b.identity([name,mark,row["reason"]])
            if not (cache or art or preview or part):
                row["protected"] = "Type non pris en charge · vérifier dans le gestionnaire de téléchargements"
                continue
            final = partial(p) if part else None
            if time.time() - p.lstat().st_mtime < 7*DAY:
                row["protected"] = "Modifié il y a moins de 7 jours"
                continue
            token = mark
            key = b.identity([name, token, final]) if part else b.identity([name, token])
            if part:
                row["partial"] = True
            row.update(maintenanceId=key, automatic=cache)
            valid[key] = (p, token)
        except (OSError, RuntimeError) as err:
            row["protected"] = ("Fichier absent depuis l’analyse · actualisez le rapport"
                                if isinstance(err, FileNotFoundError) else str(err))
    if result["errors"]:
        valid.clear()
        for row in result["review"]:
            row.pop("maintenanceId", None)
    return result, valid


def latest_report():
    path = max((b.STATE/"reports").glob("cleanup-*.json"), default=None)
    b.require(path and not path.is_symlink(), "Relancez l’analyse")
    report = json.loads(path.read_text())
    return report


def reviewed(key, report=None):
    report = report or latest_report()
    row = next((r for r in report["review"] if r.get("reviewId")==key), None)
    b.require(row and not report["errors"], "Rapport incomplet ou périmé · relancez l’analyse")
    return row, report


def comparison(key, report=None):
    row, report = reviewed(key, report)
    b.require(row.get("comparison"), "Groupe absent")
    paths = [Path(x) for x in row["path"].split("\n")]
    digest = next((g["sha256"] for g in report["duplicates"] if g["paths"]==list(map(str,paths))),None)
    b.require(len(set(paths))==len(paths)>=2 and all(x.is_relative_to(b.ROOT)
              and x.suffix.lower() in b.org.VIDEO_EXTENSIONS for x in paths)
              and group_id(paths,digest)==key, "Fichiers modifiés · relancez l’analyse")
    return paths,digest


def trailer_entries(paths, digest, choice):
    b.require(digest and all(x.parent.name.lower()=="trailers" for x in paths), "Groupe non autorisé")
    src = next((x for x in paths if b.identity(str(x))==choice),None)
    b.require(src is not None, "Copie inconnue")
    keep = next(x for x in paths if x!=src)
    for x in (src,keep):
        b.exact(x,digest)
    b.require(not src.samefile(keep), "Même fichier")
    entries = [(str(src),signature(src))]
    for child in src.parent.iterdir():
        if child==src or not child.name.lower().startswith(src.stem.lower()):
            continue
        suffix = child.name[len(src.stem):]
        b.require(re.fullmatch(r"(?i)\.trickplay|-(poster|backdrop|logo|landscape)\.(jpg|jpeg|webp|png)",suffix),
                  "Autre fichier associé · vérifier le dossier")
        entries.append((str(child),signature(child)))
    return entries


def compare(key):
    paths,digest = comparison(key)
    result = dict(files=[dict(path=str(x),size=x.stat().st_size,technical=w.technical(x)) for x in paths])
    sources = set(map(str,paths))
    if digest and all(x.parent.name.lower()=="trailers" for x in paths):
        for item in result["files"]:
            item["choice"] = b.identity(item["path"])
        result["kind"] = "isolateTrailer"
    elif digest:
        copies = {r["source"]:r for r in b.copies(b.catalog()) if r["source"] in sources and r["digest"]==digest}
        for item in result["files"]:
            r = copies.get(item["path"])
            if r and not r["reason"]:
                item["choice"] = r["id"]
            else:
                item["reason"] = r["reason"] if r else "Copie protégée"
        result["kind"] = "duplicateMedia"
    else:
        pair = next((g for g in w.quality_plan() if {r["source"] for r in g["versions"]}==sources),None)
        if pair and pair.get("id"):
            result.update(kind="preferMedia",warnings=pair["warnings"])
            for item in result["files"]:
                if item["path"]==pair["versions"][1]["source"]:
                    item["choice"] = pair["id"]
        else:
            result["reason"] = pair["reason"] if pair else "Identité commune non confirmée · vérifiez les identifiants TMDb dans Rangement."
    return result


def publish():
    result, _ = inventory()
    reports = b.STATE/"reports"
    reports.mkdir(exist_ok=True)
    name = time.strftime("cleanup-%Y%m%dT%H%M%SZ.json", time.gmtime())
    path = reports/name
    b.require(not os.path.lexists(path), "Analyse déjà enregistrée à cette seconde")
    w.private_write(path, result)
    return name


def old_reports():
    reports = b.STATE/"reports"
    found = {}
    for path in sorted(reports.glob("*.json"), reverse=True):
        match = REPORT.fullmatch(path.name)
        if not match or path.is_symlink():
            continue
        if not found.setdefault(match[1], []):
            found[match[1]].append(path)
            continue
        if path.stat().st_mtime < time.time() - 30*DAY:
            yield path
            md = path.with_suffix(".md")
            if md.is_file() and not md.is_symlink():
                yield md


def ledger():
    return sorted(b.STATE.glob("maintenance-*.json"), key=lambda p:p.stat().st_mtime, reverse=True)


def move(job, reverse=False):
    key = job["id"]
    log = b.STATE/("maintenance-"+key+".json")
    base = b.STATE/"reports" if job["archive"] else b.ROOT
    store = b.STATE/"reports-archive" if job["archive"] else b.QUARANTINE
    folder = store/key
    b.require(folder.resolve() == folder and base.resolve() == base, "Chemin non autorisé")
    if not reverse:
        folder.mkdir(parents=True, mode=0o700, exist_ok=False)
    steps = []
    for n, (name, token) in enumerate(job["entries"]):
        p = Path(name)
        q = folder/(str(n)+p.suffix)
        b.require(p.is_relative_to(base) and p.resolve()==p and q.resolve()==q,
                  "Chemin hors bibliothèque")
        if reverse:
            p, q = q, p
        if reverse and not os.path.lexists(p) and os.path.lexists(q) and signature(q)==token:
            continue
        b.require(not os.path.lexists(q) and signature(p)==token, "Fichier modifié ou occupé : "+name)
        steps.append((p, q, token))
    job["state"] = "restoring" if reverse else "moving"
    w.private_write(log, job)
    for n, (p, q, token) in enumerate(steps, 1):
        b.require(p.resolve()==p and q.resolve()==q and signature(p)==token, "Source modifiée")
        b.relocate(p, q, b.stamp(p))
        b.progress("recoverMedia" if reverse else "isolateMedia", n, len(steps), q.name if reverse else p.name)
    job["state"] = "restored" if reverse else "isolated"
    w.private_write(log, job)


def guarded_move(job, ids):
    with ExitStack() as stack:
        parts = []
        for key,(name,mark) in zip(ids,job["entries"]):
            p = Path(name)
            if p.suffix.lower() not in (".part",".crdownload"):
                continue
            stream = stack.enter_context(p.open("r+b"))
            try:
                fcntl.flock(stream,fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as err:
                raise RuntimeError("Téléchargement verrouillé ou verrou indisponible") from err
            parts.append((key,p,mark,stream))
        if parts:
            time.sleep(2)
            b.idle()
        for key,p,mark,stream in parts:
            b.require(os.path.samestat(os.fstat(stream.fileno()),p.lstat()) and signature(p)==mark
                      and b.identity([str(p),mark,partial(p)])==key, "Téléchargement modifié")
        move(job)


def handle(action, ids):
    if action in ("previewPurge","emptyQuarantine"):
        import quarantine_cleanup
        return quarantine_cleanup.handle(action, ids)
    if action in ("reportBatch","reportChoices"):
        import report_batch
        return report_batch.handle(action, ids)
    if action in ("ignoreMedia","unignoreMedia","compareMedia"):
        b.require(0<len(ids)<=500 and all(re.fullmatch("[a-f0-9]{64}",i) for i in ids), "Identifiant incorrect")
        if action=="compareMedia":
            b.require(len(ids)==1, "Choisissez un groupe")
            return compare(ids[0])
        hidden = ignored()
        if action=="ignoreMedia":
            report = latest_report()
            for key in ids:
                reviewed(key, report)
            hidden.update(ids)
        else:
            hidden.difference_update(ids)
        w.private_write(b.STATE/"ignored-media.json",sorted(hidden))
        return dict(ignored=sorted(hidden))
    if action == "maintenanceLog":
        jobs = [json.loads(p.read_text()) for p in ledger()]
        return dict(ignored=sorted(ignored()),archives=sum(p.suffix==".json" for p in old_reports()),
                    jobs=[dict(id=j["id"], count=len(j["entries"]), archive=j["archive"], date=j["date"],
                               state=j["state"]) for j in jobs if j["state"] not in ("restored","purged")])
    b.idle()
    if action == "inspectMedia":
        return dict(name=publish(), message="Analyse terminée")
    if action in ("duplicateMedia","preferMedia"):
        b.require(len(ids)==2, "Sélection absente")
        result = compare(ids[0])
        b.require(result.get("kind")==action and any(x.get("choice")==ids[1] for x in result["files"]),
                  "Comparaison périmée")
        response = b.handle("prefer" if action=="preferMedia" else "isolate",ids[1:])
        try:
            response["name"] = publish()
        except Exception:
            response["message"] += " · Analyse à relancer"
        return response
    if action == "recoverMedia":
        b.require(len(ids)==1 and re.fullmatch("[a-f0-9]{32}", ids[0]), "Lot invalide")
        path = b.STATE/("maintenance-"+ids[0]+".json")
        job = json.loads(path.read_text())
        b.require(job["id"]==ids[0] and job["state"] in ("isolated","moving","restoring"), "Lot non restaurable")
        move(job, True)
        message = "Restauration terminée"
    else:
        archive = action=="archiveReports"
        if action=="isolateTrailer":
            b.require(len(ids)==2, "Choisissez une seule bande-annonce")
            paths,digest = comparison(ids[0])
            entries = trailer_entries(paths,digest,ids[1])
            b.require(group_id(paths,digest)==ids[0], "Copies modifiées")
        elif archive:
            entries = [(str(p), signature(p)) for p in old_reports()]
        else:
            b.require(action=="isolateMedia" and 0<len(ids)<=500 and len(set(ids))==len(ids),
                      "Sélection invalide")
            report, valid = inventory()
            hidden = ignored()
            for row in report["review"]:
                if row.get("reviewId") in hidden:
                    valid.pop(row.get("maintenanceId"),None)
            b.require(all(i in valid for i in ids), "Analyse incomplète ou sélection périmée. Relancez l’analyse.")
            entries = [(str(valid[i][0]), valid[i][1]) for i in ids]
        b.require(entries, "Aucun élément à traiter")
        b.idle()
        job = dict(id=uuid.uuid4().hex, entries=entries, archive=archive, date=time.time())
        if action=="isolateMedia":
            guarded_move(job,ids)
        else:
            move(job)
        message = "Archivage terminé" if archive else f"{len(entries)} élément(s) en quarantaine"
    result = dict(message=message)
    if not job["archive"]:
        try:
            result["name"] = publish()
        except Exception as err:
            result["message"] += " · Analyse à relancer : "+str(err)
    return result
