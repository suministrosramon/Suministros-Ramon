"""Lectura de archivos: imágenes de cualquier formato, PDF, documentos de Office y videos."""
from __future__ import annotations

import io
import re
import zipfile
from datetime import datetime
from pathlib import Path

from PIL import Image, ImageOps

Image.MAX_IMAGE_PIXELS = 300_000_000  # permite planos/imágenes muy grandes

try:  # HEIC/HEIF/AVIF (fotos de iPhone)
    import pillow_heif

    pillow_heif.register_heif_opener()
    try:
        pillow_heif.register_avif_opener()
    except Exception:
        pass
except ImportError:
    pass

try:
    import pymupdf as fitz  # PyMuPDF
except ImportError:  # pragma: no cover
    try:
        import fitz  # versiones antiguas de PyMuPDF
    except ImportError:
        fitz = None

try:
    import cv2
except ImportError:  # pragma: no cover
    cv2 = None


EXT_IMAGEN = {
    ".jpg", ".jpeg", ".jpe", ".jfif", ".png", ".gif", ".bmp", ".dib", ".tif", ".tiff",
    ".webp", ".heic", ".heif", ".avif", ".ico", ".psd", ".tga", ".pcx", ".ppm", ".pgm",
    ".pbm", ".jp2", ".j2k", ".svg", ".dds", ".icns",
}
EXT_PDF = {".pdf", ".xps", ".oxps", ".epub", ".cbz"}
EXT_OFFICE = {".docx", ".pptx", ".xlsx", ".odt", ".odp", ".ods"}
EXT_VIDEO = {
    ".mp4", ".mov", ".avi", ".mkv", ".wmv", ".flv", ".webm", ".m4v", ".3gp", ".mpg",
    ".mpeg", ".mts", ".m2ts", ".ts", ".vob", ".ogv",
}
EXT_SOPORTADAS = EXT_IMAGEN | EXT_PDF | EXT_OFFICE | EXT_VIDEO


def tipo_de_archivo(ruta: Path) -> str:
    ext = ruta.suffix.lower()
    if ext in EXT_IMAGEN:
        return "Imagen"
    if ext in EXT_PDF:
        return "PDF"
    if ext in EXT_OFFICE:
        return "Documento"
    if ext in EXT_VIDEO:
        return "Video"
    return "Otro"


def listar_archivos(origen, recursivo: bool = True, excluir: Path | None = None) -> list[Path]:
    """Devuelve los archivos soportados en una carpeta (o la lista de archivos dada)."""
    if isinstance(origen, (list, tuple)):
        return [Path(p) for p in origen if Path(p).suffix.lower() in EXT_SOPORTADAS]
    origen = Path(origen)
    if origen.is_file():
        return [origen] if origen.suffix.lower() in EXT_SOPORTADAS else []
    iterador = origen.rglob("*") if recursivo else origen.glob("*")
    excluir = excluir.resolve() if excluir else None
    archivos = []
    for p in iterador:
        if not p.is_file() or p.suffix.lower() not in EXT_SOPORTADAS or p.name.startswith("~$"):
            continue
        if excluir is not None:
            try:
                p.resolve().relative_to(excluir)
                continue  # no volver a analizar la carpeta de destino
            except ValueError:
                pass
        archivos.append(p)
    return sorted(archivos)


# --------------------------------------------------------------------------- imágenes
def cargar_imagen(ruta: Path) -> Image.Image:
    """Abre cualquier imagen y la devuelve en RGB/RGBA, orientada correctamente."""
    ruta = Path(ruta)
    if ruta.suffix.lower() == ".svg":
        if fitz is None:
            raise RuntimeError("Para leer SVG instale PyMuPDF")
        with fitz.open(str(ruta)) as doc:
            pix = doc[0].get_pixmap(dpi=150)
            return Image.open(io.BytesIO(pix.tobytes("png"))).convert("RGB")
    img = Image.open(ruta)
    try:
        img.seek(0)  # primer cuadro de GIF/TIFF animados
    except EOFError:
        pass
    img = ImageOps.exif_transpose(img)
    if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
        return img.convert("RGBA")
    return img.convert("RGB")


def a_rgb(img: Image.Image, fondo=(255, 255, 255)) -> Image.Image:
    if img.mode == "RGBA":
        base = Image.new("RGB", img.size, fondo)
        base.paste(img, mask=img.split()[3])
        return base
    return img.convert("RGB")


def info_exif(ruta: Path) -> dict:
    """Datos de cámara y fecha (si existen)."""
    datos = {}
    try:
        with Image.open(ruta) as img:
            exif = img.getexif()
            if exif:
                datos["camara"] = " ".join(
                    str(exif.get(t, "")).strip("\x00 ") for t in (271, 272)
                ).strip()
                fecha = exif.get(306) or exif.get_ifd(0x8769).get(36867)
                if fecha:
                    datos["fecha"] = str(fecha)
                datos["software"] = str(exif.get(305, "")).strip("\x00 ")
    except Exception:
        pass
    return datos


def fecha_archivo(ruta: Path, exif: dict | None = None) -> datetime:
    if exif and exif.get("fecha"):
        try:
            return datetime.strptime(exif["fecha"][:19], "%Y:%m:%d %H:%M:%S")
        except ValueError:
            pass
    return datetime.fromtimestamp(Path(ruta).stat().st_mtime)


# --------------------------------------------------------------------------- PDF
def leer_pdf(ruta: Path, max_paginas: int = 15):
    """Devuelve lista de dicts {pagina, texto, imagen (PIL o None si tiene texto)}."""
    if fitz is None:
        raise RuntimeError("Instale PyMuPDF (pip install pymupdf) para leer PDF")
    paginas = []
    with fitz.open(str(ruta)) as doc:
        for i, page in enumerate(doc):
            if i >= max_paginas:
                break
            texto = page.get_text("text") or ""
            imagen = None
            # Página escaneada (sin texto) o la primera página: se renderiza para OCR / análisis visual
            if len(texto.strip()) < 40 or i == 0:
                pix = page.get_pixmap(dpi=200 if len(texto.strip()) < 40 else 110)
                imagen = Image.open(io.BytesIO(pix.tobytes("png"))).convert("RGB")
            paginas.append({"pagina": i + 1, "texto": texto, "imagen": imagen,
                            "escaneada": len(texto.strip()) < 40})
    return paginas


def imagenes_de_pdf(ruta: Path, tamano_min: int = 120):
    """Genera (pagina, indice, bytes, extension, texto_pagina) de las imágenes incrustadas."""
    if fitz is None:
        raise RuntimeError("Instale PyMuPDF (pip install pymupdf)")
    vistos = set()
    with fitz.open(str(ruta)) as doc:
        for num, page in enumerate(doc, start=1):
            texto = page.get_text("text") or ""
            n = 0
            for info in page.get_images(full=True):
                xref = info[0]
                if xref in vistos:
                    continue
                vistos.add(xref)
                try:
                    datos = doc.extract_image(xref)
                except Exception:
                    continue
                if not datos or min(datos.get("width", 0), datos.get("height", 0)) < tamano_min:
                    continue
                ext = datos.get("ext", "png")
                contenido = datos["image"]
                if ext in ("jpx", "jb2", "jbig2", "pam", "pnm", "ppm"):  # formatos raros -> PNG
                    try:
                        pix = fitz.Pixmap(doc, xref)
                        if pix.n - pix.alpha >= 4:
                            pix = fitz.Pixmap(fitz.csRGB, pix)
                        contenido, ext = pix.tobytes("png"), "png"
                    except Exception:
                        continue
                n += 1
                yield num, n, contenido, ext, texto


# --------------------------------------------------------------------------- Office
_RE_ETIQUETAS = re.compile(r"<[^>]+>")


def leer_office(ruta: Path) -> str:
    """Extrae el texto de .docx/.pptx/.xlsx/.odt (sin dependencias extra)."""
    partes = []
    with zipfile.ZipFile(ruta) as z:
        for nombre in z.namelist():
            if nombre.endswith(".xml") and (
                nombre.startswith(("word/document", "word/header", "word/footer", "ppt/slides/slide",
                                   "xl/sharedStrings", "content.xml"))
            ):
                xml = z.read(nombre).decode("utf-8", "ignore")
                xml = re.sub(r"</(w:p|a:p|text:p|si)>", "\n", xml)
                partes.append(_RE_ETIQUETAS.sub(" ", xml))
    texto = "\n".join(partes)
    return re.sub(r"[ \t]+", " ", texto)


def imagenes_de_office(ruta: Path):
    """Genera (indice, bytes, extension) de las imágenes incrustadas en documentos Office."""
    with zipfile.ZipFile(ruta) as z:
        n = 0
        for nombre in z.namelist():
            if "/media/" in nombre or nombre.startswith("Pictures/"):
                ext = Path(nombre).suffix.lower().lstrip(".")
                if ext in ("png", "jpg", "jpeg", "gif", "bmp", "tif", "tiff", "webp"):
                    n += 1
                    yield n, z.read(nombre), ext


def primera_imagen_office(ruta: Path) -> Image.Image | None:
    for _, datos, _ in imagenes_de_office(ruta):
        try:
            return Image.open(io.BytesIO(datos)).convert("RGB")
        except Exception:
            continue
    return None


# --------------------------------------------------------------------------- Video
def info_video(ruta: Path) -> dict:
    if cv2 is None:
        raise RuntimeError("Instale opencv-python para analizar videos")
    cap = cv2.VideoCapture(str(ruta))
    try:
        fps = cap.get(cv2.CAP_PROP_FPS) or 0
        total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        ancho = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
        alto = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
    finally:
        cap.release()
    duracion = total / fps if fps else 0
    return {"fps": fps, "cuadros": total, "ancho": ancho, "alto": alto, "duracion": duracion}


def cuadros_video(ruta: Path, cantidad: int = 12):
    """Devuelve [(segundo, PIL.Image)] repartidos uniformemente a lo largo del video."""
    if cv2 is None:
        raise RuntimeError("Instale opencv-python para analizar videos")
    cap = cv2.VideoCapture(str(ruta))
    resultado = []
    try:
        total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        fps = cap.get(cv2.CAP_PROP_FPS) or 25
        if total <= 0:  # algunos formatos no reportan el total: leer secuencialmente
            i = 0
            while len(resultado) < cantidad:
                ok, frame = cap.read()
                if not ok:
                    break
                if i % int(fps * 2 or 1) == 0:
                    resultado.append((i / fps, _bgr_a_pil(frame)))
                i += 1
            return resultado
        indices = sorted({int(total * (k + 0.5) / cantidad) for k in range(cantidad)})
        for idx in indices:
            cap.set(cv2.CAP_PROP_POS_FRAMES, idx)
            ok, frame = cap.read()
            if ok:
                resultado.append((idx / fps, _bgr_a_pil(frame)))
    finally:
        cap.release()
    return resultado


def escenas_video(ruta: Path, maximo: int = 20, umbral: float = 0.45):
    """Cuadros representativos: uno por cada cambio de escena (comparando histogramas)."""
    if cv2 is None:
        raise RuntimeError("Instale opencv-python para analizar videos")
    cap = cv2.VideoCapture(str(ruta))
    escenas = []
    try:
        fps = cap.get(cv2.CAP_PROP_FPS) or 25
        paso = max(1, int(fps / 2))  # revisar 2 cuadros por segundo
        anterior = None
        i = 0
        while True:
            ok = cap.grab()
            if not ok:
                break
            if i % paso == 0:
                ok, frame = cap.retrieve()
                if not ok:
                    break
                hsv = cv2.cvtColor(cv2.resize(frame, (160, 90)), cv2.COLOR_BGR2HSV)
                hist = cv2.calcHist([hsv], [0, 1], None, [32, 32], [0, 180, 0, 256])
                cv2.normalize(hist, hist)
                if anterior is None or cv2.compareHist(anterior, hist, cv2.HISTCMP_BHATTACHARYYA) > umbral:
                    nitidez = cv2.Laplacian(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), cv2.CV_64F).var()
                    if nitidez > 15:  # descartar cuadros negros o muy borrosos
                        escenas.append((i / fps, _bgr_a_pil(frame)))
                        anterior = hist
                if len(escenas) >= maximo:
                    break
            i += 1
    finally:
        cap.release()
    return escenas


def _bgr_a_pil(frame) -> Image.Image:
    return Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
