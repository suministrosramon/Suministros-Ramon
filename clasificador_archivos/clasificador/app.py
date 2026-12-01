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
from tkinter import filedialog, messagebox, ttk

from PIL import Image, ImageTk

from . import __version__, ia_claude, lectores, ocr, organizador
from .analizador import CATEGORIA_ADULTO, CATEGORIA_REVISAR, CATEGORIAS, Analizador
from .catalogo import cargar_catalogo
from .config import RUTA_CATALOGO, cargar_config, clave_api, guardar_config
from .contenido import DetectorAdulto
from .extractor import Extractor, extraer_todo

COLUMNAS = [
    ("nombre", "Archivo", 220), ("categoria", "Categoría", 90), ("tipo_imagen", "Tipo", 130),
    ("marca", "Marca", 110), ("modelo", "Modelo", 100), ("producto", "Producto", 140),
    ("tipo_documento", "Documento", 110), ("nuevo_nombre", "Nuevo nombre", 280),
]
COLORES = {"Trabajo": "#e8f3ff", "Personal": "#eefbea", "Adulto": "#ffe3e3", "Revisar": "#fff4d6",
           "Sin clasificar": "#f2f2f2"}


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
        self.geometry("1320x780")
        self.minsize(1000, 600)

        self.cfg = cargar_config()
        self.cat = cargar_catalogo()
        self.detector = DetectorAdulto()
        self.resultados = []
        self.archivos_elegidos: list[str] = []
        self.cola: queue.Queue = queue.Queue()
        self.cancelar = threading.Event()
        self.trabajando = False
        self._miniatura = None
        self._mostrar_sensible = False

        self.v_origen = tk.StringVar()
        self.v_destino = tk.StringVar()
        self.v_recursivo = tk.BooleanVar(value=True)
        self.v_ia = tk.BooleanVar(value=bool(self.cfg.get("usar_ia")))
        self.v_modo = tk.StringVar(value=organizador.MODOS["marca"])
        self.v_mover = tk.BooleanVar(value=False)
        self.v_aplicar_nombre = tk.BooleanVar(value=True)
        self.v_plantilla = tk.StringVar(value=self.cfg.get("plantilla_nombre"))
        self.v_filtro = tk.StringVar(value="Todos")
        self.v_estado = tk.StringVar(value="Listo.")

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
        estilo.configure("Treeview", rowheight=24)

    def _construir(self):
        arriba = ttk.Frame(self, padding=(10, 8, 10, 4))
        arriba.pack(fill="x")
        arriba.columnconfigure(1, weight=1)

        ttk.Label(arriba, text="Origen (carpeta o archivos):").grid(row=0, column=0, sticky="w")
        ttk.Entry(arriba, textvariable=self.v_origen).grid(row=0, column=1, sticky="ew", padx=6)
        ttk.Button(arriba, text="Carpeta…", command=self._elegir_carpeta).grid(row=0, column=2)
        ttk.Button(arriba, text="Archivos…", command=self._elegir_archivos).grid(row=0, column=3, padx=(4, 0))

        ttk.Label(arriba, text="Carpeta principal de destino:").grid(row=1, column=0, sticky="w", pady=(6, 0))
        ttk.Entry(arriba, textvariable=self.v_destino).grid(row=1, column=1, sticky="ew", padx=6, pady=(6, 0))
        ttk.Button(arriba, text="Elegir…", command=self._elegir_destino).grid(row=1, column=2, pady=(6, 0))
        ttk.Button(arriba, text="Abrir", command=self._abrir_destino).grid(row=1, column=3, padx=(4, 0), pady=(6, 0))

        opciones = ttk.Frame(arriba)
        opciones.grid(row=2, column=0, columnspan=4, sticky="w", pady=(6, 0))
        ttk.Checkbutton(opciones, text="Incluir subcarpetas", variable=self.v_recursivo).pack(side="left")
        ttk.Checkbutton(opciones, text="Análisis profundo con IA (Claude, requiere internet y clave)",
                        variable=self.v_ia, command=self._cambio_ia).pack(side="left", padx=16)

        clas = ttk.LabelFrame(self, text="Opciones de clasificación y nombre", padding=(10, 6))
        clas.pack(fill="x", padx=10, pady=4)
        ttk.Label(clas, text="Clasificar:").grid(row=0, column=0, sticky="w")
        ttk.Combobox(clas, textvariable=self.v_modo, values=list(organizador.MODOS.values()),
                     state="readonly", width=30).grid(row=0, column=1, sticky="w", padx=6)
        ttk.Radiobutton(clas, text="Copiar (conserva originales)", variable=self.v_mover,
                        value=False).grid(row=0, column=2, padx=(16, 4))
        ttk.Radiobutton(clas, text="Mover", variable=self.v_mover, value=True).grid(row=0, column=3)
        ttk.Checkbutton(clas, text="Aplicar el nuevo nombre al clasificar",
                        variable=self.v_aplicar_nombre).grid(row=0, column=4, padx=16)
        ttk.Label(clas, text="Plantilla de nombre:").grid(row=1, column=0, sticky="w", pady=(6, 0))
        ttk.Entry(clas, textvariable=self.v_plantilla, width=60).grid(row=1, column=1, columnspan=3,
                                                                       sticky="ew", padx=6, pady=(6, 0))
        ttk.Button(clas, text="Actualizar nombres", command=self._recalcular_nombres).grid(
            row=1, column=4, sticky="w", padx=16, pady=(6, 0))
        ttk.Label(clas, foreground="#666",
                  text="Campos: {marca} {modelo} {producto} {tipo_documento} {tipo_imagen} {categoria} "
                       "{fecha} {descripcion} {original}").grid(row=2, column=1, columnspan=4, sticky="w", padx=6)

        botones = ttk.Frame(self, padding=(10, 4))
        botones.pack(fill="x")
        self.botones_accion = []
        for texto, cmd in (("1. Analizar", self.analizar), ("2. Clasificar en carpetas", self.clasificar),
                           ("Renombrar archivos", self.renombrar), ("Extraer imágenes", self.extraer)):
            b = ttk.Button(botones, text=texto, style="Accion.TButton", command=cmd)
            b.pack(side="left", padx=(0, 6))
            self.botones_accion.append(b)
        ttk.Separator(botones, orient="vertical").pack(side="left", fill="y", padx=8)
        for texto, cmd in (("Deshacer último", self.deshacer), ("Exportar reporte", self.exportar),
                           ("Configuración", self.configuracion)):
            b = ttk.Button(botones, text=texto, command=cmd)
            b.pack(side="left", padx=(0, 6))
            self.botones_accion.append(b)
        self.b_detener = ttk.Button(botones, text="Detener", command=self.cancelar.set, state="disabled")
        self.b_detener.pack(side="right")

        # Tabla + vista previa
        panel = ttk.PanedWindow(self, orient="horizontal")
        panel.pack(fill="both", expand=True, padx=10, pady=4)

        izq = ttk.Frame(panel)
        filtro = ttk.Frame(izq)
        filtro.pack(fill="x", pady=(0, 4))
        ttk.Label(filtro, text="Mostrar:").pack(side="left")
        cb = ttk.Combobox(filtro, textvariable=self.v_filtro, values=["Todos"] + CATEGORIAS,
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
        self.t_detalle = tk.Text(der, height=18, wrap="word", font=("Segoe UI", 9), relief="flat",
                                 background="#fafafa")
        self.t_detalle.pack(fill="both", expand=True)
        self.t_detalle.configure(state="disabled")
        panel.add(der, weight=2)

        abajo = ttk.Frame(self, padding=(10, 2, 10, 8))
        abajo.pack(fill="x", side="bottom", before=panel)  # siempre visible aunque la ventana sea pequeña
        self.barra = ttk.Progressbar(abajo, mode="determinate")
        self.barra.pack(fill="x")
        ttk.Label(abajo, textvariable=self.v_estado).pack(anchor="w")

        self.menu = tk.Menu(self, tearoff=False)
        self.menu.add_command(label="Editar datos / nombre…", command=self._editar)
        self.menu.add_command(label="Abrir archivo", command=self._abrir_seleccion)
        self.menu.add_command(label="Abrir carpeta del archivo", command=lambda: self._abrir_seleccion(True))
        self.menu.add_separator()
        for cat in CATEGORIAS:
            self.menu.add_command(label=f"Marcar como: {cat}", command=lambda c=cat: self._marcar(c))

    # ================================================================== utilidades de UI
    def _revisar_requisitos(self):
        avisos = []
        if not ocr.configurar(self.cfg.get("tesseract_cmd", ""), self.cfg.get("idiomas_ocr", "spa+eng")):
            avisos.append("No se encontró Tesseract OCR: no se leerá el texto dentro de imágenes "
                          "(vea Configuración / LEEME).")
        if not self.detector.disponible:
            avisos.append("NudeNet no está instalado: la detección de contenido para adultos será aproximada.")
        if avisos:
            self.v_estado.set("  ·  ".join(avisos))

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

    def _elegir_carpeta(self):
        c = filedialog.askdirectory(title="Carpeta con los archivos a analizar")
        if c:
            self.archivos_elegidos = []
            self.v_origen.set(c)
            if not self.v_destino.get():
                self.v_destino.set(str(Path(c).parent / "Archivos clasificados"))

    def _elegir_archivos(self):
        ext = " ".join(f"*{e}" for e in sorted(lectores.EXT_SOPORTADAS))
        archivos = filedialog.askopenfilenames(title="Archivos a analizar",
                                               filetypes=[("Imágenes, PDF, documentos y videos", ext),
                                                          ("Todos", "*.*")])
        if archivos:
            self.archivos_elegidos = list(archivos)
            self.v_origen.set(f"{len(archivos)} archivo(s) seleccionado(s)")
            if not self.v_destino.get():
                self.v_destino.set(str(Path(archivos[0]).parent / "Archivos clasificados"))

    def _elegir_destino(self):
        c = filedialog.askdirectory(title="Carpeta principal donde se acomodará todo")
        if c:
            self.v_destino.set(c)

    def _abrir_destino(self):
        d = self.v_destino.get().strip()
        if d and Path(d).exists():
            abrir_con_sistema(d)
        else:
            messagebox.showinfo("Destino", "La carpeta de destino todavía no existe.")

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
        return [getattr(r, c[0]) for c in COLUMNAS]

    def _agregar_fila(self, idx: int):
        r = self.resultados[idx]
        filtro = self.v_filtro.get()
        if filtro != "Todos" and r.categoria != filtro:
            return
        tags = [r.categoria] + (["error"] if r.error else [])
        self.tabla.insert("", "end", iid=str(idx), values=self._valores(r), tags=tags)
        self._actualizar_resumen()

    def _refrescar_tabla(self):
        seleccion = self.tabla.selection()
        self.tabla.delete(*self.tabla.get_children())
        filtro = self.v_filtro.get()
        for idx, r in enumerate(self.resultados):
            if filtro == "Todos" or r.categoria == filtro:
                tags = [r.categoria] + (["error"] if r.error else [])
                self.tabla.insert("", "end", iid=str(idx), values=self._valores(r), tags=tags)
        validos = [s for s in seleccion if self.tabla.exists(s)]
        if validos:
            self.tabla.selection_set(validos)
        self._actualizar_resumen()

    def _actualizar_resumen(self):
        conteo = {}
        for r in self.resultados:
            conteo[r.categoria] = conteo.get(r.categoria, 0) + 1
        self.l_resumen.configure(text="  ".join(f"{k}: {v}" for k, v in conteo.items()))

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

    def _abrir_seleccion(self, carpeta=False):
        sel = self.tabla.selection()
        if sel:
            ruta = Path(self.resultados[int(sel[0])].ruta)
            if ruta.exists():
                abrir_con_sistema(ruta.parent if carpeta else ruta)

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
                img.thumbnail((380, 300))
                self._miniatura = ImageTk.PhotoImage(img)
                self.l_imagen.configure(image=self._miniatura, text="")
            else:
                self._miniatura = None
                self.l_imagen.configure(image="", text="(sin vista previa)")
        detalle = [
            f"Archivo: {r.nombre}", f"Ruta: {r.ruta}", f"Categoría: {r.categoria}",
            f"Tipo: {r.tipo_archivo} · {r.tipo_imagen}", f"Documento: {r.tipo_documento or '-'}",
            f"Marca: {r.marca or '-'}", f"Modelo: {r.modelo or '-'}", f"Producto: {r.producto or '-'}",
            f"Descripción: {r.descripcion or '-'}", f"Confianza marca/modelo: {r.confianza:.0%}",
            f"Contenido sensible: {r.puntaje_adulto:.0%} · Rostros: {r.rostros}",
            f"Fecha: {r.fecha} · Método: {r.metodo}", f"Nuevo nombre: {r.nuevo_nombre}",
        ]
        if r.notas:
            detalle.append("Notas: " + "; ".join(r.notas))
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
        ruta = Path(r.ruta)
        if not ruta.exists():
            return None
        try:
            if r.tipo_archivo == "Imagen":
                return lectores.cargar_imagen(ruta)
            if r.tipo_archivo == "PDF" and lectores.fitz is not None:
                with lectores.fitz.open(str(ruta)) as doc:
                    return Image.open(io.BytesIO(doc[0].get_pixmap(dpi=60).tobytes("png")))
            if r.tipo_archivo == "Video":
                cuadros = lectores.cuadros_video(ruta, 1)
                return cuadros[0][1] if cuadros else None
            if r.tipo_archivo == "Documento":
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

    # ================================================================== acciones
    def _destino(self) -> Path | None:
        d = self.v_destino.get().strip()
        if not d:
            messagebox.showwarning("Destino", "Elija la carpeta principal de destino.")
            return None
        return Path(d)

    def analizar(self):
        origen = self.archivos_elegidos or self.v_origen.get().strip()
        if not origen or (isinstance(origen, str) and not Path(origen).exists()):
            messagebox.showwarning("Origen", "Elija una carpeta o archivos para analizar.")
            return
        destino = Path(self.v_destino.get()) if self.v_destino.get().strip() else None
        archivos = lectores.listar_archivos(origen, self.v_recursivo.get(), excluir=destino)
        if not archivos:
            messagebox.showinfo("Analizar", "No se encontraron imágenes, PDF, documentos ni videos.")
            return
        if not self._iniciar(f"Analizando {len(archivos)} archivo(s)…"):
            return
        self.resultados = []
        self.tabla.delete(*self.tabla.get_children())
        self.cfg["usar_ia"] = self.v_ia.get()
        self.cfg["plantilla_nombre"] = self.v_plantilla.get()
        plantilla = self.v_plantilla.get()

        def trabajo():
            try:
                analizador = Analizador(self.cfg, self.cat, self.detector)
                for i, ruta in enumerate(archivos):
                    self._progreso(i, len(archivos), ruta.name)
                    r = analizador.analizar(ruta)
                    r.nuevo_nombre = organizador.nombre_sugerido(r, plantilla)
                    self.resultados.append(r)
                    self.cola.put(("resultado", len(self.resultados) - 1))
                errores = sum(1 for r in self.resultados if r.error)
                self.cola.put(("fin", f"Análisis terminado: {len(self.resultados)} archivo(s)"
                                      + (f", {errores} con error" if errores else "")
                                      + ". Revise y edite los datos antes de clasificar o renombrar."))
            except InterruptedError:
                self.cola.put(("fin", f"Detenido. {len(self.resultados)} archivo(s) analizados."))
            except Exception as e:
                self.cola.put(("error", f"{type(e).__name__}: {e}"))

        threading.Thread(target=trabajo, daemon=True).start()

    def _requiere_analisis(self) -> bool:
        if not self.resultados:
            messagebox.showinfo("Primero analice", "Primero presione «1. Analizar».")
            return False
        return True

    def clasificar(self):
        if not self._requiere_analisis():
            return
        destino = self._destino()
        if destino is None:
            return
        elegidos = self._seleccionados()
        accion = "MOVER" if self.v_mover.get() else "copiar"
        if not messagebox.askyesno("Clasificar", f"Se van a {accion} {len(elegidos)} archivo(s) a:\n{destino}\n\n"
                                                 f"{self.v_modo.get()}"
                                                 f"{' con el nuevo nombre' if self.v_aplicar_nombre.get() else ''}."
                                                 "\n\n¿Continuar?"):
            return
        if not self._iniciar("Clasificando…"):
            return
        modo, mover, renombrar = self._modo(), self.v_mover.get(), self.v_aplicar_nombre.get()

        def trabajo():
            try:
                res = organizador.clasificar(elegidos, destino, modo, mover, renombrar, progreso=self._progreso)
                organizador.exportar_reporte(self.resultados, destino / "reporte_clasificacion.csv")
                self.cola.put(("refrescar",))
                self.cola.put(("fin", f"Clasificados: {res['hechos']}", self._mensaje(res, destino)))
            except InterruptedError:
                self.cola.put(("fin", "Detenido."))
            except Exception as e:
                self.cola.put(("error", f"{type(e).__name__}: {e}"))

        threading.Thread(target=trabajo, daemon=True).start()

    def renombrar(self):
        if not self._requiere_analisis():
            return
        elegidos = [r for r in self._seleccionados() if r.nuevo_nombre and r.nuevo_nombre != r.nombre]
        if not elegidos:
            messagebox.showinfo("Renombrar", "No hay archivos con un nombre nuevo distinto.")
            return
        ejemplo = "\n".join(f"  {r.nombre}  →  {r.nuevo_nombre}" for r in elegidos[:6])
        if not messagebox.askyesno("Renombrar", f"Se renombrarán {len(elegidos)} archivo(s) en su carpeta "
                                                f"actual, por ejemplo:\n\n{ejemplo}\n\n¿Continuar?"):
            return
        carpeta_registro = self._destino() or Path(elegidos[0].ruta).parent
        if not self._iniciar("Renombrando…"):
            return

        def trabajo():
            try:
                res = organizador.renombrar_en_su_lugar(elegidos, carpeta_registro, progreso=self._progreso)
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
        destino = self._destino()
        if destino is None:
            return
        elegidos = self._seleccionados()
        if not messagebox.askyesno(
                "Extraer imágenes",
                f"Se extraerán las imágenes de {len(elegidos)} archivo(s) (PDF, documentos, cuadros de video "
                f"e imágenes) y se guardarán con marca y modelo en:\n{destino / organizador.CARPETA_EXTRAIDAS}"
                "\n\n¿Continuar?"):
            return
        if not self._iniciar("Extrayendo imágenes…"):
            return
        self.cfg["usar_ia"] = self.v_ia.get()

        def trabajo():
            try:
                extractor = Extractor(self.cfg, self.cat, self.detector)
                res = extraer_todo(extractor, elegidos, destino, progreso=self._progreso)
                self.cola.put(("fin", f"Imágenes extraídas: {res['hechos']}", self._mensaje(res, destino)))
            except InterruptedError:
                self.cola.put(("fin", "Detenido."))
            except Exception as e:
                self.cola.put(("error", f"{type(e).__name__}: {e}"))

        threading.Thread(target=trabajo, daemon=True).start()

    @staticmethod
    def _mensaje(res: dict, destino: Path | None = None) -> str:
        texto = f"Operaciones realizadas: {res['hechos']}"
        if destino:
            texto += f"\nCarpeta: {destino}"
        if res.get("errores"):
            texto += f"\n\nErrores ({len(res['errores'])}):\n" + "\n".join(res["errores"][:10])
        texto += "\n\nPuede revertirlo con «Deshacer último»."
        return texto

    def deshacer(self):
        destino = self.v_destino.get().strip()
        registro = organizador.ultimo_registro(destino) if destino else None
        if registro is None:
            registro = filedialog.askopenfilename(title="Archivo de registro a deshacer",
                                                  filetypes=[("Registro", "*.json")])
            if not registro:
                return
        if not messagebox.askyesno("Deshacer", f"¿Deshacer la operación registrada en\n{registro}?"):
            return
        try:
            res = organizador.deshacer(registro)
        except Exception as e:
            messagebox.showerror("Deshacer", str(e))
            return
        messagebox.showinfo("Deshacer", f"Operaciones revertidas: {res['hechos']}"
                            + (f"\nErrores: {len(res['errores'])}" if res["errores"] else "")
                            + "\n\nVuelva a analizar para actualizar la lista.")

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
            self.v_estado.set("Configuración guardada.")
            self._revisar_requisitos()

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
    App().mainloop()
    return 0
