## Jellyfin Organizer 3.0.0

### 3.0.0.2

- Correction en un clic des noms « Titre - 01 - Épisode » : la saison vient du dossier.
- Les épisodes doubles consécutifs (S09E19E20) peuvent être rangés.
- La raison est affichée quand la correction automatique est impossible.

### Correctif 3.0.0.1

- Publication d'une révision patch `3.0.0.1` pour exposer une nouvelle mise à jour dans Jellyfin.
- Aucun changement fonctionnel V3 supplémentaire : ce patch stabilise la diffusion (version, package, manifeste).

### Base V3 (changelog réinitialisé)

- Suppression du doublon "Paramètres" dans le menu Jellyfin : le tableau de bord reste visible, la page de configuration reste accessible depuis la fiche du plugin.
- Reprise des traitements batch Séries sans relancer les indexations déjà effectuées (pas de réindexation inutile après interruption).

### Notes

- Ce fichier repart volontairement de la V3 pour garder un historique lisible.
- Les versions antérieures restent consultables via l'historique Git et les releases GitHub archivées.
