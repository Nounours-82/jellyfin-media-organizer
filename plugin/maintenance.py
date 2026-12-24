"""Reversible maintenance based on a fresh server-side inventory."""
import json
import os
import re
import time
import uuid
from pathlib import Path

import batches as b
import workflows as w

ACTIONS = ("inspectMedia", "isolateMedia", "maintenanceLog", "recoverMedia", "archiveReports")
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


def inventory():
    b.progress("inspectMedia")
    libs = [name for name in (*b.LIBS, "Serie", "Trailers") if (b.ROOT/name).is_dir()]
    b.require("Films" in libs, "Montage incomplet")
    result = b.org.cleanup_report(str(b.ROOT), libs)
    valid = {}
    for row in result["review"]:
        name = row["path"]
        if "\n" in name:
            continue
        p = Path(name)
        cache = p.name.casefold() in ("thumbs.db", ".ds_store", "ehthumbs.db")
        art = p.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp")
        preview = p.suffix.lower() == ".trickplay"
        if not (cache or art or preview):
            continue
        try:
            if time.time() - p.lstat().st_mtime < 7*DAY:
                row["protected"] = "Modifié il y a moins de 7 jours"
                continue
            token = signature(p)
            key = b.identity([name, token])
            row.update(maintenanceId=key, automatic=cache)
            valid[key] = (p, token)
        except (OSError, RuntimeError) as err:
            row["protected"] = str(err)
    if result["errors"]:
        valid.clear()
        for row in result["review"]:
            row.pop("maintenanceId", None)
    return result, valid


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


def handle(action, ids):
    if action == "maintenanceLog":
        jobs = [json.loads(p.read_text()) for p in ledger()]
        return dict(archives=sum(p.suffix==".json" for p in old_reports()),
                    jobs=[dict(id=j["id"], count=len(j["entries"]), archive=j["archive"], date=j["date"],
                               state=j["state"]) for j in jobs if j["state"]!="restored"])
    b.idle()
    if action == "inspectMedia":
        return dict(name=publish(), message="Analyse terminée")
    if action == "recoverMedia":
        b.require(len(ids)==1 and re.fullmatch("[a-f0-9]{32}", ids[0]), "Lot invalide")
        path = b.STATE/("maintenance-"+ids[0]+".json")
        job = json.loads(path.read_text())
        b.require(job["id"]==ids[0] and job["state"]!="restored", "Lot déjà restauré")
        move(job, True)
        message = "Restauration terminée"
    else:
        archive = action=="archiveReports"
        if archive:
            entries = [(str(p), signature(p)) for p in old_reports()]
        else:
            b.require(action=="isolateMedia" and 0<len(ids)<=500 and len(set(ids))==len(ids),
                      "Sélection invalide")
            _, valid = inventory()
            b.require(all(i in valid for i in ids), "Analyse incomplète ou sélection périmée. Relancez l’analyse.")
            entries = [(str(valid[i][0]), valid[i][1]) for i in ids]
        b.require(entries, "Aucun élément à traiter")
        b.idle()
        job = dict(id=uuid.uuid4().hex, entries=entries, archive=archive, date=time.time())
        move(job)
        message = "Archivage terminé" if archive else f"{len(entries)} élément(s) en quarantaine"
    result = dict(message=message)
    if not job["archive"]:
        try:
            result["name"] = publish()
        except Exception as err:
            result["message"] += " · Analyse à relancer : "+str(err)
    return result
