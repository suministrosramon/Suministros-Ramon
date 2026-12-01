"""Carga del catálogo de marcas, productos y tipos de documento (catalogo.json)."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from .config import RUTA_CATALOGO


@dataclass
class Marca:
    nombre: str
    patrones: list  # lista de (regex compilado, alias)
    patrones_nombre: list = field(default_factory=list)  # sin distinguir mayúsculas (nombres de archivo)


@dataclass
class Catalogo:
    marcas: list = field(default_factory=list)
    productos: dict = field(default_factory=dict)      # tipo -> [regex]
    documentos: dict = field(default_factory=dict)     # tipo -> [regex]
    palabras_trabajo: list = field(default_factory=list)
    prefijos_norma: set = field(default_factory=set)

    def nombres_marcas(self) -> list:
        return [m.nombre for m in self.marcas]


def _regex_palabra(texto: str, exacta: bool) -> re.Pattern:
    # \b no funciona bien con símbolos como ™ o guiones al inicio/fin; usamos límites propios.
    cuerpo = re.escape(texto).replace(r"\ ", r"[\s\-_]*")
    patron = rf"(?<![A-Za-z0-9ÁÉÍÓÚÑáéíóúñ]){cuerpo}(?![A-Za-z0-9ÁÉÍÓÚÑáéíóúñ])"
    return re.compile(patron, 0 if exacta else re.IGNORECASE)


def cargar_catalogo(ruta: Path | None = None) -> Catalogo:
    ruta = Path(ruta) if ruta else RUTA_CATALOGO
    datos = json.loads(ruta.read_text(encoding="utf-8"))
    cat = Catalogo()
    for nombre, info in datos.get("marcas", {}).items():
        alias = list(dict.fromkeys([nombre] + info.get("alias", [])))
        exacta = bool(info.get("exacta", False))
        cat.marcas.append(Marca(
            nombre,
            [(_regex_palabra(a, exacta), a) for a in alias],
            [(_regex_palabra(a, False), a) for a in alias],
        ))
    for tipo, palabras in datos.get("productos", {}).items():
        cat.productos[tipo] = [_regex_palabra(p, False) for p in palabras]
    for tipo, palabras in datos.get("documentos", {}).items():
        cat.documentos[tipo] = [_regex_palabra(p, False) for p in palabras]
    cat.palabras_trabajo = [_regex_palabra(p, False) for p in datos.get("palabras_trabajo", [])]
    cat.prefijos_norma = {p.upper() for p in datos.get("prefijos_norma", [])}
    return cat
