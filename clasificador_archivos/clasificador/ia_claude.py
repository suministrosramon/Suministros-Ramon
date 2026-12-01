"""Análisis profundo opcional con Claude (requiere clave de API y conexión a internet).

Claude "mira" la imagen, las páginas del PDF o los cuadros del video y devuelve
categoría, marca, modelo, tipo de producto y una descripción corta en JSON.
"""
from __future__ import annotations

import base64
import io
import json
from pathlib import Path

from PIL import Image

try:
    import anthropic
except ImportError:  # pragma: no cover
    anthropic = None

CATEGORIAS = ["Trabajo", "Personal", "Adulto", "Indeterminado"]

_ESQUEMA = {
    "type": "object",
    "properties": {
        "categoria": {"type": "string", "enum": CATEGORIAS},
        "tipo_imagen": {"type": "string"},
        "tipo_documento": {"type": "string"},
        "marca": {"type": "string"},
        "modelo": {"type": "string"},
        "producto": {"type": "string"},
        "descripcion": {"type": "string"},
        "confianza": {"type": "number"},
    },
    "required": ["categoria", "tipo_imagen", "tipo_documento", "marca", "modelo", "producto",
                 "descripcion", "confianza"],
    "additionalProperties": False,
}

_INSTRUCCIONES = """Eres un asistente que organiza los archivos de una empresa mexicana que distribuye \
equipo de protección personal y seguridad industrial (guantes, cascos, lentes, respiradores, calzado, \
arneses, ropa de protección, señalización, etc.).

Analiza con detalle el archivo que se te muestra (imagen, páginas de un PDF o cuadros de un video) y \
el texto extraído por OCR, y responde SOLO con el JSON pedido:

- categoria: "Trabajo" si es material de trabajo (productos, fichas técnicas, hojas de seguridad, \
facturas, cotizaciones, catálogos, logotipos de marcas, fotos de producto, documentos de la empresa); \
"Personal" si son fotos o videos personales (familia, amigos, viajes, selfies, mascotas, comida, \
memes, etc.); "Adulto" si contiene desnudos o contenido sexual explícito; "Indeterminado" si no se \
puede saber.
- tipo_imagen: uno de "Ficha técnica", "Documento escaneado", "Foto de producto", "Logotipo", \
"Captura de pantalla", "Fotografía", "Gráfico con texto", "Gráfico o ilustración", "Video".
- tipo_documento: "Ficha técnica", "Hoja de seguridad", "Factura", "Cotización", "Orden de compra", \
"Remisión", "Certificado", "Manual o instructivo", "Catálogo", "Lista de precios" o "" si no aplica.
- marca: el fabricante o marca del producto tal como aparece (por ejemplo 3M, MSA, Ansell, \
Safe-Fit, Steelpro). Prefiere estas marcas conocidas si coinciden: {marcas}. "" si no se ve ninguna.
- modelo: el modelo, número de parte, código o SKU del producto principal (por ejemplo 6200, \
SF1501, V-Gard 500). "" si no aparece. No inventes datos.
- producto: tipo de producto en español y en plural ("Guantes", "Cascos", "Lentes y gafas", \
"Protección respiratoria", "Calzado de seguridad", "Ropa de protección", "Protección auditiva", \
"Protección contra caídas", etc.) o "" si no aplica.
- descripcion: máximo 8 palabras que describan el contenido.
- confianza: de 0 a 1, qué tan seguro estás de la marca y el modelo."""


def disponible() -> bool:
    return anthropic is not None


def _imagen_a_bloque(img: Image.Image, lado_max: int = 1568) -> dict:
    img = img.convert("RGB")
    img.thumbnail((lado_max, lado_max))
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=85)
    return {
        "type": "image",
        "source": {"type": "base64", "media_type": "image/jpeg",
                   "data": base64.standard_b64encode(buf.getvalue()).decode("ascii")},
    }


def analizar(cfg: dict, clave: str, nombre_archivo: str, texto: str,
             imagenes: list[Image.Image] | None = None, pdf: Path | None = None,
             marcas_conocidas: list[str] | None = None) -> dict:
    """Devuelve el dict del esquema. Lanza RuntimeError con un mensaje claro si falla."""
    if anthropic is None:
        raise RuntimeError("Instale el paquete 'anthropic' (pip install anthropic)")
    if not clave:
        raise RuntimeError("Falta la clave de API de Claude (Configuración)")

    contenido = []
    if pdf is not None and pdf.stat().st_size < 25 * 1024 * 1024:
        contenido.append({
            "type": "document",
            "source": {"type": "base64", "media_type": "application/pdf",
                       "data": base64.standard_b64encode(pdf.read_bytes()).decode("ascii")},
        })
    for img in (imagenes or [])[:6]:
        contenido.append(_imagen_a_bloque(img))
    contenido.append({
        "type": "text",
        "text": f"Nombre del archivo: {nombre_archivo}\n\nTexto extraído (OCR, puede tener errores):\n"
                f"{(texto or '')[:6000]}",
    })

    cliente = anthropic.Anthropic(api_key=clave, max_retries=3, timeout=180)
    try:
        respuesta = cliente.beta.messages.create(
            model=cfg.get("modelo_ia") or "claude-opus-5-5",
            max_tokens=4000,
            system=_INSTRUCCIONES.format(marcas=", ".join(marcas_conocidas or [])),
            messages=[{"role": "user", "content": contenido}],
            output_config={"effort": cfg.get("esfuerzo_ia") or "low",
                           "format": {"type": "json_schema", "schema": _ESQUEMA}},
            # Si el modelo declina analizar el archivo, la API reintenta con el modelo de respaldo recomendado
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )
    except anthropic.AuthenticationError as e:
        raise RuntimeError("Clave de API de Claude inválida") from e
    except anthropic.RateLimitError as e:
        raise RuntimeError("Límite de uso de la API alcanzado; intente más tarde") from e
    except anthropic.APIStatusError as e:
        raise RuntimeError(f"Error de la API de Claude ({e.status_code}): {e.message}") from e
    except anthropic.APIConnectionError as e:
        raise RuntimeError("Sin conexión con la API de Claude") from e

    if respuesta.stop_reason == "refusal":
        # El contenido no pudo analizarse: se manda a revisión manual
        return {"categoria": "Indeterminado", "tipo_imagen": "", "tipo_documento": "", "marca": "",
                "modelo": "", "producto": "", "descripcion": "Requiere revisión manual",
                "confianza": 0.0, "rechazado": True}
    texto_json = next((b.text for b in respuesta.content if b.type == "text"), "")
    try:
        return json.loads(texto_json)
    except ValueError as e:
        raise RuntimeError("La respuesta de Claude no fue JSON válido") from e
