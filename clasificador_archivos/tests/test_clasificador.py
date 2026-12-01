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
    assert any((destino / organizador.CARPETA_DUPLICADOS).iterdir())  # el archivo repetido se separa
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
