"""Renommage direct des épisodes à corriger, sans lot à vérifier ensuite.

Le client ne fournit jamais de chemin : il désigne un fichier par un jeton et
propose seulement un nouveau nom, sans dossier ni extension.
"""
import json
import os
import re
import time
import uuid
from pathlib import Path

import batches as b
import workflows as w

SKIPPED = ("trailers", "extras", "bonus", "@eadir")
NUMBERED = re.compile(r"(.+?) - (\d{1,3})( - .+)?")
COMPACT = re.compile(r"(.+?)[ ._-]+[Ss](\d\d)(\d\d)")


def videos(root):
    for base, dirs, files in os.walk(root):
        dirs[:] = sorted(n for n in dirs if n.lower() not in SKIPPED
                         and not n.startswith((".", "@", "#")) and not n.lower().endswith(".trickplay"))
        for name in sorted(files):
            path = Path(base)/name
            if path.suffix.lower() in w.org.VIDEO_EXTENSIONS and not path.is_symlink():
                yield path


def token(path):
    return b.identity([str(path), b.stamp(path)])


def standard_name(title, span):
    season, first, last = span
    return "%s - S%02dE%02d" % (title, season, first)+("-E%02d" % last if last > first else "")


def suggestion(path):
    season = w.season_folder(path.parent.name)
    match = COMPACT.fullmatch(path.stem)
    if match and season == int(match[2]):
        return "%s - S%02dE%02d" % (match[1], season, int(match[3]))
    match = NUMBERED.fullmatch(path.stem)
    if match and season is not None and not w.numbering(path.stem):
        return "%s - S%02dE%02d%s" % (match[1], season, int(match[2]), match[3] or "")
    return path.stem


def problems(root, indexed):
    """Fichiers à corriger d'une série, avec ceux qui portent le même numéro."""
    found = []
    for path in videos(root):
        season = w.season_folder(path.parent.name)
        span = w.episode_span(path.stem)
        issue = ""
        if not span or (season is not None and span[0] != season):
            issue = "Numéro à préciser"
        elif str(path) not in indexed:
            issue = "Non reconnu par Jellyfin"
        found.append((path, span, issue))
    numbers = {(s[0], n) for _, s, issue in found if issue and s for n in range(s[1], s[2]+1)}
    title = w.safe_title(re.sub(r"(?: \((?:19|20)\d\d\))?(?: \[tmdbid-\d+\])?$", "", root.name, flags=re.I))
    result = []
    for path, span, issue in found:
        if not issue and span and any((span[0], n) in numbers for n in range(span[1], span[2]+1)):
            issue = "Même numéro qu’un fichier à corriger"
        if not issue:
            continue
        proposed = suggestion(path)
        # Nom standard seulement si aucun autre fichier ne porte ce numéro.
        if span and proposed == path.stem and not any(
                other != path and s and s[0] == span[0] and s[1] <= span[2] and span[1] <= s[2]
                for other, s, _ in found):
            proposed = standard_name(title, span)
        try:
            result.append(dict(token=token(path), folder=str(path.parent.relative_to(root)),
                               name=path.stem, ext=path.suffix, proposed=proposed,
                               issue=issue, size=path.stat().st_size))
        except (RuntimeError, OSError):
            continue
    return result


def companions(path):
    """La vidéo et ses annexes de même nom."""
    files = [path]
    for other in sorted(path.parent.iterdir()):
        if other == path or not other.name.casefold().startswith(path.stem.casefold()):
            continue
        suffix = other.name[len(path.stem):]
        if suffix.startswith((".", "-")) and w.EXTRAS.fullmatch(suffix):
            files.append(other)
    return files


def check_name(name):
    b.require(name and name == name.strip() and not name.startswith((".", "-"))
              and not re.search(r'[\x00-\x1f<>:"/\\|?*]', name)
              and len(os.fsencode(name)) <= 200, "Nom invalide : "+name)


def move(changes):
    done = []
    try:
        for a, z, sig in changes:
            b.relocate(Path(a), Path(z), sig)
            done.append((a, z, sig))
    except Exception:
        for a, z, sig in reversed(done):
            b.relocate(Path(z), Path(a), sig)
        raise


def not_busy(paths, jobs):
    playing = {(s.get("NowPlayingItem") or {}).get("Path") for s in b.api("/Sessions") or []}
    b.require(not playing & paths, "Fichier en cours de lecture")
    locked = set()
    for job in jobs:
        if job.get("kind") or job["state"] in ("verified", "restored"):
            continue
        for row in job["rows"]:
            locked |= {row["source"], str(b.destination(row))}
    b.require(not locked & paths, "Fichier utilisé par un lot en attente dans le Journal")


def refresh(show):
    try:
        b.api("/Items/"+show+"/Refresh?Recursive=true", "POST")
        return "Jellyfin réindexe la série."
    except Exception:
        return "Lancez « Indexer cette médiathèque » pour mettre Jellyfin à jour."


def rename(ids, jobs):
    b.require(len(ids) >= 3 and len(ids) % 2 == 1, "Demande incomplète")
    show = next((s for s in w.shows() if s["id"] == ids[0]), None)
    b.require(show, "Série introuvable")
    wanted = dict(zip(ids[1::2], ids[2::2]))
    b.require(len(wanted) == len(ids)//2, "Fichier demandé deux fois")
    paths = {}
    for path in videos(Path(show["path"])):
        try:
            key = token(path)
        except (RuntimeError, OSError):
            continue
        if key in wanted:
            paths[key] = path
    b.require(len(paths) == len(wanted), "Les fichiers ont changé. Actualisez la liste.")
    changes, targets = [], set()
    for key, name in wanted.items():
        path = paths[key]
        check_name(name)
        if name == path.stem:
            continue
        for source in companions(path):
            target = source.with_name(name+source.name[len(path.stem):])
            b.require(not os.path.lexists(target) and str(target).casefold() not in targets,
                      "Ce nom existe déjà : "+target.name)
            targets.add(str(target).casefold())
            changes.append([str(source), str(target), b.stamp(source)])
    b.require(changes, "Aucun nom modifié")
    not_busy({c[0] for c in changes}, jobs)
    log = dict(id=uuid.uuid4().hex, date=time.time(), show=show["id"], changes=changes)
    w.private_write(b.STATE/("quickfix-"+log["id"]+".json"), log)
    move(changes)
    return dict(message=f"{len(wanted)} vidéo(s) renommée(s). "+refresh(show["id"]), undo=log["id"])


def undo(ids, jobs):
    b.require(len(ids) == 1 and re.fullmatch("[a-f0-9]{32}", ids[0]), "Annulation invalide")
    path = b.STATE/("quickfix-"+ids[0]+".json")
    b.require(path.is_file(), "Ce renommage est déjà annulé")
    log = json.loads(path.read_text(encoding="utf-8"))
    changes = [[z, a, sig] for a, z, sig in reversed(log["changes"])]
    not_busy({c[0] for c in changes}, jobs)
    move(changes)
    path.unlink()
    return dict(message="Anciens noms rétablis. "+refresh(log["show"]))
