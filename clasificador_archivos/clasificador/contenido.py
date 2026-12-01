"""Análisis visual: contenido para adultos, rostros y tipo de imagen."""
from __future__ import annotations

import threading

import numpy as np
from PIL import Image

try:
    import cv2
except ImportError:  # pragma: no cover
    cv2 = None

# Partes del cuerpo que NudeNet marca como contenido explícito y su peso
_ETIQUETAS_EXPLICITAS = {
    "FEMALE_GENITALIA_EXPOSED": 1.0,
    "MALE_GENITALIA_EXPOSED": 1.0,
    "ANUS_EXPOSED": 1.0,
    "FEMALE_BREAST_EXPOSED": 0.85,
    "BUTTOCKS_EXPOSED": 0.7,
}
_ETIQUETAS_SUGERENTES = {
    "FEMALE_GENITALIA_COVERED": 0.35,
    "BUTTOCKS_COVERED": 0.2,
    "FEMALE_BREAST_COVERED": 0.15,
    "BELLY_EXPOSED": 0.1,
}


class DetectorAdulto:
    """Usa NudeNet (modelo local, sin internet). Si no está instalado, usa una
    aproximación por porcentaje de piel que solo sirve para marcar 'Revisar'."""

    def __init__(self):
        self._detector = None
        self._error = None
        self._lock = threading.Lock()

    @property
    def disponible(self) -> bool:
        self._cargar()
        return self._detector is not None

    def _cargar(self):
        if self._detector is not None or self._error is not None:
            return
        with self._lock:
            if self._detector is None and self._error is None:
                try:
                    from nudenet import NudeDetector

                    self._detector = NudeDetector()
                except Exception as e:  # nudenet/onnxruntime no instalados
                    self._error = str(e)

    def puntuar(self, img: Image.Image) -> tuple[float, list[str], bool]:
        """Devuelve (puntuación 0-1, etiquetas encontradas, es_modelo_real)."""
        self._cargar()
        if self._detector is not None:
            arr = np.array(img.convert("RGBA"))  # NudeNet convierte RGBA->BGR internamente
            try:
                with self._lock:
                    detecciones = self._detector.detect(arr)
            except Exception:
                detecciones = []
            puntaje, etiquetas = 0.0, []
            for d in detecciones:
                clase, score = d.get("class", ""), float(d.get("score", 0))
                peso = _ETIQUETAS_EXPLICITAS.get(clase) or _ETIQUETAS_SUGERENTES.get(clase)
                if peso and score >= 0.35:
                    puntaje = max(puntaje, min(1.0, score * peso * 1.15))
                    etiquetas.append(clase)
            return round(puntaje, 2), sorted(set(etiquetas)), True
        return round(porcentaje_piel(img) * 0.6, 2), [], False


def porcentaje_piel(img: Image.Image) -> float:
    """Fracción aproximada de píxeles con tono de piel (YCrCb)."""
    peq = img.convert("RGB").resize((160, 160))
    ycbcr = np.array(peq.convert("YCbCr"), dtype=np.int32)
    cb, cr = ycbcr[..., 1], ycbcr[..., 2]
    mascara = (cr >= 135) & (cr <= 180) & (cb >= 85) & (cb <= 135)
    return float(mascara.mean())


_cascada = None


def contar_rostros(img: Image.Image) -> int:
    global _cascada
    if cv2 is None:
        return 0
    try:
        if _cascada is None:
            _cascada = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
        gris = np.array(img.convert("L"))
        escala = 800 / max(gris.shape)
        if escala < 1:
            gris = cv2.resize(gris, None, fx=escala, fy=escala)
        lado_min = max(30, int(min(gris.shape) * 0.06))
        caras = _cascada.detectMultiScale(gris, scaleFactor=1.1, minNeighbors=6, minSize=(lado_min, lado_min))
        return len(caras)
    except Exception:
        return 0


def estadisticas_visuales(img: Image.Image) -> dict:
    """Características simples para distinguir fotos, documentos, logotipos, capturas."""
    rgb = img.convert("RGB")
    peq = rgb.resize((200, max(2, int(200 * rgb.height / max(1, rgb.width)))))
    arr = np.asarray(peq, dtype=np.int16)
    gris = arr.mean(axis=2)
    blanco = float(((arr > 235).all(axis=2)).mean())
    saturacion = float((arr.max(axis=2) - arr.min(axis=2)).mean() / 255)
    colores = len(np.unique((arr // 32).reshape(-1, 3), axis=0))
    transparencia = 0.0
    if img.mode == "RGBA":
        alfa = np.asarray(img.split()[3])
        transparencia = float((alfa < 20).mean())
    # Borde: ¿el contorno de la imagen es casi uniforme? (fondo blanco de foto de producto)
    borde = np.concatenate([arr[0], arr[-1], arr[:, 0], arr[:, -1]])
    borde_uniforme = float((borde.std(axis=0).mean()) < 18)
    bordes_fuertes = float((np.abs(np.diff(gris, axis=1)) > 60).mean())
    return {
        "blanco": round(blanco, 3),
        "saturacion": round(saturacion, 3),
        "colores": int(colores),
        "transparencia": round(transparencia, 3),
        "borde_uniforme": borde_uniforme,
        "bordes_fuertes": round(bordes_fuertes, 3),
        "ancho": img.width,
        "alto": img.height,
    }


_RESOLUCIONES_PANTALLA = {
    (1920, 1080), (1366, 768), (1536, 864), (1440, 900), (1280, 720), (1280, 800), (2560, 1440),
    (1600, 900), (3840, 2160), (2560, 1600), (2880, 1800), (1170, 2532), (1080, 2400), (1080, 2340),
    (1080, 1920), (1284, 2778), (1179, 2556), (1290, 2796), (750, 1334), (828, 1792), (1242, 2688),
    (720, 1600), (1440, 3200), (1080, 2408),
}


def tipo_de_imagen(stats: dict, largo_texto: int, extension: str, exif: dict, nombre: str) -> str:
    ancho, alto = stats["ancho"], stats["alto"]
    nombre = nombre.lower()
    if "screenshot" in nombre or "captura" in nombre or "screen shot" in nombre or (
        (ancho, alto) in _RESOLUCIONES_PANTALLA and extension == ".png" and not exif.get("camara")
    ):
        return "Captura de pantalla"
    if largo_texto > 350 and stats["blanco"] > 0.35:
        return "Documento escaneado"
    if (stats["transparencia"] > 0.15 or (max(ancho, alto) <= 600 and stats["colores"] <= 40)) and largo_texto < 120:
        return "Logotipo"
    if exif.get("camara"):
        return "Fotografía"
    if stats["borde_uniforme"] and stats["blanco"] > 0.3 and largo_texto < 350:
        return "Foto de producto"
    if largo_texto > 120:
        return "Gráfico con texto"
    if stats["colores"] > 120:
        return "Fotografía"
    return "Gráfico o ilustración"
