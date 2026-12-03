"""De dónde vienen los archivos: la computadora, una cuenta en línea o los adjuntos del correo."""
from __future__ import annotations

import shutil
import tempfile
from pathlib import Path

from . import correo, lectores
from .analizador import Analizador, Resultado
from .nube import huella_de, servicio

ORIGEN_COMPUTADORA = "computadora"
ORIGEN_NUBE = "nube"
ORIGEN_CORREO = "correo"
# Tipos de los que vale la pena descargar el contenido para analizarlo
_TIPOS_CON_CONTENIDO = {"Imagen", "PDF", "Word", "Excel", "PowerPoint", "Texto", "Video"}


def carpeta_temporal(nombre: str) -> Path:
    """Carpeta temporal limpia para descargar archivos en línea o adjuntos antes de analizarlos."""
    carpeta = Path(tempfile.gettempdir()) / "ClasificadorArchivos" / nombre
    shutil.rmtree(carpeta, ignore_errors=True)
    carpeta.mkdir(parents=True, exist_ok=True)
    return carpeta


def analizar_computadora(analizador: Analizador, origen, recursivo: bool, tipo: str,
                         excluir: Path | None = None, progreso=None, al_terminar_uno=None) -> list[Resultado]:
    archivos = lectores.listar_archivos(origen, recursivo, excluir=excluir, tipo=tipo)
    resultados = []
    for i, ruta in enumerate(archivos):
        if progreso:
            progreso(i, len(archivos), ruta.name)
        r = analizador.analizar(ruta)
        resultados.append(r)
        if al_terminar_uno:
            al_terminar_uno(r)
    return resultados


def _dentro_de(ruta: str, carpeta: str) -> bool:
    carpeta = carpeta.strip("/").lower()
    return bool(carpeta) and (ruta.lower() == carpeta or ruta.lower().startswith(carpeta + "/"))


def analizar_nube(analizador: Analizador, cuenta: str, carpeta: str, tipo: str, carpeta_destino: str = "",
                  max_mb: int = 300, progreso=None, al_terminar_uno=None) -> list[Resultado]:
    """Lista la cuenta en línea, descarga temporalmente lo que hay que leer y lo analiza."""
    rclone = servicio()
    if progreso:
        progreso(0, 1, f"Leyendo la lista de archivos de {cuenta}…")
    entradas = [e for e in rclone.listar(cuenta, carpeta)
                if lectores.incluir(e["Name"], tipo) and not _dentro_de(e["Path"], carpeta_destino)]
    cache = carpeta_temporal(f"nube_{cuenta.strip(':')}")
    resultados = []
    for i, e in enumerate(entradas):
        if progreso:
            progreso(i, len(entradas), e["Path"])
        tamano = int(e.get("Size") or 0)
        tipo_archivo = lectores.tipo_de_archivo(e["Name"])
        descargar = tipo_archivo in _TIPOS_CON_CONTENIDO and 0 <= tamano <= max_mb * 1024 * 1024
        local = cache / str(i) / e["Name"]
        if descargar:
            try:
                rclone.descargar(cuenta, e["Path"], local.parent, e["Name"])
            except Exception as err:
                descargar = False
                motivo = f"No se pudo descargar: {err}"
            else:
                motivo = ""
        else:
            motivo = ""
        r = analizador.analizar(local, solo_nombre=not descargar)
        if motivo:
            r.notas.append(motivo)
        r.ruta = str(local) if descargar else ""
        r.origen, r.cuenta, r.ruta_nube = ORIGEN_NUBE, cuenta, e["Path"]
        r.hash_nube = huella_de(e)
        r.tamano = tamano if tamano > 0 else r.tamano
        if e.get("ModTime") and (not r.fecha or not descargar):
            r.fecha = e["ModTime"][:10]
        resultados.append(r)
        if al_terminar_uno:
            al_terminar_uno(r)
    return resultados


def analizar_correo(analizador: Analizador, servidor: str, usuario: str, contrasena: str, dias: int,
                    tipo: str, buzon: str = "INBOX", progreso=None, cancelado=None,
                    al_terminar_uno=None) -> list[Resultado]:
    cache = carpeta_temporal("correo")
    adjuntos = correo.descargar_adjuntos(servidor, usuario, contrasena, cache, dias, buzon, tipo=tipo,
                                         progreso=progreso, cancelado=cancelado)
    resultados = []
    for i, a in enumerate(adjuntos):
        if progreso:
            progreso(i, len(adjuntos), a["ruta"].name)
        r = analizador.analizar(a["ruta"])
        r.origen = ORIGEN_CORREO
        r.cuenta = usuario
        r.notas.append(f"Correo de {a['remitente']} — «{a['asunto']}»")
        if a["fecha"]:
            r.fecha = r.fecha if r.camara else a["fecha"]
        resultados.append(r)
        if al_terminar_uno:
            al_terminar_uno(r)
    return resultados

