## Jellyfin Organizer 3.0.0

Le menu ne montre plus l’entrée Paramètres en double : seul le tableau de bord reste visible, tout en conservant l’ouverture de la configuration depuis la fiche du plugin.

La relance d’un traitement groupé Séries après interruption ne redemande plus les indexations déjà lancées. Les rafraîchissements réussis sont mémorisés et repris uniquement sur les séries restantes.
## Jellyfin Organizer 2.19.18

Le menu Jellyfin distingue les pages Paramètres et tableau de bord tout en gardant la route de configuration attendue par Jellyfin. Les rafraîchissements complets rapprochés d’une même médiathèque sont regroupés pour éviter les indexations relancées après plusieurs renommages de dossiers racine.

## Jellyfin Organizer 2.19.17

Les signalements d’épisodes hors saison peuvent préparer un aperçu groupé ciblé sur les séries concernées. Les conflits et épisodes ambigus restent visibles dans les exclusions avant confirmation.

## Jellyfin Organizer 2.19.16

Les signalements hors saison ouvrent le traitement groupé Par saison. Les vidéos non indexées ne renvoient plus vers une indexation générale ; le rapport invite à comparer les épisodes Jellyfin. Le traitement ne confond plus les tags d’encodage comme `x265-5.1` avec une numérotation d’épisode double.

## Jellyfin Organizer 2.19.15

Le détecteur d’épisodes doubles ne confond plus les tags d’encodage vidéo comme `x265-5.1` avec une numérotation. Les vrais épisodes doubles restent bloqués pour vérification.

## Jellyfin Organizer 2.19.14

Le tableau de bord et les paramètres sont tous deux accessibles depuis le menu Jellyfin. La page Paramètres est intégrée comme un fragment Jellyfin et déclare ses composants requis.

## Jellyfin Organizer 2.19.13

La page Paramètres utilise le nom exact du plugin pour le routage Jellyfin et charge son formulaire séparément, sans entrée de menu supplémentaire.

## Jellyfin Organizer 2.19.12

Les dossiers résiduels peuvent être sélectionnés et isolés en un lot, avec un seul rafraîchissement de la médiathèque Séries.

## Jellyfin Organizer 2.19.11

La confirmation des numérotations compactes fonctionne aussi lorsque les épisodes n'ont pas d'identifiants de fournisseur dans Jellyfin.

## Jellyfin Organizer 2.19.10

La page Paramètres est la seule entrée Organizer dans le menu. Elle contient un lien vers le tableau de bord, pour éviter deux entrées distinctes.

## Jellyfin Organizer 2.19.9

Les renommages d’épisodes actualisent maintenant la série concernée au lieu de rescanner toute la médiathèque Séries. Les renommages de dossiers complets gardent l’actualisation de bibliothèque nécessaire.

## Jellyfin Organizer 2.19.8

La page Paramètres est désormais marquée comme page principale et enregistrée avant Rangement. Jellyfin 12 la choisit ainsi pour le bouton Paramètres du plugin ; les deux pages restent accessibles dans le menu.

## Jellyfin Organizer 2.19.7

Les fusions de collections en double peuvent maintenant être sélectionnées par groupe et exécutées en un lot, avec une seule actualisation Jellyfin.

## Jellyfin Organizer 2.19.6

La page Doublons permet maintenant de sélectionner une copie dans plusieurs groupes et de les isoler en une seule opération. Les films, séries, signalements et caches disposent aussi de commandes groupées.

## Jellyfin Organizer 2.19.5

Les actions de quarantaine sur les caches peuvent maintenant être ajoutées à un lot, puis exécutées ensemble en une seule analyse. L’archivage des anciens rapports ne recharge plus le rapport courant.

## Jellyfin Organizer 2.19.4

Le bouton « Paramètres » de la fiche du plugin ouvre maintenant la page de configuration de la clé API. La page Rangement reste accessible dans le menu principal.

La clé API peut maintenant être enregistrée dans les paramètres de l’extension. Elle n’est pas réaffichée après l’enregistrement. Le fichier api.env reste disponible comme solution de repli.
