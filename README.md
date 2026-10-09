# prix-pc

Chaque matin, le script relève le prix des composants de la config PC décrite dans `config.yaml` chez LDLC, TopAchat, Alternate et Rue du Commerce. Il garde l'historique et poste un récap sur Discord.

## Ce que contient le récap
- **Total de la config** : la somme du meilleur prix de chaque poste, comparée au budget. Il est accompagné des variations sur la veille, 7 jours et 30 jours, du plus bas suivi et d'une sparkline sur 30 jours.
- **Une ligne par poste** : le produit le moins cher du jour, le marchand (avec un lien), la variation sur la veille et le plus bas suivi.
- **Signaux** :
  - les baisses et les hausses notables (≥ 20 €, ou ≥ 5 % avec au moins 5 €) ;
  - les nouveaux plus bas ;
  - les produits en rupture partout.
- **Repère** : l'écart du total à son plus bas sur 30 jours, à partir de 7 jours d'historique. C'est un constat, pas une prédiction.
- **PC montés équivalents** : leur prix, pour comparer avec la config en pièces.
- **Bons plans Dealabs** des dernières 24 h qui citent un composant suivi.
- **Pied de message** : le nombre de fiches lues et les échecs par marchand. Si un marchand échoue tous les jours, il a changé son site ou bloque le script.

## Comment le prix est choisi
Un **poste** (CPU, GPU, etc.) contient des **produits équivalents**, par exemple une RTX 5070 Ti et une RX 9070 XT. Chaque produit a plusieurs **offres**, c'est-à-dire des URL de fiches chez différents marchands, éventuellement pour plusieurs modèles de la même puce.

Le prix d'un poste est celui de l'offre la moins chère **en stock**. Une offre en rupture est ignorée tant qu'une autre est disponible.

## Usage local
```bash
pip install -r requirements.txt
python -m prixpc.main --dry-run                       # relève et affiche le récap, sans rien envoyer ni enregistrer
python -m prixpc.main --check "https://www.ldlc.com/fiche/PB00664304.html"   # teste une fiche
python -m prixpc.main --search "RX 9070 XT" --must "9070 XT"                 # cherche chez les 5 marchands
python -m prixpc.main --search "PC Gamer 9800X3D" --no-filter                # garde les PC complets
python -m unittest discover -s tests -t .
```
Pour ajouter ou remplacer un composant, lance `--search`, copie les URL voulues dans `config.yaml`, puis vérifie avec `--dry-run`.

## Mise en ligne (GitHub Actions)
Le workflow `.github/workflows/prixpc.yml` tourne tous les jours à 06:17 UTC, soit 8 h 17 l'été et 7 h 17 l'hiver. Il se lance aussi à la main : onglet *Actions*, puis *prix-pc*, puis *Run workflow*.

Secrets du repo :

| Secret | Contenu |
|---|---|
| `DISCORD_BOT_TOKEN` + `DISCORD_CHANNEL_ID` | Le token du bot et l'ID du salon. On peut mettre `DISCORD_WEBHOOK_URL` à la place. |

La base SQLite est conservée sur la branche `data` et réécrite à chaque run. Un deuxième run le même jour remplace le relevé du jour au lieu de le doubler.

En local, les mêmes variables se mettent dans un fichier `.env` à la racine, ignoré par git.

## Sources écartées
- Materiel.net affiche les mêmes prix que LDLC, puisque c'est le même groupe, et bloque l'IP au bout de quelques dizaines de requêtes. `--search` l'interroge encore, mais il n'est plus suivi chaque jour.
- Amazon.fr, Idealo, Fnac et PCComponentes bloquent les requêtes automatiques.
- LeDénicheur protège ses pages par un défi Cloudflare.
- PCPartPicker charge ses prix en JavaScript et interdit le scraping.
