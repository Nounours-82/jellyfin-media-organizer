"""Batch scan settings and deferred previews, under operation.lock."""
import json
from contextlib import contextmanager

import batches as b
import workflows as w

FLAGS = ("ExtractChapterImagesDuringLibraryScan", "ExtractTrickplayImagesDuringLibraryScan")


def library(root):
    match, = [v for v in b.api("/Library/VirtualFolders") if str(root) in v.get("Locations", [])]
    return match


def update(root, key, values):
    current = library(root)
    b.require(current["ItemId"] == key, "Bibliothèque modifiée")
    options = current["LibraryOptions"]
    if all(options.get(k) == v for k, v in values.items()):
        return
    b.api("/Library/VirtualFolders/LibraryOptions", "POST",
          dict(Id=key, LibraryOptions={**options, **values}))
    actual = library(root)["LibraryOptions"]
    b.require(all(actual.get(k) == v for k, v in values.items()),
              "Réglages d’analyse non appliqués")


def restore():
    path = b.STATE/"scan-restore.json"
    if path.exists():
        saved = json.loads(path.read_text())
        update(saved["root"], saved["id"], saved["values"])
        path.unlink()


@contextmanager
def lightweight(root):
    restore()
    lib = library(root)
    values = {k: True for k in FLAGS if lib.get("LibraryOptions", {}).get(k) is True}
    if values:
        w.private_write(b.STATE/"scan-restore.json",
                        dict(root=str(root), id=lib["ItemId"], values=values))
    try:
        if values:
            update(root, lib["ItemId"], dict.fromkeys(values, False))
        yield
    finally:
        restore()


def verify(job, index):
    # Work on a separate journal until finish validates and saves the entire job.
    rows, missing = [], []
    for row in job["rows"]:
        files = []
        for entry, (src, dst, stamp) in zip(row["files"], b.steps({"rows":[row]}), strict=True):
            if src.suffix.lower() == dst.suffix.lower() == ".trickplay":
                try:
                    dst.lstat()
                except FileNotFoundError:
                    if src != dst:
                        try:
                            src.lstat()
                        except FileNotFoundError:
                            pass
                        else:
                            raise RuntimeError("Aperçu encore présent à la source " + str(src))
                    missing.append(dict(source=str(src), path=str(dst), stamp=stamp,
                                        video=str(b.destination(row))))
                    continue
            files.append(entry)
        rows.append(dict(row, files=files))
    candidate = dict(job, rows=rows, deferredTrickplay=missing)
    w.finish(candidate, "verify", index=index)
    job.update(candidate)


def regenerate():
    try:
        task, = [t for t in b.api("/ScheduledTasks") if t["Key"] == "RefreshTrickplayImages"]
        if task["State"] == "Running":
            return "Génération Trickplay déjà en cours."
        b.idle()
        b.require(task["State"] == "Idle", "Tâche indisponible")
        b.api("/ScheduledTasks/Running/"+task["Id"], "POST")
        return "Génération globale Trickplay demandée."
    except (OSError, RuntimeError, ValueError, KeyError):
        return "Lancez la génération Trickplay dans les tâches planifiées de Jellyfin."


def complete(result, path):
    if result["phase"] == "finished" and result.get("missingPreviews"):
        result["previewMessage"] = regenerate()
        state = json.loads(path.read_text())
        state["previewMessage"] = result["previewMessage"]
        w.private_write(path, state)
    return result
