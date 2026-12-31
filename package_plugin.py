"""Build a Jellyfin catalog and versioned ZIP from a compiled Organizer DLL."""
import datetime as dt
import hashlib
import json
from pathlib import Path
import sys
import zipfile

ROOT = Path(__file__).resolve().parent
REPO = "Nounours-82/jellyfin-media-organizer"


def _release_notes_for_version(notes_text, version):
    parts = version.split(".")
    short_version = ".".join(parts[:3]) if len(parts) >= 3 else version
    header = f"## Jellyfin Organizer {short_version}"
    lines = notes_text.splitlines()
    start = None
    for idx, line in enumerate(lines):
        if line.strip() == header:
            start = idx
            break
    if start is None:
        return notes_text.strip()
    end = len(lines)
    for idx in range(start + 1, len(lines)):
        if lines[idx].startswith("## "):
            end = idx
            break
    return "\n".join(lines[start:end]).strip()


def build(dll):
    plugin = ROOT / "plugin"
    meta = json.loads((plugin / "meta.json").read_text(encoding="utf-8"))
    version = meta["version"]
    dest = ROOT / "dist"
    dest.mkdir(exist_ok=True)
    archive = dest / f"Jellyfin.Plugin.Organizer_{version}.zip"
    files = [dll, ROOT / "jellyfin_organizer.py", plugin / "logo.png",
             *(plugin / name for name in ("batches.py", "bulk_scan.py", "fast_scan.py", "workflows.py", "maintenance.py", "report_batch.py", "quarantine_cleanup.py", "cleanup_series.py", "series_batch.py", "normalize.py", "films_batch.py", "tracking.py", "series_tree.py", "diagnostics.py", "duplicate_hub.py", "quickfix.py", "run.py"))]
    if dll.name != "Jellyfin.Plugin.Organizer.dll" or dll.read_bytes()[:2] != b"MZ":
        raise ValueError("DLL Organizer attendue")
    with zipfile.ZipFile(archive, "w") as out:
        for path in files:
            data = path.read_bytes()
            if path.suffix == ".py":
                data = data.replace(b"\r\n", b"\n")
                compile(data, path.name, "exec")
            entry = zipfile.ZipInfo(path.name)
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            out.writestr(entry, data, compress_type=zipfile.ZIP_DEFLATED)
    data = archive.read_bytes()
    manifest = ROOT / "manifest.json"
    catalog = json.loads(manifest.read_text(encoding="utf-8")) if manifest.exists() else []
    previous = next((p for p in catalog if p["guid"] == meta["guid"]), {})
    package = {k:meta[k] for k in ("guid", "name", "description", "overview", "category")}
    package["owner"] = REPO.split("/")[0]
    package["imageUrl"] = f"https://raw.githubusercontent.com/{REPO}/v{version}/plugin/logo.png"
    release = {
        "version": version,
        "changelog": _release_notes_for_version((ROOT / "RELEASE.md").read_text(encoding="utf-8"), version),
        "targetAbi": meta["targetAbi"],
        "sourceUrl": f"https://github.com/{REPO}/releases/download/v{version}/{archive.name}",
        "checksum": hashlib.md5(data, usedforsecurity=False).hexdigest(),
        "timestamp": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    }
    older = previous.get("versions", [])
    for existing in older:
        if existing["version"] == version:
            if existing["checksum"] != release["checksum"]:
                raise ValueError("Archive différente. Incrémentez la version avant publication.")
            release["timestamp"] = existing["timestamp"]
    package["versions"] = [release] + [v for v in older if v["version"] != version]
    catalog = [package] + [p for p in catalog if p["guid"] != meta["guid"]]
    manifest.write_text(json.dumps(catalog, indent=2, ensure_ascii=False)+"\n", encoding="utf-8")
    archive.with_suffix(".zip.sha256").write_text(
        hashlib.sha256(data).hexdigest()+"  "+archive.name+"\n", encoding="ascii")
    print(archive)


if __name__ == "__main__":
    build(Path(sys.argv[1]))
