@echo off
rem Glisser le .cav de TopoCalc'R sur ce fichier pour recalculer les coupes.
rem Il faut Therion, Python, numpy et shapely (pip install numpy shapely).
cd /d "%~dp0"
if "%~1"=="" (
  echo Glisse un fichier .cav sur ce fichier.
  pause
  exit /b 1
)
set "THERION=therion"
where therion >nul 2>nul || set "THERION=C:\Program Files\Therion\therion.exe"
set "SQL=Outputs\Dent_stations.sql"
"%THERION%" Dent_stations.thconfig
if errorlevel 1 goto erreur
python Scripts\coupes_therion.py projetee --projet Dent-tot.th --sql %SQL% --azimut 90 --sans Horvath --cav "%~1" -o Coupe_projetee
if errorlevel 1 goto erreur
call :itineraire Pq0 G0 Auto_P40-Glaz "%~1" || goto erreur
call :itineraire G0 Gm0 Auto_Glaz-Guiers_Mort "%~1" || goto erreur
call :itineraire G0 C0 Auto_Glaz-Chevalier "%~1" || goto erreur
call :itineraire T0 Gm0 Auto_Therese-Guiers_Mort "%~1" || goto erreur
rem Les numeros suivent l'ordre des coupes dans le .cav : a verifier dans la liste affichee si une coupe est ajoutee.
python Scripts\coupes_therion.py dessinee "%~1" -o Coupes_developpees --nom 1=Glaz_G34_1 --nom 2=Glaz_G34_2 --nom 3=Sureau --nom 4=Galois --nom 5=Frigo --nom 6=GSM1 --nom 7=Belvedere
if errorlevel 1 goto erreur
echo.
echo Termine. Compiler Dent-tot_coupe_90.thconfig ou un .thconfig de Coupes_developpees.
pause
exit /b 0
:itineraire
python Scripts\coupes_therion.py itineraire --sql %SQL% --de %1 --a %2 --nom %3 --cav "%~4" -o Coupes_developpees
exit /b %errorlevel%
:erreur
echo.
echo Arret sur une erreur, voir ci-dessus.
pause
exit /b 1
