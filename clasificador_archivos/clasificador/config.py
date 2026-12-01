"""Configuración del programa (se guarda en config.json junto al programa)."""
from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path

CONGELADO = getattr(sys, "frozen", False)  # True cuando corre como programa instalado (.exe)

if CONGELADO:
    # Programa instalado: los archivos incluidos están junto al .exe y la configuración del
    # usuario se guarda en %APPDATA%\ClasificadorArchivos (siempre se puede escribir ahí).
    RAIZ_PROGRAMA = Path(sys.executable).resolve().parent
    RECURSOS = Path(getattr(sys, "_MEIPASS", RAIZ_PROGRAMA))
    DATOS_USUARIO = Path(os.environ.get("APPDATA") or Path.home()) / "ClasificadorArchivos"
else:
    RAIZ_PROGRAMA = Path(__file__).resolve().parent.parent
    RECURSOS = RAIZ_PROGRAMA
    DATOS_USUARIO = RAIZ_PROGRAMA

RUTA_CONFIG = DATOS_USUARIO / "config.json"
RUTA_CATALOGO = DATOS_USUARIO / "catalogo.json"

if CONGELADO and not RUTA_CATALOGO.exists():
    try:  # primera vez: copiar el catálogo incluido para que el usuario pueda editarlo
        DATOS_USUARIO.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(RECURSOS / "catalogo.json", RUTA_CATALOGO)
    except OSError:
        RUTA_CATALOGO = RECURSOS / "catalogo.json"

VALORES_POR_DEFECTO = {
    # OCR (lectura de texto dentro de imágenes)
    "tesseract_cmd": "",              # vacío = detectar automáticamente
    "idiomas_ocr": "spa+eng",
    "max_paginas_pdf": 15,            # páginas a leer por PDF
    # Videos
    "frames_video": 12,               # cuadros a revisar por video
    "max_frames_extraer": 20,         # cuadros a guardar al "Extraer imágenes" de un video
    # Contenido para adultos
    "umbral_adulto": 0.45,            # 0 a 1; más bajo = más estricto
    # Extracción de imágenes
    "tamano_min_imagen": 80,          # px; imágenes más pequeñas se ignoran (íconos)
    # Nombres
    "plantilla_nombre": "{marca}_{modelo}_{producto}_{tipo_documento}",
    # Archivos en línea
    "max_mb_nube": 300,               # archivos más grandes se clasifican solo por su nombre
    "carpeta_destino_nube": "Archivos clasificados",
    "ultima_cuenta": "",
    "correo_proveedor": "Correo de la empresa (otro servidor)",
    "correo_servidor": "",
    "correo_usuario": "",
    "correo_dias": 30,
    # Inteligencia artificial (Claude) opcional
    "usar_ia": False,
    "api_key": "",                    # vacío = usar variable de entorno ANTHROPIC_API_KEY
    "modelo_ia": "claude-opus-5-5",
    "esfuerzo_ia": "low",             # low | medium | high
}


def _detectar_tesseract() -> str:
    for base in (RAIZ_PROGRAMA, RECURSOS):  # Tesseract incluido en el instalador
        incluido = base / "Tesseract-OCR" / ("tesseract.exe" if sys.platform.startswith("win") else "tesseract")
        if incluido.is_file():
            return str(incluido)
    encontrado = shutil.which("tesseract")
    if encontrado:
        return encontrado
    if sys.platform.startswith("win"):
        candidatos = [
            r"C:\Program Files\Tesseract-OCR\tesseract.exe",
            r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
            os.path.expandvars(r"%LOCALAPPDATA%\Programs\Tesseract-OCR\tesseract.exe"),
            os.path.expandvars(r"%LOCALAPPDATA%\Tesseract-OCR\tesseract.exe"),
        ]
        for c in candidatos:
            if os.path.isfile(c):
                return c
    elif sys.platform == "darwin":
        for c in ("/opt/homebrew/bin/tesseract", "/usr/local/bin/tesseract"):
            if os.path.isfile(c):
                return c
    return ""


def cargar_config() -> dict:
    cfg = dict(VALORES_POR_DEFECTO)
    if RUTA_CONFIG.exists():
        try:
            cfg.update(json.loads(RUTA_CONFIG.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            pass
    if not cfg.get("tesseract_cmd") or not os.path.isfile(cfg["tesseract_cmd"]):
        cfg["tesseract_cmd"] = _detectar_tesseract()
    return cfg


def guardar_config(cfg: dict) -> None:
    RUTA_CONFIG.parent.mkdir(parents=True, exist_ok=True)
    RUTA_CONFIG.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")


def clave_api(cfg: dict) -> str:
    return (cfg.get("api_key") or os.environ.get("ANTHROPIC_API_KEY", "")).strip()
