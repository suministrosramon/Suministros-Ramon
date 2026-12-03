"""Punto de entrada del programa de Windows (ClasificadorArchivos.exe).

ClasificadorArchivos.exe                       -> abre la ventana
ClasificadorArchivos.exe --prueba SALIDA.json ARCHIVOS...
                                               -> autoprueba sin ventana (la usa la compilación)
"""
import json
import os
import sys
import traceback

# En un .exe sin consola, stdout/stderr no existen; algunas librerías escriben en ellos.
if sys.stdout is None:
    sys.stdout = open(os.devnull, "w", encoding="utf-8")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w", encoding="utf-8")


def autoprueba(salida: str, archivos: list) -> int:
    informe = {"ok": False}
    try:
        from clasificador import contenido, ocr
        from clasificador.analizador import Analizador
        from clasificador.catalogo import cargar_catalogo
        from clasificador.config import RUTA_CATALOGO, RUTA_CONFIG, cargar_config
        from clasificador.extractor import Extractor, extraer_todo

        cfg = cargar_config()
        cat = cargar_catalogo()
        detector = contenido.DetectorAdulto()
        analizador = Analizador(cfg, cat, detector)
        informe.update(
            tesseract=cfg.get("tesseract_cmd"), ocr=ocr.disponible(), idiomas=ocr._estado["idiomas"],
            nudenet=detector.disponible, marcas=len(cat.marcas), config=str(RUTA_CONFIG),
            catalogo=str(RUTA_CATALOGO),
        )
        try:
            import anthropic  # noqa: F401

            informe["anthropic"] = True
        except Exception as e:  # pragma: no cover
            informe["anthropic"] = f"{type(e).__name__}: {e}"
        resultados = [analizador.analizar(a) for a in archivos]
        informe["resultados"] = [
            {k: v for k, v in r.a_dict().items() if k not in ("texto", "ruta")} for r in resultados
        ]
        if archivos:
            from pathlib import Path

            destino = Path(salida).parent / "prueba_extraccion"
            informe["extraccion"] = extraer_todo(Extractor(cfg, cat, detector), resultados, destino)["hechos"]
        informe["ok"] = all(not r.error for r in resultados)
        informe["nube"] = _prueba_nube(analizador, archivos)
    except Exception:
        informe["excepcion"] = traceback.format_exc()
    with open(salida, "w", encoding="utf-8") as f:
        json.dump(informe, f, ensure_ascii=False, indent=2)
    return 0 if informe["ok"] else 1


def _prueba_nube(analizador, archivos: list):
    """Conecta una «cuenta» de prueba que apunta a la carpeta de muestras y la revisa con rclone."""
    import subprocess
    from pathlib import Path

    from clasificador import fuentes, lectores, nube

    exe = nube.ruta_rclone()
    if not exe or not archivos:
        return "rclone no encontrado"
    carpeta = Path(archivos[0]).parent
    entorno = dict(os.environ, RCLONE_CONFIG=str(nube.ruta_config()))
    nube.ruta_config().parent.mkdir(parents=True, exist_ok=True)
    subprocess.run([exe, "config", "create", "PruebaCI", "alias", f"remote={carpeta}"], env=entorno,
                   capture_output=True, check=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    try:
        rs = fuentes.analizar_nube(analizador, "PruebaCI", "", lectores.TIPO_TODO)
        return {"archivos": len(rs), "marcas": sorted({r.marca for r in rs if r.marca}),
                "huellas": all(r.hash_nube for r in rs)}
    finally:
        nube.servicio().desconectar("PruebaCI")
        nube.servicio().detener()


def main() -> int:
    if len(sys.argv) >= 3 and sys.argv[1] == "--prueba":
        return autoprueba(sys.argv[2], sys.argv[3:])
    from clasificador.app import main as abrir_ventana

    return abrir_ventana()


if __name__ == "__main__":
    sys.exit(main())
