@echo off
rem Glisser le .cav de TopoCalc'R sur ce fichier pour mettre a jour Dessin_TopoCalcR.
rem Il faut Therion, Python, numpy et shapely (pip install numpy shapely).
rem Un export SVG Plani du meme nom, a cote du .cav, ajoute les fleches d'eau et d'air.
cd /d "%~dp0"
if "%~1"=="" (
  echo Glisse un fichier .cav sur ce fichier.
  pause
  exit /b 1
)
set "SVG="
if exist "%~dpn1.svg" set SVG=--svg "%~dpn1.svg"
set "THERION=therion"
where therion >nul 2>nul || set "THERION=C:\Program Files\Therion\therion.exe"
"%THERION%" Dent_stations.thconfig
if errorlevel 1 goto erreur
python Scripts\topocalcr2therion.py "%~1" -o Dessin_TopoCalcR --projet Dent-tot.th --sql Outputs\Dent_stations.sql %SVG% --avec Dessin_TopoDroid/dessin.th=M-TopoDroid --nom Glaz_2=Amalgame --nom Glaz_3=Elle_mattendait --nom Glaz_4=Reconciliation --nom Bob_Bouay=Bob_Vouay --nom Av-Seyssins=Seyssins
if errorlevel 1 goto erreur
echo.
echo Termine. Ouvrir ou compiler Dent-tot_dessin.thconfig.
pause
exit /b 0
:erreur
echo.
echo Arret sur une erreur, voir ci-dessus.
pause
exit /b 1
