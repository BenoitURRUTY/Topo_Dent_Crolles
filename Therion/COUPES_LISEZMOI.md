# Coupes (24/12/2026)

Rien n'a été modifié dans `Dent-tot.th`, `Dent.thconfig`, `Data/` ni dans le dessin en plan.

## Contenu

- `Dent-tot_coupe_90.thconfig` et `Coupe_projetee/` : coupe projetée du réseau, regard vers l'est (nord à gauche). 11 921 visées, 719 scraps de 40 stations au plus. Horvath, trop loin du reste, n'y est pas.
- `Coupes_developpees/` : un `.th`, un `.th2` et un `.thconfig` par coupe, chacune compilable seule.
- `Outputs/Coupes_apercu.pdf` : aperçu des 14 coupes, dessiné à partir de l'export SIG de Therion (ce n'est pas le PDF de Therion).
- `Scripts/coupes_therion.py` et `Maj_coupes.bat` : mise à jour.

## D'où vient chaque coupe

| Coupe | Origine | À savoir |
|---|---|---|
| Projetée | visées et habillage | silhouettes calculées : hauteur et encombrement des galeries, pas un dessin |
| `Auto_...` (4 itinéraires) | plus court chemin entre deux entrées | mêmes silhouettes, tout est déroulé vers la droite |
| Traversee_Pulpite-Glaz | dessin TopoCalc'R, « Pulpite Glaz - coupe traversée 240209 bis.Cav » | 85 % des galeries fermées |
| Glaz_G34_1, Glaz_G34_2 | dessin TopoCalc'R, .cav du 26/09/2026 | 58 et 62 % ; traits emmêlés en tête de puits |
| Chevalier_Puits_Edmond | dessin TopoCalc'R, « Coupe Edmond 230819-part.cav » | 82 % ; puits parallèles superposés |
| Sureau, Galois, Belvedere, Frigo, GSM1 | dessin TopoCalc'R, .cav du 26/09/2026 | 89 à 100 % |

## Limite des coupes dessinées

Le sens gauche ou droite de chaque visée n'a pas été trouvé dans le `.cav`. Il est déduit de la continuité des traits.
Une coupe peut donc être en miroir, et quelques visées repliées du mauvais côté.
Pour corriger : changer `extend left` / `extend right` dans le `.th`, puis reprendre le `.th2`.
Quand un trait saute de plus de 10 m en changeant de visée, il est coupé.

## Mettre à jour

Glisser le `.cav` sur `Maj_coupes.bat`. Il recalcule la projetée, les quatre itinéraires et les sept coupes du `.cav` principal.
Un `.th2` retouché à la main n'est pas écrasé : la nouvelle version est écrite à côté en `.nouveau.th2`.

Autre direction de regard :
`python Scripts\coupes_therion.py projetee --projet Dent-tot.th --sql Outputs\Dent_stations.sql --azimut 17 --sans Horvath -o Coupe_projetee`

Autre itinéraire (`--par` impose un passage) :
`python Scripts\coupes_therion.py itineraire --sql Outputs\Dent_stations.sql --de T0 --a G0 --nom Therese-Glaz -o Coupes_developpees`
