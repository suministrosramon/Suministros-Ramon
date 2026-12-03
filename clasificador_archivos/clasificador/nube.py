"""Archivos en línea (Google Drive, OneDrive, Dropbox, Box, pCloud y otros) usando rclone.

rclone (https://rclone.org, licencia MIT) se incluye en el instalador. El inicio de sesión se hace en
el navegador con la página oficial de cada servicio; el programa nunca ve la contraseña.
Los movimientos y copias se hacen dentro de la nube (no se vuelven a subir los archivos).
"""
from __future__ import annotations

import atexit
import json
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

from .config import DATOS_USUARIO, RAIZ_PROGRAMA, RECURSOS

SERVICIOS = [
    # (nombre que ve el usuario, tipo de rclone, nombre sugerido para la cuenta)
    ("Google Drive", "drive", "GoogleDrive"),
    ("OneDrive", "onedrive", "OneDrive"),
    ("Dropbox", "dropbox", "Dropbox"),
    ("Box", "box", "Box"),
    ("pCloud", "pcloud", "pCloud"),
    ("Otro servicio (asistente avanzado de rclone)", "", ""),
]
NOMBRES_TIPO = {t: n for n, t, _ in SERVICIOS if t}
ORDEN_HUELLAS = ("sha256", "sha1", "md5", "quickxor", "dropbox")
_CREAR_SIN_VENTANA = 0x08000000 if sys.platform.startswith("win") else 0
_CREAR_CONSOLA = 0x00000010 if sys.platform.startswith("win") else 0


class ErrorNube(RuntimeError):
    pass


def ruta_rclone() -> str:
    exe = "rclone.exe" if sys.platform.startswith("win") else "rclone"
    for base in (RAIZ_PROGRAMA, RECURSOS):
        candidato = base / "rclone" / exe
        if candidato.is_file():
            return str(candidato)
    return shutil.which("rclone") or ""


def ruta_config() -> Path:
    return DATOS_USUARIO / "rclone.conf"


class Rclone:
    """Servidor local de rclone (solo escucha en 127.0.0.1) al que se le envían órdenes."""

    def __init__(self):
        self._proceso = None
        self._puerto = 0
        self._lock = threading.Lock()

    @property
    def disponible(self) -> bool:
        return bool(ruta_rclone())

    def _entorno(self) -> dict:
        entorno = dict(os.environ)
        entorno["RCLONE_CONFIG"] = str(ruta_config())
        return entorno

    def iniciar(self) -> None:
        with self._lock:
            if self._proceso and self._proceso.poll() is None:
                return
            exe = ruta_rclone()
            if not exe:
                raise ErrorNube("No se encontró rclone (necesario para los archivos en línea).")
            DATOS_USUARIO.mkdir(parents=True, exist_ok=True)
            with socket.socket() as s:
                s.bind(("127.0.0.1", 0))
                self._puerto = s.getsockname()[1]
            self._proceso = subprocess.Popen(
                [exe, "rcd", "--rc-no-auth", f"--rc-addr=127.0.0.1:{self._puerto}", "--log-level=ERROR"],
                env=self._entorno(), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                creationflags=_CREAR_SIN_VENTANA,
            )
            atexit.register(self.detener)
            limite = time.time() + 20
            while time.time() < limite:
                try:
                    self._post("rc/noop", {})
                    return
                except (urllib.error.URLError, ConnectionError, OSError):
                    time.sleep(0.3)
            raise ErrorNube("rclone no respondió al iniciar.")

    def detener(self) -> None:
        if self._proceso and self._proceso.poll() is None:
            self._proceso.terminate()
            try:
                self._proceso.wait(5)
            except subprocess.TimeoutExpired:
                self._proceso.kill()

    def _post(self, metodo: str, datos: dict, tiempo: float = 3600) -> dict:
        peticion = urllib.request.Request(
            f"http://127.0.0.1:{self._puerto}/{metodo}", data=json.dumps(datos).encode("utf-8"),
            headers={"Content-Type": "application/json"}, method="POST")
        try:
            with urllib.request.urlopen(peticion, timeout=tiempo) as resp:
                return json.loads(resp.read() or b"{}")
        except urllib.error.HTTPError as e:
            try:
                detalle = json.loads(e.read()).get("error", str(e))
            except Exception:
                detalle = str(e)
            raise ErrorNube(detalle) from e

    def llamar(self, metodo: str, **datos) -> dict:
        self.iniciar()
        return self._post(metodo, datos)

    # -------------------------------------------------------------- cuentas
    def cuentas(self) -> list[tuple[str, str]]:
        """[(nombre_cuenta, tipo)] de las cuentas conectadas."""
        if not self.disponible:
            return []
        datos = self.llamar("config/dump")
        return sorted((n, info.get("type", "")) for n, info in datos.items())

    def conectar(self, nombre: str, tipo: str) -> bool:
        """Abre el navegador para iniciar sesión (o el asistente de rclone si `tipo` está vacío)."""
        exe = ruta_rclone()
        if not exe:
            raise ErrorNube("No se encontró rclone.")
        DATOS_USUARIO.mkdir(parents=True, exist_ok=True)
        comando = [exe, "config"] if not tipo else [exe, "config", "create", nombre, tipo]
        # Se abre una ventana de consola por si el servicio hace alguna pregunta
        proceso = subprocess.Popen(comando, env=self._entorno(), creationflags=_CREAR_CONSOLA)
        proceso.wait()
        return proceso.returncode == 0

    def desconectar(self, nombre: str) -> None:
        self.llamar("config/delete", name=nombre)

    # -------------------------------------------------------------- archivos
    @staticmethod
    def fs(cuenta: str) -> str:
        return cuenta if cuenta.endswith(":") else cuenta + ":"

    def listar(self, cuenta: str, carpeta: str = "", recursivo: bool = True) -> list[dict]:
        """Archivos de la carpeta con su tamaño, fecha y huella de contenido (sin descargarlos)."""
        datos = self.llamar("operations/list", fs=self.fs(cuenta), remote=carpeta.strip("/"),
                            opt={"recurse": recursivo, "showHash": True, "filesOnly": True})
        return datos.get("list", [])

    def carpetas(self, cuenta: str, carpeta: str = "") -> list[str]:
        datos = self.llamar("operations/list", fs=self.fs(cuenta), remote=carpeta.strip("/"),
                            opt={"dirsOnly": True})
        return sorted(e["Path"] for e in datos.get("list", []))

    def descargar(self, cuenta: str, ruta: str, carpeta_local: Path, nombre_local: str) -> Path:
        carpeta_local.mkdir(parents=True, exist_ok=True)
        self.llamar("operations/copyfile", srcFs=self.fs(cuenta), srcRemote=ruta,
                    dstFs=str(carpeta_local), dstRemote=nombre_local)
        return carpeta_local / nombre_local

    def subir(self, archivo_local: Path, cuenta: str, ruta: str) -> None:
        archivo_local = Path(archivo_local)
        self.llamar("operations/copyfile", srcFs=str(archivo_local.parent), srcRemote=archivo_local.name,
                    dstFs=self.fs(cuenta), dstRemote=ruta)

    def mover(self, cuenta: str, origen: str, destino: str) -> None:
        self.llamar("operations/movefile", srcFs=self.fs(cuenta), srcRemote=origen,
                    dstFs=self.fs(cuenta), dstRemote=destino)

    def copiar(self, cuenta: str, origen: str, destino: str) -> None:
        self.llamar("operations/copyfile", srcFs=self.fs(cuenta), srcRemote=origen,
                    dstFs=self.fs(cuenta), dstRemote=destino)

    def borrar(self, cuenta: str, ruta: str) -> None:
        self.llamar("operations/deletefile", fs=self.fs(cuenta), remote=ruta)

    def quitar_carpeta_vacia(self, cuenta: str, ruta: str) -> None:
        try:
            self.llamar("operations/rmdir", fs=self.fs(cuenta), remote=ruta)
        except ErrorNube:
            pass


def huella_de(entrada: dict) -> str:
    """Huella del contenido que reporta el servicio (sirve para detectar archivos repetidos)."""
    hashes = entrada.get("Hashes") or {}
    for tipo in ORDEN_HUELLAS:
        if hashes.get(tipo):
            return f"{tipo}:{hashes[tipo]}"
    return ""


_rclone = None


def servicio() -> Rclone:
    """Instancia compartida del servidor de rclone."""
    global _rclone
    if _rclone is None:
        _rclone = Rclone()
    return _rclone
