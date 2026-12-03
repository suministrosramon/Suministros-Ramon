"""Pruebas: python -m pytest tests"""
import sys
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from clasificador import organizador  # noqa: E402
from clasificador.analizador import Analizador, Resultado  # noqa: E402
from clasificador.catalogo import cargar_catalogo  # noqa: E402
from clasificador.config import VALORES_POR_DEFECTO  # noqa: E402
from clasificador.extraccion import analizar_texto  # noqa: E402


@pytest.fixture(scope="module")
def cat():
    return cargar_catalogo()


def test_ficha_tecnica(cat):
    texto = "FICHA TÉCNICA\nRespirador de media cara 3M™ Serie 6000\nModelo: 6200\nCumple NIOSH. Peso 82 g."
    i = analizar_texto(texto, "documento.pdf", cat)
    assert (i.marca, i.modelo, i.producto, i.tipo_documento) == ("3M", "6200", "Protección respiratoria",
                                                                 "Ficha técnica")


@pytest.mark.parametrize("nombre, marca, modelo", [
    ("Safe-Fit_1501.jpg", "Safe-Fit", "1501"),
    ("SF1501_2__57557.jpg", "", "SF1501"),
    ("IMG_2031.jpg", "", ""),
    ("diapositiva1.jpg", "", ""),
    ("msa.png", "MSA", ""),
])
def test_nombre_de_archivo(cat, nombre, marca, modelo):
    i = analizar_texto("", nombre, cat)
    assert (i.marca, i.modelo) == (marca, modelo)


def test_normas_y_unidades_no_son_modelo(cat):
    i = analizar_texto("Guante Ansell cumple EN388 y ANSI A4, peso 250G, 12V, 2024", "x.pdf", cat)
    assert i.modelo == ""


def test_nombre_sugerido_y_carpetas():
    r = Resultado(ruta="x", nombre="doc (1).pdf", extension=".pdf", tipo_archivo="PDF", categoria="Trabajo",
                  marca="3M", modelo="6200", producto="Protección respiratoria", tipo_documento="Ficha técnica")
    assert organizador.nombre_sugerido(r, VALORES_POR_DEFECTO["plantilla_nombre"]) == \
        "3M_6200_Protección-respiratoria_Ficha-técnica.pdf"
    assert organizador.carpeta_relativa(r, "marca") == Path("Trabajo/3M/6200/Ficha técnica")
    assert organizador.carpeta_relativa(r, "producto") == Path("Trabajo/Protección respiratoria/3M")
    assert organizador.carpeta_relativa(r, "tipo") == Path("Trabajo/Ficha técnica/3M")
    r.categoria = "Adulto"
    assert organizador.carpeta_relativa(r, "marca") == Path(organizador.CARPETA_ADULTO)


def test_limpiar_nombres_invalidos_windows():
    assert organizador.limpiar('Modelo: 6200/07 "A"?') == "Modelo- 6200-07 -A"
    assert organizador.limpiar("CON") == "_CON"


def _imagen_con_texto(ruta: Path, texto: str):
    img = Image.new("RGB", (900, 300), "white")
    ImageDraw.Draw(img).text((20, 120), texto, fill="black")
    img.save(ruta)


def test_clasificar_y_deshacer(tmp_path, cat):
    origen = tmp_path / "entrada"
    origen.mkdir()
    _imagen_con_texto(origen / "Safe-Fit_1501.png", "Bota")
    (origen / "copia.png").write_bytes((origen / "Safe-Fit_1501.png").read_bytes())
    cfg = dict(VALORES_POR_DEFECTO)
    analizador = Analizador(cfg, cat)
    resultados = []
    for p in sorted(origen.iterdir()):
        r = analizador.analizar(p)
        r.nuevo_nombre = organizador.nombre_sugerido(r, cfg["plantilla_nombre"])
        resultados.append(r)
    destino = tmp_path / "salida"
    res = organizador.clasificar(resultados, destino, "marca", mover=True)
    assert res["hechos"] == 2 and not res["errores"]
    assert list(origen.iterdir()) == []
    assert any((destino / organizador.CARPETA_REPETIDOS).iterdir())  # el archivo repetido se separa
    organizador.deshacer(res["registro"])
    assert sorted(p.name for p in origen.iterdir()) == ["Safe-Fit_1501.png", "copia.png"]


def test_renombrar_en_su_lugar(tmp_path):
    f = tmp_path / "a.png"
    Image.new("RGB", (10, 10)).save(f)
    r = Resultado(ruta=str(f), nombre="a.png", extension=".png", nuevo_nombre="MSA_V-Gard.png")
    res = organizador.renombrar_en_su_lugar([r], tmp_path)
    assert res["hechos"] == 1 and (tmp_path / "MSA_V-Gard.png").exists()
    organizador.deshacer(res["registro"])
    assert f.exists()


# ----------------------------------------------------------------------------- tipos y repetidos
from clasificador import duplicados, lectores  # noqa: E402


def test_botones_documentos_y_videos(tmp_path):
    for n in ("a.mp4", "b.docx", "c.xlsx", "d.jpg", "desktop.ini", "~$temp.docx", "e.zip"):
        (tmp_path / n).write_bytes(b"x")
    docs = {p.name for p in lectores.listar_archivos(tmp_path, tipo=lectores.TIPO_DOCUMENTOS)}
    videos = {p.name for p in lectores.listar_archivos(tmp_path, tipo=lectores.TIPO_VIDEOS)}
    assert docs == {"b.docx", "c.xlsx", "d.jpg", "e.zip"}
    assert videos == {"a.mp4"}


def test_documentos_sin_marca_van_por_tipo():
    r = Resultado(ruta="x", nombre="ventas.xlsx", extension=".xlsx", tipo_archivo="Excel", categoria="Trabajo")
    assert organizador.carpeta_relativa(r, "marca") == Path("Trabajo/Documentos/Excel")
    r.tipo_documento = "Factura"
    assert organizador.carpeta_relativa(r, "marca") == Path("Trabajo/Documentos/Factura")
    r.categoria = "Sin clasificar"
    assert organizador.carpeta_relativa(r, "marca") == Path("Sin clasificar/Excel")


def test_repetidos_exactos_con_distinto_nombre(tmp_path):
    contenido = b"contenido de la factura" * 100
    nombres = ["factura (1).pdf", "factura.pdf", "otra copia - copia.pdf"]
    resultados = []
    for n in nombres:
        (tmp_path / n).write_bytes(contenido)
        resultados.append(Resultado(ruta=str(tmp_path / n), nombre=n, extension=".pdf", tamano=len(contenido)))
    (tmp_path / "distinto.pdf").write_bytes(b"otro" * 100)
    resultados.append(Resultado(ruta=str(tmp_path / "distinto.pdf"), nombre="distinto.pdf", extension=".pdf",
                                tamano=400))
    resumen = duplicados.marcar_repetidos(resultados)
    assert resumen["exactos"] == 2
    conservado = [r for r in resultados if not r.repetido_de]
    assert sorted(r.nombre for r in conservado) == ["distinto.pdf", "factura.pdf"]  # se queda el nombre limpio
    assert organizador.carpeta_relativa(resultados[0], "marca") == Path(organizador.CARPETA_REPETIDOS)


def test_fotos_parecidas():
    base = Image.new("RGB", (400, 300))
    d = ImageDraw.Draw(base)
    for i in range(0, 400, 40):
        d.rectangle([i, 0, i + 20, 300], fill=(i % 255, 120, 200))
    d.ellipse([100, 50, 300, 250], fill="yellow")
    reducida = base.resize((200, 150))
    otra = Image.new("RGB", (400, 300), "white")
    ImageDraw.Draw(otra).line([0, 0, 400, 300], fill="black", width=30)
    rs = []
    for nombre, img in (("foto.jpg", base), ("foto_whatsapp.jpg", reducida), ("otra.jpg", otra)):
        rs.append(Resultado(ruta="", nombre=nombre, extension=".jpg", tipo_archivo="Imagen",
                            huella_visual=duplicados.huella_visual(img), proporcion=img.width / img.height))
    assert duplicados.marcar_repetidos(rs)["parecidas"] == 1
    assert rs[1].parecido_a == "foto.jpg" and not rs[2].parecido_a


def test_no_repite_lo_que_ya_estaba_en_destino(tmp_path, cat):
    destino = tmp_path / "destino" / "Trabajo"
    destino.mkdir(parents=True)
    _imagen_con_texto(destino / "ya_acomodado.png", "Hola")
    entrada = tmp_path / "entrada"
    entrada.mkdir()
    (entrada / "nuevo.png").write_bytes((destino / "ya_acomodado.png").read_bytes())
    r = Analizador(dict(VALORES_POR_DEFECTO), cat).analizar(entrada / "nuevo.png")
    organizador.clasificar([r], tmp_path / "destino", "marca")
    assert r.repetido_de.startswith("ya estaba en el destino")
    assert (tmp_path / "destino" / organizador.CARPETA_REPETIDOS / "nuevo.png").exists()


# ----------------------------------------------------------------------------- en línea (rclone)
import shutil as _shutil  # noqa: E402
import subprocess  # noqa: E402


@pytest.mark.skipif(not _shutil.which("rclone"), reason="rclone no instalado")
def test_nube_clasificar_y_deshacer(tmp_path, cat, monkeypatch):
    from clasificador import config, fuentes, nube
    from clasificador.almacen import AlmacenNube

    monkeypatch.setattr(config, "DATOS_USUARIO", tmp_path / "datos")
    monkeypatch.setattr(nube, "DATOS_USUARIO", tmp_path / "datos")
    monkeypatch.setattr(organizador, "CARPETA_REGISTROS_NUBE", tmp_path / "datos" / "registros")
    nube._rclone = None
    cuenta_dir = tmp_path / "cuenta"
    (cuenta_dir / "Docs").mkdir(parents=True)
    _imagen_con_texto(cuenta_dir / "Docs" / "Safe-Fit_1501.png", "Bota")
    _shutil.copy(cuenta_dir / "Docs" / "Safe-Fit_1501.png", cuenta_dir / "copia.png")
    (tmp_path / "datos").mkdir()
    subprocess.run(["rclone", "config", "create", "Prueba", "alias", f"remote={cuenta_dir}",
                    "--config", str(tmp_path / "datos" / "rclone.conf")], check=True, capture_output=True)
    try:
        rs = fuentes.analizar_nube(Analizador(dict(VALORES_POR_DEFECTO), cat), "Prueba", "",
                                   lectores.TIPO_DOCUMENTOS, "Clasificados")
        assert len(rs) == 2 and all(r.hash_nube for r in rs)
        res = organizador.clasificar(rs, "Clasificados", "marca", mover=True, almacen=AlmacenNube("Prueba"))
        assert res["hechos"] == 2 and res["repetidos"] == 1
        assert (cuenta_dir / "Clasificados" / organizador.CARPETA_REPETIDOS / "copia.png").exists()
        organizador.deshacer(res["registro"])
        assert (cuenta_dir / "copia.png").exists() and (cuenta_dir / "Docs" / "Safe-Fit_1501.png").exists()
    finally:
        nube.servicio().detener()
        nube._rclone = None


# ----------------------------------------------------------------------------- correo (servidor simulado)
def test_adjuntos_de_correo(tmp_path, monkeypatch):
    from email.message import EmailMessage

    from clasificador import correo

    msg = EmailMessage()
    msg["From"], msg["Subject"], msg["Date"] = "proveedor@ejemplo.com", "Ficha técnica", "Mon, 10 Nov 2025 10:00:00 -0600"
    msg.set_content("Le envío la ficha")
    msg.add_attachment(b"%PDF-1.4 prueba", maintype="application", subtype="pdf", filename="ficha_3M_6200.pdf")
    msg.add_attachment(b"video", maintype="video", subtype="mp4", filename="demo.mp4")
    crudo = msg.as_bytes()

    class ImapFalso:
        def __init__(self, *a, **k):
            pass

        def login(self, u, c):
            if c != "secreta":
                raise correo.imaplib.IMAP4.error("bad")

        def select(self, buzon, readonly=False):
            assert readonly  # nunca marca correos como leídos
            return "OK", [b"1"]

        def search(self, *a):
            return "OK", [b"1"]

        def fetch(self, mid, partes):
            assert "PEEK" in partes
            return "OK", [(b"1", crudo)]

        def logout(self):
            pass

    monkeypatch.setattr(correo.imaplib, "IMAP4_SSL", ImapFalso)
    docs = correo.descargar_adjuntos("imap.x", "yo", "secreta", tmp_path, tipo=lectores.TIPO_DOCUMENTOS)
    assert [d["ruta"].name for d in docs] == ["2025-11-10_ficha_3M_6200.pdf"]
    assert docs[0]["asunto"] == "Ficha técnica"
    videos = correo.descargar_adjuntos("imap.x", "yo", "secreta", tmp_path / "v", tipo=lectores.TIPO_VIDEOS)
    assert [d["ruta"].name for d in videos] == ["2025-11-10_demo.mp4"]
    with pytest.raises(correo.ErrorCorreo):
        correo.descargar_adjuntos("imap.x", "yo", "mala", tmp_path)


def test_rfc_no_es_modelo(cat):
    assert analizar_texto("Factura\nRFC: SRA010101AAA\nGuantes Ansell", "f.txt", cat).modelo == ""


# ----------------------------------------------------------------------------- IA (API simulada)
def test_analisis_claude_envia_solicitud_y_lee_json(monkeypatch):
    import json
    from types import SimpleNamespace

    from clasificador import ia_claude

    esperado = {
        "categoria": "Trabajo", "tipo_imagen": "Ficha técnica", "tipo_documento": "Ficha técnica",
        "marca": "3M", "modelo": "6200", "producto": "Protección respiratoria",
        "descripcion": "Respirador 3M", "confianza": 0.98,
    }
    llamada = {}

    class Messages:
        def create(self, **kwargs):
            llamada.update(kwargs)
            return SimpleNamespace(
                stop_reason="end_turn",
                content=[SimpleNamespace(type="text", text=json.dumps(esperado, ensure_ascii=False))],
            )

    class Cliente:
        def __init__(self, **kwargs):
            llamada["cliente"] = kwargs
            self.beta = SimpleNamespace(messages=Messages())

    monkeypatch.setattr(ia_claude.anthropic, "Anthropic", Cliente)
    resultado = ia_claude.analizar({}, "sk-prueba", "ficha.pdf", "3M 6200", marcas_conocidas=["3M"])

    assert resultado == esperado
    assert llamada["cliente"]["api_key"] == "sk-prueba"
    assert llamada["messages"][0]["content"][-1]["text"].startswith("Nombre del archivo: ficha.pdf")
    assert llamada["output_config"]["format"]["type"] == "json_schema"
