"""Ventana principal del Clasificador de Archivos (Tkinter, incluido con Python)."""
from __future__ import annotations

import io
import os
import queue
import subprocess
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk

from PIL import Image, ImageTk

from . import __version__, correo, duplicados, fuentes, ia_claude, lectores, nube, ocr, organizador
from .almacen import AlmacenLocal, AlmacenNube
from .analizador import CATEGORIA_ADULTO, CATEGORIA_REVISAR, CATEGORIAS, Analizador
from .catalogo import cargar_catalogo
from .config import RUTA_CATALOGO, cargar_config, clave_api, guardar_config
from .contenido import DetectorAdulto
from .extractor import Extractor, extraer_todo

COLUMNAS = [
    ("nombre", "Archivo", 210), ("categoria", "Categoría", 90), ("tipo_imagen", "Tipo", 120),
    ("marca", "Marca", 100), ("modelo", "Modelo", 90), ("producto", "Producto", 130),
    ("tipo_documento", "Documento", 100), ("repetido", "Repetido de", 150),
    ("nuevo_nombre", "Nuevo nombre", 260),
]
COLORES = {"Trabajo": "#e8f3ff", "Personal": "#eefbea", "Adulto": "#ffe3e3", "Revisar": "#fff4d6",
           "Sin clasificar": "#f2f2f2", "Repetido": "#efe6ff"}
FILTRO_REPETIDOS = "Repetidos"
CUENTA_CORREO = "✉ Correo electrónico (adjuntos)"

# Carpetas de Windows (funcionan aunque estén dentro de OneDrive o en otro disco)
_CARPETAS_CONOCIDAS = {
    "Escritorio": ("{B4BFCC3A-DB2C-424C-B029-7FE99A87C641}", ("Desktop", "Escritorio")),
    "Documentos": ("{FDD39AD0-238F-46AF-ADB4-6C85480369C7}", ("Documents", "Documentos")),
    "Descargas": ("{374DE290-123F-4565-9164-39C4925E467B}", ("Downloads", "Descargas")),
    "Imágenes": ("{33E28130-4E1E-4676-835A-98395C3BC3BB}", ("Pictures", "Imágenes")),
    "Videos": ("{18989B1D-99B5-455B-841C-AB7C74E4DDFC}", ("Videos", "Vídeos")),
}


def carpeta_conocida(nombre: str) -> Path:
    guid, alternativas = _CARPETAS_CONOCIDAS[nombre]
    if sys.platform.startswith("win"):
        try:
            import ctypes
            import uuid
            from ctypes import wintypes

            class GUID(ctypes.Structure):
                _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD), ("Data3", wintypes.WORD),
                            ("Data4", ctypes.c_ubyte * 8)]

            u = uuid.UUID(guid)
            g = GUID(u.fields[0], u.fields[1], u.fields[2], (ctypes.c_ubyte * 8)(*u.bytes[8:]))
            ruta = ctypes.c_wchar_p()
            if ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(g), 0, None, ctypes.byref(ruta)) == 0:
                resultado = Path(ruta.value)
                ctypes.windll.ole32.CoTaskMemFree(ruta)
                return resultado
        except Exception:
            pass
    for alt in alternativas:
        if (Path.home() / alt).exists():
            return Path.home() / alt
    return Path.home() / alternativas[0]


def abrir_con_sistema(ruta) -> None:
    ruta = str(ruta)
    if sys.platform.startswith("win"):
        os.startfile(ruta)  # noqa: S606 (archivo elegido por el usuario)
    elif sys.platform == "darwin":
        subprocess.Popen(["open", ruta])
    else:
        subprocess.Popen(["xdg-open", ruta])


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(f"Clasificador de Archivos – Suministros Ramón  v{__version__}")
        self.geometry("1300x820")
        self.minsize(1000, 640)

        self.cfg = cargar_config()
        self.cat = cargar_catalogo()
        self.detector = DetectorAdulto()
        self.rclone = nube.servicio()
        self.resultados = []
        self.archivos_elegidos: list[str] = []
        self.cola: queue.Queue = queue.Queue()
        self.cancelar = threading.Event()
        self.trabajando = False
        self._miniatura = None
        self._mostrar_sensible = False
        # Dónde estaban los archivos del último análisis
        self.fuente = fuentes.ORIGEN_COMPUTADORA
        self.cuenta = ""

        self.v_origen = tk.StringVar()
        self.v_destino = tk.StringVar(value=str(carpeta_conocida("Documentos") / "Archivos clasificados"))
        self.v_recursivo = tk.BooleanVar(value=True)
        self.v_ia = tk.BooleanVar(value=bool(self.cfg.get("usar_ia")))
        self.v_modo = tk.StringVar(value=organizador.MODOS["marca"])
        self.v_mover = tk.BooleanVar(value=False)
        self.v_aplicar_nombre = tk.BooleanVar(value=True)
        self.v_repetidos = tk.BooleanVar(value=True)
        self.v_plantilla = tk.StringVar(value=self.cfg.get("plantilla_nombre"))
        self.v_filtro = tk.StringVar(value="Todos")
        self.v_estado = tk.StringVar(value="Listo.")
        # En línea
        self.v_cuenta = tk.StringVar(value=self.cfg.get("ultima_cuenta", ""))
        self.v_carpeta_nube = tk.StringVar()
        self.v_destino_nube = tk.StringVar(value=self.cfg.get("carpeta_destino_nube", "Archivos clasificados"))
        self.v_proveedor = tk.StringVar(value=self.cfg.get("correo_proveedor"))
        self.v_servidor = tk.StringVar(value=self.cfg.get("correo_servidor", ""))
        self.v_usuario = tk.StringVar(value=self.cfg.get("correo_usuario", ""))
        self.v_contrasena = tk.StringVar()
        self.v_dias = tk.IntVar(value=int(self.cfg.get("correo_dias", 30)))
        self.v_destino_correo = tk.StringVar(value=str(carpeta_conocida("Documentos") / "Adjuntos clasificados"))

        self._estilos()
        self._construir()
        self.after(100, self._leer_cola)
        self.after(300, self._revisar_requisitos)

    # ================================================================== interfaz
    def _estilos(self):
        estilo = ttk.Style(self)
        if "vista" in estilo.theme_names():
            estilo.theme_use("vista")
        elif "clam" in estilo.theme_names():
            estilo.theme_use("clam")
        estilo.configure("Accion.TButton", padding=(10, 6), font=("Segoe UI", 10, "bold"))
        estilo.configure("Grande.TButton", padding=(18, 10), font=("Segoe UI", 11, "bold"))
        estilo.configure("Titulo.TLabel", font=("Segoe UI", 10, "bold"))
        estilo.configure("Treeview", rowheight=24)

    def _construir(self):
        # ---------------------------------------------------------- 1) dónde están los archivos
        self.pestanas = ttk.Notebook(self)
        self.pestanas.pack(fill="x", padx=10, pady=(8, 2))
        self.pestanas.add(self._pestana_computadora(), text="  💻  Archivos de esta computadora  ")
        self.pestanas.add(self._pestana_en_linea(), text="  ☁  Archivos en línea (nube y correo)  ")
        self.pestanas.bind("<<NotebookTabChanged>>", lambda e: self._actualizar_cuentas(silencioso=True)
                           if self.pestanas.index("current") == 1 else None)

        # ---------------------------------------------------------- 2) qué revisar
        que = ttk.Frame(self, padding=(10, 6, 10, 2))
        que.pack(fill="x")
        ttk.Label(que, text="¿Qué quiere revisar y acomodar?", style="Titulo.TLabel").pack(side="left")
        self.b_docs = ttk.Button(que, text="🖼  Imágenes y documentos (fotos, Word, Excel, PDF…)",
                                 style="Grande.TButton", command=lambda: self.analizar(lectores.TIPO_DOCUMENTOS))
        self.b_docs.pack(side="left", padx=(12, 6))
        self.b_videos = ttk.Button(que, text="🎬  Videos", style="Grande.TButton",
                                   command=lambda: self.analizar(lectores.TIPO_VIDEOS))
        self.b_videos.pack(side="left", padx=6)
        ttk.Checkbutton(que, text="Análisis profundo con IA (Claude)", variable=self.v_ia,
                        command=self._cambio_ia).pack(side="left", padx=12)

        # ---------------------------------------------------------- 3) opciones
        clas = ttk.LabelFrame(self, text="Opciones para acomodar", padding=(10, 4))
        clas.pack(fill="x", padx=10, pady=4)
        ttk.Label(clas, text="Clasificar:").grid(row=0, column=0, sticky="w")
        ttk.Combobox(clas, textvariable=self.v_modo, values=list(organizador.MODOS.values()),
                     state="readonly", width=28).grid(row=0, column=1, sticky="w", padx=6)
        ttk.Radiobutton(clas, text="Copiar (conserva originales)", variable=self.v_mover,
                        value=False).grid(row=0, column=2, padx=(12, 4))
        ttk.Radiobutton(clas, text="Mover", variable=self.v_mover, value=True).grid(row=0, column=3)
        ttk.Checkbutton(clas, text="Poner el nuevo nombre", variable=self.v_aplicar_nombre).grid(
            row=0, column=4, padx=12)
        ttk.Checkbutton(clas, text="Separar repetidos en la carpeta «Archivos repetidos»",
                        variable=self.v_repetidos).grid(row=1, column=5, padx=4, pady=(4, 0), sticky="w")
        ttk.Label(clas, text="Plantilla de nombre:").grid(row=1, column=0, sticky="w", pady=(4, 0))
        ttk.Entry(clas, textvariable=self.v_plantilla, width=56).grid(row=1, column=1, columnspan=3,
                                                                       sticky="ew", padx=6, pady=(4, 0))
        ttk.Button(clas, text="Actualizar nombres", command=self._recalcular_nombres).grid(
            row=1, column=4, sticky="w", padx=12, pady=(4, 0))
        ttk.Label(clas, foreground="#666", text="Campos: {marca} {modelo} {producto} {tipo_documento} {fecha} "
                                                "{descripcion} {original}").grid(row=2, column=1, columnspan=4,
                                                                                 sticky="w", padx=6)

        # ---------------------------------------------------------- 4) acciones
        botones = ttk.Frame(self, padding=(10, 2))
        botones.pack(fill="x")
        self.botones_accion = [self.b_docs, self.b_videos]
        for texto, cmd in (("📁 Clasificar y acomodar", self.clasificar), ("✏ Renombrar archivos", self.renombrar),
                           ("🖼 Extraer imágenes", self.extraer)):
            b = ttk.Button(botones, text=texto, style="Accion.TButton", command=cmd)
            b.pack(side="left", padx=(0, 6))
            self.botones_accion.append(b)
        ttk.Separator(botones, orient="vertical").pack(side="left", fill="y", padx=8)
        for texto, cmd in (("↩ Deshacer último", self.deshacer), ("Exportar reporte", self.exportar),
                           ("⚙ Configuración", self.configuracion)):
            b = ttk.Button(botones, text=texto, command=cmd)
            b.pack(side="left", padx=(0, 6))
            self.botones_accion.append(b)
        self.b_detener = ttk.Button(botones, text="Detener", command=self.cancelar.set, state="disabled")
        self.b_detener.pack(side="right")

        # ---------------------------------------------------------- barra de estado (abajo, siempre visible)
        abajo = ttk.Frame(self, padding=(10, 2, 10, 8))
        abajo.pack(fill="x", side="bottom")
        self.barra = ttk.Progressbar(abajo, mode="determinate")
        self.barra.pack(fill="x")
        ttk.Label(abajo, textvariable=self.v_estado).pack(anchor="w")

        # ---------------------------------------------------------- tabla + vista previa
        panel = ttk.PanedWindow(self, orient="horizontal")
        panel.pack(fill="both", expand=True, padx=10, pady=4)
        izq = ttk.Frame(panel)
        filtro = ttk.Frame(izq)
        filtro.pack(fill="x", pady=(0, 4))
        ttk.Label(filtro, text="Mostrar:").pack(side="left")
        cb = ttk.Combobox(filtro, textvariable=self.v_filtro, values=["Todos"] + CATEGORIAS + [FILTRO_REPETIDOS],
                          state="readonly", width=16)
        cb.pack(side="left", padx=6)
        cb.bind("<<ComboboxSelected>>", lambda e: self._refrescar_tabla())
        self.l_resumen = ttk.Label(filtro, text="", foreground="#444")
        self.l_resumen.pack(side="left", padx=12)
        ttk.Label(filtro, foreground="#666",
                  text="Doble clic para editar · Sin selección = se aplica a todos los visibles").pack(side="right")

        marco_tabla = ttk.Frame(izq)
        marco_tabla.pack(fill="both", expand=True)
        self.tabla = ttk.Treeview(marco_tabla, columns=[c[0] for c in COLUMNAS], show="headings",
                                  selectmode="extended")
        for clave, titulo, ancho in COLUMNAS:
            self.tabla.heading(clave, text=titulo, command=lambda c=clave: self._ordenar(c))
            self.tabla.column(clave, width=ancho, minwidth=60, stretch=clave in ("nombre", "nuevo_nombre"))
        for cat, color in COLORES.items():
            self.tabla.tag_configure(cat, background=color)
        self.tabla.tag_configure("error", foreground="#b00020")
        sy = ttk.Scrollbar(marco_tabla, orient="vertical", command=self.tabla.yview)
        sx = ttk.Scrollbar(marco_tabla, orient="horizontal", command=self.tabla.xview)
        self.tabla.configure(yscrollcommand=sy.set, xscrollcommand=sx.set)
        self.tabla.grid(row=0, column=0, sticky="nsew")
        sy.grid(row=0, column=1, sticky="ns")
        sx.grid(row=1, column=0, sticky="ew")
        marco_tabla.rowconfigure(0, weight=1)
        marco_tabla.columnconfigure(0, weight=1)
        self.tabla.bind("<<TreeviewSelect>>", lambda e: self._vista_previa())
        self.tabla.bind("<Double-1>", lambda e: self._editar())
        self.tabla.bind("<Button-3>", self._menu_contextual)
        self.tabla.bind("<Button-2>", self._menu_contextual)
        panel.add(izq, weight=4)

        der = ttk.Frame(panel, padding=(8, 0, 0, 0))
        self.l_imagen = ttk.Label(der, text="Seleccione un archivo para ver la vista previa",
                                  anchor="center", justify="center")
        self.l_imagen.pack(fill="x", pady=(0, 6))
        self.b_mostrar = ttk.Button(der, text="Mostrar de todos modos", command=self._mostrar_oculto)
        self.t_detalle = tk.Text(der, height=14, wrap="word", font=("Segoe UI", 9), relief="flat",
                                 background="#fafafa")
        self.t_detalle.pack(fill="both", expand=True)
        self.t_detalle.configure(state="disabled")
        panel.add(der, weight=2)

        self.menu = tk.Menu(self, tearoff=False)
        self.menu.add_command(label="Editar datos / nombre…", command=self._editar)
        self.menu.add_command(label="Abrir archivo", command=self._abrir_seleccion)
        self.menu.add_command(label="Abrir carpeta del archivo", command=lambda: self._abrir_seleccion(True))
        self.menu.add_command(label="No es repetido (acomodarlo normal)", command=self._no_repetido)
        self.menu.add_separator()
        for cat in CATEGORIAS:
            self.menu.add_command(label=f"Marcar como: {cat}", command=lambda c=cat: self._marcar(c))

    def _pestana_computadora(self) -> ttk.Frame:
        f = ttk.Frame(self.pestanas, padding=(10, 8))
        f.columnconfigure(1, weight=1)
        rapidas = ttk.Frame(f)
        rapidas.grid(row=0, column=0, columnspan=4, sticky="w", pady=(0, 6))
        ttk.Label(rapidas, text="Carpetas rápidas:").pack(side="left", padx=(0, 6))
        for nombre in _CARPETAS_CONOCIDAS:
            ttk.Button(rapidas, text=nombre, command=lambda n=nombre: self._usar_carpeta(carpeta_conocida(n))
                       ).pack(side="left", padx=2)
        ttk.Button(rapidas, text="Toda mi carpeta de usuario",
                   command=lambda: self._usar_carpeta(Path.home())).pack(side="left", padx=2)

        ttk.Label(f, text="Origen (carpeta o archivos):").grid(row=1, column=0, sticky="w")
        ttk.Entry(f, textvariable=self.v_origen).grid(row=1, column=1, sticky="ew", padx=6)
        ttk.Button(f, text="Carpeta…", command=self._elegir_carpeta).grid(row=1, column=2)
        ttk.Button(f, text="Archivos…", command=self._elegir_archivos).grid(row=1, column=3, padx=(4, 0))
        ttk.Label(f, text="Carpeta principal de destino:").grid(row=2, column=0, sticky="w", pady=(6, 0))
        ttk.Entry(f, textvariable=self.v_destino).grid(row=2, column=1, sticky="ew", padx=6, pady=(6, 0))
        ttk.Button(f, text="Elegir…", command=lambda: self._elegir_destino(self.v_destino)).grid(
            row=2, column=2, pady=(6, 0))
        ttk.Button(f, text="Abrir", command=lambda: self._abrir_carpeta(self.v_destino.get())).grid(
            row=2, column=3, padx=(4, 0), pady=(6, 0))
        ttk.Checkbutton(f, text="Incluir subcarpetas", variable=self.v_recursivo).grid(
            row=3, column=1, sticky="w", padx=6, pady=(4, 0))
        return f

    def _pestana_en_linea(self) -> ttk.Frame:
        f = ttk.Frame(self.pestanas, padding=(10, 8))
        f.columnconfigure(1, weight=1)
        ttk.Label(f, text="Cuenta:").grid(row=0, column=0, sticky="w")
        self.cb_cuenta = ttk.Combobox(f, textvariable=self.v_cuenta, state="readonly", width=40)
        self.cb_cuenta.grid(row=0, column=1, sticky="w", padx=6)
        self.cb_cuenta.bind("<<ComboboxSelected>>", lambda e: self._mostrar_panel_cuenta())
        acciones = ttk.Frame(f)
        acciones.grid(row=0, column=2, columnspan=2, sticky="w")
        ttk.Button(acciones, text="➕ Conectar cuenta (Google Drive, OneDrive, Dropbox…)",
                   command=self._conectar_cuenta).pack(side="left", padx=(0, 4))
        ttk.Button(acciones, text="Quitar cuenta", command=self._quitar_cuenta).pack(side="left")

        # Panel de nube
        self.panel_nube = ttk.Frame(f)
        self.panel_nube.columnconfigure(1, weight=1)
        ttk.Label(self.panel_nube, text="Carpeta de la nube a revisar:").grid(row=0, column=0, sticky="w")
        ttk.Entry(self.panel_nube, textvariable=self.v_carpeta_nube).grid(row=0, column=1, sticky="ew", padx=6)
        ttk.Button(self.panel_nube, text="Elegir…", command=lambda: self._elegir_carpeta_nube(
            self.v_carpeta_nube)).grid(row=0, column=2)
        ttk.Label(self.panel_nube, text="(vacío = toda la cuenta)", foreground="#666").grid(row=0, column=3, padx=6)
        ttk.Label(self.panel_nube, text="Carpeta principal en la nube:").grid(row=1, column=0, sticky="w", pady=(6, 0))
        ttk.Entry(self.panel_nube, textvariable=self.v_destino_nube).grid(row=1, column=1, sticky="ew", padx=6,
                                                                          pady=(6, 0))
        ttk.Button(self.panel_nube, text="Elegir…", command=lambda: self._elegir_carpeta_nube(
            self.v_destino_nube)).grid(row=1, column=2, pady=(6, 0))
        ttk.Label(self.panel_nube, foreground="#666",
                  text="Los archivos se acomodan dentro de su misma nube.").grid(row=1, column=3, padx=6, pady=(6, 0))

        # Panel de correo
        self.panel_correo = ttk.Frame(f)
        self.panel_correo.columnconfigure(5, weight=1)
        ttk.Label(self.panel_correo, text="Proveedor:").grid(row=0, column=0, sticky="w")
        cb = ttk.Combobox(self.panel_correo, textvariable=self.v_proveedor, values=list(correo.PROVEEDORES),
                          state="readonly", width=36)
        cb.grid(row=0, column=1, columnspan=2, sticky="w", padx=6)
        cb.bind("<<ComboboxSelected>>", lambda e: self._cambio_proveedor())
        ttk.Label(self.panel_correo, text="Servidor IMAP:").grid(row=0, column=3, sticky="w", padx=(12, 0))
        ttk.Entry(self.panel_correo, textvariable=self.v_servidor, width=30).grid(row=0, column=4, sticky="w", padx=6)
        ttk.Button(self.panel_correo, text="? Ayuda", command=lambda: messagebox.showinfo(
            "Correo", correo.AYUDA_CONTRASENA)).grid(row=0, column=5, sticky="w")
        ttk.Label(self.panel_correo, text="Correo:").grid(row=1, column=0, sticky="w", pady=(6, 0))
        ttk.Entry(self.panel_correo, textvariable=self.v_usuario, width=34).grid(row=1, column=1, columnspan=2,
                                                                                 sticky="w", padx=6, pady=(6, 0))
        ttk.Label(self.panel_correo, text="Contraseña:").grid(row=1, column=3, sticky="w", padx=(12, 0), pady=(6, 0))
        ttk.Entry(self.panel_correo, textvariable=self.v_contrasena, show="•", width=30).grid(
            row=1, column=4, sticky="w", padx=6, pady=(6, 0))
        dias = ttk.Frame(self.panel_correo)
        dias.grid(row=1, column=5, sticky="w", pady=(6, 0))
        ttk.Label(dias, text="Correos de los últimos").pack(side="left")
        ttk.Spinbox(dias, from_=1, to=3650, textvariable=self.v_dias, width=6).pack(side="left", padx=4)
        ttk.Label(dias, text="días").pack(side="left")
        ttk.Label(self.panel_correo, text="Guardar en (esta computadora):").grid(row=2, column=0, columnspan=2,
                                                                               sticky="w", pady=(6, 0))
        ttk.Entry(self.panel_correo, textvariable=self.v_destino_correo).grid(row=2, column=2, columnspan=3,
                                                                              sticky="ew", padx=6, pady=(6, 0))
        ttk.Button(self.panel_correo, text="Elegir…", command=lambda: self._elegir_destino(
            self.v_destino_correo)).grid(row=2, column=5, sticky="w", pady=(6, 0))

        self.l_sin_cuentas = ttk.Label(
            f, foreground="#555", justify="left",
            text="Todavía no hay cuentas conectadas. Presione «Conectar cuenta»: se abrirá su navegador para "
                 "que inicie sesión en la página oficial del servicio\n(el programa nunca ve su contraseña). "
                 "Para revisar adjuntos de correo elija «Correo electrónico» en la lista de cuentas.")
        self._actualizar_cuentas(silencioso=True)
        return f

    # ================================================================== cuentas en línea
    def _actualizar_cuentas(self, silencioso=False):
        cuentas = []
        try:
            cuentas = [f"{n}  ({nube.NOMBRES_TIPO.get(t, t)})" for n, t in self.rclone.cuentas()]
        except Exception as e:
            if not silencioso:
                messagebox.showerror("Cuentas en línea", str(e))
        valores = cuentas + [CUENTA_CORREO]
        self.cb_cuenta.configure(values=valores)
        if self.v_cuenta.get() not in valores:
            self.v_cuenta.set(cuentas[0] if cuentas else "")
        self._mostrar_panel_cuenta()

    def _cuenta_nube(self) -> str:
        texto = self.v_cuenta.get()
        return "" if not texto or texto == CUENTA_CORREO else texto.split("  (")[0]

    def _mostrar_panel_cuenta(self):
        for w in (self.panel_nube, self.panel_correo, self.l_sin_cuentas):
            w.grid_forget()
        if self.v_cuenta.get() == CUENTA_CORREO:
            self.panel_correo.grid(row=1, column=0, columnspan=4, sticky="ew", pady=(8, 0))
        elif self._cuenta_nube():
            self.panel_nube.grid(row=1, column=0, columnspan=4, sticky="ew", pady=(8, 0))
        else:
            self.l_sin_cuentas.grid(row=1, column=0, columnspan=4, sticky="w", pady=(8, 0))

    def _cambio_proveedor(self):
        servidor, _ = correo.PROVEEDORES.get(self.v_proveedor.get(), ("", 993))
        if servidor:
            self.v_servidor.set(servidor)

    def _conectar_cuenta(self):
        if not self.rclone.disponible:
            messagebox.showerror("Conectar cuenta", "Falta rclone (se incluye en el instalador del programa).")
            return
        v = tk.Toplevel(self)
        v.title("Conectar cuenta en línea")
        v.transient(self)
        v.grab_set()
        ttk.Label(v, text="¿Qué servicio quiere conectar?", style="Titulo.TLabel").pack(anchor="w", padx=14,
                                                                                         pady=(12, 6))
        eleccion = tk.IntVar(value=0)
        for i, (nombre, _, _) in enumerate(nube.SERVICIOS):
            ttk.Radiobutton(v, text=nombre, variable=eleccion, value=i).pack(anchor="w", padx=24, pady=2)
        ttk.Label(v, foreground="#555", justify="left", wraplength=430,
                  text="Se abrirá su navegador en la página oficial del servicio para que inicie sesión y dé "
                       "permiso. Al terminar, regrese a este programa. Si aparece una ventana negra con "
                       "preguntas, normalmente basta con presionar Enter.").pack(anchor="w", padx=14, pady=10)

        def continuar():
            nombre_visible, tipo, sugerido = nube.SERVICIOS[eleccion.get()]
            existentes = {n.lower() for n, _ in self.rclone.cuentas()}
            nombre = sugerido or "MiNube"
            n = 2
            while nombre.lower() in existentes:
                nombre = f"{sugerido or 'MiNube'}{n}"
                n += 1
            if tipo:
                nombre = simpledialog.askstring("Nombre de la cuenta", "Nombre para reconocer esta cuenta:",
                                                initialvalue=nombre, parent=v) or nombre
                nombre = "".join(c for c in nombre if c.isalnum() or c in "-_ ").strip() or sugerido
            v.destroy()
            self.v_estado.set(f"Esperando el inicio de sesión de {nombre_visible} en el navegador…")

            def trabajo():
                try:
                    ok = self.rclone.conectar(nombre, tipo)
                    self.cola.put(("cuentas", nombre if ok else ""))
                except Exception as e:
                    self.cola.put(("error", str(e)))

            threading.Thread(target=trabajo, daemon=True).start()

        b = ttk.Frame(v)
        b.pack(pady=(0, 12))
        ttk.Button(b, text="Continuar", command=continuar).pack(side="left", padx=4)
        ttk.Button(b, text="Cancelar", command=v.destroy).pack(side="left", padx=4)

    def _quitar_cuenta(self):
        cuenta = self._cuenta_nube()
        if not cuenta:
            return
        if messagebox.askyesno("Quitar cuenta", f"¿Desconectar la cuenta «{cuenta}» de este programa?\n"
                                                "(Sus archivos en línea no se borran.)"):
            try:
                self.rclone.desconectar(cuenta)
            except Exception as e:
                messagebox.showerror("Quitar cuenta", str(e))
            self._actualizar_cuentas()

    def _elegir_carpeta_nube(self, variable: tk.StringVar):
        cuenta = self._cuenta_nube()
        if not cuenta:
            return
        v = tk.Toplevel(self)
        v.title(f"Carpetas de {cuenta}")
        v.transient(self)
        v.grab_set()
        actual = tk.StringVar(value=variable.get().strip("/"))
        ttk.Label(v, textvariable=actual).pack(anchor="w", padx=10, pady=(10, 4))
        lista = tk.Listbox(v, width=60, height=16)
        lista.pack(padx=10, fill="both", expand=True)

        def cargar():
            lista.delete(0, "end")
            v.configure(cursor="watch")
            v.update()
            try:
                carpetas = self.rclone.carpetas(cuenta, actual.get())
            except Exception as e:
                carpetas = []
                messagebox.showerror("Nube", str(e), parent=v)
            v.configure(cursor="")
            if actual.get():
                lista.insert("end", "⬆ ..")
            for c in carpetas:
                lista.insert("end", "📁 " + c.split("/")[-1])

        def entrar(_=None):
            sel = lista.curselection()
            if not sel:
                return
            texto = lista.get(sel[0])
            if texto.startswith("⬆"):
                actual.set("/".join(actual.get().split("/")[:-1]))
            else:
                actual.set("/".join(p for p in (actual.get(), texto[2:]) if p))
            cargar()

        lista.bind("<Double-1>", entrar)
        b = ttk.Frame(v)
        b.pack(pady=10)
        ttk.Button(b, text="Abrir carpeta", command=entrar).pack(side="left", padx=4)
        ttk.Button(b, text="Usar esta carpeta", command=lambda: (variable.set(actual.get()), v.destroy())
                   ).pack(side="left", padx=4)
        ttk.Button(b, text="Cancelar", command=v.destroy).pack(side="left", padx=4)
        cargar()

    # ================================================================== utilidades de UI
    def _revisar_requisitos(self):
        avisos = []
        if not ocr.configurar(self.cfg.get("tesseract_cmd", ""), self.cfg.get("idiomas_ocr", "spa+eng")):
            avisos.append("No se encontró Tesseract OCR: no se leerá el texto dentro de imágenes.")
        if not self.detector.disponible:
            avisos.append("NudeNet no está instalado: la detección de contenido para adultos será aproximada.")
        self.v_estado.set("  ·  ".join(avisos) if avisos else "Listo. Elija dónde están los archivos y "
                                                             "presione «Imágenes y documentos» o «Videos».")

    def _cambio_ia(self):
        if self.v_ia.get():
            if not ia_claude.disponible():
                messagebox.showwarning("IA", "Instale el paquete 'anthropic' (pip install anthropic).")
                self.v_ia.set(False)
            elif not clave_api(self.cfg):
                messagebox.showinfo("IA", "Escriba su clave de API de Claude en Configuración.")
                self.v_ia.set(False)
                self.configuracion()
        self.cfg["usar_ia"] = self.v_ia.get()
        guardar_config(self.cfg)

    def _usar_carpeta(self, carpeta: Path):
        self.archivos_elegidos = []
        self.v_origen.set(str(carpeta))

    def _elegir_carpeta(self):
        c = filedialog.askdirectory(title="Carpeta con los archivos a revisar")
        if c:
            self._usar_carpeta(Path(c))

    def _elegir_archivos(self):
        archivos = filedialog.askopenfilenames(title="Archivos a revisar", filetypes=[("Todos", "*.*")])
        if archivos:
            self.archivos_elegidos = list(archivos)
            self.v_origen.set(f"{len(archivos)} archivo(s) seleccionado(s)")

    def _elegir_destino(self, variable: tk.StringVar):
        c = filedialog.askdirectory(title="Carpeta principal donde se acomodará todo")
        if c:
            variable.set(c)

    def _abrir_carpeta(self, ruta: str):
        if ruta and Path(ruta).exists():
            abrir_con_sistema(ruta)
        else:
            messagebox.showinfo("Destino", "La carpeta todavía no existe; se crea al clasificar.")

    def _modo(self) -> str:
        return next(k for k, v in organizador.MODOS.items() if v == self.v_modo.get())

    def _seleccionados(self) -> list:
        ids = self.tabla.selection() or self.tabla.get_children()
        return [self.resultados[int(i)] for i in ids]

    def _iniciar(self, texto: str) -> bool:
        if self.trabajando:
            messagebox.showinfo("Espere", "Hay un proceso en curso.")
            return False
        self.trabajando = True
        self.cancelar.clear()
        for b in self.botones_accion:
            b.configure(state="disabled")
        self.b_detener.configure(state="normal")
        self.barra.configure(value=0)
        self.v_estado.set(texto)
        return True

    def _terminar(self, mensaje: str):
        self.trabajando = False
        for b in self.botones_accion:
            b.configure(state="normal")
        self.b_detener.configure(state="disabled")
        self.v_estado.set(mensaje)

    def _progreso(self, i, total, nombre):
        self.cola.put(("progreso", i, total, nombre))
        if self.cancelar.is_set():
            raise InterruptedError

    def _leer_cola(self):
        try:
            while True:
                msg = self.cola.get_nowait()
                tipo = msg[0]
                if tipo == "progreso":
                    _, i, total, nombre = msg
                    self.barra.configure(maximum=max(total, 1), value=i)
                    self.v_estado.set(f"[{i + 1}/{total}] {nombre}")
                elif tipo == "resultado":
                    self._agregar_fila(msg[1])
                elif tipo == "refrescar":
                    self._refrescar_tabla()
                elif tipo == "cuentas":
                    self._actualizar_cuentas()
                    if msg[1]:
                        for valor in self.cb_cuenta["values"]:
                            if valor.startswith(msg[1] + "  ("):
                                self.v_cuenta.set(valor)
                        self._mostrar_panel_cuenta()
                        self.v_estado.set(f"Cuenta «{msg[1]}» conectada.")
                    else:
                        self.v_estado.set("No se conectó la cuenta.")
                elif tipo == "fin":
                    self.barra.configure(value=self.barra["maximum"])
                    self._terminar(msg[1])
                    if len(msg) > 2 and msg[2]:
                        messagebox.showinfo("Terminado", msg[2])
                elif tipo == "error":
                    self._terminar("Error.")
                    messagebox.showerror("Error", msg[1])
        except queue.Empty:
            pass
        self.after(100, self._leer_cola)

    # ================================================================== tabla
    def _valores(self, r):
        valores = []
        for clave, _, _ in COLUMNAS:
            if clave == "repetido":
                valores.append(r.repetido_de or (f"≈ {r.parecido_a}" if r.parecido_a else ""))
            else:
                valores.append(getattr(r, clave))
        return valores

    def _visible(self, r) -> bool:
        filtro = self.v_filtro.get()
        if filtro == "Todos":
            return True
        if filtro == FILTRO_REPETIDOS:
            return bool(r.repetido_de or r.parecido_a)
        return r.categoria == filtro

    def _tags(self, r):
        return ["Repetido" if (r.repetido_de or r.parecido_a) else r.categoria] + (["error"] if r.error else [])

    def _agregar_fila(self, idx: int):
        r = self.resultados[idx]
        if self._visible(r):
            self.tabla.insert("", "end", iid=str(idx), values=self._valores(r), tags=self._tags(r))
        self._actualizar_resumen()

    def _refrescar_tabla(self):
        seleccion = self.tabla.selection()
        self.tabla.delete(*self.tabla.get_children())
        for idx, r in enumerate(self.resultados):
            if self._visible(r):
                self.tabla.insert("", "end", iid=str(idx), values=self._valores(r), tags=self._tags(r))
        validos = [s for s in seleccion if self.tabla.exists(s)]
        if validos:
            self.tabla.selection_set(validos)
        self._actualizar_resumen()

    def _actualizar_resumen(self):
        conteo = {}
        for r in self.resultados:
            conteo[r.categoria] = conteo.get(r.categoria, 0) + 1
        repetidos = sum(1 for r in self.resultados if r.repetido_de or r.parecido_a)
        texto = "  ".join(f"{k}: {v}" for k, v in conteo.items())
        if repetidos:
            texto += f"   Repetidos: {repetidos}"
        self.l_resumen.configure(text=texto)

    def _ordenar(self, columna):
        filas = [(self.tabla.set(i, columna).lower(), i) for i in self.tabla.get_children()]
        invertir = getattr(self, "_orden_invertido", False)
        filas.sort(reverse=invertir)
        for pos, (_, i) in enumerate(filas):
            self.tabla.move(i, "", pos)
        self._orden_invertido = not invertir

    def _menu_contextual(self, evento):
        fila = self.tabla.identify_row(evento.y)
        if fila:
            if fila not in self.tabla.selection():
                self.tabla.selection_set(fila)
            self.menu.tk_popup(evento.x_root, evento.y_root)

    def _marcar(self, categoria):
        plantilla = self.v_plantilla.get()
        for i in self.tabla.selection():
            r = self.resultados[int(i)]
            r.categoria = categoria
            r.nuevo_nombre = organizador.nombre_sugerido(r, plantilla)
        self._refrescar_tabla()
        self._vista_previa()

    def _no_repetido(self):
        for i in self.tabla.selection():
            r = self.resultados[int(i)]
            r.repetido_de = r.parecido_a = ""
            r.no_repetido = True
        self._refrescar_tabla()

    def _abrir_seleccion(self, carpeta=False):
        sel = self.tabla.selection()
        if sel:
            r = self.resultados[int(sel[0])]
            if r.ruta and Path(r.ruta).exists():
                abrir_con_sistema(Path(r.ruta).parent if carpeta else r.ruta)
            elif r.origen == fuentes.ORIGEN_NUBE:
                messagebox.showinfo("En línea", f"Este archivo está en {r.cuenta}:\n{r.ruta_nube}")

    def _recalcular_nombres(self):
        self.cfg["plantilla_nombre"] = self.v_plantilla.get()
        guardar_config(self.cfg)
        for r in self.resultados:
            r.nuevo_nombre = organizador.nombre_sugerido(r, self.v_plantilla.get())
        self._refrescar_tabla()

    # ================================================================== vista previa
    def _vista_previa(self):
        sel = self.tabla.selection()
        if not sel:
            return
        r = self.resultados[int(sel[0])]
        self.b_mostrar.pack_forget()
        sensible = r.categoria in (CATEGORIA_ADULTO, CATEGORIA_REVISAR) and not self._mostrar_sensible
        self._mostrar_sensible = False
        if sensible:
            self._miniatura = None
            self.l_imagen.configure(image="", text="Vista previa oculta\n(posible contenido sensible)")
            self.b_mostrar.pack(before=self.t_detalle, pady=(0, 6))
        else:
            img = self._miniatura_de(r)
            if img is not None:
                img.thumbnail((380, 280))
                self._miniatura = ImageTk.PhotoImage(img)
                self.l_imagen.configure(image=self._miniatura, text="")
            else:
                self._miniatura = None
                self.l_imagen.configure(image="", text="(sin vista previa)")
        ubicacion = f"{r.cuenta}: {r.ruta_nube}" if r.origen == fuentes.ORIGEN_NUBE else r.ruta
        detalle = [
            f"Archivo: {r.nombre}", f"Ubicación: {ubicacion}", f"Categoría: {r.categoria}",
            f"Tipo: {r.tipo_archivo} · {r.tipo_imagen}", f"Documento: {r.tipo_documento or '-'}",
            f"Marca: {r.marca or '-'}", f"Modelo: {r.modelo or '-'}", f"Producto: {r.producto or '-'}",
            f"Descripción: {r.descripcion or '-'}", f"Confianza marca/modelo: {r.confianza:.0%}",
            f"Contenido sensible: {r.puntaje_adulto:.0%} · Rostros: {r.rostros}",
            f"Fecha: {r.fecha} · Tamaño: {r.tamano / 1048576:.1f} MB · Método: {r.metodo}",
            f"Nuevo nombre: {r.nuevo_nombre}",
        ]
        if r.repetido_de:
            detalle.append(f"REPETIDO de: {r.repetido_de}")
        if r.parecido_a:
            detalle.append(f"Foto muy parecida a: {r.parecido_a}")
        if r.notas:
            detalle.append("Notas: " + "; ".join(dict.fromkeys(r.notas)))
        if r.error:
            detalle.append(f"ERROR: {r.error}")
        detalle += ["", "Texto encontrado:", (r.texto or "(ninguno)").strip()[:3000]]
        self.t_detalle.configure(state="normal")
        self.t_detalle.delete("1.0", "end")
        self.t_detalle.insert("1.0", "\n".join(detalle))
        self.t_detalle.configure(state="disabled")

    def _mostrar_oculto(self):
        self._mostrar_sensible = True
        self._vista_previa()

    def _miniatura_de(self, r):
        if not r.ruta or not Path(r.ruta).exists():
            return None
        ruta = Path(r.ruta)
        try:
            if r.tipo_archivo == "Imagen":
                return lectores.cargar_imagen(ruta)
            if r.tipo_archivo == "PDF" and lectores.fitz is not None:
                with lectores.fitz.open(str(ruta)) as doc:
                    return Image.open(io.BytesIO(doc[0].get_pixmap(dpi=60).tobytes("png")))
            if r.tipo_archivo == "Video":
                cuadros = lectores.cuadros_video(ruta, 1)
                return cuadros[0][1] if cuadros else None
            if lectores.es_documento_office(ruta):
                return lectores.primera_imagen_office(ruta)
        except Exception:
            return None
        return None

    # ================================================================== edición
    def _editar(self):
        sel = self.tabla.selection()
        if not sel:
            return
        r = self.resultados[int(sel[0])]
        v = tk.Toplevel(self)
        v.title(f"Editar – {r.nombre}")
        v.transient(self)
        v.grab_set()
        v.columnconfigure(1, weight=1)
        campos = {}
        filas = [("marca", "Marca"), ("modelo", "Modelo"), ("producto", "Tipo de producto"),
                 ("tipo_documento", "Tipo de documento"), ("descripcion", "Descripción")]
        for n, (clave, titulo) in enumerate(filas):
            ttk.Label(v, text=titulo + ":").grid(row=n, column=0, sticky="w", padx=10, pady=4)
            var = tk.StringVar(value=getattr(r, clave))
            if clave == "marca":
                w = ttk.Combobox(v, textvariable=var, values=self.cat.nombres_marcas(), width=50)
            elif clave == "producto":
                w = ttk.Combobox(v, textvariable=var, values=list(self.cat.productos), width=50)
            elif clave == "tipo_documento":
                w = ttk.Combobox(v, textvariable=var, values=[""] + list(self.cat.documentos), width=50)
            else:
                w = ttk.Entry(v, textvariable=var, width=52)
            w.grid(row=n, column=1, sticky="ew", padx=10, pady=4)
            campos[clave] = var
        n = len(filas)
        ttk.Label(v, text="Categoría:").grid(row=n, column=0, sticky="w", padx=10, pady=4)
        v_cat = tk.StringVar(value=r.categoria)
        ttk.Combobox(v, textvariable=v_cat, values=CATEGORIAS, state="readonly").grid(
            row=n, column=1, sticky="w", padx=10, pady=4)
        ttk.Label(v, text="Nuevo nombre:").grid(row=n + 1, column=0, sticky="w", padx=10, pady=4)
        v_nombre = tk.StringVar(value=r.nuevo_nombre)
        ttk.Entry(v, textvariable=v_nombre, width=52).grid(row=n + 1, column=1, sticky="ew", padx=10, pady=4)

        def aplicar_campos():
            for clave, var in campos.items():
                setattr(r, clave, var.get().strip())
            r.categoria = v_cat.get()

        def recalcular():
            aplicar_campos()
            v_nombre.set(organizador.nombre_sugerido(r, self.v_plantilla.get()))

        def guardar():
            aplicar_campos()
            nombre = organizador.limpiar(v_nombre.get(), 150)
            if nombre and not nombre.lower().endswith(r.extension):
                nombre += r.extension
            r.nuevo_nombre = nombre or r.nombre
            v.destroy()
            self._refrescar_tabla()
            self._vista_previa()

        b = ttk.Frame(v)
        b.grid(row=n + 2, column=0, columnspan=2, pady=10)
        ttk.Button(b, text="Recalcular nombre", command=recalcular).pack(side="left", padx=4)
        ttk.Button(b, text="Guardar", command=guardar).pack(side="left", padx=4)
        ttk.Button(b, text="Cancelar", command=v.destroy).pack(side="left", padx=4)
        v.bind("<Return>", lambda e: guardar())
        v.bind("<Escape>", lambda e: v.destroy())

    # ================================================================== análisis
    def analizar(self, tipo: str):
        """Botones «Imágenes y documentos» y «Videos»."""
        en_linea = self.pestanas.index("current") == 1
        nombre_tipo = "videos" if tipo == lectores.TIPO_VIDEOS else "imágenes y documentos"
        self.cfg["usar_ia"] = self.v_ia.get()
        self.cfg["plantilla_nombre"] = self.v_plantilla.get()
        plantilla = self.v_plantilla.get()

        if not en_linea:
            origen = self.archivos_elegidos or self.v_origen.get().strip()
            if not origen or (isinstance(origen, str) and not Path(origen).exists()):
                messagebox.showwarning("Origen", "Elija una carpeta (por ejemplo «Escritorio» o «Documentos») "
                                                 "o unos archivos para revisar.")
                return
            destino = Path(self.v_destino.get()) if self.v_destino.get().strip() else None

            def obtener(an, al_terminar):
                return fuentes.analizar_computadora(an, origen, self.v_recursivo.get(), tipo, excluir=destino,
                                                    progreso=self._progreso, al_terminar_uno=al_terminar)
            fuente, cuenta = fuentes.ORIGEN_COMPUTADORA, ""
        elif self.v_cuenta.get() == CUENTA_CORREO:
            servidor, usuario, contrasena = (self.v_servidor.get().strip(), self.v_usuario.get().strip(),
                                             self.v_contrasena.get())
            if not (servidor and usuario and contrasena):
                messagebox.showwarning("Correo", "Escriba el servidor IMAP, su correo y su contraseña.\n\n"
                                       + correo.AYUDA_CONTRASENA)
                return
            self.cfg.update(correo_proveedor=self.v_proveedor.get(), correo_servidor=servidor,
                            correo_usuario=usuario, correo_dias=int(self.v_dias.get()))
            guardar_config(self.cfg)  # la contraseña NO se guarda

            def obtener(an, al_terminar):
                return fuentes.analizar_correo(an, servidor, usuario, contrasena, int(self.v_dias.get()), tipo,
                                               progreso=self._progreso, cancelado=self.cancelar.is_set,
                                               al_terminar_uno=al_terminar)
            fuente, cuenta = fuentes.ORIGEN_CORREO, usuario
        else:
            cuenta = self._cuenta_nube()
            if not cuenta:
                messagebox.showinfo("En línea", "Primero conecte una cuenta con «Conectar cuenta».")
                return
            carpeta, destino_nube = self.v_carpeta_nube.get().strip("/"), self.v_destino_nube.get().strip("/")
            self.cfg.update(ultima_cuenta=self.v_cuenta.get(), carpeta_destino_nube=destino_nube)
            guardar_config(self.cfg)

            def obtener(an, al_terminar):
                return fuentes.analizar_nube(an, cuenta, carpeta, tipo, destino_nube,
                                             int(self.cfg.get("max_mb_nube", 300)), progreso=self._progreso,
                                             al_terminar_uno=al_terminar)
            fuente = fuentes.ORIGEN_NUBE

        if not self._iniciar(f"Buscando {nombre_tipo}…"):
            return
        self.resultados = []
        self.tabla.delete(*self.tabla.get_children())
        self.fuente, self.cuenta = fuente, cuenta

        def al_terminar(r):
            r.nuevo_nombre = organizador.nombre_sugerido(r, plantilla)
            self.resultados.append(r)
            self.cola.put(("resultado", len(self.resultados) - 1))

        def trabajo():
            try:
                analizador = Analizador(self.cfg, self.cat, self.detector)
                obtener(analizador, al_terminar)
                resumen = duplicados.marcar_repetidos(self.resultados)
                self.cola.put(("refrescar",))
                errores = sum(1 for r in self.resultados if r.error)
                texto = f"Revisión terminada: {len(self.resultados)} {nombre_tipo}"
                if resumen["exactos"] or resumen["parecidas"]:
                    texto += f", {resumen['exactos']} repetidos y {resumen['parecidas']} fotos muy parecidas"
                if errores:
                    texto += f", {errores} con error"
                self.cola.put(("fin", texto + ". Revise y corrija los datos; luego presione «Clasificar y acomodar»."))
            except InterruptedError:
                self.cola.put(("fin", f"Detenido. {len(self.resultados)} archivo(s) revisados."))
            except Exception as e:
                self.cola.put(("error", f"{type(e).__name__}: {e}"))

        threading.Thread(target=trabajo, daemon=True).start()

    # ================================================================== acciones
    def _destino_y_almacen(self):
        """(carpeta principal, almacén, mover) según de dónde vinieron los archivos analizados."""
        if self.fuente == fuentes.ORIGEN_NUBE:
            destino = self.v_destino_nube.get().strip("/")
            if not destino:
                messagebox.showwarning("Destino", "Escriba la carpeta principal en la nube.")
                return None
            return destino, AlmacenNube(self.cuenta), self.v_mover.get()
        variable = self.v_destino_correo if self.fuente == fuentes.ORIGEN_CORREO else self.v_destino
        if not variable.get().strip():
            messagebox.showwarning("Destino", "Elija la carpeta principal de destino.")
            return None
        # Los adjuntos de correo están en una carpeta temporal: se mueven de ahí al destino
        mover = True if self.fuente == fuentes.ORIGEN_CORREO else self.v_mover.get()
        return Path(variable.get().strip()), AlmacenLocal(), mover

    def _requiere_analisis(self) -> bool:
        if not self.resultados:
            messagebox.showinfo("Primero revise", "Primero presione «Imágenes y documentos» o «Videos».")
            return False
        return True

    def clasificar(self):
        if not self._requiere_analisis():
            return
        datos = self._destino_y_almacen()
        if datos is None:
            return
        destino, almacen, mover = datos
        elegidos = self._seleccionados()
        donde = f"{self.cuenta}: {destino}" if almacen.es_nube else str(destino)
        accion = "MOVER" if mover and self.fuente != fuentes.ORIGEN_CORREO else "copiar"
        pregunta = (f"Se van a {accion} {len(elegidos)} archivo(s) a:\n{donde}\n\n{self.v_modo.get()}"
                    f"{' con el nuevo nombre' if self.v_aplicar_nombre.get() else ''}.")
        if self.v_repetidos.get():
            pregunta += f"\n\nLos repetidos irán a la carpeta «{organizador.CARPETA_REPETIDOS}»."
        if not messagebox.askyesno("Clasificar y acomodar", pregunta + "\n\n¿Continuar?"):
            return
        if not self._iniciar("Acomodando…"):
            return
        modo, renombrar, separar = self._modo(), self.v_aplicar_nombre.get(), self.v_repetidos.get()

        def trabajo():
            try:
                res = organizador.clasificar(elegidos, destino, modo, mover, renombrar, separar,
                                             progreso=self._progreso, almacen=almacen)
                reporte_local = (organizador.CARPETA_REGISTROS_NUBE if almacen.es_nube else Path(destino))
                organizador.exportar_reporte(self.resultados, Path(reporte_local) / "reporte_clasificacion.csv")
                self.cola.put(("refrescar",))
                mensaje = self._mensaje(res, donde)
                if res.get("repetidos") or res.get("parecidas"):
                    mensaje += (f"\n\nRepetidos separados: {res['repetidos']}  ·  Fotos muy parecidas: "
                                f"{res['parecidas']}\nRevise la carpeta «{organizador.CARPETA_REPETIDOS}» y "
                                "bórrela cuando esté seguro.")
                self.cola.put(("fin", f"Acomodados: {res['hechos']}", mensaje))
            except InterruptedError:
                self.cola.put(("fin", "Detenido."))
            except Exception as e:
                self.cola.put(("error", f"{type(e).__name__}: {e}"))

        threading.Thread(target=trabajo, daemon=True).start()

    def renombrar(self):
        if not self._requiere_analisis():
            return
        if self.fuente == fuentes.ORIGEN_CORREO:
            messagebox.showinfo("Renombrar", "Los adjuntos de correo reciben su nuevo nombre al "
                                             "«Clasificar y acomodar» (el correo original no se modifica).")
            return
        elegidos = [r for r in self._seleccionados() if r.nuevo_nombre and r.nuevo_nombre != r.nombre]
        if not elegidos:
            messagebox.showinfo("Renombrar", "No hay archivos con un nombre nuevo distinto.")
            return
        ejemplo = "\n".join(f"  {r.nombre}  →  {r.nuevo_nombre}" for r in elegidos[:6])
        if not messagebox.askyesno("Renombrar", f"Se renombrarán {len(elegidos)} archivo(s) en su carpeta "
                                                f"actual, por ejemplo:\n\n{ejemplo}\n\n¿Continuar?"):
            return
        if self.fuente == fuentes.ORIGEN_NUBE:
            almacen, registro = AlmacenNube(self.cuenta), None
        else:
            almacen = AlmacenLocal()
            registro = Path(self.v_destino.get().strip() or Path(elegidos[0].ruta).parent)
        if not self._iniciar("Renombrando…"):
            return

        def trabajo():
            try:
                res = organizador.renombrar_en_su_lugar(elegidos, registro, progreso=self._progreso,
                                                        almacen=almacen)
                self.cola.put(("refrescar",))
                self.cola.put(("fin", f"Renombrados: {res['hechos']}", self._mensaje(res)))
            except InterruptedError:
                self.cola.put(("fin", "Detenido."))
            except Exception as e:
                self.cola.put(("error", f"{type(e).__name__}: {e}"))

        threading.Thread(target=trabajo, daemon=True).start()

    def extraer(self):
        if not self._requiere_analisis():
            return
        datos = self._destino_y_almacen()
        if datos is None:
            return
        destino, almacen, _ = datos
        elegidos = self._seleccionados()
        donde = f"{self.cuenta}: {destino}" if almacen.es_nube else str(destino)
        if not messagebox.askyesno(
                "Extraer imágenes",
                f"Se extraerán las imágenes de {len(elegidos)} archivo(s) (PDF, documentos, cuadros de video "
                f"e imágenes) y se guardarán con marca y modelo en:\n{donde} / {organizador.CARPETA_EXTRAIDAS}"
                "\n\n¿Continuar?"):
            return
        if not self._iniciar("Extrayendo imágenes…"):
            return
        self.cfg["usar_ia"] = self.v_ia.get()

        def trabajo():
            try:
                extractor = Extractor(self.cfg, self.cat, self.detector)
                res = extraer_todo(extractor, elegidos, destino, progreso=self._progreso, almacen=almacen)
                self.cola.put(("fin", f"Imágenes extraídas: {res['hechos']}", self._mensaje(res, donde)))
            except InterruptedError:
                self.cola.put(("fin", "Detenido."))
            except Exception as e:
                self.cola.put(("error", f"{type(e).__name__}: {e}"))

        threading.Thread(target=trabajo, daemon=True).start()

    @staticmethod
    def _mensaje(res: dict, destino=None) -> str:
        texto = f"Operaciones realizadas: {res['hechos']}"
        if destino:
            texto += f"\nCarpeta: {destino}"
        if res.get("errores"):
            texto += f"\n\nErrores ({len(res['errores'])}):\n" + "\n".join(res["errores"][:10])
        texto += "\n\nPuede revertirlo con «Deshacer último»."
        return texto

    def deshacer(self):
        registro = organizador.ultimo_registro(self.v_destino.get().strip(), self.v_destino_correo.get().strip())
        if registro is None:
            registro = filedialog.askopenfilename(title="Archivo de registro a deshacer",
                                                  filetypes=[("Registro", "*.json")])
            if not registro:
                return
        if not messagebox.askyesno("Deshacer", f"¿Deshacer la última operación?\n\n{Path(registro).name}"):
            return
        if not self._iniciar("Deshaciendo…"):
            return

        def trabajo():
            try:
                res = organizador.deshacer(registro)
                texto = f"Operaciones revertidas: {res['hechos']}"
                if res["errores"]:
                    texto += f"\nErrores: {len(res['errores'])}\n" + "\n".join(res["errores"][:10])
                self.cola.put(("fin", "Deshecho.", texto + "\n\nVuelva a revisar para actualizar la lista."))
            except Exception as e:
                self.cola.put(("error", f"{type(e).__name__}: {e}"))

        threading.Thread(target=trabajo, daemon=True).start()

    def exportar(self):
        if not self._requiere_analisis():
            return
        ruta = filedialog.asksaveasfilename(title="Guardar reporte", defaultextension=".csv",
                                            initialfile="reporte_clasificacion.csv",
                                            filetypes=[("CSV (Excel)", "*.csv")])
        if ruta:
            organizador.exportar_reporte(self.resultados, ruta)
            if messagebox.askyesno("Reporte", "Reporte guardado. ¿Abrirlo?"):
                abrir_con_sistema(ruta)

    def configuracion(self):
        v = tk.Toplevel(self)
        v.title("Configuración")
        v.transient(self)
        v.grab_set()
        v.columnconfigure(1, weight=1)
        campos = [
            ("tesseract_cmd", "Ruta de Tesseract OCR (tesseract.exe)", "ruta"),
            ("idiomas_ocr", "Idiomas OCR (spa+eng)", "texto"),
            ("max_paginas_pdf", "Páginas a leer por PDF", "entero"),
            ("frames_video", "Cuadros a revisar por video", "entero"),
            ("max_frames_extraer", "Cuadros máximos a extraer por video", "entero"),
            ("tamano_min_imagen", "Tamaño mínimo de imagen a extraer (px)", "entero"),
            ("max_mb_nube", "En línea: tamaño máximo a descargar para revisar (MB)", "entero"),
            ("umbral_adulto", "Sensibilidad contenido adulto (0.2 estricto – 0.8 permisivo)", "decimal"),
            ("api_key", "Clave de API de Claude (opcional)", "secreto"),
            ("modelo_ia", "Modelo de Claude", "texto"),
            ("esfuerzo_ia", "Esfuerzo de la IA (low, medium, high)", "texto"),
        ]
        vars_ = {}
        for n, (clave, titulo, tipo) in enumerate(campos):
            ttk.Label(v, text=titulo + ":").grid(row=n, column=0, sticky="w", padx=10, pady=4)
            var = tk.StringVar(value=str(self.cfg.get(clave, "")))
            ttk.Entry(v, textvariable=var, width=50, show="*" if tipo == "secreto" else "").grid(
                row=n, column=1, sticky="ew", padx=10, pady=4)
            if tipo == "ruta":
                ttk.Button(v, text="…", width=3, command=lambda var=var: var.set(
                    filedialog.askopenfilename(title="tesseract.exe") or var.get())).grid(row=n, column=2, padx=(0, 10))
            vars_[clave] = (var, tipo)

        def guardar():
            for clave, (var, tipo) in vars_.items():
                valor = var.get().strip()
                try:
                    if tipo == "entero":
                        valor = int(valor)
                    elif tipo == "decimal":
                        valor = float(valor)
                except ValueError:
                    messagebox.showerror("Configuración", f"Valor inválido en «{clave}»", parent=v)
                    return
                self.cfg[clave] = valor
            guardar_config(self.cfg)
            v.destroy()
            self._revisar_requisitos()
            self.v_estado.set("Configuración guardada.")

        def recargar_catalogo():
            try:
                self.cat = cargar_catalogo()
                messagebox.showinfo("Catálogo", f"Catálogo recargado: {len(self.cat.marcas)} marcas.", parent=v)
            except Exception as e:
                messagebox.showerror("Catálogo", f"El catálogo tiene un error:\n{e}", parent=v)

        b = ttk.Frame(v)
        b.grid(row=len(campos), column=0, columnspan=3, pady=10)
        ttk.Button(b, text="Editar marcas y productos (catalogo.json)",
                   command=lambda: abrir_con_sistema(RUTA_CATALOGO)).pack(side="left", padx=4)
        ttk.Button(b, text="Recargar catálogo", command=recargar_catalogo).pack(side="left", padx=4)
        ttk.Button(b, text="Guardar", command=guardar).pack(side="left", padx=4)
        ttk.Button(b, text="Cancelar", command=v.destroy).pack(side="left", padx=4)


def main() -> int:
    if sys.platform.startswith("win"):
        try:  # texto nítido en pantallas con escala (125%, 150%)
            import ctypes

            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass
    app = App()
    try:
        app.mainloop()
    finally:
        nube.servicio().detener()
    return 0
