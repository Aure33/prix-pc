# prix-pc

Le script suit le prix de trois configs de PC gamer (tour seule, objectif 120 fps minimum pour environ 2 000 €) chez LDLC, TopAchat, Alternate, Rue du Commerce et Amazon.fr, ainsi que sur Dealabs. Il compare aussi ces prix à ceux de marchands européens qui livrent en France (Amazon Allemagne, Espagne et Italie, Jacob, Arlt). Il poste un récap sur Discord tous les jours à **8 h** et à **18 h**, heure de Paris.

Le récap a deux pages, qu'on change avec les boutons **◀ France** et **Étranger ▶** sous le message.

## Les trois configs
| Config | Processeur | Carte graphique | Le reste |
|---|---|---|---|
| **Radeon** | Ryzen 7 9800X3D | RX 9070 XT 16 Go | Partagé : RAM 32 Go DDR5, carte mère B850 Wi-Fi, SSD 2 To, boîtier, ventirad, alimentation 850 W |
| **GeForce** | Ryzen 7 9800X3D | RTX 5070 Ti 16 Go | Comme la Radeon |
| **120 fps** | Ryzen 7 7800X3D | RX 9070 16 Go ou RTX 5070 12 Go, la moins chère | Comme la Radeon, mais avec un SSD de 1 To |

Les pièces partagées ne sont relevées qu'une fois.

**La config 120 fps vise 120 fps en 1080p**, ou en 1440p avec l'upscaling (FSR / DLSS). Les configs Radeon et GeForce visent le 1440p en natif.

Le processeur X3D compte autant que la carte graphique pour tenir les fps **minimum**. Son cache 3D évite les chutes dans les jeux gourmands en processeur, là où un Ryzen 5 7500F décroche.

## Compatibilité : ce qui va avec quoi
- **Le processeur fixe la plateforme.** Les Ryzen 7000 et 9000 (9800X3D, 7500F…) utilisent le socket **AM5**. Il leur faut une carte mère AM5 (B650, B850, X670, X870) et de la **DDR5**. Pas de DDR4, et pas de carte mère Intel.
- **La carte graphique est indépendante du processeur.** Une Radeon (AMD) ou une GeForce (Nvidia) fonctionne avec n'importe quel processeur, car le port PCIe est standard. Les configs Radeon et GeForce ne diffèrent donc que par la carte graphique.
- **Pour la RAM**, il faut un kit de **2 barrettes** (2 × 16 Go) pour le double canal, idéalement en DDR5-6000 avec un profil EXPO (le XMP marche aussi en général).
- **Pour l'alimentation**, 850 W suffisent pour toutes ces cartes (300 W environ pour une 9070 XT ou une 5070 Ti). Les modèles suivis (RM850e, A850GL) ont le connecteur 12V-2x6 des cartes récentes et des PCIe 8 broches. La carte la plus gourmande en prises, la XFX Mercury 9070 XT, demande 3 prises 8 broches : la RM850e les fournit avec l'adaptateur livré.
- **Pour le boîtier**, il faut vérifier la longueur maximale de carte graphique et la hauteur maximale du ventirad. La carte suivie la plus longue (XFX Mercury) fait 360 mm ; les boîtiers suivis acceptent au moins 392 mm (Lancool 216), jusqu'à 416 mm (Pop 2 Air). Les ventirads font au plus 159 mm (Freezer 36) ; les boîtiers acceptent au moins 170 mm.
- **À ne pas prendre par erreur** en remplaçant une pièce : de la DDR4, une carte mère « B850M » (micro-ATX), « B850I » ou ITX, une carte mère ou graphique « PZ » / « BTF » (prises à l'arrière, il faut le boîtier qui va avec), un SSD au format 2230 (pour consoles portables), un processeur sans « X3D » si l'objectif 120 fps minimum compte.
- **Processeur « tray »** (sans boîte) : même puce, aucun problème de compatibilité, mais pas de boîte et une garantie assurée par le vendeur plutôt que par AMD.
- **Pour ajouter un composant**, vérifie ces points sur sa fiche.

## Ce que contient le récap
- **En-tête** : une ligne par config, avec son total et ce qui a changé en mots (« 📉 12 € de moins qu'hier », « 📈 5 € de plus qu'à 8 h », « prix stable » ou « 🏆 son prix le plus bas depuis le début du suivi »). Un ✅ s'affiche quand la config passe sous le budget.
- **Conseils d'achat**, pièce par pièce. Ce sont des constats, pas des prédictions :
  - 🟢 **Achat conseillé** : au plus bas depuis au moins 14 jours **et** au moins 5 % sous la moyenne des 30 derniers jours, **ou** un deal Dealabs actif au moins 5 % moins cher que nos marchands.
  - 🟡 **Bon prix** : au plus bas depuis au moins 7 jours, ou au moins 3 % sous la moyenne sur 30 jours.
  - 🔴 **Plutôt attendre** : au moins 5 % au-dessus du plus bas des 30 derniers jours.
  - Il faut 7 jours de relevés avant que les conseils basés sur l'historique apparaissent. Les deals Dealabs comptent dès le premier jour.
- **Une case par pièce** :
  - le meilleur prix en stock et le marchand, avec un lien ;
  - ce qui a changé, seulement si quelque chose a bougé ;
  - le modèle exact, sauf s'il répète le nom de la pièce ;
  - le plus bas vu, seulement si le prix actuel est au-dessus.
- **Mouvements** : les baisses et hausses notables, et les ruptures.
- **Dealabs** : les autres deals actifs moins chers et les nouveaux deals. Dealabs couvre aussi Cdiscount, la Fnac et les vendeurs tiers d’Amazon, que le script ne lit pas directement.
- **🌍 Étranger** : une ligne renvoie vers la page Étranger quand une pièce y est moins chère livrée en France, ou en stock alors qu'elle est en rupture en France (voir plus bas).
- **Codes promo** : une ligne résume les offres utiles des 4 marchands. Le détail est dans le fichier joint `codes-promo.md` (voir plus bas).
- **PC montés équivalents**, comparés à la config en pièces.
- **Graphique** des totaux et de chaque pièce sur 30 jours, à partir de 2 jours d'historique.
- **Pied de message** : les fiches lues, les échecs, et les fiches à remplacer (en erreur 3 passages de suite).

### La mention Discord
Quand une pièce passe en 🟢, le bot mentionne le propriétaire du serveur, ou l'ID du secret `DISCORD_MENTION_ID` s'il est défini. Il ne mentionne pas deux fois la même pièce en moins de 72 h, sauf si le prix a encore baissé d'au moins 2 %.

## Page Étranger
- **Sites suivis** : Amazon.de, Amazon.es et Amazon.it (offres **vendues par Amazon** uniquement), Jacob.de (Trusted Shops, protection d'achat jusqu'à 20 000 €) et Arlt (chaîne allemande). Tous livrent en France.
- **Prix comparé = prix livré en France** : `max(prix affiché, prix HT × 1,20) + livraison`.
  - Un marchand de l'UE facture la TVA française (20 %) pour une livraison en France. Une TVA d'origine plus basse (Allemagne, 19 %) est donc corrigée à la hausse. Une TVA plus haute (Italie 22 %, Espagne 21 %) n'est jamais supposée baisser : une économie n'est jamais surestimée.
  - Livraison : Amazon voit le serveur en France, donc la fiche affiche directement les frais pour la France ; sinon 10 € forfaitaires. Jacob : 16,99 €. Arlt : 19 €.
- **Ce que montre la page** :
  - 🟢 les pièces **moins chères qu'en France**, livraison comprise, d'au moins 10 € **et** 3 % (réglable dans `config.yaml`, section `abroad`) ;
  - les **commandes groupées** : plusieurs pièces moins chères chez le même site, avec une seule livraison ;
  - les pièces **en stock seulement à l'étranger** ;
  - pour le reste, l'écart avec la France en une ligne par pièce.
- **Garantie** : la garantie légale de 2 ans vaut dans toute l'UE, mais un retour se fait vers le pays du vendeur.
- **Ajouter une fiche** : l'ASIN d'un produit (`amazon: [B0…]` dans `config.yaml`) vaut pour Amazon.fr (prix France) et pour Amazon.de, .es et .it (page Étranger). Les autres fiches étrangères vont dans la liste `abroad` du produit. Vérifie chaque fiche avec `--check`.
- **Sites écartés** :
  - ils bloquent le serveur (403, captcha, 429) : Mindfactory, Caseking, Computeruniverse, Galaxus, PCComponentes, Coolmod, Alza, Proshop, Cyberport, Notebooksbilliger, MediaMarkt, x-kom, Geizhals/heise, Idealo, la recherche Amazon (les fiches Amazon, elles, répondent) ;
  - Alternate.de, .be et .nl, LDLC Espagne et Belgique : mêmes sociétés que les sites français, qui y renvoient les clients français ;
  - Drako.it, e-tec.at et KM Computer : frais de port variables ou « à partir de », donc prix livré incertain ;
  - les sites hors UE (Royaume-Uni, Suisse) : douane et TVA à l'import.

## Codes promo
- **Recherche** : à chaque récap, le script lit la page de chaque marchand sur Poulpeo. Les URL se règlent dans `config.yaml`, section `promos`.
- **Le fichier joint `codes-promo.md`** contient, pour chaque marchand :
  - d'abord les offres **utiles pour ta config** : valables sur tout le site (livraison, « −5 % sur tout le site ») ou sur des composants (cartes graphiques, alimentations…), avec leur type (code ou offre sans code), leur description, leur date de fin (⏰ si elle tombe aujourd'hui ou demain) et un lien ;
  - ensuite les autres offres du site, en une ligne chacune.
- **Limite** : Poulpeo masque le code complet et ne le révèle qu'au clic. Le fichier n'en donne que la fin (« …EIA ») et le lien « voir le code », qui l'affiche en 1 clic.
- **Avant de valider** : vérifie toujours le code dans le panier, car il peut exclure la marketplace ou certaines marques.
- **Ce qui est jugé utile** se règle avec les listes `site_wide`, `components` et `exclude` de la section `promos`.

## Comment le prix est choisi
Une **pièce** contient des **produits équivalents**, et chaque produit plusieurs **offres** : des URL de fiches chez différents marchands, éventuellement pour plusieurs modèles de la même puce. Le prix d'une pièce est celui de l'offre la moins chère **en stock**. Une offre en rupture est ignorée tant qu'une autre est disponible.

La structure se règle dans `config.yaml` : `parts` (les pièces), `builds` (les configs), `advice` (les seuils des conseils), `deals` (les filtres Dealabs) et `reference` (les PC montés).

## Usage local
```bash
pip install -r requirements.txt
python -m prixpc.main --moment matin --dry-run    # relève et affiche, sans envoyer ni enregistrer (graphique dans data/prix.png)
python -m prixpc.main --check "https://www.ldlc.com/fiche/PB00664304.html"   # teste une fiche
python -m prixpc.main --search "RX 9070 XT" --must "9070 XT"                 # cherche chez les marchands
python -m prixpc.main --search "RX 9070 XT" --only LDLC TopAchat              # … chez certains seulement
python -m unittest discover -s tests -t .
```
Pour ajouter un composant :
1. Lance `--search`. Fais **une recherche à la fois** : les rafales font bloquer l'IP.
2. Copie les URL dans `config.yaml`.
3. Vérifie le résultat avec `--dry-run`.

## Exécution sur le serveur Oracle
- **Emplacement** : le projet tourne sur `ubuntu@141.253.101.226`, dans `~/PrixPC`, avec un environnement Python dans `.venv`. La base est `data/prixpc.db` et le journal `logs/cron.log`.
- **Crons** : le serveur est en UTC. Les crons tirent à 6 h 05 et 7 h 05 UTC, puis à 16 h 05 et 17 h 05 UTC. Le script ne travaille que si l'heure de Paris tombe dans un créneau (8 h-13 h ou 18 h-23 h) et que ce créneau n'a pas déjà été envoyé. Le récap part donc à 8 h 05 et 18 h 05 heure de Paris, été comme hiver, sans retouche.
- **Secrets** : `DISCORD_BOT_TOKEN`, `DISCORD_CHANNEL_ID` et `DISCORD_MENTION_ID` sont dans `~/PrixPC/.env` (droits 600).
- **Déployer une modification** depuis ce dossier :
  ```bash
  rsync -az --exclude .git --exclude data --exclude logs --exclude .venv --exclude .env --exclude __pycache__ \
    -e "ssh -i ~/.ssh/id_ed25519" ./ ubuntu@141.253.101.226:PrixPC/
  ```
- **Lancer un récap à la main**, sans mention :
  ```bash
  ssh -i ~/.ssh/id_ed25519 ubuntu@141.253.101.226 \
    'cd ~/PrixPC && .venv/bin/python -m prixpc.main --moment soir --force --no-mention'
  ```
- **Envoyer un aperçu**, qui ne compte ni pour le matin ni pour le soir, n'enregistre rien et n'envoie pas de mention :
  ```bash
  ssh -i ~/.ssh/id_ed25519 ubuntu@141.253.101.226 'cd ~/PrixPC && .venv/bin/python -m prixpc.main --preview'
  ```
- **Pages du récap (boutons ◀ ▶)** : un petit bot, `python -m prixpc.pager`, tourne en continu comme service **utilisateur** (il ne touche pas aux services système des autres projets). Il remet dans le message la page enregistrée par le récap (table `pages`, gardée 30 jours). S'il est arrêté, la page France reste affichée et seul le clic échoue.
  ```bash
  # installation (une fois)
  sudo loginctl enable-linger ubuntu
  mkdir -p ~/.config/systemd/user && cp ~/PrixPC/deploy/prixpc-pager.service ~/.config/systemd/user/
  systemctl --user daemon-reload && systemctl --user enable --now prixpc-pager
  # état et journal ; après un déploiement : systemctl --user restart prixpc-pager
  systemctl --user status prixpc-pager
  journalctl --user -u prixpc-pager -n 50
  ```
- **Dealabs bloque l'IP du serveur** par une vérification anti-robot (403 Cloudflare). Le script essaie à chaque passage, s'arrête au premier refus et l'indique dans le pied du message. Les prix des marchands ne sont pas concernés.

Avant le 11/10/2026, le projet tournait sur GitHub Actions. GitHub retardait les crons de plusieurs heures, au point de les faire tomber hors créneau. La branche `data` du repo garde l'historique de cette période.

## Sources écartées
- Materiel.net affiche les mêmes prix que LDLC (même groupe) et bloque l'IP au bout de quelques dizaines de requêtes. `--search` l'interroge encore.
- Idealo, Fnac et PCComponentes bloquent les requêtes automatiques. Dealabs les couvrirait en partie, mais il bloque l'IP du serveur. Depuis le serveur Oracle, les fiches Amazon.fr répondent et sont suivies ; la recherche Amazon reste bloquée.
- LeDénicheur est protégé par un défi Cloudflare.
- PCPartPicker charge ses prix en JavaScript et interdit le scraping.

Prix de lancement, pour mémoire : RX 9070 XT ≈ 699 €, RTX 5070 Ti ≥ 879 €, Ryzen 7 9800X3D 479 $.
