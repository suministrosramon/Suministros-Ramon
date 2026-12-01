"""Dónde se mueven/copian los archivos: en la computadora o dentro de una cuenta en línea."""
from __future__ import annotations

import posixpath
import shutil
from pathlib import Path

from .nube import Rclone, servicio


class AlmacenLocal:
    es_nube = False
    nombre = "computadora"

    def unir(self, base, *partes) -> str:
        return str(Path(base).joinpath(*[str(p) for p in partes]))

    def padre(self, ruta) -> str:
        return str(Path(ruta).parent)

    def nombre_de(self, ruta) -> str:
        return Path(ruta).name

    def existe(self, ruta) -> bool:
        return Path(ruta).exists()

    def ruta_libre(self, ruta) -> str:
        ruta = Path(ruta)
        if not ruta.exists():
            return str(ruta)
        n = 2
        while True:
            candidata = ruta.with_name(f"{ruta.stem} ({n}){ruta.suffix}")
            if not candidata.exists():
                return str(candidata)
            n += 1

    def mover(self, origen, destino) -> None:
        Path(destino).parent.mkdir(parents=True, exist_ok=True)
        if str(origen).lower() == str(destino).lower() and Path(origen).parent == Path(destino).parent:
            Path(origen).rename(destino)  # solo cambian mayúsculas/minúsculas
        else:
            shutil.move(str(origen), str(destino))

    def copiar(self, origen, destino) -> None:
        Path(destino).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(str(origen), str(destino))

    def borrar(self, ruta) -> None:
        Path(ruta).unlink()

    def subir(self, archivo_local, destino) -> None:
        if Path(archivo_local).resolve() != Path(destino).resolve():
            self.copiar(archivo_local, destino)

    def quitar_carpetas_vacias(self, ruta, niveles: int = 5) -> None:
        carpeta = Path(ruta).parent
        for _ in range(niveles):
            try:
                carpeta.rmdir()
            except OSError:
                break
            carpeta = carpeta.parent

    def describir(self) -> dict:
        return {"almacen": "local"}


class AlmacenNube:
    """Rutas dentro de una cuenta en línea, por ejemplo 'Archivos clasificados/Trabajo/3M/ficha.pdf'."""
    es_nube = True

    def __init__(self, cuenta: str, rclone: Rclone | None = None):
        self.cuenta = cuenta.rstrip(":")
        self.nombre = self.cuenta
        self.rclone = rclone or servicio()
        self._existentes: set[str] = set()
        self._carpetas_leidas: set[str] = set()

    def unir(self, base, *partes) -> str:
        piezas = [str(x).replace("\\", "/").strip("/") for x in (base, *partes)]
        return "/".join(p for p in piezas if p and p != ".")

    def padre(self, ruta) -> str:
        return posixpath.dirname(str(ruta))

    def nombre_de(self, ruta) -> str:
        return posixpath.basename(str(ruta))

    def _leer_carpeta(self, carpeta: str) -> None:
        if carpeta in self._carpetas_leidas:
            return
        self._carpetas_leidas.add(carpeta)
        try:
            for e in self.rclone.listar(self.cuenta, carpeta, recursivo=False):
                self._existentes.add(e["Path"].lower())
        except Exception:
            pass  # la carpeta aún no existe

    def existe(self, ruta) -> bool:
        self._leer_carpeta(self.padre(ruta))
        return str(ruta).lower() in self._existentes

    def ruta_libre(self, ruta) -> str:
        if not self.existe(ruta):
            return str(ruta)
        base, ext = posixpath.splitext(str(ruta))
        n = 2
        while self.existe(f"{base} ({n}){ext}"):
            n += 1
        return f"{base} ({n}){ext}"

    def mover(self, origen, destino) -> None:
        self.rclone.mover(self.cuenta, str(origen), str(destino))
        self._existentes.discard(str(origen).lower())
        self._existentes.add(str(destino).lower())

    def copiar(self, origen, destino) -> None:
        self.rclone.copiar(self.cuenta, str(origen), str(destino))
        self._existentes.add(str(destino).lower())

    def borrar(self, ruta) -> None:
        self.rclone.borrar(self.cuenta, str(ruta))
        self._existentes.discard(str(ruta).lower())

    def subir(self, archivo_local, destino) -> None:
        self.rclone.subir(Path(archivo_local), self.cuenta, str(destino))
        self._existentes.add(str(destino).lower())

    def quitar_carpetas_vacias(self, ruta, niveles: int = 5) -> None:
        carpeta = self.padre(ruta)
        for _ in range(niveles):
            if not carpeta or carpeta == ".":
                break
            self.rclone.quitar_carpeta_vacia(self.cuenta, carpeta)
            carpeta = self.padre(carpeta)

    def describir(self) -> dict:
        return {"almacen": "nube", "cuenta": self.cuenta}


def almacen_de(op: dict):
    """Reconstruye el almacén a partir de una operación guardada en el registro."""
    if op.get("almacen") == "nube":
        return AlmacenNube(op["cuenta"])
    return AlmacenLocal()
