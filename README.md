# Jellyfin Organizer (safe-first)

Ce script est conçu pour inventorier et préparer un plan de rangement sans modifier les médias.

## Modes

- `scan` : inventaire fichiers + API Jellyfin si clé fournie.
- `dry-run` : inventaire + plan théorique de déplacements (lecture seule).
- `api-check` : diagnostic API Jellyfin (lecture seule), avec fallback automatique sur plusieurs méthodes d'authentification.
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
/usr/bin/python3 ~/scripts/jellyfin-organizer/jellyfin_organizer.py api-check
```

Les rapports sont générés dans `~/scripts/jellyfin-organizer/reports/`.

## Diagnostic API (401)

Le script tente automatiquement plusieurs stratégies d'authentification Jellyfin :

- `authorization-header`
- `x-emby-token`
- `x-mediabrowser-token`
- `query-api-key`

Le rapport `scan-*.json`/`scan-*.md` inclut les tentatives et la stratégie retenue.
