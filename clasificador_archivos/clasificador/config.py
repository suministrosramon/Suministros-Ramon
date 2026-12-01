"""Configuración del programa (se guarda en config.json junto al programa)."""
from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path

RAIZ_PROGRAMA = Path(__file__).resolve().parent.parent
RUTA_CONFIG = RAIZ_PROGRAMA / "config.json"
RUTA_CATALOGO = RAIZ_PROGRAMA / "catalogo.json"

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
    # Inteligencia artificial (Claude) opcional
    "usar_ia": False,
    "api_key": "",                    # vacío = usar variable de entorno ANTHROPIC_API_KEY
    "modelo_ia": "claude-opus-5-5",
    "esfuerzo_ia": "low",             # low | medium | high
}


def _detectar_tesseract() -> str:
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
    if not cfg.get("tesseract_cmd"):
        cfg["tesseract_cmd"] = _detectar_tesseract()
    return cfg


def guardar_config(cfg: dict) -> None:
    RUTA_CONFIG.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")


def clave_api(cfg: dict) -> str:
    return (cfg.get("api_key") or os.environ.get("ANTHROPIC_API_KEY", "")).strip()
