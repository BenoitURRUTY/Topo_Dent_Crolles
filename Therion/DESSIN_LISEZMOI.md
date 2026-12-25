# Dessin en plan converti (24/12/2026, version 2.1)

Rien n'a été modifié dans `Dent-tot.th`, `Dent.thconfig` ni `Data/`.

## Contenu

- `Dessin_TopoCalcR/` : dessin de « Dent de Crolles 260926.cav », un `.th2` par cavité (24 fichiers, 987 scraps).
- `Dessin_TopoDroid/` : croquis TopoDroid des séances absentes du .cav (Glaz 03/10 au 14/11/2026, Guiers Mort 21/11/2026), 17 scraps.
- `Dent-tot_dessin.th` et `Dent-tot_dessin.thconfig` : copie de `Dent-tot.th` avec le dessin, et son export.
- `Outputs/Dessin_apercu_1-1000.pdf` : aperçu dessiné à partir de l'export SIG de Therion (ce n'est pas le PDF de Therion).
- `Scripts/topocalcr2therion.py`, `Maj_dessin_TopoCalcR.bat`, `Dent_stations.thconfig` : mise à jour en une fois.

## Règles de découpage

- Les parois sont appariées par couleur TopoCalc'R : une couleur correspond à un étage.
- Un scrap contient 40 stations au plus. Il est coupé dans une section étroite, à un puits, à un changement d'étage ou à une superposition.
- Chaque scrap a un seul contour extérieur. Les piliers sont des parois `-outline in`.
- Les raccords ajoutés sont des `line wall -subtype invisible`. Les parois qui ne bordent pas le scrap sont en `-outline none`.
- La map `M-TopoCalcR` empile les scraps de haut en bas, avec un `break` là où ils se superposent.

## Contours corrigés (version 2.1)

- Un pilier qui touchait une paroi en un point est écarté de 2 à 8 cm.
- Le lissage est réduit là où il faisait se croiser les parois.
- Les raccords entre lignes de paroi sont décalés de 5 à 20 cm quand MetaPost se trompait en comptant les tours du contour.
- Reste avec Therion 6.2 : 2 « invalid scrap outline » (Sureau-19 et Sureau-23) et une vingtaine de « scrap outline intersects itself ».
- Quatre scraps ont été repris un par un (Glaz-67, Glaz-124, Glaz-361, Sureau-19). Avec un nouveau `.cav`, le script ne refait pas ces quatre reprises.

## Compiler

Compiler `Dent-tot_dessin.thconfig` (compter 8 min ou plus). Le `.lox` est la partie la plus longue.
Pour une seule cavité, remplacer la ligne `select` : par exemple `select M-P40@Dent`.

## Mettre à jour avec un nouveau .cav

Glisser le `.cav` sur `Maj_dessin_TopoCalcR.bat`. Il faut Python avec numpy et shapely (`pip install numpy shapely`).
Un export SVG « Plani » du même nom, posé à côté du `.cav`, ajoute les flèches d'eau et d'air.
Un `.th2` retouché à la main n'est pas écrasé : la nouvelle version est écrite à côté en `.nouveau.th2`.

## À reprendre

- 11 % du cheminement dessiné n'est pas rempli : parois manquantes ou trop ouvertes pour savoir où est le vide.
- Morceaux de traits non placés : Pulpite 150 (surtout Murphy, désactivé dans `Dent-tot.th`), Guiers Mort 21, Chevalier 15, A4 6, autres cavités 5.
- Coupes non converties.
