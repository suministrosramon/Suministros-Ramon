@echo off
chcp 65001 >nul
title Instalador - Clasificador de Archivos
cd /d "%~dp0"
echo.
echo === Instalando el Clasificador de Archivos ===
echo.
where py >nul 2>nul
if %errorlevel%==0 (set PY=py -3) else (set PY=python)
%PY% --version >nul 2>nul
if errorlevel 1 (
  echo No se encontro Python. Instalelo desde https://www.python.org/downloads/
  echo IMPORTANTE: marque la casilla "Add python.exe to PATH" al instalar.
  pause
  exit /b 1
)
if not exist ".venv" %PY% -m venv .venv
call ".venv\Scripts\activate.bat"
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
if errorlevel 1 (
  echo Hubo un error instalando las dependencias.
  pause
  exit /b 1
)
echo.
if exist "C:\Program Files\Tesseract-OCR\tesseract.exe" (
  echo Tesseract OCR ya esta instalado.
) else (
  echo Instalando Tesseract OCR para leer el texto de las imagenes...
  winget install -e --id UB-Mannheim.TesseractOCR --accept-package-agreements --accept-source-agreements
  if errorlevel 1 echo No se pudo instalar automaticamente. Descarguelo de https://github.com/UB-Mannheim/tesseract/wiki
)
echo.
echo Instalacion terminada. Abra el programa con "iniciar.bat".
pause
