"""Entrée locale des tâches Jellyfin. Aucun argument libre."""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import jellyfin_organizer as organizer

os.umask(0o077)
if len(sys.argv) != 2 or sys.argv[1] not in ("scan", "dry-run", "cleanup", "api-check"):
    sys.exit(2)
mode = sys.argv[1]
root = Path("/mnt/media")
if not root.is_mount() or not (root / "Films").is_dir():
    sys.exit("Montage NAS indisponible")
reports = Path("/var/lib/jellyfin/organizer/reports")
config = "/etc/jellyfin/organizer/api.env"
if mode != "cleanup" and not organizer.load_kv_file(config).get("JELLYFIN_API_KEY"):
    sys.exit("Configuration API indisponible")
before = set(reports.glob("scan-*.json"))
libraries = [name for name in ("Films","Serie","Dessin Animé","Animé","Trailers")
             if (root/name).is_dir() and not (root/name).is_symlink()]
if "Films" not in libraries:
    sys.exit("Dossier Films invalide")
status = organizer.main([mode, "--media-root", str(root), "--reports-dir", str(reports),
                         "--config-file", config, "--jellyfin-url", "http://127.0.0.1:8096",
                         "--libraries", *libraries])
if not status and mode != "cleanup":
    import json
    latest, = set(reports.glob("scan-*.json")) - before
    scan = json.loads(latest.read_text(encoding="utf-8"))
    if scan["errors"] or any(lib["errors"] for lib in scan["libraries"].values()):
        sys.exit("Inventaire incomplet")
sys.exit(status)
