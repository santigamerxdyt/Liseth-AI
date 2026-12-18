"""
JARVIS / Liseth - Native Windows Desktop Application (pywebview).
Launches FastAPI backend in a background thread and opens a native application window.
"""
import threading
import time
import uvicorn
import socket
from app.config import settings

def find_available_port(preferred_port: int, host: str = "127.0.0.1") -> int:
    candidates = [preferred_port, 3001, 3002, 8000, 8080]
    for port in candidates:
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                s.bind((host, port))
                return port
        except OSError:
            continue
    raise RuntimeError("Ningún puerto local disponible para Liseth.")


def main():
    active_port = find_available_port(settings.PORT)
    settings.PORT = active_port
    for host in ("127.0.0.1", "localhost"):
        origin = f"http://{host}:{active_port}"
        if origin not in settings.ALLOWED_ORIGINS:
            settings.ALLOWED_ORIGINS.append(origin)
    server = uvicorn.Server(uvicorn.Config("app.main:app", host="127.0.0.1", port=active_port,
                                          log_level="warning", access_log=False))
    backend_thread = threading.Thread(target=server.run, name="LisethAPI", daemon=True)
    backend_thread.start()
    try:
        deadline = time.monotonic() + 30
        while not server.started and backend_thread.is_alive() and time.monotonic() < deadline:
            time.sleep(0.05)
        if not server.started:
            raise RuntimeError("El servidor de Liseth no pudo iniciar en 30 segundos.")
        _open_window(active_port)
    finally:
        server.should_exit = True
        backend_thread.join(timeout=15)
        if backend_thread.is_alive():
            print("[!] El servidor excedió el plazo de apagado de 15 segundos.")


def _open_window(active_port):
    try:
        import webview
        webview.create_window(
            title="Liseth — Asistente Personal de Santiago",
            url=f"http://127.0.0.1:{active_port}",
            width=1280,
            height=850,
            min_size=(900, 600),
            background_color="#04070d",
            text_select=True,
        )
        webview.start(debug=False)
        print("[*] Ventana de escritorio cerrada. Liseth finalizada.")
    except Exception as e:
        print(f"[!] No se pudo iniciar la ventana nativa ({e}).")
        print("[*] Conmutando de emergencia al navegador predeterminado...")
        import webbrowser
        webbrowser.open(f"http://127.0.0.1:{active_port}")
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            print("\n[*] Liseth detenida.")
if __name__ == "__main__":
    main()
