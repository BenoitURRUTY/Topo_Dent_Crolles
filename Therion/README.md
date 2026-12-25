# Base de données topographiques du système karstique de la Dent de Crolles (38, France)


## Overview

Ce dépôt contient les données topographiques et les dessins associés des cavités de la Dent de Crolles



## Description

Ce dépôt sauvegarde les données topographiques et de dessin. Ces fichiers sont pour le logiciel Therion.

## Organisation

- `Dent.thconfig` : le seul fichier à compiler pour le réseau. Il sort le plan, la coupe projetée, le modèle 3D, le KML et la base SQL.
- `Dent-tot.th` : appel des cavités et jonctions entre elles. `Dent-maps.th` : cartes du réseau.
- `Data/<cavité>/` : une cavité, compilable seule avec son `.thconfig`
	- `X-tot.th`, `X-maps.th` : séances, raccords, dessins et cartes (`MP-X-plan-tot`, `MC-X-coupe-tot`)
	- `data/` : séances `.th`, plan `X-plan.th2` (scraps `SP-X-n`), coupe développée `X-coupe.th2` (scraps `SC-X-n`) et `X-coupe_extend.th`, le sens des visées de cette coupe
- `Data/Itineraires/` : développées à cheval sur plusieurs cavités (P40 - Glaz, Glaz - Guiers Mort, Glaz - Chevalier, Thérèse - Guiers Mort, Pulpite - Glaz). Leurs visées sont recopiées du réseau, donc elles ne sont pas appelées par `Dent-tot.th`.
- `Data/Dent-coupe_elevation.th2` : coupe projetée du réseau, silhouettes calculées.
- `Scripts/` : mise à jour du dessin. `Sauvegardes/` : états antérieurs.

Deux cartes du plan général sont dans `Dent-maps.th` : `MP-Dent-plan-etages`, où les galeries sont empilées dans l'ordre des altitudes, et `MP-Dent-plan-tot`, une cavité après l'autre.

## Mettre à jour le dessin depuis TopoCalc'R

Glisser le `.cav` sur `Scripts/Maj_dessin.bat`. Un `.th2` ou un `-maps.th` retouché à la main n'est pas écrasé : la nouvelle version est écrite à côté, en `.nouveau`.

Quand les séances d'octobre et novembre 2026 seront dessinées dans TopoCalc'R, retirer les croquis TopoDroid avec `python Scripts/ranger_dessin.py --sans-croquis`.

## Licence

- L'ensemble de ces données est publié sous la licence libre Creative Commons Attribution-ShareAlike-NonCommercial (Attribution, partage à l'identique et non commerciale) :

	http://creativecommons.org/licenses/by-nc-sa/4.0/

## Remerciement

Merci à Alain Maurice et à l'ensemble des motivés pour réaliser cette nouvelle topograhie.

## Auteur de la base de données

Benoît Urruty 

## Contact

[b.urruty77@gmail.com](b.urruty77@gmail.com )
