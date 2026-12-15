# Échiquier Toolkit

**Boîte à outils d'analyse et de simulation pour *Échiquier: Theaters of Operations*, wargame moderne aéronaval et terrestre.**

[![CI](https://github.com/kazkaz2900/echiquier-toolkit/actions/workflows/ci.yml/badge.svg)](https://github.com/kazkaz2900/echiquier-toolkit/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.9%E2%80%933.13-blue)
![Dépendances](https://img.shields.io/badge/d%C3%A9pendances-aucune-brightgreen)
[![Licence : MIT](https://img.shields.io/badge/licence-MIT-green)](LICENSE)

**Le jeu :** [Échiquier: Theaters of Operations sur itch.io](https://kazkaz2900.itch.io/echiquier-theaters-of-operations)

*[English version](README.md)*

Le toolkit porte en Python le modèle de combat du jeu. Il couvre :

* les capteurs : radar, MGE, IRST et sonar ;
* le brouillage, les domaines de tir, l'énergie des missiles et la Pk ;
* la lutte contre les avaries ;
* les batteries des sous-marins.

Il ajoute aussi des outils que le jeu n'a pas :

* une base d'équipements interrogeable ;
* des calculateurs de portée ;
* des simulateurs Monte-Carlo de raids de missiles et de combat aérien au-delà de la portée visuelle ;
* un vrai solveur d'analyse du mouvement de la cible (TMA) sur relèvements seuls ;
* des comptes rendus d'engagement tirés de vos sauvegardes.

Des tests de parité exécutent le propre code JavaScript du jeu. Ils vérifient que le portage donne les
mêmes résultats, jusqu'à la même suite de tirages aléatoires.

## Fonctions

| Module | Rôle |
|---|---|
| `echiquier.db` | Base de 78 plateformes, 91 armes et 101 capteurs, avec les noms anglais et français. La recherche propose des clés proches en cas de faute de frappe. Elle donne aussi des valeurs dérivées : rayon d'action, autonomie, canaux de conduite de tir, configurations d'emport. |
| `echiquier.sensors` | Portage de `detectOne` : radar (horizon, vue plongeante, fouillis de mer, furtivité), brouillage d'accompagnement et d'autoprotection (distance de brûlage), MGE, visuel, IRST, MAD, sonar passif et actif (couche thermique, bruit ambiant, cavitation, zones de convergence, contre-détection). Comprend aussi des calculateurs de portée déterministes. |
| `echiquier.engagement` | Domaine de tir (aspect, altitude, doctrine), règles de guidage, choix de l'arme, taille des salves, énergie des missiles, détail de la Pk, contre-mesures, lutte contre les avaries. |
| `echiquier.salvo` | Raids antinavires en Monte-Carlo contre un groupe naval à défense aérienne étagée : vagues multi-axes, formations, EMCON, saturation des canaux de conduite de tir, leurres, avaries. Résultats avec intervalles de Wilson à 95 %. |
| `echiquier.bvr` | Combat au-delà de la portée visuelle entre deux patrouilles : guet aérien et brouilleur en soutien, EMCON avec désignation par MGE, ROE, manœuvres crank, drag et beam, énergie des missiles. |
| `echiquier.tma` | Analyse du mouvement de la cible sur relèvements seuls : maximum de vraisemblance par Levenberg-Marquardt avec covariance, recoupement, distance d'Ekelund, et le modèle simplifié du jeu pour comparaison. |
| `echiquier.subs` | Batterie des sous-marins diesel : autonomie, vitesse de distance maximale, temps au schnorchel, taux d'indiscrétion. |
| `echiquier.savefile` | Lecture des sauvegardes `.echiquier` : compte rendu en Markdown ou JSON, bilan, pertes, munitions consommées, comparaison de deux sauvegardes, tableau des unités en CSV. |

Les équations sont détaillées (en anglais) dans [docs/models.md](docs/models.md). La base est consultable
dans [docs/database/](docs/database/README.md).

## Installation

Il faut Python 3.9 ou plus récent. Aucune dépendance.

```bash
pip install git+https://github.com/kazkaz2900/echiquier-toolkit
```

Ou, depuis un clone :

```bash
git clone https://github.com/kazkaz2900/echiquier-toolkit && cd echiquier-toolkit
pip install -e .
python -m unittest discover -s tests -t .
```

## Exemples

```bash
echiquier db show RAFALE-M                                   # fiche d'une plateforme
echiquier db compare METEOR AIM-120D R-77-1
echiquier radar --target HARPOON                             # missile rasant : limité par l'horizon
echiquier radar --target SU-35S --jam-distance 40 --spj      # brouillage
echiquier sonar --observer FREMM --target KILO --speed 6
echiquier sonar --target VIRGINIA --speed 25                 # cavitation : zones de convergence
echiquier envelope METEOR                                    # portée de tir selon l'aspect et l'altitude
echiquier pk AIM-120D --target SU-35S
echiquier ssk                                                # batterie d'un sous-marin diesel
echiquier salvo --ships DDG51,FREMM,FREMM --raid P800:8 --raid 3M54:8::90 --runs 500
echiquier salvo --ships STEREG --raid HARPOON:8 --runs 1 --trace
echiquier bvr --blue RAFALE-M:2 --red SU-35S:2 --blue-support E-2D --runs 300
echiquier tma                                                # démonstration TMA
echiquier aar examples/sample.echiquier                      # compte rendu d'une sauvegarde
```

Ajoutez `--lang fr` pour les noms français, `-f csv|json|md` pour changer de format, `--json` pour les
simulations. La référence complète est dans [docs/cli.md](docs/cli.md).

## Fidélité au jeu

`tools/gen_parity.sh` charge les fichiers `util.js`, `db.js` et `sim.js` du jeu dans JavaScriptCore (fourni
avec macOS) ou Node.js. Il enregistre des résultats de référence dans `tests/fixtures/parity.json`.

`tests/test_parity.py` compare le portage Python à ces résultats :

* la géodésie ;
* le générateur aléatoire, bit à bit ;
* la physique de 46 plateformes ;
* 1 590 domaines de tir ;
* 32 probabilités de destruction ;
* 53 séquences de détection de 40 balayages chacune, avec les mêmes graines.

## Limites

* Le toolkit ne contient ni le jeu ni ses ressources : carte, modèles 3D, scénarios, campagne, interface.
  Pour jouer, il faut [le jeu lui-même](https://kazkaz2900.itch.io/echiquier-theaters-of-operations).
* Les valeurs de la base et les règles sont celles du jeu. Elles sont équilibrées pour le jeu, issues de
  sources ouvertes et simplifiées : ce ne sont **pas** des performances réelles.
* Les simulateurs Monte-Carlo appliquent les règles du jeu dans un monde réduit : mer plate, pas de relief,
  un seul engagement. Ils servent à comparer des options, pas à prédire des engagements réels.

## Licence

[MIT](LICENSE). Le jeu *Échiquier: Theaters of Operations* lui-même n'est pas couvert par cette licence.
