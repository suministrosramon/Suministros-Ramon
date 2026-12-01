"""Descarga de archivos adjuntos de correo (IMAP) para analizarlos y acomodarlos.

Los correos NO se modifican ni se marcan como leídos: solo se descargan copias de los adjuntos.
"""
from __future__ import annotations

import email
import imaplib
import re
from datetime import datetime, timedelta
from email.header import decode_header, make_header
from email.utils import parsedate_to_datetime
from pathlib import Path

from . import lectores

PROVEEDORES = {
    "Correo de la empresa (otro servidor)": ("", 993),
    "Gmail": ("imap.gmail.com", 993),
    "Yahoo": ("imap.mail.yahoo.com", 993),
    "iCloud": ("imap.mail.me.com", 993),
    "Zoho": ("imap.zoho.com", 993),
    "Outlook / Hotmail (requiere permiso especial)": ("outlook.office365.com", 993),
}
AYUDA_CONTRASENA = (
    "Gmail, Yahoo e iCloud piden una «contraseña de aplicación» (no la contraseña normal):\n"
    "• Gmail: myaccount.google.com → Seguridad → Verificación en dos pasos → Contraseñas de aplicaciones.\n"
    "• Correo de la empresa: use el servidor IMAP que le dio su proveedor (por ejemplo mail.suempresa.com.mx).\n"
    "• Outlook/Hotmail personales ya no permiten entrar con contraseña desde otros programas; para esas "
    "cuentas reenvíe los correos a otra cuenta o descargue los adjuntos a una carpeta."
)


class ErrorCorreo(RuntimeError):
    pass


def _texto(valor) -> str:
    if not valor:
        return ""
    try:
        return str(make_header(decode_header(valor)))
    except Exception:
        return str(valor)


def _nombre_seguro(nombre: str) -> str:
    nombre = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "-", nombre).strip(" .")
    return nombre[:150] or "adjunto"


def descargar_adjuntos(servidor: str, usuario: str, contrasena: str, carpeta_local: Path, dias: int = 30,
                       buzon: str = "INBOX", puerto: int = 993, tipo: str = lectores.TIPO_TODO,
                       progreso=None, cancelado=None) -> list[dict]:
    """Descarga los adjuntos de los últimos `dias` días. Devuelve [{ruta, remitente, asunto, fecha}]."""
    carpeta_local = Path(carpeta_local)
    carpeta_local.mkdir(parents=True, exist_ok=True)
    try:
        conexion = imaplib.IMAP4_SSL(servidor, puerto, timeout=60)
    except OSError as e:
        raise ErrorCorreo(f"No se pudo conectar con el servidor «{servidor}»: {e}") from e
    try:
        try:
            conexion.login(usuario, contrasena)
        except imaplib.IMAP4.error as e:
            raise ErrorCorreo("El servidor rechazó el usuario o la contraseña.\n\n" + AYUDA_CONTRASENA) from e
        estado, _ = conexion.select(f'"{buzon}"', readonly=True)  # solo lectura: no marca como leído
        if estado != "OK":
            raise ErrorCorreo(f"No existe la carpeta de correo «{buzon}».")
        desde = (datetime.now() - timedelta(days=dias)).strftime("%d-%b-%Y")
        estado, datos = conexion.search(None, "SINCE", desde)
        ids = datos[0].split() if estado == "OK" and datos and datos[0] else []
        guardados = []
        for i, mid in enumerate(reversed(ids)):  # los más recientes primero
            if cancelado and cancelado():
                break
            if progreso:
                progreso(i, len(ids), f"Correo {i + 1} de {len(ids)}")
            estado, partes = conexion.fetch(mid, "(BODY.PEEK[])")
            if estado != "OK" or not partes or not isinstance(partes[0], tuple):
                continue
            mensaje = email.message_from_bytes(partes[0][1])
            remitente, asunto = _texto(mensaje.get("From")), _texto(mensaje.get("Subject"))
            try:
                fecha = parsedate_to_datetime(mensaje.get("Date"))
            except Exception:
                fecha = None
            for parte in mensaje.walk():
                nombre = parte.get_filename()
                if not nombre or parte.get_content_maintype() == "multipart":
                    continue
                nombre = _nombre_seguro(_texto(nombre))
                if not lectores.incluir(nombre, tipo):
                    continue
                datos_adjunto = parte.get_payload(decode=True)
                if not datos_adjunto:
                    continue
                prefijo = fecha.strftime("%Y-%m-%d") if fecha else "sin-fecha"
                destino = carpeta_local / f"{prefijo}_{nombre}"
                n = 2
                while destino.exists():
                    destino = carpeta_local / f"{prefijo}_{Path(nombre).stem} ({n}){Path(nombre).suffix}"
                    n += 1
                destino.write_bytes(datos_adjunto)
                guardados.append({"ruta": destino, "remitente": remitente, "asunto": asunto,
                                  "fecha": fecha.strftime("%Y-%m-%d") if fecha else ""})
        return guardados
    finally:
        try:
            conexion.logout()
        except Exception:
            pass
