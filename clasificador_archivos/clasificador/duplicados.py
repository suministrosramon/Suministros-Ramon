"""Detección de archivos repetidos.

* Repetidos exactos: mismo contenido byte por byte (huella SHA-256, o la huella que da la nube).
  No importa el nombre: "factura.pdf" y "factura (1).pdf" son el mismo archivo si su contenido es igual.
* Fotos muy parecidas: la misma foto reenviada (WhatsApp, redimensionada, recomprimida). Se comparan
  con una "huella visual" y van a una subcarpeta aparte para que usted las revise antes de borrar.
"""
from __future__ import annotations

import hashlib
import re
from collections import defaultdict
from pathlib import Path

from PIL import Image

_PATRON_COPIA = re.compile(r"(\(\d+\)|\bcopia\b|\bcopy\b|- copia|_\d{1,2}$|\s\d{1,2}$)", re.IGNORECASE)


def hash_completo(ruta) -> str:
    h = hashlib.sha256()
    with open(ruta, "rb") as f:
        for bloque in iter(lambda: f.read(1024 * 1024), b""):
            h.update(bloque)
    return "sha256:" + h.hexdigest()


def huella_visual(img: Image.Image) -> str:
    """dHash de 64 bits: casi igual aunque la foto cambie de tamaño o de compresión."""
    gris = img.convert("L").resize((9, 8), Image.LANCZOS)
    px = gris.tobytes()
    bits = 0
    for fila in range(8):
        for col in range(8):
            bits = (bits << 1) | (px[fila * 9 + col] > px[fila * 9 + col + 1])
    return f"{bits:016x}"


def distancia(a: str, b: str) -> int:
    return bin(int(a, 16) ^ int(b, 16)).count("1")


def _preferencia(r) -> tuple:
    """El que se conserva: nombre sin "(1)" / "copia", el más antiguo y el de nombre más corto."""
    tallo = Path(r.nombre).stem
    return (bool(_PATRON_COPIA.search(tallo)), r.fecha or "9999", len(r.nombre), r.nombre.lower())


def _clave_exacta(r, cache: dict) -> str:
    if r.hash_nube:
        return r.hash_nube
    if r.origen == "nube" or not r.ruta or not Path(r.ruta).exists():
        return ""
    if r.ruta not in cache:
        try:
            cache[r.ruta] = hash_completo(r.ruta)
        except OSError:
            cache[r.ruta] = ""
    return cache[r.ruta]


def marcar_repetidos(resultados: list, ya_en_destino: dict | None = None, umbral_parecidas: int = 3) -> dict:
    """Marca `r.repetido_de` y `r.parecido_a`. Devuelve un resumen con cuántos encontró.

    `ya_en_destino`: {huella: nombre} de archivos que ya estaban en la carpeta de destino, para no
    volver a guardar algo que ya se había acomodado antes.
    """
    for r in resultados:
        r.repetido_de = ""
        r.parecido_a = ""
    cache: dict = {}
    # 1) Repetidos exactos: solo se calcula la huella completa de archivos con el mismo tamaño
    por_tamano = defaultdict(list)
    for r in resultados:
        if r.error:
            continue
        por_tamano[(r.tamano, r.hash_nube[:7] if r.hash_nube else "")].append(r)
    grupos = defaultdict(list)
    for (tamano, _), lista in por_tamano.items():
        if len(lista) == 1 and not ya_en_destino:
            continue
        for r in lista:
            clave = _clave_exacta(r, cache)
            if clave:
                grupos[clave].append(r)
    exactos = 0
    for clave, lista in grupos.items():
        if ya_en_destino and clave in ya_en_destino:
            for r in lista:
                r.repetido_de = f"ya estaba en el destino: {ya_en_destino[clave]}"
                exactos += 1
            continue
        if len(lista) < 2:
            continue
        lista.sort(key=_preferencia)
        original = lista[0]
        for r in lista[1:]:
            r.repetido_de = original.nombre
            exactos += 1

    # 2) Fotos muy parecidas (entre las que no son repetidos exactos)
    fotos = [r for r in resultados if r.huella_visual and not r.repetido_de and not r.error]
    fotos.sort(key=_preferencia)
    indice = defaultdict(list)  # si la distancia es <= 3, al menos 1 de los 4 trozos de 16 bits coincide
    parecidas = 0
    for r in fotos:
        trozos = [r.huella_visual[i:i + 4] for i in range(0, 16, 4)]
        candidatos = {id(o): o for i, t in enumerate(trozos) for o in indice[(i, t)]}
        for o in candidatos.values():
            if distancia(r.huella_visual, o.huella_visual) <= umbral_parecidas and _proporcion_similar(r, o):
                r.parecido_a = o.nombre
                parecidas += 1
                break
        if not r.parecido_a:
            for i, t in enumerate(trozos):
                indice[(i, t)].append(r)
    for r in resultados:  # lo que el usuario marcó como «no es repetido» se acomoda normal
        if r.no_repetido and (r.repetido_de or r.parecido_a):
            exactos -= bool(r.repetido_de)
            parecidas -= bool(r.parecido_a)
            r.repetido_de = r.parecido_a = ""
    return {"exactos": exactos, "parecidas": parecidas}


def _proporcion_similar(a, b) -> bool:
    """Evita confundir imágenes de distinta forma (un logotipo horizontal y uno cuadrado)."""
    if not a.proporcion or not b.proporcion:
        return True
    return abs(a.proporcion - b.proporcion) < 0.08
