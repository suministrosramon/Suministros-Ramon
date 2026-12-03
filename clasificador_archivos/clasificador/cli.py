"""Modo línea de comandos (útil para procesar miles de archivos o programar tareas)."""
from __future__ import annotations

import argparse
from pathlib import Path

from . import organizador
from .analizador import Analizador
from .catalogo import cargar_catalogo
from .config import cargar_config
from .contenido import DetectorAdulto
from .extractor import Extractor, extraer_todo
from .lectores import listar_archivos


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="clasificador", add_help=False,
                                description="Analiza, clasifica, renombra y extrae imágenes de archivos.")
    p.add_argument("-h", "--ayuda", "--help", action="help", help="muestra esta ayuda")
    p.add_argument("origen", nargs="?", help="carpeta o archivo a analizar")
    p.add_argument("--destino", help="carpeta principal donde se acomoda todo")
    p.add_argument("--modo", choices=list(organizador.MODOS), default="marca", help="cómo clasificar")
    p.add_argument("--mover", action="store_true", help="mover en lugar de copiar")
    p.add_argument("--sin-renombrar", action="store_true", help="clasificar conservando el nombre original")
    p.add_argument("--renombrar-en-sitio", action="store_true", help="solo renombrar en su carpeta actual")
    p.add_argument("--extraer", action="store_true", help="extraer imágenes a la carpeta destino")
    p.add_argument("--solo-analizar", action="store_true", help="no mover/copiar nada, solo el reporte")
    p.add_argument("--ia", action="store_true", help="usar Claude para un análisis más profundo")
    p.add_argument("--sin-subcarpetas", action="store_true")
    p.add_argument("--tipo", choices=["documentos", "videos", "todo"], default="todo",
                   help="documentos = imágenes y documentos (todo menos video); videos = solo videos")
    p.add_argument("--deshacer", metavar="REGISTRO", help="deshacer usando un archivo de _registro")
    a = p.parse_args(argv)

    if a.deshacer:
        res = organizador.deshacer(a.deshacer)
        print(f"Deshechas {res['hechos']} operaciones. Errores: {len(res['errores'])}")
        return 0
    if not a.origen:
        p.error("indique la carpeta o archivo a analizar")

    cfg = cargar_config()
    if a.ia:
        cfg["usar_ia"] = True
    cat = cargar_catalogo()
    detector = DetectorAdulto()
    analizador = Analizador(cfg, cat, detector)
    destino = Path(a.destino) if a.destino else Path(a.origen).resolve().parent / "Archivos clasificados"
    archivos = listar_archivos(a.origen, not a.sin_subcarpetas, excluir=destino, tipo=a.tipo)
    print(f"{len(archivos)} archivo(s) encontrados")
    resultados = []
    for i, ruta in enumerate(archivos, 1):
        r = analizador.analizar(ruta)
        r.nuevo_nombre = organizador.nombre_sugerido(r, cfg["plantilla_nombre"])
        resultados.append(r)
        print(f"[{i}/{len(archivos)}] {r.nombre} -> {r.categoria} | {r.tipo_imagen} | "
              f"marca={r.marca or '-'} modelo={r.modelo or '-'} producto={r.producto or '-'} "
              f"| {r.nuevo_nombre}" + (f" | ERROR {r.error}" if r.error else ""))

    reporte = organizador.exportar_reporte(resultados, destino / "reporte_clasificacion.csv")
    print(f"Reporte: {reporte}")
    if a.solo_analizar:
        return 0
    if a.renombrar_en_sitio:
        res = organizador.renombrar_en_su_lugar(resultados, destino)
        print(f"Renombrados: {res['hechos']}  Registro: {res['registro']}")
    else:
        res = organizador.clasificar(resultados, destino, a.modo, a.mover, not a.sin_renombrar)
        print(f"Clasificados: {res['hechos']}  Repetidos: {res['repetidos']}  Fotos parecidas: {res['parecidas']}"
              f"  Registro: {res['registro']}")
    for e in res["errores"]:
        print("  ERROR", e)
    if a.extraer:
        res = extraer_todo(Extractor(cfg, cat, detector), resultados, destino)
        print(f"Imágenes extraídas: {res['hechos']}")
        for e in res["errores"]:
            print("  ERROR", e)
    return 0
