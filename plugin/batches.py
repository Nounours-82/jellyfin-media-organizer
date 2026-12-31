"""Transactions locales. Les clients ne fournissent jamais de chemin."""
import fcntl
import hashlib
import json
import os
import re
import stat
import sys
import time
import uuid
import urllib.request
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.modules.setdefault("batches", sys.modules[__name__])
import jellyfin_organizer as org


def require(ok, message):
    if not ok:
        raise RuntimeError(str(message))


def api(path, method="GET", data=None):
    client = org.JellyfinApiClient("http://127.0.0.1:8096",
        org.jellyfin_api_key(),
        auth_strategy=org.JellyfinApiClient.AUTH_AUTHORIZATION_HEADER)
    req = client._build_request(path)
    if data is not None:
        req.add_header("Content-Type", "application/json")
        req.data = json.dumps(data).encode()
    req.method = method
    with urllib.request.urlopen(req, timeout=30) as res:
        return json.loads(res.read() or b"null")

ROOT = Path("/mnt/media")
STATE = Path("/var/lib/jellyfin/organizer")
LIBS = ("Films", "Dessin Animé", "Animé")
LIMIT = 25
QUERY = "?Recursive=true&IncludeItemTypes=Movie&CollapseBoxSetItems=false&Limit=10000"


def items(path):
    """Fetch complete collections, refusing inconsistent pages before planning."""
    from urllib.parse import parse_qsl, urlencode
    endpoint, _, query = path.partition("?")
    params = [(k, v) for k, v in parse_qsl(query, keep_blank_values=True)
              if k.lower() not in ("startindex", "limit")]
    output, seen = [], set()
    total = None
    while total is None or len(output) < total:
        url = endpoint+"?"+urlencode(params+[("StartIndex", len(output)), ("Limit", 2000)])
        data = api(url)
        page = data["Items"]
        if total is None:
            total = data["TotalRecordCount"]
        require(data["TotalRecordCount"] == total and len(output)+len(page) <= total
                and (page or not total), "Résultats Jellyfin incomplets")
        for item in page:
            key = item.get("PlaylistItemId") or item.get("Id")
            require(key and key not in seen, "Élément répété dans les résultats Jellyfin")
            seen.add(key)
        output.extend(page)
    return output


def catalog():
    movies = items("/Items"+QUERY+"&Fields=Path,ProviderIds,MediaSources,LockedFields")
    users = api("/Users")
    require(users, "Aucun compte disponible")
    history = [{i["Id"]: i.get("UserData") for i in items("/Users/"+u["Id"]+"/Items"+QUERY)}
               for u in users]
    # The unscoped Jellyfin query can return empty box sets.
    visible = {i["Id"] for i in items("/Items"+QUERY.replace("false", "true"))}
    linked = {i["Id"] for i in movies if i["Id"] not in visible}
    playlists = set()
    for group in items("/Items?Recursive=true&IncludeItemTypes=Playlist,BoxSet&Limit=10000"):
        linked.update(i["Id"] for i in items("/Users/"+users[0]["Id"]+"/Items?ParentId="+group["Id"]+
                                             "&CollapseBoxSetItems=false&Limit=10000"))
    for user in users:
        prefix = "/Users/"+user["Id"]+"/Items?"
        for playlist in items(prefix+"Recursive=true&IncludeItemTypes=Playlist&Limit=10000"):
            playlists.update(i["Id"] for i in items(prefix+"ParentId="+playlist["Id"]+"&Limit=10000"))
    index = {}
    for item in movies:
        if not item.get("Path"):
            continue
        key = item["Id"]
        rows = [h.get(key) for h in history]
        item["_playlist"] = key in playlists
        item["_collection"] = key in linked
        item["_multiple"] = item["Path"] in index
        reason = ""
        if not all(rows):
            reason = "Comptes non vérifiables"
        elif any(r.get(k) for r in rows for k in ("Played", "PlayCount", "IsFavorite",
                 "LastPlayedDate", "Rating", "PlaybackPositionTicks", "Likes")):
            reason = "Historique, note ou favori"
        elif key in linked or key in playlists:
            reason = "Coffret ou liste de lecture"
        elif item.get("LockData") or item.get("LockedFields"):
            reason = "Métadonnées verrouillées"
        elif len(item.get("MediaSources", [])) != 1 or item["Path"] in index:
            reason = "Sources multiples"
        index[item["Path"]] = (item, reason)
    return index


def stamp(p):
    s = p.lstat()
    require(not p.is_symlink() and (stat.S_ISDIR(s.st_mode) if p.suffix.lower() == ".trickplay" or p.name == "trailers"
            else stat.S_ISREG(s.st_mode) and s.st_nlink == 1), "Lien ou type interdit : "+p.name)
    return [s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns]


def identity(row):
    return hashlib.sha256(json.dumps(row, sort_keys=True).encode()).hexdigest()


def build(index):
    rows = []
    for lib in LIBS:
        base = ROOT/lib
        if lib != "Films" and not os.path.lexists(base):
            continue
        require(base.is_dir() and not base.is_symlink(), lib)
        paths = sorted(base.iterdir())
        videos = [p for p in paths if p.suffix.lower() in org.VIDEO_EXTENSIONS]
        names = {p.name.casefold() for p in paths}
        keys = Counter(org.detect_title_year_from_filename(p.stem.casefold()) for p in videos)
        groups = defaultdict(list)
        for p in videos:
            item, reason = index.get(str(p), ({}, "Film non indexé"))
            ext = item.get("ProviderIds", {})
            year = item.get("ProductionYear")
            title = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "-", item.get("Name", "")).strip(" .")
            target = base / f"{title} ({year})"
            row = dict(source=str(p), target=str(target), library=lib, reason=reason,
                       item=item.get("Id"), providers=ext, files=[])
            rows.append(row)
            groups[target.name.casefold()].append(row)
            if keys[org.detect_title_year_from_filename(p.stem.casefold())] > 1:
                row["reason"] = "Plusieurs versions possibles"
            if row["reason"]:
                continue
            # A franchise prefix can identify a documentary instead of the feature.
            if re.match(r"^.+?\s+-\s+(?:19|20)\d{2}\s+-\s+\S", p.stem):
                row["reason"] = "Saga, année et sous-titre à identifier manuellement"
                continue
            if not (title and isinstance(year, int) and (ext.get("Tmdb") or ext.get("Imdb"))):
                row["reason"] = "Identification incomplète"
                continue
            if target.name.casefold() in names or len(os.fsencode(target.name)) > 250:
                row["reason"] = "Destination existante ou trop longue"
                continue
            try:
                for f in paths:
                    if f == p or not f.name.casefold().startswith(p.stem.casefold()):
                        continue
                    suffix = f.name[len(p.stem):].lower()
                    if not suffix.startswith((".", "-")):
                        continue
                    require(re.fullmatch(r"\.trickplay|\.(nfo|srt|ass|ssa|sub|idx|jpg|jpeg|png|webp)|"
                            r"-(poster|backdrop|landscape|logo)[0-9]*\.(jpg|jpeg|png|webp)|"
                            r"(\.[\w-]+)+\.(srt|ass|ssa|sub|idx)", suffix),
                            "Association ambiguë : "+f.name)
                    row["files"].append([f.name, stamp(f)])
                row["files"].append([p.name, stamp(p)])
                require(p.stat().st_size > 0, "Vidéo vide")
            except (OSError, RuntimeError) as exc:
                row["reason"] = str(exc)
        for group in groups.values():
            if len(group) > 1:
                for row in group:
                    if not row["reason"]:
                        row["reason"] = "Même destination"
    hits = Counter((r["library"], name.casefold()) for r in rows for name, _ in r["files"])
    for row in rows:
        if any(hits[row["library"], n.casefold()] > 1 for n, _ in row["files"]):
            row["reason"] = "Fichier associé à deux films"
        row["id"] = identity(row)
    return rows


def blockers(tasks=None):
    messages = []
    if any(s.get("NowPlayingItem") or s.get("TranscodingInfo") for s in api("/Sessions")):
        messages.append("Lecture ou transcodage en cours")
    for task in (api("/ScheduledTasks") if tasks is None else tasks):
        if task["State"] == "Idle":
            continue
        name = task.get("Name") or "Tâche Jellyfin"
        percent = task.get("CurrentProgressPercentage")
        if isinstance(percent, (float, int)) and 0 <= percent <= 100:
            name += " · " + format(percent, ".2f").replace(".", ",") + " %"
        messages.append(name)
    return messages


class BusyError(RuntimeError):
    def __init__(self, reasons):
        self.reasons = reasons
        super().__init__("Jellyfin est occupé.\n" + "\n".join(reasons) +
                         "\nAttendez la fin de cette activité, puis réessayez. Aucun lancement automatique.")


def idle():
    reasons = blockers()
    if reasons:
        raise BusyError(reasons)


def nfs_mount():
    try:
        for line in Path("/proc/self/mountinfo").read_text().splitlines():
            fields, info = line.split(" - ", 1)
            _, _, device, root, mount, *_ = fields.split()
            kind, source, *_ = info.split()
            if mount == str(ROOT) and kind in ("nfs", "nfs4"):
                major, minor = map(int, device.split(":"))
                if ROOT.stat().st_dev == os.makedev(major, minor):
                    return [source, root, os.statvfs(ROOT).f_fsid]
    except (OSError, AttributeError, ValueError):
        pass
    return None


def save(job):
    if job["state"] == "moving" and "storage" not in job:
        job["storage"] = nfs_mount()
    path = STATE / ("lot-"+job["id"]+".json")
    tmp = path.with_suffix(".tmp")
    with tmp.open("w") as out:
        os.fchmod(out.fileno(), 0o600)
        json.dump(job, out, ensure_ascii=False)
        out.flush()
        os.fsync(out.fileno())
    tmp.replace(path)
    fd = os.open(STATE, os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def relocate(a, b, expected):
    require(stamp(a) == expected, "Source modifiée : "+str(a))
    require(not os.path.lexists(b), "Destination occupée : "+str(b))
    # NFS does not implement RENAME_NOREPLACE. Reserve the exact name first.
    directory = a.is_dir()
    if directory:
        b.mkdir()
    else:
        b.touch(exist_ok=False)
    reserved = b.lstat()
    try:
        require(os.path.samestat(reserved, b.lstat()) and stamp(a) == expected, b)
        a.rename(b)
    except Exception:
        if os.path.lexists(b) and os.path.samestat(reserved, b.lstat()):
            if directory:
                b.rmdir()
            elif not b.stat().st_size:
                b.unlink()
        raise


def destination(row):
    return Path(row["target"])/row.get("filename", Path(row["source"]).name)


def steps(job):
    for row in job["rows"]:
        base = ROOT/row["library"]
        dest = Path(row["target"])
        require(row["library"] in LIBS+("Serie",) and base.resolve()==base, "Bibliothèque invalide")
        if row.get("workflow"):
            source = Path(row["source"])
            require(source.is_relative_to(base) and source.parent.resolve()==source.parent, "Source invalide")
            base = source.parent
            if row.get("episode"):
                require(dest.parent.parent==ROOT/"Serie" and dest.resolve()==dest, "Saison invalide")
            elif row.get("workflow") == "normalize":
                require(row["library"] == "Films" and dest.parent == ROOT/"Films"
                        and dest.resolve() == dest and base.parent in (ROOT, ROOT/"Films")
                        and not base.name.startswith((".", "@", "#"))
                        and base.name.lower() not in ("trailers", "extras", "bonus", "sample"),
                        "Dossier invalide")
            else:
                require(dest.parent==base and base==ROOT/row["library"], "Dossier invalide")
        else:
            require(dest.parent == base, "Dossier invalide")
        require(dest.name not in (".", "..") and not dest.is_symlink(), "Chemin invalide")
        for name, expected in row["files"]:
            require(Path(name).name == name and name not in (".", ".."), "Nom invalide")
            new = row.get("renames", {}).get(name, name)
            require(Path(new).name == new and new not in ("", ".", ".."), "Nom cible invalide")
            yield base/name, dest/new, expected


def progress(phase, done=0, total=0, title="", films=0, count=0):
    if os.getenv("ORGANIZER_PROGRESS") == "1":
        try:
            print("PROGRESS " + json.dumps(dict(phase=phase, done=done, total=total,
                  title=title, films=films, count=count)), flush=True)
        except OSError:
            # A disconnected observer must not interrupt a filesystem transaction.
            pass


def episode_parents(row):
    if row.get("workflow") != "episodes" or row.get("library") != "Serie":
        return []
    series = Path(row["target"]).parent
    folder = Path(row["source"]).parent
    if (series.parent != ROOT/"Serie" or not series.is_dir() or series.resolve() != series
            or not folder.is_relative_to(series) or folder.resolve() != folder):
        return []
    result = []
    for part in folder.relative_to(series).parts:
        if part.startswith((".", "@", "#")) or part.lower() in ("extras", "trailers", "bonus"):
            return []
        series = series / part
        result.append(series)
    return result


def restore(job):
    if job.get("tree"):
        import series_tree
        return series_tree.restore(job)
    for row in job["rows"]:
        if row.get("workflow") == "normalize":
            folder = Path(row["source"]).parent
            if folder.parent == ROOT/"Films" and folder.resolve() == folder and not folder.exists():
                folder.mkdir()
    progress("restore")
    reverse = []
    for a, b, expected in steps(job):
        require(not b.parent.exists() or job["created"].get(str(b.parent),
                job.get("existing", {}).get(str(b.parent))) == b.parent.stat().st_ino,
                "Dossier remplacé : "+str(b.parent))
        if os.path.lexists(a):
            require(stamp(a) == expected and not os.path.lexists(b), "Conflit : "+str(a))
        else:
            require(stamp(b) == expected, "Fichier modifié : "+str(b))
            reverse.append((b, a, expected))
    for name, signature in job.get("generated", {}).items():
        path = Path(name)
        require(path in [destination(r).with_suffix(".nfo") for r in job["rows"]]
                and path.parent.resolve()==path.parent, "Métadonnées hors du lot")
        if os.path.lexists(path):
            require(stamp(path)==signature, "Fiche locale modifiée : "+name)
    job["state"] = "restoring"
    save(job)
    for row in job["rows"]:
        for folder in episode_parents(row):
            if not folder.exists():
                folder.mkdir()
    for n, args in enumerate(reversed(reverse), 1):
        relocate(*args)
        progress("restore", n, len(reverse), args[0].parent.name)
    for name, signature in job.get("generated", {}).items():
        path = Path(name)
        if os.path.lexists(path):
            require(stamp(path)==signature, "Fiche locale modifiée : "+name)
            path.unlink()
    for path, inode in reversed(list(job["created"].items())):
        p = Path(path)
        if (p.exists() and not p.is_symlink() and p.stat().st_ino == inode
                and not any(p.iterdir())):
            p.rmdir()
    job["state"] = "restored"
    save(job)


def execute(rows, snapshots=None, metadata=None, *, registered=None):
    job = dict(id=uuid.uuid4().hex, date=time.time(), rows=rows, created={}, state="moving")
    if snapshots is not None:
        job.update(snapshots=snapshots, existing={})
    if metadata is not None:
        job.update(metadata=metadata, generated={})
    for source, target, _ in steps(job):
        require(not os.path.lexists(target), "Destination occupée : "+str(target))
    save(job)
    if registered:
        registered(job)
    total = sum(len(row["files"]) for row in rows)
    films = 0
    progress("folders", count=len(rows))
    try:
        for row in rows:
            folder = Path(row["target"])
            if row.get("workflow"):
                if str(folder) in job["created"] or str(folder) in job["existing"]:
                    continue
                if row.get("episode") and not folder.parent.exists():
                    folder.parent.mkdir(mode=0o755)
                    job["created"][str(folder.parent)] = folder.parent.stat().st_ino
                    save(job)
                if row.get("existing"):
                    require(folder.is_dir() and folder.stat().st_ino==row["existing"], "Dossier changé")
                    job["existing"][str(folder)] = row["existing"]
                    save(job)
                    continue
            folder.mkdir(mode=0o755)
            job["created"][str(folder)] = folder.stat().st_ino
            save(job)
        if metadata is not None:
            import workflows
            for row, info in zip(rows, metadata, strict=True):
                if not info.get("nfo"):
                    continue
                path = destination(row).with_suffix(".nfo")
                require(path.parent.resolve()==path.parent and path.parent.stat().st_ino==
                        job["created"].get(str(path.parent), job.get("existing",{}).get(str(path.parent))),
                        "Dossier remplacé")
                with path.open("xb") as out:
                    out.write(info["nfo"].encode("utf-8"))
                    out.flush()
                    os.fsync(out.fileno())
                job["generated"][str(path)] = stamp(path)
                save(job)
        progress("move", 0, total, Path(rows[0]["target"]).name, 0, len(rows))
        for n, (a, b, expected) in enumerate(steps(job), 1):
            require(b.parent.resolve()==b.parent and b.parent.stat().st_ino==
                    job["created"].get(str(b.parent),job.get("existing",{}).get(str(b.parent))),
                    "Dossier remplacé")
            relocate(a, b, expected)
            require(stamp(b) == expected, b)
            # build() always puts the video last, after its sidecars.
            if a.suffix.lower() in org.VIDEO_EXTENSIONS:
                films += 1
            progress("move", n, total, b.parent.name, films, len(rows))
    except Exception:
        restore(job)
        raise
    job["state"] = "pending"
    save(job)
    return job


def refresh(job):
    progress("refresh")
    try:
        episode_rows = [r for r in job["rows"] if r.get("episode")]
        scopes = {r.get("scope") for r in episode_rows}
        tree_root_moved = bool(job.get("tree") and job.get("source") != job.get("target"))
        if episode_rows and len(scopes) == 1 and None not in scopes and not tree_root_moved:
            scope, = scopes
            api("/Items/"+scope+"/Refresh?Recursive=true", "POST")
            return "Réindexation demandée pour la série concernée."
        needed = {str(ROOT/r["library"]) for r in job["rows"]}
        if any(r.get("episode") for r in job["rows"]):
            needed.add(str(ROOT/"Serie"))
        libraries = api("/Library/VirtualFolders")
        refresh_task = next((t for t in api("/ScheduledTasks")
                             if t.get("Key") == "RefreshLibrary"), None)
        scan_active = bool(refresh_task and refresh_task.get("State") != "Idle")
        scan_active = scan_active or any(
            v.get("RefreshStatus") in ("Active", "Queued", "Pending")
            for v in libraries
        )
        marker_path = STATE/"library-refresh-requests.json"
        try:
            markers = json.loads(marker_path.read_text())
            if not isinstance(markers, dict):
                markers = {}
        except (OSError, ValueError):
            markers = {}
        now = time.time()
        markers = {key: value for key, value in markers.items()
                   if isinstance(value, (int, float)) and now-value < 600}
        coalesced = False
        for lib in libraries:
            if needed.intersection(lib.get("Locations") or []):
                key = lib["ItemId"]
                if scan_active or now-markers.get(key, 0) < 180:
                    coalesced = True
                else:
                    markers[key] = now
                    w.private_write(marker_path, markers)
                    try:
                        api("/Items/"+key+"/Refresh?Recursive=true", "POST")
                    except Exception:
                        markers.pop(key, None)
                        if markers:
                            w.private_write(marker_path, markers)
                        else:
                            marker_path.unlink(missing_ok=True)
                        raise
                needed.difference_update(lib["Locations"])
        require(not needed, "Bibliothèque manquante")
        if coalesced:
            return "Indexation déjà en cours ou demandée récemment pour cette médiathèque ; aucun nouveau balayage n'a été lancé."
        return "Réindexation demandée. Vérifiez le lot dans quelques minutes."
    except Exception:
        return "Lancez l’analyse des bibliothèques Jellyfin, puis vérifiez le lot."


def same_storage(job, old, current, reverse):
    mount = nfs_mount()
    if not mount or ROOT.stat().st_dev != current:
        return False
    if "storage" in job:
        return job["storage"] == mount
    # Legacy tree journals recorded the series folder inode before the rename.
    if not job.get("tree"):
        return False
    folder = Path(job["source" if reverse else "target"])
    if folder.parent != ROOT/"Serie" or folder.resolve() != folder:
        return False
    info = folder.stat()
    return info.st_dev == current and any(
        z == job["target"] and a == job["source"] and sig == [old, info.st_ino]
        for a,z,sig in job["tree"])


def check_files(job, reverse=False, on_file=None):
    warnings = []
    remounts = {}
    for n,(a,z,expected) in enumerate(steps(job),1):
        if reverse:
            a,z = z,a
        sidecar = z.suffix.lower() in org.ASSET_EXTENSIONS | {".vtt", ".trickplay"}
        reason = None
        try:
            actual = stamp(z)
        except FileNotFoundError:
            if not sidecar:
                raise
            reason = "Absent"
        else:
            if actual[1:] != expected[1:]:
                reason = "Modifié"
            elif actual[0] != expected[0]:
                pair = expected[0], actual[0]
                if pair not in remounts:
                    remounts[pair] = same_storage(job,*pair,reverse)
                if not remounts[pair]:
                    reason = "Stockage différent"
        if a != z and os.path.lexists(a):
            reason = "Ancien chemin occupé"
        if reason:
            require(sidecar, reason+" : "+str(z))
            warnings.append(reason+" · "+z.name)
        if on_file:
            on_file(n,z)
    job["sidecarWarnings"] = warnings


def warning_summary(job):
    warnings = job.get("sidecarWarnings", [])
    return f" Annexes ignorées : {len(warnings)}. Détails dans le Journal." if warnings else ""


def verify(job, index, on_check=None):
    total = sum(len(row["files"]) for row in job["rows"])
    check_files(job, on_file=None if on_check else lambda n,p: progress("check",n,total,p.parent.name))
    waiting, conflicts = [], []
    for n, row in enumerate(job["rows"], 1):
        name = str(destination(row))
        item = index.get(name, ({}, ""))[0]
        title = Path(row["target"]).name
        expected = {k:v for k,v in row["providers"].items() if k in ("Imdb","Tmdb") and v}
        actual = item.get("ProviderIds") or {}
        different = [f"{k} attendu {v}, reçu {actual[k]}" for k,v in expected.items()
                     if actual.get(k) and actual[k] != v]
        if different:
            conflicts.append(title+" — "+", ".join(different))
        elif row["source"] in index or not item or not expected or any(not actual.get(k) for k in expected):
            waiting.append(title)
        if on_check:
            on_check(n)
        else:
            progress("metadata", n, len(job["rows"]), title)
    if waiting or conflicts:
        count = len(job["rows"])
        message = [f"{total} éléments contrôlés sur le NAS. {count-len(waiting)-len(conflicts)}/{count} fiches confirmées."]
        if conflicts:
            message.append("Identifiants différents à contrôler dans Jellyfin :\n"+"\n".join(conflicts))
        if waiting:
            message.append(f"Réindexation ou métadonnées en attente ({len(waiting)}) : "+
                           ", ".join(waiting)+". Réessayez « Vérifier » après l’analyse, sans déplacer à nouveau les fichiers.")
        raise RuntimeError("\n".join(message))
    job["state"] = "verified"
    save(job)


QUARANTINE = ROOT/".organizer-quarantine"
RETENTION = 30*86400


def exact(path, digest):
    p = Path(path)
    require(p.is_relative_to(ROOT) and p.resolve() == p and p.suffix.lower() in org.VIDEO_EXTENSIONS,
            "Chemin non autorisé")
    stamp(p)
    require(org.video_digest(p, org.video_stamp(p.lstat())) == digest, "Contenu différent : "+p.name)


def copies(index):
    reports = sorted((STATE/"reports").glob("cleanup-*.json"))
    if not reports:
        return []
    rows = []
    for group in json.loads(reports[-1].read_text()).get("duplicates", []):
        paths = sorted(group["paths"])
        if len(paths) < 2:
            continue
        for source in paths:
            p = Path(source)
            if not p.is_file() or p.resolve() != p or not p.is_relative_to(ROOT):
                continue
            others = [x for x in paths if x != source and Path(x).is_file()
                      and Path(x).is_relative_to(ROOT) and Path(x).resolve() == Path(x)]
            if not others:
                continue
            reason = index.get(source, (None, "Non indexé"))[1]
            files = []
            if p.relative_to(ROOT).parts[0] not in LIBS:
                reason = "Bibliothèque hors périmètre"
            for f in sorted(p.parent.iterdir()):
                if f == p or not f.name.casefold().startswith(p.stem.casefold()):
                    continue
                if not re.fullmatch(r"\.trickplay|-(poster|backdrop|landscape|logo)[0-9]*\.(jpg|jpeg|webp|png)",
                                    f.name[len(p.stem):].lower()):
                    reason = "Autres fichiers associés à vérifier"
                    break
                files.append([f.name, stamp(f)])
            files.append([p.name, stamp(p)])
            row = dict(source=source, keep=others[0], digest=group["sha256"],
                       reason=reason, size=group["bytes_each"], files=files)
            row["id"] = identity(row)
            rows.append(row)
    return rows


def review_version(job):
    import workflows
    require(job.get("kind")=="quality" and job["state"]=="isolated" and len(job["rows"])==1
            and re.fullmatch("[a-f0-9]{32}",job["id"]), "Version indisponible")
    row=job["rows"][0]
    source=Path(row["source"])
    require(row["library"] in LIBS and source.parent==ROOT/row["library"]
            and source.suffix.lower() in org.VIDEO_EXTENSIONS, "Source invalide")
    isolated=QUARANTINE/job["id"]/source.name
    require(isolated.resolve()==isolated and isolated.is_file() and stamp(isolated)==job["signature"],
            "Version isolée absente ou modifiée")
    # Follow a later Organizer rename only when the original file signature still matches.
    matches=[]
    tmdb=row["providers"].get("Tmdb")
    require(tmdb, "Référence TMDb manquante")
    for item in items("/Items"+QUERY+"&Fields=Path,ProviderIds"):
        if (item.get("ProviderIds") or {}).get("Tmdb")!=tmdb or not item.get("Path"):
            continue
        path=Path(item["Path"])
        if (path.is_relative_to(source.parent) and path.resolve()==path and path.is_file()
                and path.suffix.lower() in org.VIDEO_EXTENSIONS and stamp(path)==row["keepStamp"]):
            matches.append(path)
    require(len(matches)==1, "Version conservée absente, modifiée ou non réindexée. Suppression bloquée.")
    keep=matches[0]
    require(not os.path.samefile(keep,isolated),"Même fichier")
    high,low={},{}
    retained=workflows.technical(keep,high)
    removed=workflows.technical(isolated,low)
    require(high and low and high["audio"] and low["audio"] and
            abs(high["duration"]-low["duration"])<=30 and
            high["width"]>=low["width"] and high["height"]>=low["height"] and
            high["width"]*high["height"]>=1.5*low["width"]*low["height"],
            "Impossible de confirmer la version de meilleure résolution")
    details=dict(keep=str(keep),remove=source.name,retained=retained,removed=removed,
                 size=job["signature"][2])
    details["token"]=identity([job["id"],job["signature"],row["keepStamp"],details,high,low])
    return details


def discard_version(action, ids, jobs):
    require(len(ids)==(1 if action=="reviewVersion" else 2),"Confirmation manquante")
    job=next((j for j in jobs if j["id"]==ids[0]),None)
    require(job and job.get("kind")=="quality","Version introuvable")
    require(not any(j["state"] in ("pending","moving","restoring","returning","isolating")
                    for j in jobs),"Terminez le lot en cours avant de supprimer une version")
    idle()
    details=review_version(job)
    if action=="reviewVersion":
        return details
    require(ids[1]==details["token"],"Comparaison modifiée. Recommencez depuis le journal.")
    row=job["rows"][0]
    path=QUARANTINE/job["id"]/details["remove"]
    keep=Path(details["keep"])
    idle()
    require(keep.resolve()==keep and stamp(keep)==row["keepStamp"] and
            path.resolve()==path and stamp(path)==job["signature"],"Fichiers modifiés")
    path.unlink()
    job.update(state="purged",purgedAt=time.time(),kept=str(keep))
    save(job)
    return {"message":"Vidéo supprimée définitivement : "+path.name+
            ". Version conservée : "+keep.name+". Les annexes restent en quarantaine."}


def quarantine(action, ids, jobs, *, prepared=None):
    require(not QUARANTINE.is_symlink(), "Quarantaine invalide")
    if action in ("isolate","prefer"):
        if prepared is not None:
            row = prepared
        elif action=="prefer":
            import workflows
            require(not any(j["state"] in ("pending","moving","restoring","returning","isolating")
                            for j in jobs),"Vérifiez ou restaurez le lot précédent")
            idle()
            row=workflows.quality_choice(ids)
        else:
            chosen = [r for r in copies(catalog()) if [r["id"]] == ids and not r["reason"]]
            require(len(chosen) == 1, "Doublon périmé ou protégé")
            row = chosen[0]
        src = Path(row["source"])
        job = dict(id=uuid.uuid4().hex, date=time.time(), rows=[row], state="isolating",
                   signature=stamp(src), kind="quality" if action=="prefer" else "duplicate")
    else:
        job = next((j for j in jobs if [j["id"]] == ids and (j.get("kind") == "duplicate"
                    or (j.get("kind")=="quality" and action=="restore"))), None)
        require(job and job["state"] in ("isolated", "isolating"), "Copie indisponible")
        row = job["rows"][0]
        src = Path(row["source"])
    dst = QUARANTINE/job["id"]/src.name
    require(src.resolve() == src and dst.resolve() == dst, "Lien interdit")
    if action in ("isolate","prefer"):
        if action=="isolate":
            exact(src, row["digest"])
            exact(row["keep"], row["digest"])
        else:
            keep=Path(row["keep"])
            require(keep.resolve()==keep and stamp(keep)==row["keepStamp"],"Version conservée modifiée")
        require(not os.path.samefile(src, row["keep"]), "Même fichier")
        idle()
        dst.parent.mkdir(parents=True, mode=0o700)
        save(job)
        for name, signature in row["files"]:
            relocate(src.parent/name, dst.parent/name, signature)
        job["state"] = "isolated"
    else:
        if action == "purge":
            require(time.time()-job["date"] >= RETENTION and job["state"] == "isolated",
                    "Délai de 30 jours non atteint")
            exact(dst, row["digest"])
            exact(row["keep"], row["digest"])
            require(not os.path.samefile(dst, row["keep"]), "Même fichier")
            idle()
            require(stamp(dst) == job["signature"], "Copie modifiée")
            dst.unlink()
            job["state"] = "purged"
        else:
            reverse = []
            for name, signature in row["files"]:
                a, b = src.parent/name, dst.parent/name
                if os.path.lexists(a):
                    require(stamp(a) == signature and not os.path.lexists(b), "Conflit : "+name)
                else:
                    require(stamp(b) == signature, "Copie modifiée : "+name)
                    reverse.append((b, a, signature))
            idle()
            for step in reversed(reverse):
                relocate(*step)
            job["state"] = "restored"
    save(job)
    if prepared is not None:
        return job
    if action == "purge":
        return {"message": "Vidéo supprimée. Les éventuels fichiers annexes restent en quarantaine."}
    if action=="prefer":
        return {"message":"Version conservée : "+Path(row["keep"]).name+
                ". Autre version en quarantaine. Restauration possible dans le journal. "+
                refresh({"rows":[{"library":row["library"]}]})}
    return {"message": "Copie isolée ou restaurée. "+refresh({"rows":[{"library":src.relative_to(ROOT).parts[0]}]})}


def pending_jobs(jobs):
    return [j for j in jobs if not j.get("kind") and j["state"] in ("pending","returning")]


def pending_token(pending):
    return identity(sorted((j["id"],j["state"],j["date"],len(j["rows"])) for j in pending))


def history(jobs):
    pending = pending_jobs(jobs)
    result = dict(jobs=[dict(id=j["id"], date=j["date"], state=j["state"],
                              migration="snapshots" in j,kind=j.get("kind"),
                              sidecarWarnings=j.get("sidecarWarnings",[]),
                              series=(j.get("series") or {}).get("name"),
                              titles=[r.get("label") or Path(r.get("target", r["source"])).name for r in j["rows"]])
                        for j in jobs])
    if pending:
        result.update(token=pending_token(pending), pending=len(pending),
                      total=sum(len(j["rows"]) for j in pending))
    path = STATE/"journal-verification.json"
    if path.exists():
        result["verification"] = json.loads(path.read_text())
    return result


def verify_pending(jobs, ids):
    import workflows as w
    pending = pending_jobs(jobs)
    require(pending and ids==[pending_token(pending)], "Journal modifié · actualisez avant de confirmer")
    require(not any(j["state"] in ("moving","restoring","isolating","purging") for j in jobs),
            "Terminez l’opération interrompue avant de vérifier les lots.")
    idle()
    report = dict(total=len(pending),checked=0,validated=0,items=0,issues=[],started=time.time())
    path = STATE/"journal-verification.json"
    total = sum(len(j["rows"]) for j in pending)
    done = 0
    episodes = parents = None
    def emit(n=0):
        progress("verifyAll",done+n,total,label,report["checked"],len(pending))
    for job in pending:
        label = (job.get("series") or {}).get("name") or job["rows"][0].get("label") or job["id"]
        emit()
        try:
            idle()
            if "snapshots" in job:
                require(len(job["snapshots"])==len(job["rows"]), "Sauvegarde des historiques incomplète")
                if job.get("tree"):
                    if episodes is None:
                        episodes = w.lookup_index(job)
                    if parents is None:
                        parents = w.shows()
                    w.finish(job,"verify",index=episodes,parents=parents,on_sync=emit)
                else:
                    w.finish(job,"verify",on_sync=emit)
            else:
                require(job["state"]=="pending","Retour sans sauvegarde · contrôle individuel requis")
                if job.get("metadata"):
                    check_files(job)
                    w.recover_missing(job)
                verify(job,catalog(),on_check=emit)
            report["validated"] += 1
            report["items"] += len(job["rows"])
        except BusyError as exc:
            report["paused"] = str(exc)
            break
        except (RuntimeError,OSError,ValueError,KeyError) as exc:
            report["issues"].append(dict(id=job["id"],label=label,reason=str(exc)[:240]))
        done += len(job["rows"])
        report["checked"] += 1
        w.private_write(path,report)
        emit()
    report["ended"] = time.time()
    w.private_write(path,report)
    return history(jobs)


def journal_scan(tasks=None):
    task = next((t for t in (api("/ScheduledTasks") if tasks is None else tasks) if t.get("Key")=="RefreshLibrary"),None)
    require(task,"Tâche d’indexation indisponible")
    last = task.get("LastExecutionResult") or {}
    if task["State"]=="Idle":
        active=[v for v in api("/Library/VirtualFolders") if v.get("RefreshStatus") in ("Active","Queued","Pending")]
        if active:
            return dict(running=True, library=" · ".join(v["Name"] for v in active),
                        percent=active[0].get("RefreshProgress") if len(active)==1 else None,
                        end=last.get("EndTimeUtc"), status=last.get("Status"))
    return dict(running=task["State"]!="Idle", percent=task.get("CurrentProgressPercentage"),
                end=last.get("EndTimeUtc"), status=last.get("Status"))


def journal_status(tasks=None):
    path=STATE/"journal-auto.json"
    result=STATE/"journal-auto-result.json"
    info=journal_scan(tasks) if tasks is not None else journal_scan()
    if path.exists():
        info["queued"]=json.loads(path.read_text())["token"]
    if result.exists():
        info["auto"]=json.loads(result.read_text())
    return info


def auto_verify(action, ids, jobs):
    import workflows as w
    path=STATE/"journal-auto.json"
    result=STATE/"journal-auto-result.json"
    pending=pending_jobs(jobs)
    token=pending_token(pending)
    def finish(message):
        w.private_write(result,dict(message=message,time=time.time()))
        path.unlink(missing_ok=True)
        return dict(message=message)
    if action=="autoArm":
        require(pending and ids==[token],"Lots modifiés. Actualisez le Journal.")
        scan=journal_scan()
        require(scan["running"],"L’analyse est terminée. Actualisez le Journal.")
        require(not path.exists(),"Vérification déjà programmée")
        w.private_write(path,dict(token=token,previous=scan["end"],created=time.time(),library=scan.get("library")))
        result.unlink(missing_ok=True)
        return history(jobs)
    if not path.exists():
        return history(jobs) if action=="autoCancel" else {}
    queued=json.loads(path.read_text())
    if action=="autoCancel":
        require(ids==[queued["token"]],"Programmation modifiée")
        finish("Vérification automatique annulée.")
        return history(jobs)
    if time.time()-queued["created"]>86400:
        return finish("Délai de 24 h dépassé. Vérifiez manuellement les lots.")
    if not pending or queued["token"]!=token:
        return finish("Liste des lots modifiée. Vérification automatique annulée.")
    scan=journal_scan()
    if scan["running"]:
        if queued.pop("idleSince",None):
            w.private_write(path,queued)
        return {}
    if queued.get("library") and scan["end"]==queued["previous"]:
        # Library refreshes have no task result. Require two idle samples.
        if not queued.get("idleSince"):
            w.private_write(path,dict(queued,idleSince=time.time()))
            return {}
        if time.time()-queued["idleSince"]<5:
            return {}
    elif not scan["end"] or scan["end"]==queued["previous"] or scan["status"]!="Completed":
        return finish("Fin d’analyse non confirmée ou analyse interrompue. Vérification non lancée.")
    if blockers() or (STATE/"fast-restore.json").exists():
        return {}
    # Claim once under operation.lock. A restart must not replay a partially applied batch.
    finish("Vérification démarrée. En cas d’interruption, consultez le bilan des lots.")
    try:
        report=verify_pending(jobs,[token])["verification"]
    except Exception as exc:
        return finish("Vérification interrompue · "+str(exc)[:180])
    return finish(f"Vérification automatique · {report['validated']} / {report['total']} lots validés.")


def compact_jobs():
    # The cache is for display only. All writes reload and validate the original journals.
    import workflows as w
    path=STATE/"workspace-index.json"
    try:
        cached=json.loads(path.read_text())
    except (OSError,ValueError):
        cached={}
    fresh={}
    for file in STATE.glob("lot-*.json"):
        st=file.stat()
        stamp=[st.st_ino,st.st_size,st.st_mtime_ns]
        entry=cached.get(file.name,{})
        if entry.get("stamp")!=stamp:
            j=json.loads(file.read_text())
            entry=dict(stamp=stamp,id=j["id"],state=j["state"],date=j["date"],kind=j.get("kind"),
                       count=len(j["rows"]),libraries=sorted({r["library"] for r in j["rows"] if r.get("library")}),
                       label=(j.get("series") or {}).get("name") or (j["rows"][0].get("label") if j["rows"] else None))
        fresh[file.name]=entry
    if fresh!=cached:
        with (STATE/"workspace.lock").open("a") as lock:
            fcntl.flock(lock,fcntl.LOCK_EX)
            w.private_write(path,fresh)
    return sorted(fresh.values(),key=lambda x:-x["date"])


def workspace():
    tasks=api("/ScheduledTasks")
    data=journal_status(tasks)
    data["blockers"]=blockers(tasks)
    jobs=pending_jobs(compact_jobs())
    data.update(lots=jobs,pending=len(jobs),total=sum(j["count"] for j in jobs))
    if jobs:
        data["token"]=identity(sorted((j["id"],j["state"],j["date"],j["count"]) for j in jobs))
    report=STATE/"journal-verification.json"
    if report.exists():
        r=json.loads(report.read_text())
        data["last"]=dict(validated=r["validated"],total=r["total"],items=r["items"],ended=r.get("ended"),
                          issues=[x for x in r["issues"] if any(j["id"]==x["id"] for j in jobs)])
    return data


def handle(action, ids):
    if action=="workspace":
        return workspace()
    if action=="journalStatus":
        return journal_status()
    if action=="tracking":
        import tracking, fast_scan
        dashboard = tracking.dashboard()
        try:
            dashboard["fast"] = fast_scan.status()
        except (OSError,ValueError,RuntimeError):
            dashboard["fast"] = {"unavailable":True}
        return dashboard
    if action in ("fastScan","fastRestore"):
        import fast_scan
        return fast_scan.run(ids) if action=="fastScan" else fast_scan.recover()
    import maintenance
    if action in maintenance.ACTIONS:
        return maintenance.handle(action, ids)
    if action in ("copies","copyCompare","copyChoice"):
        import duplicate_hub
        return duplicate_hub.handle(action,ids,[])
    if action=="boxAudit":
        import diagnostics
        return diagnostics.box_audit()
    if action in ("plan","advanced","versions","shows","episodes","anime","lookup"):
        jobs=[]
    elif action in ("quality","treePreview"):
        jobs=compact_jobs()
    else:
        jobs = sorted([json.loads(f.read_text()) for f in STATE.glob("lot-*.json")],
                  key=lambda j: -j["date"])
    if action in ("autoArm","autoCancel","autoTick"):
        with (STATE/"journal-auto.lock").open("a") as guard:
            try:
                fcntl.flock(guard,fcntl.LOCK_EX|fcntl.LOCK_NB)
            except BlockingIOError:
                raise RuntimeError("Vérification en cours. Actualisez le Journal.")
            return auto_verify(action,ids,jobs)
    if action in ("quickRename","quickMerge","quickUndo"):
        import quickfix
        run = dict(quickRename=quickfix.rename,quickMerge=quickfix.merge,quickUndo=quickfix.undo)[action]
        return run(ids, jobs)
    if action in ("residualMove","residualBatch","residualRestore"):
        import diagnostics
        return diagnostics.handle(action, ids, jobs)
    if action in ("treePreview","treeRun"):
        import series_tree
        return series_tree.handle(action, ids, jobs)
    if action in ("filmsPreview", "filmsRun", "filmsStatus"):
        import films_batch
        return films_batch.handle(action, ids, jobs)
    if action in ("seriesPreview", "seriesRun", "seriesStatus"):
        import series_batch
        return series_batch.handle(action, ids, jobs)
    if action == "indexing":
        import workflows
        job = next((j for j in jobs if j["state"] in ("pending","returning") and not j.get("kind")), None)
        if not job:
            return {}
        reverse = job["state"] == "returning"
        index = workflows.lookup_index(job, reverse)
        waiting, conflicts = [], []
        for row in job["rows"]:
            try:
                workflows.resolve({"rows":[row]}, reverse, index)
            except RuntimeError as err:
                (waiting if str(err).startswith("En attente") else conflicts).append(str(err))
        total = len(job["rows"])
        available=sum(workflows.recoverable(job,r,m,index)
                      for r,m in zip(job["rows"],job.get("metadata",[])))
        if available and not conflicts and waiting:
            waiting[0]=f"{available} fiche(s) récupérable(s) · Cliquez sur Vérifier dans le journal"
        return dict(total=total, done=total-len(waiting)-len(conflicts),
                    issue=(conflicts or waiting or [""])[0], conflicts=len(conflicts))
    if action == "history":
        return history(jobs)
    if action == "verifyAll":
        return verify_pending(jobs,ids)
    if action in ("advanced", "shows", "episodes", "anime", "lookup", "assign", "migrate",
                  "versions"):
        import workflows
        return workflows.handle(action, ids, jobs)
    if action == "quality":
        import workflows
        return {"pairs":workflows.quality_plan(),"blockers":blockers(),
                "pending":any(j["state"] in ("pending","moving","restoring","returning","isolating") for j in jobs)}
    if action in ("reviewVersion","discardVersion"):
        return discard_version(action,ids,jobs)
    if action in ("copyIsolate","copyBatch","boxBatch","boxMerge","boxRestore"):
        import duplicate_hub
        return duplicate_hub.handle(action, ids, jobs)
    if action in ("isolate", "restore", "purge", "prefer"):
        return quarantine(action, ids, jobs)
    if action in ("plan", "apply"):
        import workflows
        rows = workflows.finalize(build(catalog()))
        if action == "plan":
            return {"rows": rows, "limit": LIMIT}
        require(not any(j["state"] in ("pending", "moving", "restoring", "returning") for j in jobs),
                "Vérifiez ou annulez d’abord le lot en attente.")
        selected = [r for r in rows if r["id"] in ids and not r["reason"]]
        require(0 < len(selected) == len(ids) <= LIMIT, "Sélection périmée ou invalide. Recalculez le plan.")
        idle()
        metadata = workflows.capture(selected)
        idle()
        job = execute(selected, metadata=metadata)
        return {"message": f"{len(selected)} films rangés. "+refresh(job)}
    if action in ("undo", "verify"):
        job = next((j for j in jobs if [j["id"]] == ids and not j.get("kind")), None)
        if job and "snapshots" in job:
            import workflows
            return workflows.finish(job, action)
        require(job and job["state"] != "restored", "Lot introuvable ou déjà annulé")
        index = catalog()
        if action == "verify":
            import workflows
            if job.get("metadata") and job["state"]=="pending":
                check_files(job)
                workflows.recover_missing(job)
                index = catalog()
            verify(job, index)
            return {"message": "Chemins, fichiers et identifiants externes vérifiés."+warning_summary(job)}
        for row in job["rows"]:
            dest = str(destination(row))
            if dest in index:
                require(not index[dest][1], "Restauration bloquée : "+index[dest][1])
        idle()
        restore(job)
        return {"message": "Chemins restaurés. "+refresh(job)}
    raise ValueError("Action non reconnue")


if __name__ == "__main__":
    os.umask(0o022)
    try:
        require(ROOT.is_mount(), "Montage NAS absent")
        with (STATE/"operation.lock").open("a") as lock:
            if sys.argv[1] not in ("workspace","autoArm","autoCancel","journalStatus","history","tracking", "indexing", "treePreview", "filmsPreview", "filmsStatus"):
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    raise RuntimeError("Rangement en cours. Attendez la fin du traitement avant la maintenance.")
            action = sys.argv[1]
            args = json.load(sys.stdin)
            if action in ("apply", "migrate"):
                idle()
            result = handle(action, args)
            if action in ("plan","advanced","versions","episodes","anime","indexing"):
                result["blockers"] = blockers()
            print(json.dumps(result))
    except BusyError as exc:
        print(json.dumps({"error":str(exc), "blockers":exc.reasons}))
    except Exception as exc:
        print(json.dumps({"error": str(exc) or "Opération interrompue, consultez le journal."}))
