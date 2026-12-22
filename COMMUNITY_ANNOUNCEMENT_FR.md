# Jellyfin Media Organizer (v0.1.0)

Bonjour à tous,

Je partage un petit outil Python 3.8 orienté **sécurité** pour préparer la réorganisation d'une médiathèque Jellyfin sur NAS.

## Ce que fait la v0.1.0

- `scan` : inventaire complet (lecture seule)
- `dry-run` : simulation détaillée des déplacements (lecture seule)
- création d'un plan lisible avant toute action
- détection des collisions, doublons potentiels et orphelins

## Ce que l'outil ne fait pas (volontairement)

- aucun déplacement automatique dans cette version
- aucune suppression
- aucun écrasement

## Pourquoi

Avant de toucher des bibliothèques volumineuses, je voulais un workflow prudent : observer, simuler, valider, puis seulement appliquer.

## Retours recherchés

- stratégie d'identification (TMDB/TVDB/Jellyfin)
- gestion des multi-versions et cas limites (animés, spéciaux)
- format de rapport le plus utile pour valider un plan

Merci d'avance pour vos retours 🙌

