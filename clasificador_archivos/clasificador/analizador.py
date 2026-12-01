"""Análisis completo de un archivo: texto, marca, modelo, tipo y categoría de contenido."""
from __future__ import annotations

import hashlib
from dataclasses import asdict, dataclass, field
from pathlib import Path

from . import contenido, duplicados, ia_claude, lectores, ocr
from .catalogo import Catalogo
from .config import clave_api
from .extraccion import analizar_texto

CATEGORIA_TRABAJO = "Trabajo"
CATEGORIA_PERSONAL = "Personal"
CATEGORIA_ADULTO = "Adulto"
CATEGORIA_REVISAR = "Revisar"
CATEGORIA_SIN = "Sin clasificar"
CATEGORIAS = [CATEGORIA_TRABAJO, CATEGORIA_PERSONAL, CATEGORIA_ADULTO, CATEGORIA_REVISAR, CATEGORIA_SIN]


@dataclass
class Resultado:
    ruta: str
    nombre: str
    extension: str
    tipo_archivo: str = ""          # Imagen, PDF, Documento, Video
    tipo_imagen: str = ""           # Foto de producto, Logotipo, Documento escaneado...
    tipo_documento: str = ""        # Ficha técnica, Factura...
    categoria: str = CATEGORIA_SIN  # Trabajo, Personal, Adulto, Revisar, Sin clasificar
    marca: str = ""
    modelo: str = ""
    producto: str = ""
    descripcion: str = ""
    texto: str = ""
    puntaje_adulto: float = 0.0
    rostros: int = 0
    camara: str = ""
    confianza: float = 0.0
    fecha: str = ""                 # AAAA-MM-DD
    huella: str = ""
    metodo: str = "Local"
    nuevo_nombre: str = ""
    tamano: int = 0
    origen: str = "computadora"     # computadora, nube, correo
    cuenta: str = ""                # cuenta en línea (por ejemplo "GoogleDrive:")
    ruta_nube: str = ""             # ruta del archivo dentro de la cuenta en línea
    hash_nube: str = ""             # huella del contenido que da el servicio en línea
    repetido_de: str = ""           # si es copia exacta de otro archivo
    parecido_a: str = ""            # si es una foto casi igual a otra
    huella_visual: str = ""         # para encontrar fotos casi iguales
    no_repetido: bool = False       # el usuario indicó que no es repetido
    proporcion: float = 0.0         # ancho / alto de la imagen
    error: str = ""
    notas: list = field(default_factory=list)

    def a_dict(self) -> dict:
        d = asdict(self)
        d["notas"] = "; ".join(self.notas)
        return d


def huella_rapida(ruta: Path) -> str:
    """Huella para detectar duplicados sin leer archivos enormes completos."""
    h = hashlib.sha1()
    tam = ruta.stat().st_size
    h.update(str(tam).encode())
    with open(ruta, "rb") as f:
        h.update(f.read(1024 * 1024))
        if tam > 2 * 1024 * 1024:
            f.seek(-1024 * 1024, 2)
            h.update(f.read())
    return h.hexdigest()[:16]


def _normalizar_marca(nombre: str, cat: Catalogo) -> str:
    """Convierte la marca que devolvió la IA al nombre del catálogo, si coincide."""
    if not nombre:
        return ""
    for m in cat.marcas:
        for rx, _ in m.patrones_nombre:
            if rx.fullmatch(nombre.strip()) or rx.search(nombre):
                return m.nombre
    return nombre.strip()


class Analizador:
    def __init__(self, cfg: dict, cat: Catalogo, detector: contenido.DetectorAdulto | None = None):
        self.cfg = cfg
        self.cat = cat
        self.detector = detector or contenido.DetectorAdulto()
        ocr.configurar(cfg.get("tesseract_cmd", ""), cfg.get("idiomas_ocr", "spa+eng"))

    # ------------------------------------------------------------------ público
    def analizar(self, ruta, solo_nombre: bool = False) -> Resultado:
        """Analiza un archivo. Con `solo_nombre` (archivo en línea muy grande) no se lee el contenido."""
        ruta = Path(ruta)
        r = Resultado(ruta=str(ruta), nombre=ruta.name, extension=ruta.suffix.lower(),
                      tipo_archivo=lectores.tipo_de_archivo(ruta))
        try:
            if ruta.exists():
                r.tamano = ruta.stat().st_size
                r.huella = huella_rapida(ruta)
            imagenes_ia: list = []
            if solo_nombre:
                r.tipo_imagen = r.tipo_archivo
                r.notas.append("Analizado solo por el nombre (archivo muy grande para descargar)")
            elif r.tipo_archivo == "Imagen":
                imagenes_ia = self._analizar_imagen(ruta, r)
            elif r.tipo_archivo == "PDF":
                imagenes_ia = self._analizar_pdf(ruta, r)
            elif r.tipo_archivo == "Video":
                imagenes_ia = self._analizar_video(ruta, r)
            elif lectores.es_documento_office(ruta):
                imagenes_ia = self._analizar_office(ruta, r)
            elif r.tipo_archivo in ("Word", "Excel", "PowerPoint", "Texto"):
                r.texto = lectores.leer_texto_simple(ruta)
                r.tipo_imagen = r.tipo_archivo
            else:  # audio, comprimidos, programas, planos...: solo se usa el nombre del archivo
                r.tipo_imagen = r.tipo_archivo

            info = analizar_texto(r.texto, r.nombre, self.cat)
            r.marca, r.modelo, r.producto = info.marca, info.modelo, info.producto
            r.tipo_documento = info.tipo_documento
            r.descripcion = r.descripcion or info.titulo
            r.confianza = round((info.confianza_marca + info.confianza_modelo) / 2, 2)
            if r.tipo_documento and r.tipo_archivo in ("Imagen", "PDF") and r.tipo_imagen in (
                    "Documento escaneado", "Gráfico con texto", "Documento PDF"):
                r.tipo_imagen = r.tipo_documento if r.tipo_documento == "Ficha técnica" else r.tipo_imagen
            r.categoria = self._categoria(r, info.puntos_trabajo)

            if self.cfg.get("usar_ia"):
                self._con_ia(ruta, r, imagenes_ia)
        except Exception as e:  # un archivo dañado no detiene todo el proceso
            r.error = f"{type(e).__name__}: {e}"
            r.categoria = CATEGORIA_SIN
        if not r.fecha:
            try:
                r.fecha = lectores.fecha_archivo(ruta).strftime("%Y-%m-%d")
            except OSError:
                pass
        return r

    # ------------------------------------------------------------------ por tipo
    def _revisar_adulto(self, img, r: Resultado) -> float:
        puntaje, etiquetas, real = self.detector.puntuar(img)
        if etiquetas:
            r.notas.append("Detectado: " + ", ".join(etiquetas))
        if not real:
            r.notas.append("Detector de desnudos no instalado (se usó estimación de piel)")
        r.puntaje_adulto = max(r.puntaje_adulto, puntaje)
        return puntaje

    def _analizar_imagen(self, ruta: Path, r: Resultado) -> list:
        img = lectores.cargar_imagen(ruta)
        exif = lectores.info_exif(ruta)
        if exif.get("fecha"):
            r.fecha = lectores.fecha_archivo(ruta, exif).strftime("%Y-%m-%d")
        if exif.get("camara"):
            r.camara = exif["camara"]
        r.huella_visual = duplicados.huella_visual(img)
        r.proporcion = round(img.width / max(1, img.height), 3)
        r.texto = ocr.leer_texto(img)
        r.rostros = contenido.contar_rostros(img)
        self._revisar_adulto(img, r)
        stats = contenido.estadisticas_visuales(img)
        r.tipo_imagen = contenido.tipo_de_imagen(stats, len(r.texto.strip()), r.extension, exif, r.nombre)
        return [img]

    def _analizar_pdf(self, ruta: Path, r: Resultado) -> list:
        paginas = lectores.leer_pdf(ruta, int(self.cfg.get("max_paginas_pdf", 15)))
        textos, vistas = [], []
        escaneadas = 0
        for p in paginas:
            texto = p["texto"]
            if p["escaneada"] and p["imagen"] is not None:
                escaneadas += 1
                texto = ocr.leer_texto(p["imagen"], minucioso=False)
            textos.append(texto)
            if p["imagen"] is not None and len(vistas) < 3:
                vistas.append(p["imagen"])
        r.texto = "\n".join(textos)
        r.tipo_imagen = "Documento escaneado" if escaneadas and escaneadas == len(paginas) else "Documento PDF"
        if vistas:
            self._revisar_adulto(vistas[0], r)
        # Revisar también las imágenes incrustadas grandes (hasta 6)
        import io
        from PIL import Image
        for i, (_, _, datos, _, _) in enumerate(lectores.imagenes_de_pdf(ruta, 300)):
            if i >= 6:
                break
            try:
                self._revisar_adulto(Image.open(io.BytesIO(datos)).convert("RGB"), r)
            except Exception:
                continue
        r.notas.append(f"{len(paginas)} página(s) analizada(s)")
        return vistas

    def _analizar_office(self, ruta: Path, r: Resultado) -> list:
        r.texto = lectores.leer_office(ruta)
        r.tipo_imagen = r.tipo_archivo
        img = lectores.primera_imagen_office(ruta)
        if img is not None:
            self._revisar_adulto(img, r)
            return [img]
        return []

    def _analizar_video(self, ruta: Path, r: Resultado) -> list:
        info = lectores.info_video(ruta)
        r.tipo_imagen = "Video"
        r.notas.append(f"{int(info['duracion'] // 60)}:{int(info['duracion'] % 60):02d} min, "
                       f"{info['ancho']}x{info['alto']}")
        cuadros = lectores.cuadros_video(ruta, int(self.cfg.get("frames_video", 12)))
        if not cuadros:
            raise RuntimeError("No se pudieron leer cuadros del video (formato no soportado o dañado)")
        umbral = float(self.cfg.get("umbral_adulto", 0.45))
        sobre_umbral = 0
        textos = []
        for i, (_, img) in enumerate(cuadros):
            if self._revisar_adulto(img, r) >= umbral:
                sobre_umbral += 1
            r.rostros = max(r.rostros, contenido.contar_rostros(img))
            if i % 3 == 1:  # OCR en algunos cuadros (títulos, etiquetas, empaques)
                textos.append(ocr.leer_texto(img, minucioso=False))
        r.texto = "\n".join(t for t in textos if t.strip())
        # Un solo cuadro dudoso no basta para marcar un video completo como adulto
        if sobre_umbral == 1 and r.puntaje_adulto < 0.8 and len(cuadros) > 3:
            r.puntaje_adulto = round(umbral * 0.9, 2)
            r.notas.append("Un cuadro con posible contenido sensible")
        paso = max(1, len(cuadros) // 4)
        return [img for _, img in cuadros[::paso]][:4]

    # ------------------------------------------------------------------ decisión
    def _categoria(self, r: Resultado, puntos_trabajo: int) -> str:
        umbral = float(self.cfg.get("umbral_adulto", 0.45))
        if r.puntaje_adulto >= umbral:
            return CATEGORIA_ADULTO if self.detector.disponible else CATEGORIA_REVISAR
        trabajo = 0
        trabajo += 3 if r.marca else 0
        trabajo += 3 if r.tipo_documento else 0
        trabajo += 2 if r.producto else 0
        trabajo += 1 if r.modelo else 0
        trabajo += min(puntos_trabajo, 3)
        if r.tipo_imagen in ("Documento escaneado", "Documento PDF", "Documento", "Logotipo",
                             "Foto de producto", "Ficha técnica", "Gráfico con texto", "Excel",
                             "PowerPoint", "Diseño o plano"):
            trabajo += 2
        personal = 0
        personal += 2 if r.camara else 0
        personal += 2 if r.rostros else 0
        personal += 1 if r.tipo_imagen in ("Fotografía", "Video") else 0
        personal += 1 if r.tipo_imagen == "Captura de pantalla" and trabajo < 3 else 0
        if trabajo >= 3 and trabajo >= personal:
            return CATEGORIA_TRABAJO
        if personal >= 2:
            return CATEGORIA_PERSONAL
        if trabajo >= 2:
            return CATEGORIA_TRABAJO
        return CATEGORIA_SIN

    def _con_ia(self, ruta: Path, r: Resultado, imagenes: list) -> None:
        try:
            datos = ia_claude.analizar(
                self.cfg, clave_api(self.cfg), r.nombre, r.texto, imagenes=imagenes,
                pdf=ruta if r.extension == ".pdf" else None, marcas_conocidas=self.cat.nombres_marcas(),
            )
        except Exception as e:
            r.notas.append(f"IA no disponible: {e}")
            return
        r.metodo = "IA (Claude)"
        if datos.get("rechazado"):
            r.categoria = CATEGORIA_REVISAR
            r.notas.append("La IA no pudo analizar este archivo; revíselo manualmente")
            return
        mapa = {"Trabajo": CATEGORIA_TRABAJO, "Personal": CATEGORIA_PERSONAL, "Adulto": CATEGORIA_ADULTO}
        cat_ia = mapa.get(datos.get("categoria", ""), "")
        if r.categoria != CATEGORIA_ADULTO and cat_ia:  # el detector local de desnudos tiene prioridad
            r.categoria = cat_ia
        r.marca = _normalizar_marca(datos.get("marca", ""), self.cat) or r.marca
        r.modelo = (datos.get("modelo") or "").strip() or r.modelo
        r.producto = (datos.get("producto") or "").strip() or r.producto
        r.tipo_documento = (datos.get("tipo_documento") or "").strip() or r.tipo_documento
        if r.tipo_archivo == "Imagen" and datos.get("tipo_imagen"):
            r.tipo_imagen = datos["tipo_imagen"]
        r.descripcion = (datos.get("descripcion") or "").strip() or r.descripcion
        try:
            r.confianza = float(datos.get("confianza", r.confianza))
        except (TypeError, ValueError):
            pass
