# Plan de contribution communauté Jellyfin

## Objectif
Partager un outil **safe-first** de réorganisation de médiathèque Jellyfin (NAS), sans dépendances externes, avec modes `scan` et `dry-run`.

## Positionnement recommandé
Ce script est plus adapté à un projet **compagnon** qu'au core `jellyfin/jellyfin` :

- le core Jellyfin (serveur) n'intègre généralement pas de scripts d'administration NAS externes ;
- le script dépend fortement de l'environnement (chemins, permissions, SSH/NFS, conventions locales) ;
- une diffusion indépendante permet des itérations rapides sans contrainte de release serveur.

## Stratégie proposée

1. Créer un dépôt dédié (ex. `jellyfin-media-organizer`) sur ton compte GitHub.
2. Publier le script + README + exemples de rapports `scan`/`dry-run`.
3. Ajouter une roadmap claire (`apply`, `rollback`, reprise après interruption, tests).
4. Ouvrir un sujet de présentation dans les canaux communauté Jellyfin (forum/Discord/Reddit/GitHub Discussions selon la cible).
5. Si l'accueil est bon, proposer un référencement dans les ressources communautaires (pas forcément dans le core).

## Contenu minimal à publier

- `jellyfin_organizer.py` (mode lecture seule par défaut).
- Documentation d'installation Linux/NAS.
- Exemple de fichier `.env` **sans clé réelle**.
- Politique de sécurité :
  - pas de suppression automatique ;
  - pas d'écrasement ;
  - journalisation et rollback ;
  - validation explicite avant `apply`.
- Checklist de migration (sauvegarde, suspension tâches Jellyfin, test petit lot, contrôle historique).

## Étapes immédiates (déjà faites)

- Fork de `jellyfin/jellyfin` créé : `https://github.com/Nounours-82/jellyfin`
- Clone local disponible : `D:/Jellyfin/jellyfin`
- Branche de travail créée : `feature/jellyfin-organizer`

## Étapes suivantes conseillées

1. Garder la branche `feature/jellyfin-organizer` pour notes/expérimentations autour de l'écosystème Jellyfin.
2. Créer un **repo séparé** pour le script (recommandé).
3. Publier une v0.1.0 "scan + dry-run".
4. Ouvrir une discussion de feedback avant d'activer `apply` publiquement.

## Message de présentation (brouillon)

> Je partage un outil Python 3.8 orienté sécurité pour réorganiser une médiathèque Jellyfin sur NAS.
> Il s'appuie sur l'API Jellyfin pour préparer un plan de déplacement, avec `scan` et `dry-run` en lecture seule,
> sans suppression ni écrasement. Je cherche des retours sur la stratégie d'identification, la gestion des collisions,
> et les cas limites (multi-versions, animés, spéciaux de séries).

