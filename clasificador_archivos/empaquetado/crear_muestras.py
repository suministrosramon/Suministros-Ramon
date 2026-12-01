"""Crea archivos de muestra (imagen, PDF y video) para la autoprueba del .exe en la compilación."""
import sys
from pathlib import Path

import cv2
import numpy as np
import pymupdf
from PIL import Image, ImageDraw, ImageFont

destino = Path(sys.argv[1])
destino.mkdir(parents=True, exist_ok=True)


def fuente(tamano):
    for f in ("C:/Windows/Fonts/arialbd.ttf", "C:/Windows/Fonts/arial.ttf",
              "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"):
        try:
            return ImageFont.truetype(f, tamano)
        except OSError:
            continue
    return ImageFont.load_default()


img = Image.new("RGB", (1200, 500), "white")
d = ImageDraw.Draw(img)
d.text((40, 60), "FICHA TECNICA", fill="black", font=fuente(48))
d.text((40, 180), "Guante anticorte Ansell HyFlex", fill="black", font=fuente(44))
d.text((40, 280), "Modelo: 11-542   Norma EN 388", fill="black", font=fuente(44))
img.save(destino / "muestra_guante.png")

doc = pymupdf.open()
pagina = doc.new_page()
pagina.insert_text((50, 60), "FICHA TECNICA", fontsize=20)
pagina.insert_text((50, 100), "Respirador de media cara 3M 6200", fontsize=12)
pagina.insert_text((50, 120), "Modelo: 6200", fontsize=12)
pagina.insert_image(pymupdf.Rect(50, 150, 350, 275), filename=str(destino / "muestra_guante.png"))
doc.save(destino / "muestra_ficha.pdf")

video = cv2.VideoWriter(str(destino / "muestra_video.mp4"), cv2.VideoWriter_fourcc(*"mp4v"), 10, (640, 360))
for texto, color in (("Casco MSA V-Gard 500", (40, 40, 200)), ("Bota Safe-Fit SF1501", (60, 160, 40))):
    cuadro = Image.new("RGB", (640, 360), color)
    ImageDraw.Draw(cuadro).text((30, 150), texto, fill="white", font=fuente(40))
    arr = cv2.cvtColor(np.array(cuadro), cv2.COLOR_RGB2BGR)
    for _ in range(30):
        video.write(arr)
video.release()
print("Muestras creadas en", destino)
