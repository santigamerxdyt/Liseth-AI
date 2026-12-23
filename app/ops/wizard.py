"""Local Windows first-run assistant and operations panel."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import subprocess
import sys
import time
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
import webbrowser

from . import lifecycle, profiles
from .locks import instance_lock
from .updates import UpdateManager


def start(root):
    state = lifecycle.status(root)
    if state["running"]:
        webbrowser.open(f"http://127.0.0.1:{state['port']}")
        return state
    process = subprocess.Popen(
        [sys.executable, "-I", "-B", "tools/liseth_admin.py", "serve", "--browser"],
        cwd=root, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    for _ in range(160):
        if process.poll() is not None:
            raise ValueError("No se pudo iniciar. Abre Diagnóstico y revisa las incidencias.")
        state = lifecycle.status(root)
        if state["running"]:
            return state
        time.sleep(.25)
    raise ValueError("Inicio pendiente. Comprueba el estado antes de volver a iniciar.")


def apply_profile(root, data, key="", consent=False):
    with instance_lock(root):
        manager = UpdateManager(root)
        if manager.status()["pending"]:
            raise ValueError("Hay una actualización pendiente de recuperación.")
        return profiles.configure(root, data, key=key, online_check=consent, manager=manager)


def open_panel(root):
    window = tk.Tk()
    window.title("Liseth 5   ·   Centro de control")
    window.geometry("880x650")
    window.minsize(790, 570)
    panel = Panel(root, window)
    window.protocol("WM_DELETE_WINDOW", panel.close)
    window.mainloop()


class Panel:
    def __init__(self, root, window):
        self.root, self.window = root, window
        self.pool = ThreadPoolExecutor(max_workers=1)
        self.busy = False
        self.state = tk.StringVar(value="Comprobando el servicio…")
        self.note = tk.StringVar()
        self.fields = {}
        self.secret = tk.StringVar()
        self.consent = tk.BooleanVar()
        self.copy = tk.StringVar()
        self.component = tk.StringVar(value="todo")
        style = ttk.Style(window)
        style.configure("TButton", padding=(10, 6))
        style.configure("TNotebook.Tab", padding=(12, 7))
        header = tk.Frame(window, bg="#102c37", padx=25, pady=16)
        header.pack(fill="x")
        tk.Label(header, text="Liseth   /   5.0    BETA", bg="#102c37", fg="white",
                 font=("Segoe UI", 17, "bold")).pack(side="left")
        tk.Label(header, textvariable=self.state, bg="#102c37", fg="#8af1cd",
                 font=("Segoe UI", 11)).pack(side="right")
        self.tabs = ttk.Notebook(window)
        self.tabs.pack(fill="both", expand=True, padx=18, pady=(16, 4))
        home, config, access, check, copies, updates = [
            self.page(title) for title in ("Inicio", "Preferencias", "Permisos", "Diagnóstico", "Copias", "Versiones")]
        self.title(home, "Te damos la bienvenida a Liseth")
        self.hint(home, "Puedes empezar en este equipo sin usar Internet. El motor básico permite consultas sencillas. "
                  "Qwen y la voz necesitan componentes adicionales. En Preferencias puedes activarlos más adelante.")
        self.summary = tk.StringVar()
        ttk.Label(home, textvariable=self.summary, wraplength=710, foreground="#125f59",
                  font=("Segoe UI", 11, "bold")).pack(anchor="w", pady=12)
        self.actions(home, ("Empezar sin conexión", self.quick), ("Abrir Liseth", lambda: self.run(lambda: start(root))),
                     ("Detener", lambda: self.command("stop")), ("Estado", self.refresh))
        self.hint(home, "Para usar archivos, elige una carpeta concreta y autoriza las herramientas en Permisos. "
                  "Guarda los ajustes con el servicio detenido. Cerrar este panel deja el servicio activo.")
        self.actions(home, ("Probar inicio y base de datos", lambda: self.command("probe")),
                     ("Ver tareas", self.tasks), ("Mantenimiento local", lambda: self.command("maintain")))
        self.output(home, 6)
        self.title(config, "Elige cómo quieres trabajar")
        grid = ttk.Frame(config)
        grid.pack(fill="x")
        choices = [
            ("profile", "Perfil", profiles.MODES), ("language", "Español", profiles.LANGUAGES),
            ("model", "Motor", profiles.MODELS), ("voice", "Voz", ("off", "local", "online")),
            ("channel", "Canal", profiles.CHANNELS), ("threads", "Hilos CPU", tuple(range(1, 9))),
            ("tokenLimit", "Límite de tokens", None), ("remoteBudget", "Tope remoto", None)]
        for i, (key, title, options) in enumerate(choices):
            field = self.field(grid, i, key, title, options)
            if key == "profile":
                field.bind("<<ComboboxSelected>>", self.preset)
        self.hint(config, "local usa el motor básico. auto permite el motor local disponible. "
                  "Los proveedores externos requieren clave y un tope remoto positivo. GPU sin validar.")
        row = ttk.Frame(config)
        row.pack(anchor="w")
        ttk.Label(row, text="Clave del proveedor").pack(side="left")
        ttk.Entry(row, textvariable=self.secret, show="●", width=35).pack(side="left", padx=10)
        ttk.Checkbutton(config, text="Autorizo consultar el catálogo y probar con voz sintética si elegí voz en línea.",
                        variable=self.consent).pack(anchor="w", pady=9)
        self.actions(config, ("Validar y guardar", self.save), ("Restaurar valores del perfil", self.preset))
        self.title(access, "Permisos de esta instalación")
        flags = [("memory", "Memoria e historial"), ("tools", "Herramientas locales"),
                 ("background", "Supervisión en segundo plano"), ("agents", "Agente local"),
                 ("recovery", "Recuperación automática segura"), ("backups", "Copia incremental diaria"),
                 ("notifications", "Notificaciones si están configuradas")]
        permissions = ttk.Frame(access)
        permissions.pack(anchor="w")
        for i, (key, label) in enumerate(flags):
            self.fields[key] = tk.BooleanVar()
            ttk.Checkbutton(permissions, text=label, variable=self.fields[key]).grid(
                row=i // 2, column=i % 2, sticky="w", padx=(0, 24), pady=3)
        grid = ttk.Frame(access)
        grid.pack(anchor="w")
        self.field(grid, 0, "autonomy", "Autonomía", (0, 1, 2))
        self.hint(access, "0 manual    ·    1 supervisión    ·    2 tareas con herramientas y agente habilitado. "
                  "Las acciones sensibles conservan sus confirmaciones. Las copias necesitan el servicio activo.")
        self.roots = tk.Listbox(access, height=3, exportselection=False)
        self.roots.pack(fill="x")
        self.actions(access, ("Añadir carpeta", self.add_root), ("Quitar selección", self.remove_root),
                     ("Validar y guardar", self.save))
        self.title(check, "Estado y asistencia")
        self.actions(check, ("Examinar", lambda: self.command("diagnose")),
                     ("Incidencias", lambda: self.command("incidents")), ("Exportar ZIP", self.export))
        self.hint(check, "El informe solo se guarda en tu equipo. Abre diagnostic.json y revísalo antes de compartirlo.")
        self.output(check)
        self.title(copies, "Respaldo y recuperación")
        self.actions(copies, ("Copia completa", lambda: self.command("backup")),
                     ("Incremental", lambda: self.command("backup", "--incremental")),
                     ("Consultar copias", lambda: self.command("backups")))
        row = ttk.Frame(copies)
        row.pack(anchor="w", pady=4)
        self.ids = ttk.Combobox(row, width=40, textvariable=self.copy, state="readonly")
        self.ids.pack(side="left")
        ttk.Combobox(row, textvariable=self.component, width=17, state="readonly",
                     values=("todo", "database", "config", "data", "documents", "skills", "tokens")).pack(side="left", padx=6)
        self.actions(copies, ("Verificar", lambda: self.command("verify", self.copy.get())),
                     ("Restaurar en carpeta nueva", self.restore))
        self.hint(copies, "Detén el servicio antes de crear o restaurar copias. Los archivos restaurados se abren con esta cuenta de Windows.")
        self.output(copies)
        self.title(updates, "Actualizaciones y recuperación de versión")
        self.hint(updates, "El canal se elige en Preferencias. Solo se aceptan manifiestos firmados por una clave de confianza ya instalada. "
                  "Verifica la versión antes de aplicar. Vuelve a abrir el panel después de cambiar el código.")
        self.actions(updates, ("Estado del canal", lambda: self.command("update-status")),
                     ("Comprobar archivo", self.check_update),
                     ("Recuperar operación", lambda: self.confirm("recover-update", "¿Recuperar la operación interrumpida?")))
        self.actions(updates, ("Volver a la versión anterior", lambda: self.confirm("rollback", "¿Volver al código anterior?", "--approve")),
                     ("Retirar instalación", lambda: self.confirm("retire", "¿Desactivar esta instalación? Se conservarán datos y entorno.", "--approve")))
        self.output(updates)
        ttk.Label(window, textvariable=self.note, wraplength=745, foreground="#125f59").pack(anchor="w", padx=24, pady=9)
        try:
            self.load(profiles.read(root))
        except (OSError, ValueError):
            self.load(profiles.defaults())
            self.note.set("Perfil ilegible. Revisa o recupera los ajustes antes de guardar.")
        self.refresh()

    def page(self, title):
        page = ttk.Frame(self.tabs, padding=(20, 12))
        self.tabs.add(page, text=title)
        return page

    def title(self, page, text):
        ttk.Label(page, text=text, font=("Segoe UI", 15, "bold")).pack(anchor="w", pady=(0, 6))

    def hint(self, page, text):
        ttk.Label(page, text=text, wraplength=710, justify="left").pack(anchor="w", pady=7)

    def actions(self, page, *buttons):
        row = ttk.Frame(page)
        row.pack(anchor="w", pady=4)
        for label, command in buttons:
            ttk.Button(row, text=label, command=command).pack(side="left", padx=(0, 6))

    def output(self, page, height=10):
        page.output = tk.Text(page, height=height, state="disabled", wrap="word", padx=10, pady=8,
                              font=("Segoe UI", 10), borderwidth=1, relief="solid")
        scroll = ttk.Scrollbar(page, command=page.output.yview)
        page.output.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        page.output.pack(fill="both", expand=True)

    def field(self, grid, index, key, label, choices):
        var = self.fields[key] = tk.StringVar()
        widget = (ttk.Combobox(grid, textvariable=var, width=18, values=choices, state="readonly")
                  if choices else ttk.Entry(grid, textvariable=var, width=20))
        row, col = index // 2, index % 2 * 2
        ttk.Label(grid, text=label).grid(row=row, column=col, sticky="w", padx=(0, 14))
        widget.grid(row=row, column=col + 1, sticky="w", padx=(0, 22), pady=5)
        return widget

    def load(self, p):
        for key, var in self.fields.items():
            var.set(bool(p[key]) if key == "agents" else p[key])
        self.roots.delete(0, "end")
        for name in p["roots"]:
            self.roots.insert("end", name)
        self.secret.set("")
        self.consent.set(False)
        if p["completed"]:
            self.summary.set(f"Perfil {p['profile']}   ·   Motor {p['model']}   ·   Voz {p['voice']}   ·   "
                             f"Carpetas {len(p['roots'])}   ·   Autonomía {p['autonomy']}")
        else:
            self.summary.set("Primer inicio pendiente. Elige Empezar sin conexión o configura tus preferencias.")

    def preset(self, event=None):
        p = profiles.defaults(self.fields["profile"].get())
        p["channel"] = "development" if p["profile"] == "development" else self.fields["channel"].get()
        current = self.summary.get()
        self.load(p)
        self.summary.set(current)
        self.note.set("Se cargaron los valores iniciales. Revisa los permisos antes de guardar.")

    def add_root(self):
        path = filedialog.askdirectory(mustexist=True)
        if path:
            self.roots.insert("end", path)

    def remove_root(self):
        for index in reversed(self.roots.curselection()):
            self.roots.delete(index)

    def save(self):
        data = profiles.defaults()
        try:
            for key, var in self.fields.items():
                if key == "agents":
                    data[key] = ["local"] if var.get() else []
                else:
                    data[key] = type(data[key])(var.get())
            data["roots"] = list(self.roots.get(0, "end"))
            profiles.validate(data)
        except ValueError as exc:
            messagebox.showerror("Revisa las opciones", str(exc))
            return
        key, consent = self.secret.get(), self.consent.get()
        self.secret.set("")
        self.consent.set(False)
        self.run(lambda: apply_profile(self.root, data, key, consent), self.load)

    def quick(self):
        p = profiles.defaults()
        p["channel"] = UpdateManager(self.root).status()["channel"]
        try:
            configured = profiles.read(self.root)["completed"]
        except (ValueError, OSError):
            configured = True
        if configured and not messagebox.askyesno(
                "Configuración", "¿Reemplazar los permisos y ajustes actuales por los del perfil sin conexión?"):
            return
        self.run(lambda: apply_profile(self.root, p), lambda saved: (self.load(saved), self.run(lambda: start(self.root))))

    def run(self, work, callback=None):
        if self.busy:
            self.note.set("Espera a que termine la operación en curso.")
            return
        page = self.tabs.nametowidget(self.tabs.select())
        self.busy = True
        self.note.set("Comprobando…")
        job = self.pool.submit(work)

        def finish():
            if not job.done():
                self.window.after(120, finish)
                return
            self.busy = False
            try:
                result = job.result()
                self.note.set("Operación terminada.")
                if callback:
                    callback(result)
                elif hasattr(page, "output"):
                    self.render(page, result)
            except Exception as exc:
                self.note.set("No se completó la operación.")
                reason = str(exc) if type(exc) in (ValueError, RuntimeError) else type(exc).__name__
                messagebox.showerror("Liseth", reason[:400])
            if not self.busy and not self.state.get().startswith("Comprobando"):
                self.refresh()
        self.window.after(100, finish)

    def refresh(self):
        if self.busy:
            return
        self.state.set("Comprobando…")
        job = self.pool.submit(lifecycle.status, self.root)

        def update():
            if not job.done():
                self.window.after(120, update)
                return
            info = job.result() if not job.exception() else {"stale": True}
            self.state.set(f"Servicio activo   ·   Puerto {info['port']}" if info.get("running") else
                           "Servicio sin verificar" if info.get("stale") else "Servicio detenido")
        self.window.after(100, update)

    def command(self, *args, callback=None):
        from tools.liseth_admin import execute, parser
        self.run(lambda: execute(self.root, parser().parse_args(args)), callback)

    def confirm(self, action, text, *args):
        if messagebox.askyesno("Confirmar operación", text, default="no"):
            self.command(action, *args)

    def tasks(self):
        def get_tasks():
            import httpx
            state = lifecycle.status(self.root)
            if not state["running"]:
                raise ValueError("Inicia Liseth para consultar las tareas.")
            res = httpx.get(f"http://127.0.0.1:{state['port']}/api/system/diagnostics", trust_env=False)
            res.raise_for_status()
            return {k: res.json().get(k) for k in ("jobsPending", "heartbeat", "telegram", "status", "issues")}
        self.run(get_tasks)

    def render(self, page, value):
        if isinstance(value, dict) and "checks" in value:
            text = "\n\n".join(f"{row['component']}   ·   {row['result']}\n{row['evidence']}\n"
                               f"{row['recommendation']}" for row in value["checks"])
        else:
            if isinstance(value, list) and value and "components" in value[0]:
                self.ids["values"] = [row["id"] for row in value]
                self.ids.current(0)
            if isinstance(value, dict) and "components" in value and "id" in value:
                self.copy.set(value["id"])
            text = json.dumps(value, ensure_ascii=False, indent=2, default=str)
        page.output.configure(state="normal")
        page.output.delete("1.0", "end")
        page.output.insert("end", text)
        page.output.configure(state="disabled")

    def restore(self):
        if not self.copy.get():
            messagebox.showinfo("Copias", "Consulta las copias y elige una.")
            return
        path = filedialog.askdirectory(title="Elige dónde crear la carpeta de recuperación")
        if path:
            parts = [] if self.component.get() == "todo" else ["--component", self.component.get()]
            self.command("restore", self.copy.get(), str(Path(path) / ("Liseth-" + self.copy.get())), *parts)

    def export(self):
        name = filedialog.asksaveasfilename(defaultextension=".zip", initialfile="liseth-diagnostico.zip")
        if name:
            self.command("support", name)

    def check_update(self):
        name = filedialog.askopenfilename(filetypes=[("Manifiesto firmado", "*.json")])
        if name:
            def review(result):
                if not result["available"]:
                    messagebox.showinfo("Versiones", "La versión instalada ya está al día para este archivo.")
                    return
                self.confirm("update", f"¿Instalar la versión {result['version']} del canal {result['channel']}?\n"
                             f"Crítica: {'sí' if result['critical'] else 'no'}\nSHA-256\n{result['sha256']}",
                             name, "--approve", "--sha256", result["sha256"])
            self.command("check-update", name, callback=review)

    def close(self):
        if self.busy:
            self.note.set("Espera a que termine la operación para cerrar el panel.")
            return
        self.pool.shutdown(wait=False)
        self.window.destroy()
