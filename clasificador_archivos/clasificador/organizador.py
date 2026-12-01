"""Renombrar, clasificar en carpetas, deshacer y reportes."""
from __future__ import annotations

import csv
import json
import re
import shutil
import unicodedata
from datetime import datetime
from pathlib import Path

from .analizador import (CATEGORIA_ADULTO, CATEGORIA_PERSONAL, CATEGORIA_REVISAR,
                         CATEGORIA_TRABAJO, Resultado)

MODOS = {
    "marca": "Por marca",
    "producto": "Por tipo de producto",
    "tipo": "Por tipo de imagen / documento",
}
CARPETA_ADULTO = "Contenido para adultos (revisar)"
CARPETA_REVISAR = "Revisar manualmente"
CARPETA_EXTRAIDAS = "Imágenes extraídas"
CARPETA_REGISTRO = "_registro"
CARPETA_DUPLICADOS = "Duplicados"

_INVALIDOS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVADOS = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}


def limpiar(texto: str, max_len: int = 60) -> str:
    """Texto seguro para nombres de archivo/carpeta en Windows, Mac y Linux."""
    texto = unicodedata.normalize("NFC", str(texto or ""))
    texto = _INVALIDOS.sub("-", texto)
    texto = re.sub(r"\s+", " ", texto).strip(" .-_")
    texto = texto[:max_len].rstrip(" .-_")
    if texto.upper() in _RESERVADOS:
        texto = f"_{texto}"
    return texto


def _parte_nombre(texto: str) -> str:
    return limpiar(texto).replace(" ", "-")


def nombre_sugerido(r: Resultado, plantilla: str) -> str:
    """Nombre nuevo (con extensión). Ej.: 3M_6200_Proteccion-respiratoria_Ficha-tecnica.pdf"""
    if r.categoria in (CATEGORIA_PERSONAL, CATEGORIA_ADULTO, CATEGORIA_REVISAR) and not r.marca:
        base = f"{r.categoria}_{r.fecha or 'sin-fecha'}_{Path(r.nombre).stem}"
        return limpiar(base, 120) + r.extension
    valores = {
        "marca": r.marca, "modelo": r.modelo, "producto": r.producto,
        "tipo_documento": r.tipo_documento, "tipo_imagen": r.tipo_imagen,
        "categoria": r.categoria, "fecha": r.fecha, "descripcion": r.descripcion,
        "original": Path(r.nombre).stem,
    }
    partes = []
    for campo in re.findall(r"\{(\w+)\}", plantilla):
        valor = _parte_nombre(valores.get(campo, ""))
        if valor and valor.lower() not in (p.lower() for p in partes):
            partes.append(valor)
    if not r.marca and not r.modelo:
        partes.append(_parte_nombre(Path(r.nombre).stem))  # conservar el nombre original como referencia
    base = "_".join(p for p in partes if p) or Path(r.nombre).stem
    return limpiar(base, 120) + r.extension


def carpeta_relativa(r: Resultado, modo: str) -> Path:
    """Subcarpeta (dentro de la carpeta principal) donde va el archivo."""
    if r.categoria == CATEGORIA_ADULTO:
        return Path(CARPETA_ADULTO)
    if r.categoria == CATEGORIA_REVISAR:
        return Path(CARPETA_REVISAR)
    if r.categoria == CATEGORIA_PERSONAL:
        sub = {"Video": "Videos", "Captura de pantalla": "Capturas de pantalla"}.get(r.tipo_imagen)
        if not sub:
            sub = "Fotos" if r.tipo_archivo == "Imagen" else "Documentos"
        mes = (r.fecha or "")[:7] or "Sin fecha"
        return Path("Personal") / sub / mes
    if r.categoria == CATEGORIA_TRABAJO:
        marca = limpiar(r.marca) or "Sin marca"
        producto = limpiar(r.producto) or "Otros productos"
        tipo = limpiar(r.tipo_documento or r.tipo_imagen or r.tipo_archivo) or "Otros"
        if modo == "producto":
            return Path("Trabajo") / producto / marca
        if modo == "tipo":
            return Path("Trabajo") / tipo / marca
        destino = Path("Trabajo") / marca
        if r.modelo:
            destino /= limpiar(r.modelo)
        return destino / tipo
    return Path("Sin clasificar") / (r.tipo_archivo or "Otros")


def ruta_libre(ruta: Path) -> Path:
    """Si ya existe un archivo con ese nombre, agrega (2), (3)..."""
    if not ruta.exists():
        return ruta
    n = 2
    while True:
        candidata = ruta.with_name(f"{ruta.stem} ({n}){ruta.suffix}")
        if not candidata.exists():
            return candidata
        n += 1


def _guardar_registro(destino: Path, tipo: str, operaciones: list) -> Path | None:
    if not operaciones:
        return None
    carpeta = destino / CARPETA_REGISTRO
    carpeta.mkdir(parents=True, exist_ok=True)
    ruta = carpeta / f"{tipo}_{datetime.now():%Y%m%d_%H%M%S}.json"
    ruta.write_text(json.dumps({"tipo": tipo, "fecha": datetime.now().isoformat(timespec="seconds"),
                                "operaciones": operaciones}, indent=1, ensure_ascii=False),
                    encoding="utf-8")
    return ruta


def clasificar(resultados: list[Resultado], destino, modo: str = "marca", mover: bool = False,
               renombrar: bool = True, separar_duplicados: bool = True, progreso=None) -> dict:
    """Copia o mueve cada archivo a su carpeta dentro de `destino`."""
    destino = Path(destino)
    destino.mkdir(parents=True, exist_ok=True)
    operaciones, errores, vistos = [], [], {}
    for i, r in enumerate(resultados):
        if progreso:
            progreso(i, len(resultados), r.nombre)
        origen = Path(r.ruta)
        if not origen.exists():
            errores.append(f"{r.nombre}: ya no existe")
            continue
        sub = carpeta_relativa(r, modo)
        if separar_duplicados and r.huella and r.huella in vistos:
            sub = Path(CARPETA_DUPLICADOS)
            r.notas.append(f"Duplicado de {vistos[r.huella]}")
        elif r.huella:
            vistos[r.huella] = r.nombre
        nombre = (r.nuevo_nombre or r.nombre) if renombrar else r.nombre
        final = ruta_libre(destino / sub / limpiar(nombre, 150))
        try:
            final.parent.mkdir(parents=True, exist_ok=True)
            if mover:
                shutil.move(str(origen), str(final))
            else:
                shutil.copy2(str(origen), str(final))
            operaciones.append({"origen": str(origen), "destino": str(final), "accion": "mover" if mover else "copiar"})
            if mover:
                r.ruta, r.nombre = str(final), final.name
        except OSError as e:
            errores.append(f"{r.nombre}: {e}")
    registro = _guardar_registro(destino, "clasificacion", operaciones)
    return {"hechos": len(operaciones), "errores": errores, "registro": str(registro or "")}


def renombrar_en_su_lugar(resultados: list[Resultado], carpeta_registro, progreso=None) -> dict:
    """Renombra cada archivo en la misma carpeta donde está (opción independiente)."""
    operaciones, errores = [], []
    for i, r in enumerate(resultados):
        if progreso:
            progreso(i, len(resultados), r.nombre)
        origen = Path(r.ruta)
        nuevo = limpiar(r.nuevo_nombre or "", 150)
        if not nuevo or nuevo == origen.name or not origen.exists():
            continue
        if nuevo.lower() == origen.name.lower():
            final = origen.with_name(nuevo)  # solo cambian mayúsculas/minúsculas
        else:
            final = ruta_libre(origen.with_name(nuevo))
        try:
            origen.rename(final)
            operaciones.append({"origen": str(origen), "destino": str(final), "accion": "renombrar"})
            r.ruta, r.nombre = str(final), final.name
        except OSError as e:
            errores.append(f"{r.nombre}: {e}")
    registro = _guardar_registro(Path(carpeta_registro), "renombrado", operaciones)
    return {"hechos": len(operaciones), "errores": errores, "registro": str(registro or "")}


def deshacer(ruta_registro) -> dict:
    """Revierte una clasificación (borra copias / regresa archivos movidos) o un renombrado."""
    datos = json.loads(Path(ruta_registro).read_text(encoding="utf-8"))
    hechos, errores = 0, []
    for op in reversed(datos.get("operaciones", [])):
        origen, destino = Path(op["origen"]), Path(op["destino"])
        try:
            if op["accion"] in ("copiar", "extraer"):  # el original sigue en su lugar: borrar la copia
                if destino.exists():
                    destino.unlink()
                    hechos += 1
            elif op["accion"] in ("mover", "renombrar"):
                if destino.exists() and str(origen).lower() == str(destino).lower():
                    destino.rename(origen)  # solo cambió mayúsculas/minúsculas
                    hechos += 1
                elif destino.exists() and not origen.exists():
                    origen.parent.mkdir(parents=True, exist_ok=True)
                    shutil.move(str(destino), str(origen))
                    hechos += 1
        except OSError as e:
            errores.append(f"{destino.name}: {e}")
    # quitar carpetas que quedaron vacías
    for op in datos.get("operaciones", []):
        carpeta = Path(op["destino"]).parent
        for _ in range(4):
            try:
                carpeta.rmdir()
            except OSError:
                break
            carpeta = carpeta.parent
    Path(ruta_registro).rename(Path(ruta_registro).with_suffix(".deshecho"))
    return {"hechos": hechos, "errores": errores}


def ultimo_registro(destino) -> Path | None:
    carpeta = Path(destino) / CARPETA_REGISTRO
    if not carpeta.exists():
        return None
    registros = sorted(carpeta.glob("*.json"), key=lambda p: p.stat().st_mtime)
    return registros[-1] if registros else None


COLUMNAS_REPORTE = ["nombre", "nuevo_nombre", "categoria", "tipo_archivo", "tipo_imagen", "tipo_documento",
                    "marca", "modelo", "producto", "descripcion", "confianza", "puntaje_adulto", "rostros",
                    "fecha", "metodo", "ruta", "error", "notas"]


def exportar_reporte(resultados: list[Resultado], ruta_csv) -> Path:
    ruta_csv = Path(ruta_csv)
    ruta_csv.parent.mkdir(parents=True, exist_ok=True)
    with open(ruta_csv, "w", newline="", encoding="utf-8-sig") as f:  # utf-8-sig: Excel abre bien los acentos
        w = csv.DictWriter(f, fieldnames=COLUMNAS_REPORTE, extrasaction="ignore")
        w.writeheader()
        for r in resultados:
            w.writerow(r.a_dict())
    return ruta_csv
