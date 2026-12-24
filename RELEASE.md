## Jellyfin Organizer 2.9.0

Dans **Rangement → Séries · renommer les dossiers et les épisodes**, consultez les chemins et les motifs d’exclusion avant de sélectionner les séries. Exemple de destination : `Titre (2004) [tmdbid-123]/Saison 01/Titre - S01E01.mkv`. Les saisons spéciales portent le numéro 00.

Les séries doivent avoir une année et un identifiant TMDb. Les épisodes doivent déjà se trouver dans des sous-dossiers de saison directs et avoir une numérotation vérifiable. Une collision ou un épisode ambigu exclut la série entière. Une vérification précédente en attente bloque le lancement, mais laisse la simulation accessible.

Chaque série a son propre journal. L’opération renomme les dossiers sur place et conserve les annexes. Une fois la réindexation terminée, vérifiez les lots depuis le journal pour contrôler les identités et restaurer les historiques. Annulez les renommages dans l’ordre inverse des opérations.
