"""Renombrar, clasificar en carpetas (en la computadora o en la nube), archivos repetidos, deshacer y reportes."""
from __future__ import annotations

import csv
import json
import os
import re
import unicodedata
from datetime import datetime
from pathlib import Path

from . import duplicados
from .almacen import AlmacenLocal, almacen_de
from .analizador import (CATEGORIA_ADULTO, CATEGORIA_PERSONAL, CATEGORIA_REVISAR,
                         CATEGORIA_TRABAJO, Resultado)
from .config import DATOS_USUARIO
from .nube import huella_de

MODOS = {
    "marca": "Por marca",
    "producto": "Por tipo de producto",
    "tipo": "Por tipo de imagen / documento",
}
CARPETA_ADULTO = "Contenido para adultos (revisar)"
CARPETA_REVISAR = "Revisar manualmente"
CARPETA_EXTRAIDAS = "Imágenes extraídas"
CARPETA_REGISTRO = "_registro"
CARPETA_REPETIDOS = "Archivos repetidos"
CARPETA_PARECIDAS = "Fotos muy parecidas (revisar)"
CARPETA_REGISTROS_NUBE = DATOS_USUARIO / "registros"

_INVALIDOS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVADOS = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}
_SUBCARPETA_TIPO = {
    "Imagen": "Fotos", "Video": "Videos", "PDF": "PDF", "Word": "Word", "Excel": "Excel",
    "PowerPoint": "PowerPoint", "Texto": "Textos", "Comprimido": "Comprimidos (zip, rar)",
    "Audio": "Audios", "Programa": "Programas e instaladores", "Diseño o plano": "Diseños y planos",
}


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
    if r.repetido_de:
        return Path(CARPETA_REPETIDOS)
    if r.parecido_a:
        return Path(CARPETA_REPETIDOS) / CARPETA_PARECIDAS
    if r.categoria == CATEGORIA_ADULTO:
        return Path(CARPETA_ADULTO)
    if r.categoria == CATEGORIA_REVISAR:
        return Path(CARPETA_REVISAR)
    sub_tipo = _SUBCARPETA_TIPO.get(r.tipo_archivo, "Otros archivos")
    if r.categoria == CATEGORIA_PERSONAL:
        sub = {"Captura de pantalla": "Capturas de pantalla"}.get(r.tipo_imagen, sub_tipo)
        if r.tipo_archivo in ("Imagen", "Video"):
            return Path("Personal") / sub / ((r.fecha or "")[:7] or "Sin fecha")
        return Path("Personal") / sub
    if r.categoria == CATEGORIA_TRABAJO:
        marca = limpiar(r.marca)
        producto = limpiar(r.producto) or "Otros productos"
        tipo = limpiar(r.tipo_documento or r.tipo_imagen or r.tipo_archivo) or "Otros"
        if not marca and r.tipo_archivo not in ("Imagen", "Video"):
            # Documentos de trabajo sin marca: por tipo de documento (Factura, Cotización...) o por programa
            return Path("Trabajo") / "Documentos" / (limpiar(r.tipo_documento) or sub_tipo)
        marca = marca or "Sin marca"
        if modo == "producto":
            return Path("Trabajo") / producto / marca
        if modo == "tipo":
            return Path("Trabajo") / tipo / marca
        destino = Path("Trabajo") / marca
        if r.modelo:
            destino /= limpiar(r.modelo)
        return destino / tipo
    return Path("Sin clasificar") / sub_tipo


def ruta_libre(ruta: Path) -> Path:
    """Si ya existe un archivo con ese nombre, agrega (2), (3)..."""
    return Path(AlmacenLocal().ruta_libre(ruta))


def _origen(r: Resultado, almacen) -> str:
    return r.ruta_nube if almacen.es_nube else r.ruta


def _guardar_registro(carpeta: Path, tipo: str, operaciones: list) -> Path | None:
    if not operaciones:
        return None
    carpeta = Path(carpeta)
    carpeta.mkdir(parents=True, exist_ok=True)
    ruta = carpeta / f"{tipo}_{datetime.now():%Y%m%d_%H%M%S}.json"
    ruta.write_text(json.dumps({"tipo": tipo, "fecha": datetime.now().isoformat(timespec="seconds"),
                                "operaciones": operaciones}, indent=1, ensure_ascii=False),
                    encoding="utf-8")
    return ruta


def carpeta_registro(destino, almacen) -> Path:
    return CARPETA_REGISTROS_NUBE if almacen.es_nube else Path(destino) / CARPETA_REGISTRO


def huellas_en_destino(destino, almacen, resultados: list) -> dict:
    """{huella: nombre} de lo que ya hay en la carpeta de destino, para no guardar repetidos."""
    indice = {}
    if almacen.es_nube:
        try:
            for e in almacen.rclone.listar(almacen.cuenta, str(destino)):
                h = huella_de(e)
                if h and not e["Path"].startswith(CARPETA_REPETIDOS):
                    indice[h] = e["Name"]
        except Exception:
            pass
        return indice
    destino = Path(destino)
    if not destino.exists():
        return indice
    tamanos = {r.tamano for r in resultados if r.tamano}
    for raiz, carpetas, archivos in os.walk(destino):
        carpetas[:] = [c for c in carpetas if c not in (CARPETA_REPETIDOS, CARPETA_REGISTRO)]
        for n in archivos:
            p = Path(raiz) / n
            try:
                if p.stat().st_size in tamanos:  # solo se lee el contenido si el tamaño coincide
                    indice[duplicados.hash_completo(p)] = n
            except OSError:
                continue
    return indice


def clasificar(resultados: list[Resultado], destino, modo: str = "marca", mover: bool = False,
               renombrar: bool = True, separar_duplicados: bool = True, progreso=None, almacen=None) -> dict:
    """Copia o mueve cada archivo a su carpeta dentro de `destino` (en la computadora o en la nube)."""
    almacen = almacen or AlmacenLocal()
    destino = str(destino)
    if not almacen.es_nube:
        Path(destino).mkdir(parents=True, exist_ok=True)
    resumen_rep = {"exactos": 0, "parecidas": 0}
    if separar_duplicados:
        ya = huellas_en_destino(destino, almacen, resultados)
        resumen_rep = duplicados.marcar_repetidos(resultados, ya)
    operaciones, errores = [], []
    for i, r in enumerate(resultados):
        if progreso:
            progreso(i, len(resultados), r.nombre)
        origen = _origen(r, almacen)
        if not origen or not almacen.existe(origen):
            errores.append(f"{r.nombre}: ya no existe")
            continue
        sub = carpeta_relativa(r, modo)
        if r.repetido_de:
            r.notas.append(f"Repetido de: {r.repetido_de}")
        elif r.parecido_a:
            r.notas.append(f"Foto muy parecida a: {r.parecido_a}")
        # Los repetidos conservan su nombre original para que sea fácil reconocerlos y borrarlos
        nombre = (r.nuevo_nombre or r.nombre) if renombrar and not (r.repetido_de or r.parecido_a) else r.nombre
        final = almacen.ruta_libre(almacen.unir(destino, *sub.parts, limpiar(nombre, 150)))
        try:
            if mover:
                almacen.mover(origen, final)
            else:
                almacen.copiar(origen, final)
            operaciones.append({"origen": origen, "destino": final, "accion": "mover" if mover else "copiar",
                                **almacen.describir()})
            if mover:
                if almacen.es_nube:
                    r.ruta_nube = final
                else:
                    r.ruta = final
                r.nombre = almacen.nombre_de(final)
        except Exception as e:
            errores.append(f"{r.nombre}: {e}")
    registro = _guardar_registro(carpeta_registro(destino, almacen), "clasificacion", operaciones)
    return {"hechos": len(operaciones), "errores": errores, "registro": str(registro or ""),
            "repetidos": resumen_rep["exactos"], "parecidas": resumen_rep["parecidas"]}


def renombrar_en_su_lugar(resultados: list[Resultado], carpeta_registro_local, progreso=None, almacen=None) -> dict:
    """Renombra cada archivo en la misma carpeta donde está (opción independiente)."""
    almacen = almacen or AlmacenLocal()
    operaciones, errores = [], []
    for i, r in enumerate(resultados):
        if progreso:
            progreso(i, len(resultados), r.nombre)
        origen = _origen(r, almacen)
        nuevo = limpiar(r.nuevo_nombre or "", 150)
        if not nuevo or not origen or nuevo == almacen.nombre_de(origen):
            continue
        candidato = almacen.unir(almacen.padre(origen), nuevo)
        if nuevo.lower() == almacen.nombre_de(origen).lower():
            final = candidato  # solo cambian mayúsculas/minúsculas
        else:
            final = almacen.ruta_libre(candidato)
        try:
            almacen.mover(origen, final)
            operaciones.append({"origen": origen, "destino": final, "accion": "renombrar", **almacen.describir()})
            if almacen.es_nube:
                r.ruta_nube = final
            else:
                r.ruta = final
            r.nombre = almacen.nombre_de(final)
        except Exception as e:
            errores.append(f"{r.nombre}: {e}")
    carpeta = CARPETA_REGISTROS_NUBE if almacen.es_nube else Path(carpeta_registro_local) / CARPETA_REGISTRO
    registro = _guardar_registro(carpeta, "renombrado", operaciones)
    return {"hechos": len(operaciones), "errores": errores, "registro": str(registro or "")}


def deshacer(ruta_registro) -> dict:
    """Revierte una clasificación, un renombrado o una extracción (en la computadora o en la nube)."""
    datos = json.loads(Path(ruta_registro).read_text(encoding="utf-8"))
    hechos, errores = 0, []
    almacenes = {}
    for op in reversed(datos.get("operaciones", [])):
        clave = (op.get("almacen", "local"), op.get("cuenta", ""))
        almacen = almacenes.setdefault(clave, almacen_de(op))
        origen, destino = op["origen"], op["destino"]
        try:
            if op["accion"] in ("copiar", "extraer"):  # el original sigue en su lugar: borrar la copia
                if almacen.existe(destino):
                    almacen.borrar(destino)
                    hechos += 1
            elif op["accion"] in ("mover", "renombrar"):
                if almacen.existe(destino) and (origen.lower() == destino.lower() or not almacen.existe(origen)):
                    almacen.mover(destino, origen)
                    hechos += 1
            almacen.quitar_carpetas_vacias(destino)
        except Exception as e:
            errores.append(f"{almacen.nombre_de(destino)}: {e}")
    Path(ruta_registro).rename(Path(ruta_registro).with_suffix(".deshecho"))
    return {"hechos": hechos, "errores": errores}


def ultimo_registro(*carpetas_destino) -> Path | None:
    """El registro más reciente entre las carpetas de destino dadas y los registros de la nube."""
    candidatos = []
    for d in [*(Path(c) / CARPETA_REGISTRO for c in carpetas_destino if c), CARPETA_REGISTROS_NUBE]:
        if d.exists():
            candidatos += list(d.glob("*.json"))
    return max(candidatos, key=lambda p: p.stat().st_mtime) if candidatos else None


COLUMNAS_REPORTE = ["nombre", "nuevo_nombre", "categoria", "tipo_archivo", "tipo_imagen", "tipo_documento",
                    "marca", "modelo", "producto", "descripcion", "repetido_de", "parecido_a", "confianza",
                    "puntaje_adulto", "rostros", "fecha", "tamano", "metodo", "origen", "cuenta", "ruta_nube",
                    "ruta", "error", "notas"]


def exportar_reporte(resultados: list[Resultado], ruta_csv) -> Path:
    ruta_csv = Path(ruta_csv)
    ruta_csv.parent.mkdir(parents=True, exist_ok=True)
    with open(ruta_csv, "w", newline="", encoding="utf-8-sig") as f:  # utf-8-sig: Excel abre bien los acentos
        w = csv.DictWriter(f, fieldnames=COLUMNAS_REPORTE, extrasaction="ignore")
        w.writeheader()
        for r in resultados:
            w.writerow(r.a_dict())
    return ruta_csv
