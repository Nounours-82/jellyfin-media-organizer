<img src="plugin/logo.png" width="82" height="82" alt="" align="left">

# Jellyfin Organizer

Organisez vos films et séries depuis le tableau de bord Jellyfin. Comparez les chemins avant et après rangement, sélectionnez jusqu’à 25 vidéos par lot et suivez leur réindexation. L’extension peut renommer les annexes, conserver les fiches NFO, retrouver les historiques et isoler les doublons après confirmation.

**Adresse du dépôt à copier dans Jellyfin**

```text
https://raw.githubusercontent.com/Nounours-82/jellyfin-media-organizer/main/manifest.json
```

[Dernière version](https://github.com/Nounours-82/jellyfin-media-organizer/releases/latest) · [Signaler un problème](https://github.com/Nounours-82/jellyfin-media-organizer/issues)

## Installation

Le paquet 3.0 cible **Jellyfin 12.4.0 sous Linux**. Il inclut la DLL et les scripts. Les chemins ci-dessous sont fixes. Vérifiez la compatibilité de votre installation avant d’ajouter le dépôt.

- Jellyfin doit répondre sur `http://127.0.0.1:8096` depuis son propre environnement.
- Python 3.10 ou supérieur doit être disponible sous `/usr/bin/python3`. La comparaison des versions utilise `/usr/lib/jellyfin-ffmpeg/ffprobe`.
- Monter les médias sur `/mnt/media`. Le dossier `Films` est requis. Les dossiers facultatifs sont `Serie`, `Animé`, `Dessin Animé` et `Trailers`. Utiliser les mêmes chemins dans les bibliothèques Jellyfin. Le compte du service doit pouvoir lire les médias et écrire dans les dossiers à ranger.
- En conteneur, ces chemins doivent exister dans le conteneur. Conserver la configuration et les journaux sur des volumes persistants.

### Préparer le serveur

Créer une clé API dédiée dans le tableau de bord Jellyfin. Adapter le compte et le groupe si le service ne s’exécute pas sous `jellyfin`. Sur une installation Linux classique, préparer les dossiers avec les commandes suivantes.

```bash
sudo install -d -o jellyfin -g jellyfin -m 0700 /var/lib/jellyfin/organizer /var/lib/jellyfin/organizer/reports
sudo install -d -o root -g jellyfin -m 0750 /etc/jellyfin/organizer
sudoedit /etc/jellyfin/organizer/api.env
sudo chown root:jellyfin /etc/jellyfin/organizer/api.env
sudo chmod 0640 /etc/jellyfin/organizer/api.env
```

Dans le tableau de bord Jellyfin, ouvrir **Extensions > Jellyfin Organizer > Paramètres** et saisir la clé API. La clé enregistrée dans les paramètres est utilisée par le plugin et n’est pas réaffichée dans la page. Le fichier `api.env` reste pris en charge en repli pour les anciennes installations. Garder la clé privée et ne jamais joindre ce fichier ou les journaux privés à un ticket public.

### Ajouter le dépôt

1. Dans le tableau de bord, ouvrir **Extensions → Dépôts**, puis ajouter un dépôt nommé **Jellyfin Organizer** avec l’adresse ci-dessus.
2. Dans **Catalogue**, rechercher **Jellyfin Organizer**, choisir **Installer** et redémarrer Jellyfin hors lecture et analyse.
3. Dans **Tâches planifiées → Jellyfin Organizer**, lancer **Vérifier l’API Jellyfin**, puis **Simuler le rangement**. Contrôler les rapports avant de déplacer des fichiers.

La clé API peut aussi être configurée dans **Extensions > Jellyfin Organizer > Paramètres**. Elle est stockée dans la configuration du plugin et transmise aux scripts du serveur. Laisser le champ vide ne change pas la clé actuelle; le bouton de suppression revient au fichier `api.env` en repli.

Depuis une version 2.1 installée manuellement, conserver le dossier d’état et le fichier de configuration. Terminer tout lot en attente avant la mise à jour. Les versions 2.2 et suivantes utilisent les scripts fournis dans le ZIP.

## Ranger depuis l’extension

1. Vérifier la sauvegarde de la base et des médias. Suspendre les imports et
   les modifications externes du NAS. Éviter les lectures et tâches planifiées.
2. Ouvrir **Jellyfin Organizer → Rangement**. Choisir la bibliothèque et le traitement
   dans la liste déroulante pour charger les affiches et les destinations. Pour les séries,
   sélectionner ensuite la série. Déplier **Voir les chemins**
   pour examiner les fichiers. Utiliser **Actualiser** pour recalculer le plan. Ce plan
   interroge le serveur en direct. Le rapport historique de simulation ne
   suffit pas à autoriser un déplacement.
3. **Tout cocher** ajoute les titres visibles et autorisés. **Tout décocher**
   efface la sélection entière. Vérifier chaque chemin et déplier les fichiers associés. Filtrer par titre
   ou bibliothèque. **Voir aussi les exclusions** indique le motif des refus.
   La sélection reste active même si le filtre masque certains titres.
4. Au-delà de 25 titres, seuls les 25 premiers sont proposés à la confirmation.
   Après vérification, préparer de nouveau le rangement dans la même page pour
   retrouver les titres restants encore éligibles. Cliquer sur le bouton de rangement et relire
   la liste avant de confirmer. Le serveur recalcule le plan. Il crée un
   dossier par titre et année ou par saison et applique les noms affichés.
   Si une tâche ou une lecture est en cours, un bandeau indique le motif et
   la progression disponible. La sélection est conservée. Le lancement reste manuel.
5. La barre suit les éléments déplacés, chaque dossier Trickplay comptant
   pour un élément. Elle indique aussi le titre et le nombre de films terminés.
   Revenir sur la page pendant le traitement permet de retrouver le suivi.
   À 100 % des déplacements, attendre la réindexation. Dans **Journal**, cliquer sur
   **Vérifier** pour comparer les chemins, les attributs des fichiers et les
   identifiants IMDb/TMDb avant de lancer un autre lot. En cas de délai, ne
   pas réappliquer le lot. Contrôler le journal et réessayer la vérification.
6. **Annuler le lot** rétablit les chemins et demande une réindexation. Si
   un fichier a changé, si le chemin est occupé ou si de nouvelles données
   utilisateur sont détectées, examiner le conflit avant toute intervention.
   Un retour arrière ne reconstitue pas les anciens identifiants Jellyfin.

Le mode films classique examine les vidéos à la racine de Films, Dessin Animé et
Animé. Utiliser les modes avancés pour les coffrets, les historiques et le
classement par saison. Les listes de lecture et les profils non vérifiables
peuvent empêcher le déplacement. Les journaux privés sont dans
`/var/lib/jellyfin/organizer/lot-*.json`. Après une interruption, consulter
le journal et annuler le lot incomplet au lieu de recommencer. Ne pas modifier
les journaux. La réservation des destinations sur NFS ne remplace pas un
verrou sur les autres applications qui écrivent sur le NAS.

## Modes

- `cleanup` produit un inventaire Markdown et JSON en lecture seule. La commande
  `python3 jellyfin_organizer.py cleanup` recherche récursivement les caches,
  téléchargements partiels et dossiers Trickplay sans vidéo homonyme. Les
  illustrations sont contrôlées uniquement à la racine de Films, Animé et
  Dessin Animé. Les répertoires cachés, système et le contenu des dossiers
  Trickplay sont ignorés. Vérifier chaque association et les téléchargements
  actifs avant toute intervention. Aucune suppression automatique.

- `scan` : inventaire fichiers + API Jellyfin si clé fournie.
- `dry-run` : inventaire + plan théorique de déplacements (lecture seule).
- `api-check` : diagnostic API Jellyfin (lecture seule), avec fallback automatique sur plusieurs méthodes d'authentification.
- `apply` / `rollback` restent désactivés en ligne de commande dans le script
  d’inventaire. Utiliser les actions administrateur de l’extension.

## Modifier un identifiant TMDb

Dans **Rangement**, choisissez la médiathèque puis le traitement. Les noms
proviennent de Jellyfin. Les collections et les bibliothèques désactivées sont
masquées. Les actions dépendent du type et du chemin configurés. Le rangement
groupé des films est réservé à `/mnt/media/Films`. Pour `/mnt/media/Dessin Animé`,
le rangement simple, l’identification et la comparaison des versions sont disponibles.
La sélection reste limitée à la médiathèque choisie.

Dans **Films → Identification, historiques et coffrets** ou **Films → comparer les versions**, utiliser **Ajouter un ID TMDb** ou **TMDb … · Modifier** sur la carte du film. Saisir le numéro ou un titre, appuyer sur **Entrée**, puis confirmer la fiche. Pour les animés, utiliser **Choisir la série**.

Le choix est enregistré pour le plan, sans déplacement. Le serveur recalcule les destinations et les associations. Les cartes inchangées restent à leur place, le filtre et les sélections encore autorisées sont conservés. Une identification peut faire passer un titre dans le mode de comparaison des versions ou inversement.

## Conserver la meilleure qualité

Dans **Rangement → Films → comparer les versions**, choisir **Conserver la meilleure qualité**. Ce bouton analyse tous les groupes, indépendamment des cases cochées. Chaque proposition demande une confirmation distincte.

Le comparateur privilégie la résolution quand deux fichiers du même film ont une durée comparable (écart maximal de 30 secondes), des dimensions au moins égales et un écart d’au moins 50 % en nombre de pixels. Il ne mesure pas la qualité de l’encodage. Vérifier les pistes, la compatibilité HDR et les éditions avant de confirmer. Une langue audio connue qui manquerait dans le fichier retenu bloque l’opération. Les sous-titres intégrés et pistes non identifiées peuvent différer.

La vidéo retenue reste en place. Après contrôle des historiques et des coffrets, l’autre version et ses annexes vont dans `.organizer-quarantine`. **Journal → Restaurer** permet de les récupérer tant que la vidéo reste en quarantaine. Le classement du fichier conservé est une opération distincte, après réindexation.

Pour libérer de l’espace, ouvrir **Journal → Supprimer définitivement** sur la version écartée. Après la réindexation, vérifier les deux noms et les pistes, puis confirmer la suppression du fichier choisi. Le plugin contrôle à nouveau le fichier conservé, son identité TMDb, les résolutions et les durées. Si le contrôle échoue, aucune vidéo n’est supprimée. La suppression est irréversible et concerne uniquement la vidéo isolée. Les annexes restent en quarantaine. Le délai de 30 jours des doublons strictement identiques reste inchangé.

## Préparer la suppression des doublons

Lancer **Repérer les fichiers à nettoyer**, actualiser le rapport, puis
filtrer sur « Doublons SHA-256 » ou « Versions possibles ». Le contrôle
regroupe par taille les vidéos non vides des bibliothèques configurées et
compare les empreintes complètes des fichiers de même taille. Les liens
symboliques et les fichiers ayant plusieurs liens physiques sont exclus.
Les chemins regroupés dans une ligne ne sont pas classés par préférence.
Le champ JSON `potential_bytes` suppose qu’une copie par groupe est conservée.
Les versions possibles sont recherchées à la racine de Films, Animé et
Dessin Animé à partir du titre et de l’année déduits des noms.

Avant tout retrait, identifier le chemin utilisé par Jellyfin, vérifier les
comptes, listes, sous-titres et illustrations, puis choisir explicitement
la copie à conserver. Pour des versions différentes, comparer aussi les
langues, la durée, la compatibilité et le montage. Les versions différentes
ne sont pas proposées à la suppression.

Dans **Doublons**, choisir le chemin à isoler et contrôler celui
à conserver. Le serveur vérifie les empreintes des deux copies et déplace la
vidéo choisie avec ses illustrations et vignettes reconnues dans
`/mnt/media/.organizer-quarantine`. Les autres fichiers associés bloquent
l’opération. Utiliser **Journal → Restaurer** si nécessaire.
Après 30 jours, une confirmation explicite permet de supprimer la vidéo
isolée après une nouvelle comparaison avec la copie conservée. Les annexes
restent en quarantaine. Il n’y a pas de purge automatique.

## Lancement depuis Jellyfin

Avec un compte administrateur, ouvrir **Extensions → Jellyfin Organizer**
ou le raccourci **Jellyfin Organizer** pour consulter les rapports du serveur.
Choisir un rapport dans l’historique, filtrer les résultats ou télécharger
le JSON. Après une tâche, utiliser **Actualiser**. Les diagnostics API sont
regroupés avec les inventaires. Les rapports créés séparément sur le NAS
ne sont pas synchronisés. Les fichiers exportés contiennent des chemins
et des métadonnées de la médiathèque.

Dans le tableau de bord administrateur, ouvrir **Tâches planifiées** puis
**Jellyfin Organizer**. Utiliser ▶ pour lancer une tâche. Aucun déclencheur
par défaut. Les tâches s'exécutent une à la fois sur le serveur Jellyfin,
avec la bibliothèque NAS montée sur `/mnt/media`. Les rapports JSON et Markdown
se trouvent sur le serveur dans `/var/lib/jellyfin/organizer/reports`.
Le nettoyage produit une liste à examiner et ne supprime aucun fichier.

## Construire une version

Avec le SDK .NET 10 et les bibliothèques de Jellyfin 12.4, synchroniser la version dans `plugin/meta.json`, `plugin/Organizer.cs` et le projet .NET. Actualiser `RELEASE.md` puis exécuter depuis la racine du dépôt.

```bash
dotnet build plugin -c Release -p:JellyfinBin=/usr/lib/jellyfin/bin
python3 package_plugin.py plugin/bin/Release/net10.0/Jellyfin.Plugin.Organizer.dll
```

Publier le ZIP et son fichier SHA-256 depuis `dist/` dans une release GitHub portant le tag `v` suivi des quatre composantes de la version. Vérifier le téléchargement public et publier le manifeste à la racine de la branche `main`. Les versions publiées conservent leurs URL et leurs empreintes.

## Script autonome sur NAS

1. Copier le dossier vers `~/scripts/jellyfin-organizer/`.
2. Créer le fichier `.env` avec permissions strictes:

```bash
mkdir -p ~/scripts/jellyfin-organizer/reports
cat > ~/scripts/jellyfin-organizer/.env <<'EOF'
JELLYFIN_URL=http://serveur-jellyfin:8096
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

## Rangement dans Jellyfin Organizer 2.2

Ouvrir la page du plugin avec un compte administrateur. Choisir le mode de simulation avant de sélectionner un lot.

- **Films avec historique ou coffret** — vérifier les identités proposées et identifier manuellement les titres ambigus.
- **Comparaison des versions** — examiner les formats et les pistes. Les deux vidéos sont conservées. Les annexes partagées peuvent empêcher leur séparation.
- **Séries** — choisir une série et vérifier les saisons et les numéros des épisodes indexés. Les épisodes ambigus restent exclus.
- **Animés** — rechercher la série et confirmer son identité. Le choix est enregistré séparément du déplacement. Les profils doivent pouvoir accéder aux fiches pour sauvegarder leurs données.

L’aperçu indique le nom prévu pour chaque vidéo. Le plugin suit les modèles `Titre (année).mkv` et `Série - S01E02.mkv` en conservant l’extension et les suffixes des annexes. Le renommage concerne les nouveaux déplacements. Les anciens journaux restent utilisables.

Avant le déplacement, le plugin sauvegarde les métadonnées descriptives dans le journal et prépare une fiche NFO locale pour Jellyfin. Il conserve les NFO existants et évite de recopier une identité remplacée manuellement. Les profils restent dans le journal privé. Lors de l’annulation, les fichiers retrouvent leur nom initial. Si une fiche générée a été modifiée entre-temps, le retour est bloqué pour la préserver.

Commencer par un petit lot. Après la réindexation, ouvrir le journal et cliquer sur **Vérifier et restaurer les données**. Cette étape contrôle les identités et restaure les données de lecture et les associations aux coffrets pour les lots protégés. En cas de divergence, vérifier la fiche dans Jellyfin avant de réessayer. Après une annulation, vérifier également le retour des fichiers après réindexation.

Conserver les journaux privés dans `/var/lib/jellyfin/organizer`. Ils contiennent les chemins et les historiques par compte nécessaires à la restauration.

### Maintenance des anciens dossiers Films

Le script administrateur `plugin/normalize.py` utilise les modules de la même révision que le plugin. Exécutez-le avec le compte de service Jellyfin et la configuration habituelle du serveur. Sans argument, il affiche les identifiants du plan, les chemins actuels et les destinations proposées pour la racine de Films et ses sous-dossiers directs.

Contrôlez les correspondances TMDb avant de transmettre au script les identifiants choisis en arguments (25 maximum). Le script recalcule le plan, ignore les références TMDb multiples et crée un lot dans le journal. Vérifiez le lot dans Jellyfin avant le suivant. Le retour arrière peut recréer les dossiers sources vides. Les versions multiples restent disponibles dans « Films → comparer les versions ».

### Maintenance depuis Rapports

Dans **Rapports**, lancez **Nouvelle analyse**. Sur un rapport de nettoyage, **Actualiser** lance une nouvelle analyse. Les autres rapports sont rechargés depuis le disque. Les anciens rapports restent consultables. Seule une analyse de maintenance propose des cases à cocher. Le serveur recalcule les associations et compare les signatures avant chaque lot.

**Isoler les caches** traite les caches du filtre après confirmation. **Tout cocher** sélectionne les résultats éligibles du filtre, y compris les pages suivantes. Les sélections persistent entre les filtres. Un lot accepte jusqu’à 500 éléments. Les fichiers récents sont protégés. Les partiels `.part` et `.crdownload` doivent être inchangés depuis sept jours avec une vidéo finale homonyme de taille au moins égale. Organizer vérifie de nouveau leur signature et demande un verrou exclusif. Certains logiciels et clients NAS ne respectent pas les verrous consultatifs. Vérifiez que le téléchargement est arrêté avant confirmation.

**Comparer** affiche la taille, la résolution et les pistes disponibles. **Tout sélectionner** suit la catégorie et le filtre. Les cases de signalement permettent de masquer plusieurs lignes ou de préparer une comparaison. Sélectionner un groupe seul ne déplace aucune vidéo.

Dans **Rapports → Conserver la meilleure qualité**, la comparaison inclut aussi les vidéos déjà classées dans la même bibliothèque avec le même identifiant TMDb. La version vérifiable ayant le plus de pixels est proposée comme référence. Une copie de résolution nettement inférieure peut être présélectionnée si les durées et pistes sont compatibles. Les écarts de pistes, le HDR incertain ou une durée inconnue nécessitent un choix manuel. Changez la référence avec **Version à conserver** ou laissez plusieurs copies décochées pour les garder. Les vidéos déjà classées sont protégées.

**Traiter le lot** récapitule tous les choix, même hors du filtre courant, avec une seule confirmation pour 500 éléments au maximum. Chaque mise en quarantaine est journalisée. En cas d’interruption, vérifiez les éléments déjà traités avant de reprendre. Les annexes partagées entre versions restent en place. Après succès, le rapport est actualisé une fois pour tout le lot. Pour des bandes-annonces identiques, choisissez la copie à isoler avec ses annexes. Une copie est revérifiée par SHA-256 avant déplacement. Pour les films, les protections sur les historiques, les pistes et les identifiants restent en vigueur. Les versions et copies de films se restaurent dans le Journal, les autres éléments dans Rapports.

**Ignorer** masque une anomalie pour les administrateurs sans modifier les médias. Elle réapparaît si la signature change lors d’une nouvelle analyse. Utilisez **Afficher les éléments ignorés** puis **Ne plus ignorer** pour la rétablir.

Après une mise en quarantaine ou une restauration, une nouvelle analyse est enregistrée. **Restaurer** refuse tout écrasement. Les archives conservent les rapports de plus de 30 jours hors de la liste avec leurs fichiers Markdown. Le dernier rapport de chaque type reste disponible. La mise en quarantaine et l’archivage seuls ne libèrent pas d’espace disque.

Dans **Rapports → Vider la quarantaine**, consultez le détail des lots, les tailles et les motifs de protection. La suppression définitive exige une confirmation et un nouvel examen du contenu. Elle concerne uniquement les éléments reconnus dans les journaux. Les lots de maintenance peuvent être vidés immédiatement. Les bandes-annonces exigent une copie identique vérifiée. Le délai de 30 jours des lots de doublons reste applicable. Les versions de films nécessitent la validation individuelle du Journal. Les archives restent hors périmètre. Aucun vidage automatique n’est programmé.

### Premier rangement des séries

Dans **Rangement → Séries → rangement groupé**, consultez les nombres par série et les motifs d’exclusion. La simulation ne déplace rien. Après confirmation, Organizer vérifie à nouveau les fichiers, sauvegarde les données utilisateur et les fiches, puis crée un lot par série. Pendant cette phase, des vidéos peuvent être temporairement indisponibles dans Jellyfin. Évitez les analyses concurrentes.

Une fois les déplacements terminés, Organizer demande une analyse récursive de la bibliothèque Séries. La progression compte deux étapes par épisode (déplacement puis vérification). Le nettoyage des anciens dossiers vides attend la validation complète. Les journaux individuels restent disponibles pour le retour arrière.

Les erreurs de connexion temporaires entraînent de nouvelles tentatives pendant la même exécution. Si le serveur redémarre ou que les vérifications restent incomplètes, ouvrez **Séries → dernier bilan** et choisissez **Reprendre le traitement**. Un lot interrompu au milieu des déplacements nécessite un contrôle manuel dans le journal. Le bilan détaillé est enregistré dans le répertoire d’état sous le nom `series-summary-<identifiant>.json`.

Le client interroge les listes Jellyfin par pages de 2 000 entrées au maximum et avance du nombre de résultats reçus. Une page répétée, vide avant la fin ou dont le total change interrompt la lecture pour éviter de travailler sur un catalogue incomplet.

### Rangement groupé de Films

Dans **Rangement → Films → rangement groupé**, consultez les chemins proposés, les films déjà rangés et les exclusions. **Ranger tous les films éligibles** traite en une seule opération les films indexés à la racine de Films et dans ses sous-dossiers directs. Les versions multiples restent intactes. Les titres sans identifiant TMDb, les fiches protégées et les chemins ambigus sont écartés.

Le plugin sauvegarde les historiques, les coffrets et les fiches avant de déplacer les fichiers. Il demande une seule réindexation de Films puis contrôle les identités avant de retirer les anciens dossiers vides. **Films → dernier bilan** permet de reprendre une vérification incomplète. Le journal permet le retour arrière.

Pendant la réindexation groupée des films et des séries, Organizer suspend
l’extraction des images de chapitres et des aperçus Trickplay pour la bibliothèque
concernée. Les réglages sont rétablis à la sortie, y compris en cas d’erreur.
Après un arrêt brutal, le prochain traitement groupé récupère les réglages
sauvegardés dans `scan-restore.json`.

Si un dossier `.trickplay` a disparu après son déplacement, le journal conserve
son chemin. Les vidéos et les autres annexes restent obligatoires. Après validation
du lot entier, Organizer demande la génération globale Trickplay à Jellyfin.
Le bilan indique si un lancement manuel est nécessaire. La demande ne garantit
pas que Jellyfin a déjà recréé tous les aperçus.

### Compatibilité Jellyfin 12 et 13

Le contrôle de compatibilité compile Organizer une fois avec Jellyfin 12.4,
puis charge la même DLL avec les bibliothèques de la branche de développement
de Jellyfin 13. Il vérifie la version minimale, la page intégrée, les tâches
planifiées, la politique administrateur et la réponse du contrôleur de version.
Les tests Python et JavaScript complètent ce contrôle à chaque envoi de code,
sur les demandes de fusion et chaque lundi dans GitHub Actions.

Le test ne démarre aucun serveur et ne modifie aucune médiathèque. Avant une
migration vers Jellyfin 13, validez encore l'installation, les appels HTTP,
les droits et un cycle de rangement sur un serveur de test avec des copies.

### Vérification groupée du Journal

Une fois la réindexation terminée, ouvrez **Journal → Vérifier tous les lots en attente**.
Une confirmation couvre les lots affichés, y compris les retours à vérifier.
Les chemins, fichiers, identifiants et séries parentes sont contrôlés avant la
restauration des historiques et coffrets. Les lectures divergentes sont protégées.
Un lot en conflit reste en attente et les suivants sont examinés. Une lecture en
cours peut suspendre le traitement. Relancez le bouton pour les lots restants.
Le bilan indique séparément les lots contrôlés et les lots validés.

### Indexation rapide

Dans **Suivi → Indexation rapide**, sélectionnez une bibliothèque de films ou de séries active pour limiter le travail, ou choisissez toute la médiathèque pour lancer la tâche générale Jellyfin. Le plugin attend que le serveur soit libre avant le démarrage. Il ne modifie ni les limites de parallélisme du serveur ni les horaires des tâches planifiées.

Pendant l’analyse, Organizer désactive temporairement l’extraction des images de chapitres et des aperçus Trickplay des bibliothèques vidéo concernées. Configurez les tâches d’extraction dans Jellyfin pour le traitement différé. Le suivi indique le pourcentage fourni par Jellyfin et calcule une durée restante approximative après 30 secondes. Une analyse ciblée indique le retour au repos de la bibliothèque, sans certifier le résultat fichier par fichier.

En fin d’analyse ou en cas d’annulation, les réglages sauvegardés sont rétablis. Une interruption brutale laisse un fichier privé `fast-restore.json` que le plugin reprend au démarrage. Le bouton **Rétablir les réglages** dans Suivi permet de réessayer après une indisponibilité de l’API.

### Suivi des traitements

L’onglet **Suivi** présente le dernier traitement groupé de films ou de séries et les migrations externes compatibles. Il distingue les déplacements, les identités reconnues et les validations complètes. Les lots en attente affichent leurs fiches prêtes, incomplètes ou à contrôler.

Le relevé s’actualise chaque minute quand l’onglet est ouvert. Après deux mesures, une estimation indicative couvre les fiches incomplètes, hors validation des historiques. Les relevés sont partagés entre les sessions pour limiter les appels à Jellyfin. Le tableau n’écrit aucune donnée dans la médiathèque.

### Renommer les séries

Dans **Rangement → Séries → renommer les dossiers et les épisodes**, consultez les chemins et les motifs d’exclusion avant de sélectionner les séries. Exemple de destination : `Titre (2004) [tmdbid-123]/Saison 01/Titre - S01E01.mkv`. Les saisons spéciales portent le numéro 00.

Les séries doivent avoir une année et un identifiant TMDb. Les épisodes doivent déjà se trouver dans des sous-dossiers de saison directs et avoir une numérotation vérifiable. Une collision ou un épisode ambigu exclut la série entière. Une vérification précédente en attente bloque le lancement, mais laisse la simulation accessible.

Les épisodes doubles consécutifs déjà reconnus par Jellyfin sont renommés `Titre - S09E19-E20.mkv`. Les fichiers à corriger se renomment directement sur la carte de la série : modifiez le nom proposé puis cliquez sur **Renommer**. Ce renommage direct ne sauvegarde pas l’état de lecture ; **Annuler** reste disponible tant que la liste n’est pas actualisée. Quand un épisode est découpé en parties (`part.1`, `part.2`), **Fusionner** les assemble sans réencodage ; les originaux restent dans `.organizer-originaux` à la racine des médias, sans purge automatique.

Chaque série a son propre journal. L’opération renomme les dossiers sur place et conserve les annexes. Une fois la réindexation terminée, vérifiez les lots depuis le journal pour contrôler les identités et restaurer les historiques. Annulez les renommages dans l’ordre inverse des opérations.

### Vérification des annexes

Dans le Journal, les images, sous-titres, fiches NFO et aperçus Trickplay absents ou modifiés sont signalés sans bloquer la vérification. Dépliez « Annexes ignorées » dans le lot pour les consulter. Aucun fichier n’est supprimé. Les liens suspects, conflits vidéo et divergences d’historique restent bloquants. Les retours arrière conservent leurs contrôles stricts. Après remontage NFS, les nouveaux lots vérifient la source du montage. Pour les anciens lots de séries, Organizer compare le numéro de dossier (inode) et les signatures des vidéos.

### Traiter les anomalies dans Rangement

Dans **Séries → Renommer les dossiers et les épisodes**, le filtre regroupe les fiches partageant une référence TMDb. « Ignorer sur ce navigateur » masque un avertissement sans modifier les fichiers. Utilisez le filtre « Ignorées » pour le réafficher.

Dépliez les dossiers pour comparer leurs vidéos et bandes-annonces. « Isoler le dossier résiduel » est proposé uniquement pour une paire dont un seul dossier contient des vidéos hors bandes-annonces et dont l’autre contient uniquement des images, éventuellement un dossier trailers et ses aperçus, ou est vide. Une nouvelle comparaison précède chaque déplacement. Retrouvez le dossier dans le Journal pour le restaurer si le chemin est libre. Les dossiers contenant des épisodes ne sont jamais fusionnés automatiquement.

Pour S0101 et les autres numéros compacts, le nom corrigé est proposé sur la carte de la série. Vérifiez manuellement les épisodes doubles et les numérotations ambiguës.

Dans **Films → Comparer les collections en double**, les collections de même référence TMDb sont comparées selon les éléments visibles du profil administrateur. La comparaison est en lecture seule. La consolidation demande une confirmation.

### Doublons

- **Fichiers** regroupe les copies du dernier rapport par contenu. Relancez l’analyse pour rechercher de nouveaux fichiers. Comparez les formats puis choisissez uniquement la copie à isoler. Les bandes-annonces restent associées à leur film. Les choix « Conserver » et « Ignorer » sont enregistrés sur le serveur pour ce groupe dans Doublons. Les filtres permettent de réexaminer un choix. Le volume estimé exclut les annexes. Une mise en quarantaine ne libère pas d’espace.
- **Versions HD / 4K** présente les pistes, durées et résolutions disponibles. Le choix de conserver toutes les versions est propre au navigateur.
- **Collections** compare les identifiants Jellyfin des films et leurs chemins. Pour deux fiches identiques de même référence TMDb, choisissez la fiche à conserver. Après confirmation, Organizer déplace seulement le dossier de métadonnées en double dans la sauvegarde locale du serveur. L’opération peut être bloquée par un favori, une liste de lecture, un verrou ou une différence entre le XML et Jellyfin. Le Journal permet de restaurer le dossier si sa destination est libre. Une tâche automatique peut recréer une fiche. La conservation des deux fiches est mémorisée dans le navigateur.
- **Dossiers de séries** compare les dossiers par référence TMDb et propose d’isoler les résidus sans épisode.

Les versions, bandes-annonces et copies mises en quarantaine depuis Doublons peuvent être restaurées depuis le Journal.

### Vérification après indexation

Ouvrez **Journal** pendant l’analyse. La progression provient de Jellyfin et se met à jour toutes les cinq secondes. Si Jellyfin ne fournit pas de pourcentage, la barre reste indéterminée. « Vérifier après l’indexation » programme une seule vérification sur le serveur, y compris si vous fermez la page. « Annuler la vérification automatique » retire la demande avant son démarrage.

Le serveur attend la réussite de la tâche globale ou, pour une analyse limitée à une bibliothèque sans bilan de tâche, deux observations de repos espacées de cinq secondes. Il attend aussi la fin des lectures et des autres tâches. La programmation expire après 24 heures ou si la liste des lots change. La vérification applique les mêmes protections que la vérification manuelle et peut restaurer les historiques et coffrets manquants. Consultez le bilan avant de réessayer après une interruption.

### Travailler depuis Rangement

Le panneau d’activité affiche l’état de Jellyfin, les lots en attente et leur dernier bilan. Dépliez le compteur pour voir les séries concernées et vérifier les fiches du dernier lot à la demande. L’indexation rapide peut cibler une médiathèque ou tout le serveur selon le périmètre choisi. Les boutons de vérification immédiate ou différée concernent toujours tous les lots en attente. Chaque lancement demande confirmation.

Choisissez une médiathèque pour afficher ses raccourcis. Le périmètre « Films et animations » réunit les bibliothèques de films compatibles pour le rangement simple, l’identification et la comparaison des versions. Les sélections, filtres et positions sont séparés par traitement et par médiathèque dans la page. Les résultats d’un plan partagé sont réutilisés pendant une minute. « Actualiser » force une nouvelle lecture. Le serveur recalcule les choix avant toute intervention.

Le suivi utilise un index local des résumés de lots. Il relit les journaux modifiés, sans y recopier les historiques des utilisateurs. Les onglets Suivi, Journal et Rapports restent disponibles pour le détail.
