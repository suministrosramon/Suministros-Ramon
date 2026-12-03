"""Lectura de texto en imágenes (OCR) con Tesseract."""
from __future__ import annotations

from PIL import Image, ImageFilter, ImageOps

try:
    import pytesseract
except ImportError:  # pragma: no cover
    pytesseract = None

_estado = {"configurado": None, "disponible": False, "idiomas": "eng"}


def configurar(tesseract_cmd: str, idiomas: str = "spa+eng") -> bool:
    """Prepara Tesseract; devuelve True si está disponible."""
    if pytesseract is None:
        _estado.update(configurado=tesseract_cmd, disponible=False)
        return False
    if tesseract_cmd:
        pytesseract.pytesseract.tesseract_cmd = tesseract_cmd
    try:
        instalados = set(pytesseract.get_languages(config=""))
        pedidos = [i for i in idiomas.split("+") if i in instalados] or ["eng"]
        _estado.update(configurado=tesseract_cmd, disponible=True, idiomas="+".join(pedidos))
    except Exception:
        _estado.update(configurado=tesseract_cmd, disponible=False)
    return _estado["disponible"]


def disponible() -> bool:
    return _estado["disponible"]


def _preparar(img: Image.Image) -> Image.Image:
    if img.mode == "RGBA":
        fondo = Image.new("RGB", img.size, (255, 255, 255))
        fondo.paste(img, mask=img.split()[3])
        img = fondo
    gris = ImageOps.grayscale(img)
    ancho, alto = gris.size
    lado_mayor = max(ancho, alto)
    if lado_mayor < 1400:  # ampliar imágenes pequeñas mejora mucho la lectura
        factor = min(3.0, 1800 / max(1, lado_mayor))
        gris = gris.resize((int(ancho * factor), int(alto * factor)), Image.LANCZOS)
    elif lado_mayor > 4000:
        factor = 4000 / lado_mayor
        gris = gris.resize((int(ancho * factor), int(alto * factor)), Image.LANCZOS)
    gris = ImageOps.autocontrast(gris, cutoff=1)
    return gris.filter(ImageFilter.SHARPEN)


def leer_texto(img: Image.Image, minucioso: bool = True) -> str:
    """Devuelve el texto encontrado en la imagen ('' si no hay OCR disponible)."""
    if not _estado["disponible"]:
        return ""
    preparada = _preparar(img)
    try:
        texto = pytesseract.image_to_string(preparada, lang=_estado["idiomas"], config="--psm 3")
        if minucioso and len(texto.strip()) < 15:
            # Logotipos, etiquetas o texto suelto: probar modo de "texto disperso" y también invertido
            texto2 = pytesseract.image_to_string(preparada, lang=_estado["idiomas"], config="--psm 11")
            texto3 = pytesseract.image_to_string(ImageOps.invert(preparada), lang=_estado["idiomas"],
                                                 config="--psm 11")
            texto = "\n".join(t for t in (texto, texto2, texto3) if t.strip())
        return texto
    except Exception:
        return ""
