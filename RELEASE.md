## Jellyfin Organizer 3.0.0

### Correctif 3.0.0.1

- Compatibilité corrigée : plugin retargeté en `.NET 8` pour éviter l'état `NotSupported` côté Jellyfin.

### Base V3 (changelog réinitialisé)

- Suppression du doublon "Paramètres" dans le menu Jellyfin : le tableau de bord reste visible, la page de configuration reste accessible depuis la fiche du plugin.
- Reprise des traitements batch Séries sans relancer les indexations déjà effectuées (pas de réindexation inutile après interruption).

### Notes

- Ce fichier repart volontairement de la V3 pour garder un historique lisible.
- Les versions antérieures restent consultables via l'historique Git et les releases GitHub archivées.
