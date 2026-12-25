# Assemblage Therion du 24/12/2026

Sources : zips TopoDroid, projet Therion existant, `Dent de Crolles 260926.cav` (TopoCalc'R).
Aucun dessin n'a été touché. Les fichiers modifiés sont sauvegardés dans `Sauvegarde_assemblage_2026-12-24.zip`.

## Résultat

- 12 210 visées et 57,9 km dans l'assemblage (10 578 visées et 51,2 km avant). Les 2 Mathildes y comptent deux fois (184 m).
- Réseau principal d'un seul tenant : 55,2 km. P40, Bob Vouay et les Cartusiens y sont maintenant reliés.
- 206 `equate` ajoutés : 58 raccords entre séances, 127 repris de TopoCalc'R, 21 d'après les commentaires TopoDroid et la position.
- `Dent.thconfig` compile sans erreur (testé sans le MNT, avec Therion 6.2.0). Erreur moyenne de bouclage : 0,63 %.
- Écart avec TopoCalc'R sur 11 858 stations de même nom : 1,7 m en médiane, moins de 4,1 m pour 95 % d'entre elles (Horvath et repères GPS exclus, numérotation différente).

Chaque séance ajoutée a son fichier `.th`. Dans chaque `*-tot.th`, les ajouts sont en fin de fichier, sous « Assemblage du 24/12/2026 ». Le chiffre entre crochets est l'écart entre les deux stations avant raccord.

## Corrections faites dans l'existant

| Avant | Maintenant | Raison |
|---|---|---|
| G70.33.53.18 = Re1 (Réconciliation) | G70.33.53.18 = G70.33.53.18 | la rivière était décalée de 6,3 m |
| S76-16-57 = Me48-a10 (« a verifier ») | S76-16-57 = Me48-a9 | TopoCalc'R |
| G70.2 = 20-80 (Amalgame) | G70.2 = 20-81 | décalage d'une visée, 4,4 m |
| Me52-4a = Me56-9 | Me52-4a = Me44-6-9 | TopoCalc'R, et meilleure fermeture |
| C23-10-25 = GPS6MMM | C23-10-25 = trav13 | commentaire TopoDroid et TopoCalc'R |
| Gm17-12-4-4 = « Gm 47-3 » | Gm17-12-4-4 = Gm47-3 | faute de frappe |
| Mou12-6-1 = Mou12-6-1 (241131) | désactivé | la station n'existe pas dans 241131 |
| Eb51-a14 – Eb51-a15 (0,13 m) | renommée Eb51-a15a | visée erronée, remplacée par celle du 13/09/2026 |
| survey « Dent » dans `P40-tot.th` | survey « P40 » | évite Dent.Dent |

## À confirmer (lignes prêtes, en commentaire)

- Gi139-58 = G87.135 ou G87.136 ? (point haut du puits Chevalier)
- C38-44-4 = C38-22-22 ? (cairn du réseau supérieur)
- A55-1 = A63-6 ?
- G121-b1 = G116-3 ?
- G84.70.3 = G84.73 ?
- Gi139-10-6-1 = Gi139-10-2 ?
- Elle m'attendait : Ema38 = G87.139-2 ? (0,7 m d'écart dans TopoCalc'R)
- Bob Vouay V82, « carrefour Chevalier P36 » : station Chevalier non trouvée.

## À vérifier

- **Cartusiens – Guiers :** Ca73 = S76-16-36-21 vient de TopoCalc'R, mais le raccord absorbe 23 m (1,3 % sur 1 786 m).
- **Liaison ancienne Pulpite – Glaz** (Murphy, puits du Rasoir, 1,1 km) : absente de Therion. `Murphy_reconstruit.th` la reconstitue d'après les coordonnées compensées de TopoCalc'R, pas d'après les mesures d'origine. Elle est inactive : 3 lignes à décommenter dans `Dent-tot.th`.
- **Biboc (Caneton) :** azimuts et pentes arrondis, probablement estimés.
- **Puits des 2 Mathildes :** appelé deux fois (`Dent-tot.th` et `Glaz-tot.th`), donc compté double.
- Deux bouclages de TopoCalc'R reposent sur des visées fictives (S84-4-70, Me3-1-15a) et n'ont pas été repris.

## Estimation du dessin

Référence : le dessin d'Horvath, soit pour 100 m de plan 3 scraps, 57 lignes et 38 symboles, et pour 100 m de coupe 3 scraps, 37 lignes et 9 symboles.
Hypothèse moyenne : 15 min par scrap, 1 min 15 par ligne, 20 s par symbole. Ces temps sont supposés, pas mesurés.
La longueur en plan est la projection horizontale. Horvath, déjà dessinée, est exclue.

| Cavité | Développé (m) | En plan (m) | Scraps en plan | Plan (h) | Coupe (h) |
|---|---|---|---|---|---|
| Glaz | 28457 | 24578 | 743 | 525 | 430 |
| Guiers Mort | 9755 | 8711 | 263 | 185 | 150 |
| Chevalier-Annette | 6870 | 5743 | 174 | 125 | 105 |
| Therese | 2118 | 1249 | 38 | 25 | 30 |
| P40 | 1746 | 1404 | 42 | 30 | 25 |
| Pulpite | 1744 | 1312 | 40 | 30 | 25 |
| Sureau | 1665 | 1430 | 43 | 30 | 25 |
| Bob Vouay | 994 | 742 | 22 | 16 | 15 |
| Cartusiens | 912 | 562 | 17 | 12 | 14 |
| Glaz-Réconciliation | 880 | 841 | 25 | 18 | 13 |
| 13 petites cavités | 2102 | 1572 | 47 | 35 | 30 |
| **Total** | **57243** | **48144** | **1454** | **1050** | **850** |

| Scénario | Bas | Moyen | Haut |
|---|---|---|---|
| Plan entièrement redessiné | 650 h | 1 050 h | 1 450 h |
| Plan repris des croquis TopoDroid | 350 h | 500 h | 700 h |
| Coupe développée | 550 h | 850 h | 1 200 h |

Les croquis en plan existent presque partout ; les coupes sont presque toutes à créer.
