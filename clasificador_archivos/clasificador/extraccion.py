"""Detección de marca, modelo, tipo de producto y tipo de documento a partir de texto."""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from .catalogo import Catalogo


@dataclass
class InfoTexto:
    marca: str = ""
    modelo: str = ""
    producto: str = ""
    tipo_documento: str = ""
    titulo: str = ""
    puntos_trabajo: int = 0
    confianza_marca: float = 0.0
    confianza_modelo: float = 0.0
    detalles: dict = field(default_factory=dict)


# Etiquetas que suelen preceder al modelo / número de parte
_RE_ETIQUETA = re.compile(
    r"(?:\bmodelo|\bmodel(?:o)?\s*(?:no\.?|#)?|\bmod\.|\bn[úu]m(?:ero)?\.?\s*de\s*parte|\bno\.?\s*de\s*parte"
    r"|\bpart\s*(?:no\.?|number|#)|\bp/n|\bcat(?:[áa]logo)?\.?\s*(?:no\.?|#|n[úu]m(?:ero)?\.?)"
    r"|\bitem\s*(?:no\.?|#)|\bart[íi]culo|\bref(?:erencia)?\.?|\bsku|\bc[óo]digo(?:\s*de\s*producto)?"
    r"|\bclave|\bstyle|\bestilo)"
    r"\s*[:#\.\-–]?\s*([A-Za-z0-9][A-Za-z0-9\-\./]{1,24})",
    re.IGNORECASE,
)
_RE_TOKEN = re.compile(r"(?<![\w\-/])([A-Z0-9][A-Z0-9\-\./]{1,22}[A-Z0-9])(?![\w])")
_RE_UNIDAD = re.compile(
    r"^\d+([.,]\d+)?(MM|CM|M|KM|KG|G|MG|ML|L|LT|LTS|V|VCA|VCD|KV|W|KW|HZ|DB|PSI|MIL|MILS|OZ|IN|LB|LBS"
    r"|PZ|PZS|PCS|C|F|H|HR|HRS|MIN|S|SEG|X|GAL|AMP|A|MAH|NM|GSM|D|DIAS|AÑOS|MESES|K|MP|FPS|P)$"
)
_RE_FECHA = re.compile(r"^\d{1,4}[/\-\.]\d{1,2}[/\-\.]\d{1,4}$")
_RE_TALLAS = {"XS", "S", "M", "L", "XL", "XXL", "XXXL", "2XL", "3XL", "4XL", "5XL", "CH", "MED", "GDE"}
_PALABRAS_NO_MODELO = {
    "DE", "DEL", "LA", "EL", "LOS", "LAS", "Y", "EN", "PARA", "CON", "POR", "NO", "SI", "THE", "AND",
    "FOR", "WITH", "N/A", "NA", "TIPO", "COLOR", "TALLA", "SIZE", "MARCA", "BRAND", "PRODUCTO", "PRODUCT",
}


_PREFIJOS_AUTOMATICOS = {
    "IMG", "DSC", "DSCN", "DSCF", "PXL", "VID", "WA", "MVIMG", "PANO", "SCAN", "DOC", "PIC", "PHOTO", "FOTO",
    "VIDEO", "MOV", "GOPR", "GH", "DJI", "SCREENSHOT", "CAPTURA", "IMAGE", "IMAGES", "PAGE", "PAG", "HOJA",
    "SLIDE", "COPIA", "COPY", "FILE", "ARCHIVO", "NUEVO", "NEW", "P", "IMAGEN", "DIAPOSITIVA",
}


def _limpiar_codigo(c: str) -> str:
    return c.strip(" .-/:;,").upper()


def _es_codigo(c: str, prefijos_norma: set, permitir_solo_digitos: bool = False) -> bool:
    if not c or len(c) < 2 or len(c) > 25 or c in _PALABRAS_NO_MODELO or c in _RE_TALLAS:
        return False
    tiene_digito = any(ch.isdigit() for ch in c)
    tiene_letra = any(ch.isalpha() for ch in c)
    if not tiene_digito:
        return False
    if not tiene_letra:
        solo = re.sub(r"\D", "", c)
        if not permitir_solo_digitos or not (3 <= len(solo) <= 8):
            return False
    prefijo = re.match(r"^[A-Z]+", c)
    if prefijo and prefijo.group(0) in prefijos_norma:
        return False
    if _RE_UNIDAD.match(c) or _RE_FECHA.match(c):
        return False
    if re.fullmatch(r"\d{4}", c) and 1950 <= int(c) <= 2100 and not permitir_solo_digitos:
        return False  # probablemente un año
    if re.fullmatch(r"[\d\-\s\.]{9,}", c):
        return False  # teléfono / cuenta
    if re.fullmatch(r"[A-ZÑ&]{3,4}\d{6}[A-Z0-9]{3}", c) or re.fullmatch(r"[A-Z]{4}\d{6}[HM][A-Z]{5}[A-Z0-9]\d", c):
        return False  # RFC o CURP
    return True


def _normalizar_nombre_archivo(nombre: str) -> str:
    stem = Path(nombre).stem
    stem = re.sub(r"\(\d+\)|\bcopy\b|\bcopia\b", " ", stem, flags=re.I)
    return re.sub(r"[_]+", " ", stem).strip()


def detectar_marca(texto: str, nombre_archivo: str, cat: Catalogo) -> tuple[str, float, dict]:
    puntajes: dict[str, float] = {}
    cabecera = texto[:500]
    nombre = _normalizar_nombre_archivo(nombre_archivo)
    for marca in cat.marcas:
        p = 0.0
        for rx, _alias in marca.patrones:
            n = len(rx.findall(texto))
            if n:
                p += min(n, 8) + 0.5 * len(rx.findall(cabecera))
        for rx, _alias in marca.patrones_nombre:
            if nombre and rx.search(nombre):
                p += 3
                break
        if p:
            puntajes[marca.nombre] = p
    if not puntajes:
        return "", 0.0, {}
    mejor = max(puntajes, key=puntajes.get)
    total = sum(puntajes.values())
    return mejor, round(puntajes[mejor] / total, 2), puntajes


def detectar_modelo(texto: str, nombre_archivo: str, marca: str, cat: Catalogo) -> tuple[str, float, dict]:
    puntajes: Counter = Counter()
    pref = cat.prefijos_norma

    # 1) Valores precedidos de "Modelo:", "No. de parte", "SKU", etc.
    for m in _RE_ETIQUETA.finditer(texto):
        c = _limpiar_codigo(m.group(1))
        if _es_codigo(c, pref, permitir_solo_digitos=True):
            puntajes[c] += 10

    # 2) Código escrito justo después de la marca ("3M 6200", "Safe-Fit 1501")
    nombre = _normalizar_nombre_archivo(nombre_archivo)
    if marca:
        obj = next((x for x in cat.marcas if x.nombre == marca), None)
        alias = [a for _, a in obj.patrones] if obj else [marca]
        for a in alias:
            rx = re.compile(re.escape(a).replace(r"\ ", r"[\s\-_]*") + r"[\s\-_:®™]{1,4}([A-Za-z0-9][A-Za-z0-9\-\./]{1,20})",
                            re.IGNORECASE)
            for fuente, peso in ((texto, 6), (nombre, 5)):
                for m in rx.finditer(fuente):
                    c = _limpiar_codigo(m.group(1))
                    if _es_codigo(c, pref, permitir_solo_digitos=True):
                        puntajes[c] += peso

    # 3) Códigos alfanuméricos en el nombre del archivo (SF1501_2.jpg -> SF1501).
    #    Se ignoran nombres automáticos de cámaras/teléfonos (IMG_2031, DSC0001) y palabras (diapositiva1).
    for tok in re.split(r"[\s_()\[\]]+", nombre.upper()):
        c = _limpiar_codigo(tok)
        letras = re.match(r"^[A-Z]+", c)
        if letras and letras.group(0) in _PREFIJOS_AUTOMATICOS:
            continue
        if re.search(r"[A-ZÁÉÍÓÚÑ]{6,}", c):
            continue
        if _es_codigo(c, pref):
            puntajes[c] += 4

    # 4) Códigos alfanuméricos frecuentes en el texto
    frecuentes = Counter(_limpiar_codigo(t) for t in _RE_TOKEN.findall(texto))
    for c, n in frecuentes.items():
        if _es_codigo(c, pref):
            puntajes[c] += min(n, 5) * 1.0

    if not puntajes:
        return "", 0.0, {}
    # Si un candidato contiene a otro (6200 y 6200/07025), preferir el más mencionado y luego el más corto
    mejor = max(puntajes.items(), key=lambda kv: (kv[1], -len(kv[0])))[0]
    confianza = min(1.0, puntajes[mejor] / 10)
    return mejor, round(confianza, 2), dict(puntajes.most_common(5))


def _contar(patrones: dict, texto: str, nombre: str) -> tuple[str, dict]:
    puntajes = {}
    for tipo, regexes in patrones.items():
        p = sum(min(len(rx.findall(texto)), 5) for rx in regexes)
        p += sum(2 for rx in regexes if rx.search(nombre))
        if p:
            puntajes[tipo] = p
    if not puntajes:
        return "", {}
    return max(puntajes, key=puntajes.get), puntajes


def detectar_titulo(texto: str, cat: Catalogo | None = None) -> str:
    """Primera línea descriptiva (se omiten encabezados como 'FICHA TÉCNICA')."""
    for linea in texto.splitlines():
        linea = re.sub(r"\s+", " ", linea).strip(" -–•*·|")
        palabras = re.findall(r"[A-Za-zÁÉÍÓÚÑáéíóúñ]{3,}", linea)
        if cat and len(palabras) <= 4 and any(rx.search(linea) for rxs in cat.documentos.values() for rx in rxs):
            continue
        if len(palabras) >= 2 and 8 <= len(linea) <= 80:
            letras = sum(ch.isalpha() for ch in linea)
            if letras / max(1, len(linea)) > 0.6:
                return linea[:60]
    return ""


def analizar_texto(texto: str, nombre_archivo: str, cat: Catalogo) -> InfoTexto:
    texto = texto or ""
    info = InfoTexto()
    nombre = _normalizar_nombre_archivo(nombre_archivo)
    info.marca, info.confianza_marca, pm = detectar_marca(texto, nombre_archivo, cat)
    info.modelo, info.confianza_modelo, pmod = detectar_modelo(texto, nombre_archivo, info.marca, cat)
    info.producto, pp = _contar(cat.productos, texto, nombre)
    info.tipo_documento, pd = _contar(cat.documentos, texto, nombre)
    info.titulo = detectar_titulo(texto, cat)
    info.puntos_trabajo = sum(min(len(rx.findall(texto)), 3) for rx in cat.palabras_trabajo)
    info.detalles = {"marcas": pm, "modelos": pmod, "productos": pp, "documentos": pd}
    return info
