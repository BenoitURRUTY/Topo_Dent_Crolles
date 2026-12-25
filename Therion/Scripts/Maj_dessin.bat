@echo off
rem Glisser le .cav de TopoCalc'R sur ce fichier pour mettre a jour le plan et les coupes.
rem Il faut Therion, Python, numpy et shapely (pip install numpy shapely).
rem Un export SVG Plani du meme nom, a cote du .cav, ajoute les fleches d'eau et d'air.
rem Un .th2 retouche a la main n'est pas ecrase : la nouvelle version est ecrite a cote, en .nouveau.th2.
if "%~1"=="" (
  echo Glisse un fichier .cav sur ce fichier.
  pause
  exit /b 1
)
set "THERION=therion"
where therion >nul 2>nul || set "THERION=C:\Program Files\Therion\therion.exe"
cd /d "%~dp0.."
set "SQL=Outputs\Dent_stations.sql"
if exist %SQL% del %SQL%
rem Positions des stations : petit fichier provisoire, pour ne pas recalculer tout Dent.thconfig
(
  echo encoding utf-8
  echo source ../Dent-tot.th
  echo export database -fmt sql -o Dent_stations.sql
) > Outputs\stations.tmp
pushd Outputs
"%THERION%" stations.tmp
del stations.tmp
popd
if not exist %SQL% goto erreur
set "CONV=%TEMP%\dent_conversion"
if exist "%CONV%" rd /s /q "%CONV%"
mkdir "%CONV%"
set "SVG="
if exist "%~dpn1.svg" set SVG=--svg "%~dpn1.svg"
echo.
echo Plan (environ 5 minutes)
python Scripts\topocalcr2therion.py "%~1" -o "%CONV%\plan" --projet Dent-tot.th --sql %SQL% --dessin-seul %SVG% --nom Glaz_2=Amalgame --nom Glaz_3=Elle_mattendait --nom Glaz_4=Reconciliation
if errorlevel 1 goto erreur
echo.
echo Coupe projetee
python Scripts\coupes_therion.py projetee --sql %SQL% --azimut 90 --sans Horvath --cav "%~1" -o "%CONV%\projetee"
if errorlevel 1 goto erreur
echo.
echo Itineraires
call :itineraire Pq0 G0 Auto_P40-Glaz "%~1" || goto erreur
call :itineraire G0 Gm0 Auto_Glaz-Guiers_Mort "%~1" || goto erreur
call :itineraire G0 C0 Auto_Glaz-Chevalier "%~1" || goto erreur
call :itineraire T0 Gm0 Auto_Therese-Guiers_Mort "%~1" || goto erreur
echo.
echo Coupes developpees dessinees
rem Les numeros suivent l'ordre des coupes dans le .cav : a verifier dans la liste affichee si une coupe est ajoutee.
rem Une seule coupe par cavite. La coupe 1 du Glaz est contenue dans la coupe 2.
python Scripts\coupes_therion.py dessinee "%~1" --sql %SQL% -o "%CONV%\coupes" --nom 1= --nom 2=Glaz_G34 --nom 3=Sureau --nom 4=Galois --nom 5=Frigo --nom 6=GSM1 --nom 7=Belvedere
if errorlevel 1 goto erreur
echo.
echo Rangement dans les cavites
python Scripts\ranger_dessin.py --plan "%CONV%\plan" --projetee "%CONV%\projetee" --itineraires "%CONV%\itineraires" --coupes "%CONV%\coupes"
if errorlevel 1 goto erreur
echo.
echo Termine. Compiler Dent.thconfig, ou le .thconfig d'une cavite.
pause
exit /b 0
:itineraire
python Scripts\coupes_therion.py itineraire --sql %SQL% --de %1 --a %2 --nom %3 --cav "%~4" -o "%CONV%\itineraires"
exit /b %errorlevel%
:erreur
echo.
echo Arret sur une erreur, voir ci-dessus. Rien n'a ete range dans le projet.
pause
exit /b 1
