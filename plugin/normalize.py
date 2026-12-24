"""Preview Films maintenance. Apply only a reviewed plan by its digest."""
import collections
import fcntl
import json
import re
import sys
from pathlib import Path

import batches as b
import workflows as w

ROOT = b.ROOT / "Films"


def plan(index, excluded=None):
    films = {Path(k): v[0] for k, v in index.items() if k.startswith(str(ROOT) + "/")}
    counts = collections.Counter((i.get("ProviderIds") or {}).get("Tmdb") for i in films.values())
    dirs = collections.Counter(p.parent for p in films)
    rows = []
    def skip(p, reason):
        if excluded is not None:
            excluded.append(dict(path=str(p),reason=reason))
    for p, item in sorted(films.items()):
        ids = item.get("ProviderIds") or {}
        ref = str(ids.get("Tmdb") or "")
        year = item.get("ProductionYear")
        if not ref.isdecimal():
            skip(p,"Identifiant TMDb manquant")
            continue
        if counts[ref] != 1:
            skip(p,"Versions multiples à comparer")
            continue
        try:
            b.require(len(p.relative_to(ROOT).parts) <= 2 and
                      not any(x.lower() in ("trailers", "extras", "bonus", "sample") or
                              x.startswith((".", "@", "#")) for x in p.relative_to(ROOT).parts),
                      "Emplacement à examiner")
            b.require(index[str(p)][1]!="Comptes non vérifiables", "Comptes non vérifiables")
            b.require(p.is_file() and p.resolve()==p and p.suffix.lower() in w.org.VIDEO_EXTENSIONS, "Vidéo inaccessible")
            b.require(year and item.get("Name") and not any(item.get(k) for k in
                      ("_playlist", "_multiple", "LockedFields", "LockData")) and
                      len(item.get("MediaSources", [])) == 1, "Fiche protégée ou source multiple")
            title = w.safe_title(re.sub(r"\s+", " ", item["Name"])).removesuffix(f" ({year})")
            label = f"{title} ({year})"
            dest = ROOT / f"{label} [tmdbid-{ref}]"
            if dest == p.parent and p.stem == label:
                skip(p,"Déjà rangé")
                continue
            _, parsed = w.org.detect_title_year_from_filename(p.stem)
            b.require(not parsed or parsed==year, "Année à confirmer")
            b.require(not re.search(r"(?i)\[tmdbid-(?!"+ref+r"\])\d+\]",p.parent.name), "Identifiant du dossier à confirmer")
            b.require(not dest.exists() or dest == p.parent, "Dossier déjà occupé")
            r = dict(library="Films", workflow="normalize", source=str(p), item=item["Id"],
                     providers=ids, before=ids, episode=False, label=label, manual=False,
                     linked=bool(item.get("_collection")), reason="")
            siblings = sorted(p.parent.iterdir())
            w.attach(r, p, dest, siblings)
            w.prepare_names(r)
            if dest != p.parent and p.parent != ROOT and dirs[p.parent] == 1:
                b.require(sum(x.suffix.lower() in w.org.VIDEO_EXTENSIONS for x in siblings) == 1,
                          "Autre vidéo dans le dossier")
                for x in siblings:
                    if x.name in ("logo.png", "backdrop.jpg", "landscape.jpg", "folder.jpg", "trailers"):
                        b.require(x.name not in r["renames"].values(), "Illustration en conflit")
                        r["files"].insert(0, [x.name, b.stamp(x)])
            r["id"] = b.identity(r)
            rows.append(r)
        except (RuntimeError, OSError) as exc:
            skip(p,str(exc))
    return rows


def main():
    with (b.STATE / "operation.lock").open("r") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        rows = plan(b.catalog())
        if len(sys.argv) == 1:
            for r in rows:
                print(r["id"], r["source"], "=>", r["target"])
            return
        selected = set(sys.argv[1:])
        chosen = [r for r in rows if r["id"] in selected]
        b.require(len(chosen) == len(selected) <= 25, "Review changed plan")
        b.require(all(json.loads(f.read_text())["state"] not in
                      ("pending", "moving", "restoring", "returning", "isolating")
                      for f in b.STATE.glob("lot-*.json")), "Pending job")
        b.idle()
        data = w.snapshot(chosen)
        metadata = w.capture(chosen)
        b.idle()
        job = b.execute(chosen, data, metadata)
        print(job["id"], b.refresh(job))


if __name__ == "__main__":
    main()
