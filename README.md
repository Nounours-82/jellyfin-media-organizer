# Jellyfin Organizer (safe-first)

Ce script est conçu pour inventorier et préparer un plan de rangement sans modifier les médias.

## Modes

- `scan` : inventaire fichiers + API Jellyfin si clé fournie.
- `dry-run` : inventaire + plan théorique de déplacements (lecture seule).
- `apply` / `rollback` : volontairement désactivés dans cette première version.

## Installation NAS

1. Copier le dossier vers `~/scripts/jellyfin-organizer/`.
2. Créer le fichier `.env` avec permissions strictes:

```bash
mkdir -p ~/scripts/jellyfin-organizer/reports
cat > ~/scripts/jellyfin-organizer/.env <<'EOF'
JELLYFIN_URL=http://192.168.0.6:8096
MEDIA_ROOT=/volume2/video
JELLYFIN_API_KEY=COLLER_CLE_API_ICI
EOF
chmod 600 ~/scripts/jellyfin-organizer/.env
```

## Exécution

```bash
/usr/bin/python3 ~/scripts/jellyfin-organizer/jellyfin_organizer.py scan
/usr/bin/python3 ~/scripts/jellyfin-organizer/jellyfin_organizer.py dry-run
```

Les rapports sont générés dans `~/scripts/jellyfin-organizer/reports/`.
