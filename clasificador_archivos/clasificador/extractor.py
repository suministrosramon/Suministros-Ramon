"""Botón "Extraer imágenes": saca las imágenes de PDF, documentos Office, videos e imágenes,
les pone marca y modelo según el texto que las acompaña y las guarda ordenadas."""
from __future__ import annotations

import io
from pathlib import Path

from PIL import Image

from . import ia_claude, lectores, ocr
from .analizador import CATEGORIA_ADULTO, CATEGORIA_PERSONAL, CATEGORIA_REVISAR, Resultado, _normalizar_marca
from .catalogo import Catalogo
from .config import clave_api
from .contenido import DetectorAdulto
from .extraccion import analizar_texto
from .organizador import CARPETA_ADULTO, CARPETA_EXTRAIDAS, _guardar_registro, limpiar, ruta_libre


def _nombre_imagen(marca: str, modelo: str, producto: str, original: str, sufijo: str, ext: str) -> str:
    partes = [p.replace(" ", "-") for p in (limpiar(marca), limpiar(modelo), limpiar(producto)) if p]
    if not partes:
        partes = [limpiar(Path(original).stem).replace(" ", "-")]
    return limpiar("_".join(partes + [sufijo]), 140) + "." + ext.lstrip(".").lower()


class Extractor:
    def __init__(self, cfg: dict, cat: Catalogo, detector: DetectorAdulto | None = None):
        self.cfg = cfg
        self.cat = cat
        self.detector = detector or DetectorAdulto()
        self.tamano_min = int(cfg.get("tamano_min_imagen", 120))
        self.almacen = None      # AlmacenNube para guardar en línea
        self._base_local = None  # carpeta temporal donde se preparan las imágenes antes de subirlas
        self._base_nube = ""
        ocr.configurar(cfg.get("tesseract_cmd", ""), cfg.get("idiomas_ocr", "spa+eng"))

    def _contexto(self, texto: str, nombre: str, r: Resultado, img: Image.Image | None) -> tuple[str, str, str]:
        """Marca/modelo/producto para una imagen: texto de su página o cuadro, y si no, el del archivo."""
        # Solo el texto propio de la página/cuadro: el nombre del archivo ya está reflejado en `r`
        info = analizar_texto(texto, "", self.cat)
        marca = info.marca or r.marca
        modelo = info.modelo or r.modelo
        producto = info.producto or r.producto
        if self.cfg.get("usar_ia") and img is not None and not (marca and modelo):
            try:
                datos = ia_claude.analizar(self.cfg, clave_api(self.cfg), nombre, texto, imagenes=[img],
                                           marcas_conocidas=self.cat.nombres_marcas())
                marca = _normalizar_marca(datos.get("marca", ""), self.cat) or marca
                modelo = (datos.get("modelo") or "").strip() or modelo
                producto = (datos.get("producto") or "").strip() or producto
            except Exception:
                pass
        return marca, modelo, producto

    def _carpeta(self, base: Path, marca: str, modelo: str, adulto: bool, r: Resultado) -> Path:
        if adulto:
            return base / CARPETA_ADULTO / CARPETA_EXTRAIDAS
        if r.categoria == CATEGORIA_PERSONAL and not marca:
            return base / CARPETA_EXTRAIDAS / "Personal"
        carpeta = base / CARPETA_EXTRAIDAS / (limpiar(marca) or "Sin marca")
        if modelo:
            carpeta /= limpiar(modelo)
        return carpeta

    def _es_adulta(self, img: Image.Image, r: Resultado) -> bool:
        if r.categoria in (CATEGORIA_ADULTO, CATEGORIA_REVISAR):
            return True
        puntaje, _, _ = self.detector.puntuar(img)
        return puntaje >= float(self.cfg.get("umbral_adulto", 0.45))

    def _guardar(self, datos: bytes | None, img: Image.Image | None, ext: str, destino: Path,
                 operaciones: list, origen: str) -> Path:
        destino = ruta_libre(destino)
        destino.parent.mkdir(parents=True, exist_ok=True)
        if datos is not None:
            destino.write_bytes(datos)
        else:
            if ext in ("jpg", "jpeg"):
                lectores.a_rgb(img).save(destino, quality=92)
            else:
                img.save(destino)
        if self.almacen is not None and self.almacen.es_nube:
            # En la nube: se sube la imagen a la misma subcarpeta dentro de la carpeta principal en línea
            relativa = destino.relative_to(self._base_local).as_posix()
            remoto = self.almacen.ruta_libre(self.almacen.unir(self._base_nube, relativa))
            self.almacen.subir(destino, remoto)
            operaciones.append({"origen": origen, "destino": remoto, "accion": "extraer",
                                **self.almacen.describir()})
            return destino
        operaciones.append({"origen": origen, "destino": str(destino), "accion": "extraer"})
        return destino

    def extraer(self, r: Resultado, base, operaciones: list) -> int:
        """Extrae las imágenes de un archivo ya analizado. Devuelve cuántas guardó."""
        base = Path(base)
        ruta = Path(r.ruta) if r.ruta else None
        if ruta is None or not ruta.exists():
            return 0  # archivo en línea que no se descargó (muy grande o sin contenido legible)
        guardadas = 0
        if r.tipo_archivo == "PDF":
            if ruta.suffix.lower() != ".pdf":
                return 0
            for pagina, n, datos, ext, texto in lectores.imagenes_de_pdf(ruta, self.tamano_min):
                try:
                    img = Image.open(io.BytesIO(datos))
                    img.load()
                except Exception:
                    continue
                if not texto.strip():  # página escaneada: leer el texto con OCR
                    texto = ocr.leer_texto(img, minucioso=False)
                marca, modelo, producto = self._contexto(texto, r.nombre, r, img)
                nombre = _nombre_imagen(marca, modelo, producto, r.nombre, f"p{pagina}-{n}", ext)
                carpeta = self._carpeta(base, marca, modelo, self._es_adulta(img.convert("RGB"), r), r)
                self._guardar(datos, None, ext, carpeta / nombre, operaciones, r.ruta)
                guardadas += 1
        elif lectores.es_documento_office(ruta):
            for n, datos, ext in lectores.imagenes_de_office(ruta):
                try:
                    img = Image.open(io.BytesIO(datos))
                    img.load()
                except Exception:
                    continue
                if min(img.size) < self.tamano_min:
                    continue
                marca, modelo, producto = self._contexto(ocr.leer_texto(img, minucioso=False), r.nombre, r, img)
                nombre = _nombre_imagen(marca, modelo, producto, r.nombre, f"img{n}", ext)
                carpeta = self._carpeta(base, marca, modelo, self._es_adulta(img.convert("RGB"), r), r)
                self._guardar(datos, None, ext, carpeta / nombre, operaciones, r.ruta)
                guardadas += 1
        elif r.tipo_archivo == "Video":
            for segundo, img in lectores.escenas_video(ruta, int(self.cfg.get("max_frames_extraer", 20))):
                marca, modelo, producto = self._contexto(ocr.leer_texto(img, minucioso=False), r.nombre, r, img)
                marca_tiempo = f"{int(segundo // 60):02d}m{int(segundo % 60):02d}s"
                nombre = _nombre_imagen(marca, modelo, producto, r.nombre, f"cuadro-{marca_tiempo}", "jpg")
                carpeta = self._carpeta(base, marca, modelo, self._es_adulta(img, r), r)
                self._guardar(None, img, "jpg", carpeta / nombre, operaciones, r.ruta)
                guardadas += 1
        elif r.tipo_archivo == "Imagen":
            img = lectores.cargar_imagen(ruta)
            # Formatos poco comunes (HEIC, PSD, SVG, TIFF...) se convierten a JPG/PNG para poder usarlos
            ext = r.extension.lstrip(".")
            datos = ruta.read_bytes() if ext in ("jpg", "jpeg", "png", "webp", "gif") else None
            if datos is None:
                ext = "png" if img.mode == "RGBA" else "jpg"
            nombre = _nombre_imagen(r.marca, r.modelo, r.producto, r.nombre, "imagen", ext)
            carpeta = self._carpeta(base, r.marca, r.modelo, self._es_adulta(img, r), r)
            self._guardar(datos, img, ext, carpeta / nombre, operaciones, r.ruta)
            guardadas += 1
        return guardadas


def extraer_todo(extractor: Extractor, resultados: list[Resultado], base, progreso=None, almacen=None) -> dict:
    """Extrae las imágenes de todos los archivos. `base` es la carpeta principal (local o en la nube)."""
    operaciones, errores, total = [], [], 0
    if almacen is not None and almacen.es_nube:
        import tempfile

        extractor.almacen = almacen
        extractor._base_nube = str(base)
        extractor._base_local = Path(tempfile.mkdtemp(prefix="extraidas_"))
        base_trabajo = extractor._base_local
    else:
        base_trabajo = Path(base)
    from . import duplicados

    duplicados.marcar_repetidos(resultados)  # no extraer dos veces las imágenes de archivos repetidos
    for i, r in enumerate(resultados):
        if progreso:
            progreso(i, len(resultados), r.nombre)
        if r.repetido_de:
            continue
        try:
            total += extractor.extraer(r, base_trabajo, operaciones)
        except Exception as e:
            errores.append(f"{r.nombre}: {e}")
    from .organizador import carpeta_registro

    registro = _guardar_registro(carpeta_registro(base, almacen) if almacen else Path(base) / "_registro",
                                 "extraccion", operaciones)
    if extractor._base_local is not None:
        import shutil

        shutil.rmtree(extractor._base_local, ignore_errors=True)
        extractor._base_local = None
        extractor.almacen = None
    return {"hechos": total, "errores": errores, "registro": str(registro or "")}
