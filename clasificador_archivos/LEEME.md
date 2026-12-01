# Clasificador de Archivos – Suministros Ramón

Programa de escritorio que analiza imágenes (de cualquier formato), PDF, documentos de Office y
videos; lee el texto que traen dentro, detecta **marca, modelo y tipo de producto**, los
**clasifica** y los acomoda en carpetas. Tiene botones independientes para **renombrar** y para
**extraer imágenes**.

## Qué hace cada botón

| Botón | Qué hace |
|---|---|
| **1. Analizar** | Revisa cada archivo: lee el texto (OCR), detecta marca, modelo, producto, tipo de documento, tipo de imagen y si es de **Trabajo**, **Personal** o **Adulto**. No modifica nada. |
| **2. Clasificar en carpetas** | Copia (o mueve) los archivos a la carpeta principal de destino, ordenados por marca, por tipo de producto o por tipo de imagen o documento. Si quiere, les aplica el nuevo nombre. |
| **Renombrar archivos** | Opción independiente: solo cambia el nombre de los archivos **en su misma carpeta**, por ejemplo `documento (1).pdf` → `3M_6200_Protección-respiratoria_Ficha-técnica.pdf`. |
| **Extraer imágenes** | Saca las imágenes de los PDF y documentos, toma cuadros de cada escena de los videos y convierte las imágenes a formatos comunes. Cada imagen se nombra con la marca y el modelo que dice el texto de **su página o escena** y se guarda en `Imágenes extraídas/<Marca>/<Modelo>/`. |
| **Deshacer último** | Revierte la última clasificación, renombrado o extracción. |
| **Exportar reporte** | Guarda un CSV (se abre en Excel) con todo lo detectado. |

Antes de clasificar o renombrar puede **revisar y corregir** los datos: doble clic en una fila
(o clic derecho → *Marcar como…*). Si selecciona filas, los botones solo trabajan con esas; si no
selecciona nada, trabajan con todas las que se ven en la tabla.

## Cómo queda acomodado

Todo queda dentro de la **carpeta principal de destino** que usted elija:

```
Archivos clasificados/
├── Trabajo/
│   ├── 3M/6200/Ficha técnica/3M_6200_Protección-respiratoria_Ficha-técnica.pdf
│   ├── Ansell/Logotipo/Ansell.png
│   └── Sin marca/Foto de producto/Cascos_Casco-de-Seguridad.jpg
├── Personal/
│   ├── Fotos/2025-08/Personal_2025-08-15_IMG_2031.jpg
│   └── Videos/2025-09/...
├── Contenido para adultos (revisar)/
├── Revisar manualmente/
├── Sin clasificar/
├── Duplicados/                 ← archivos idénticos a otro ya clasificado
├── Imágenes extraídas/
│   ├── Ansell/11-542/Ansell_11-542_Guantes_p1-1.jpeg
│   └── Steelpro/SP-1020/Steelpro_SP-1020_Lentes-y-gafas_cuadro-00m04s.jpg
├── reporte_clasificacion.csv
└── _registro/                  ← historial para "Deshacer"
```

Modos de clasificación de *Trabajo*:

* **Por marca:** `Trabajo/<Marca>/<Modelo>/<Tipo de documento o imagen>/`
* **Por tipo de producto:** `Trabajo/<Guantes, Cascos, Calzado…>/<Marca>/`
* **Por tipo de imagen o documento:** `Trabajo/<Ficha técnica, Factura, Logotipo, Foto de producto…>/<Marca>/`

## Instalación en Windows (programa normal)

1. Entre a <https://github.com/suministrosramon/Suministros-Ramon/releases> y descargue
   **`Instalar_ClasificadorArchivos_<versión>.exe`**.
2. Ábralo y siga los pasos. No pide permisos de administrador y no hay que instalar nada más:
   ya incluye el lector de texto (Tesseract OCR, español e inglés) y el detector de contenido.
   * Si aparece **"Windows protegió su PC"**, presione **Más información → Ejecutar de todas formas**
     (el programa no tiene firma digital de pago).
3. Ábralo desde el acceso directo **Clasificador de Archivos** del escritorio o del menú Inicio.
   Para quitarlo: *Configuración de Windows → Aplicaciones → Clasificador de Archivos → Desinstalar*.

¿Sin instalar? Descargue **`ClasificadorArchivos_portable.zip`**, descomprímalo (por ejemplo en una
memoria USB) y abra `ClasificadorArchivos.exe`.

La configuración y el catálogo de marcas se guardan en `%APPDATA%\ClasificadorArchivos`.

### Desde el código fuente (opcional, para programadores)

1. Instale **Python 3.10 o más nuevo** desde <https://www.python.org/downloads/> y marque
   **"Add python.exe to PATH"**.
2. Ejecute **`instalar.bat`** (instala las librerías y Tesseract OCR) y luego **`iniciar.bat`**.
   Si Tesseract no se instala solo, descárguelo de <https://github.com/UB-Mannheim/tesseract/wiki>
   y marque **Spanish** en *Additional language data*.

En Mac o Linux: instale Tesseract (`brew install tesseract tesseract-lang` o
`sudo apt install tesseract-ocr tesseract-ocr-spa`) y ejecute `./iniciar.sh`.

### Crear una nueva versión del instalador

GitHub lo compila solo (`.github/workflows/clasificador-windows.yml`). Para publicar una versión nueva
en *Releases*, cree una etiqueta como `clasificador-v1.0.1` y súbala.

## Formatos que entiende

* **Imágenes:** JPG, PNG, GIF, BMP, TIFF, WEBP, HEIC/HEIF (iPhone), AVIF, ICO, PSD, TGA, JPEG 2000, SVG y otros.
* **Documentos:** PDF (con texto o escaneados), XPS, EPUB, Word (`.docx`), PowerPoint (`.pptx`), Excel (`.xlsx`) y OpenDocument.
* **Videos:** MP4, MOV, AVI, MKV, WMV, FLV, WEBM, M4V, 3GP, MPG, MTS y otros.

## Cómo decide

* **Texto:** usa el texto del PDF o, si es imagen, video o PDF escaneado, lo lee con OCR (Tesseract, español e inglés).
* **Marca:** busca las marcas del archivo `catalogo.json` (3M, MSA, Ansell, Safe-Fit, Steelpro, Infra,
  Moldex, Global Glove, etc.) en el texto y en el nombre del archivo.
* **Modelo:** busca valores después de *Modelo:, Model, No. de parte, SKU, Código, Cat. No.*, el código
  que va justo después de la marca (`3M 6200`) y códigos alfanuméricos (`SF1501`). Ignora normas
  (EN 388, ANSI, NOM…), medidas, fechas y teléfonos.
* **Producto y documento:** por palabras clave (guante, casco, respirador… / ficha técnica, hoja de seguridad, factura…).
* **Trabajo / Personal:** trabajo si tiene marca, producto, tipo de documento o es logotipo o foto de producto;
  personal si es una foto de cámara o celular, con personas y sin datos de trabajo.
* **Contenido para adultos:** usa **NudeNet**, un modelo que corre en su computadora (no sube nada a
  internet). En videos revisa varios cuadros. La vista previa de estos archivos se oculta.
* **Videos:** revisa 12 cuadros repartidos (configurable) para leer texto, detectar personas y contenido sensible.

### Análisis profundo con IA (opcional)

Marque **"Análisis profundo con IA"** y escriba su clave de API de Claude en **Configuración**
(<https://console.anthropic.com>). Claude mira la imagen, las páginas del PDF o los cuadros del
video, y reconoce marcas y modelos aunque el logotipo sea muy estilizado o el texto esté borroso.
Esta opción **envía los archivos a la API de Anthropic** y tiene costo por uso; sin ella todo se
procesa en su computadora.

## Personalizar

* **Agregar marcas, productos o tipos de documento:** *Configuración → Editar marcas y productos*
  (edita `catalogo.json`) y luego *Recargar catálogo*.
* **Formato del nombre:** cambie la plantilla, por ejemplo `{marca}_{modelo}_{descripcion}` o
  `{producto}_{marca}_{modelo}_{fecha}` y presione *Actualizar nombres*.
* **Sensibilidad de contenido para adultos, páginas por PDF, cuadros por video, tamaño mínimo de imagen:** en *Configuración*.

## Uso desde la línea de comandos (opcional)

```bash
python -m clasificador "C:\Fichas" --destino "D:\Clasificados" --modo marca --extraer
python -m clasificador "C:\Fichas" --renombrar-en-sitio
python -m clasificador "C:\Fichas" --solo-analizar          # solo genera el reporte
python -m clasificador --deshacer "D:\Clasificados\_registro\clasificacion_20260101_120000.json"
```

`python -m clasificador --ayuda` muestra todas las opciones.

## Notas

* Por seguridad, la opción predeterminada es **copiar**; los originales no se tocan. Todo se puede deshacer.
* Los logotipos muy estilizados pueden no leerse con OCR; corríjalos con doble clic o use el análisis con IA.
* La clave de API se guarda en `config.json` (en `%APPDATA%\ClasificadorArchivos` si usa el instalador); no se sube al repositorio.
