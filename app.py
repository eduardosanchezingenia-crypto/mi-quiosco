"""Mi Quiosco · servidor local.

Arranca con:  python app.py      (o doble clic en Iniciar.bat)
Abre la app en http://localhost:8765 (el puerto se cambia en fuentes.toml).

- Sirve la interfaz (carpeta web/) y los datos (datos/contenido.json).
- POST /api/actualizar lanza una actualización manual en segundo plano.
- Mientras está abierta, cada lunes a la hora fijada hace la actualización
  automática; y si el ordenador estuvo apagado el lunes, la hace al arrancar.
"""
from __future__ import annotations

import json
import sys
import threading
import time
import webbrowser
from datetime import datetime, timedelta
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

import actualizar as A

WEB = A.BASE / "web"
LOCALES = {"localhost", "127.0.0.1", "::1"}

estado = {"en_curso": False, "hechas": 0, "total": 0, "actual": "", "modo": "", "error": None, "terminado": None}
_bloqueo = threading.Lock()


def lanzar_actualizacion(automatica: bool) -> bool:
    """Arranca una actualización en un hilo. Devuelve False si ya había una en marcha."""
    with _bloqueo:
        if estado["en_curso"]:
            return False
        estado.update(en_curso=True, hechas=0, total=0, actual="", error=None,
                      modo="automática" if automatica else "manual")

    def progreso(hechas, total, nombre):
        estado.update(hechas=hechas, total=total, actual=nombre)

    def trabajo():
        try:
            A.actualizar(automatica, progreso)
        except Exception as e:  # noqa: BLE001
            estado["error"] = f"{type(e).__name__}: {e}"
            print("Error al actualizar:", e, file=sys.stderr)
        finally:
            estado.update(en_curso=False, terminado=datetime.now().isoformat(timespec="seconds"))

    threading.Thread(target=trabajo, daemon=True).start()
    return True


# ───────────────────────────── programación semanal ────────────────────────
def ultimo_hito(ajustes: dict) -> datetime:
    """Fecha/hora de la última actualización diaria que «tocaba»."""
    h, m = (int(x) for x in ajustes.get("hora_automatica", "07:00").split(":"))
    ahora = datetime.now(A.TZ_LOCAL)
    hito = ahora.replace(hour=h, minute=m, second=0, microsecond=0)
    if hito > ahora:
        hito -= timedelta(days=1)
    return hito


def toca_automatica() -> bool:
    try:
        ajustes = A.cargar_config().get("ajustes", {})
        datos = json.loads(A.CONTENIDO.read_text(encoding="utf-8")) if A.CONTENIDO.exists() else {}
    except Exception:  # noqa: BLE001
        return False
    # Si después de la hora de hoy ya hubo alguna actualización (automática o
    # manual), no se repite; si no, toca (también si el PC estaba apagado a esa hora).
    ultima = datos.get("actualizado")
    return bool(datos) and (not ultima or datetime.fromisoformat(ultima) < ultimo_hito(ajustes))


def programador():
    while True:
        if toca_automatica():
            print("Toca la actualización diaria: recopilando los últimos días…")
            lanzar_actualizacion(automatica=True)
        time.sleep(600)  # revisa cada 10 minutos


# ───────────────────────────── servidor HTTP ───────────────────────────────
class Manejador(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(WEB), **kwargs)

    def log_message(self, *args):  # silencio en la consola
        pass

    def _json(self, datos, codigo=200):
        cuerpo = json.dumps(datos, ensure_ascii=False).encode("utf-8")
        self.send_response(codigo)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(cuerpo)))
        self.end_headers()
        self.wfile.write(cuerpo)

    def end_headers(self):
        if not self.path.startswith("/api/"):
            self.send_header("Cache-Control", "no-cache")
        super().end_headers()

    def _local(self) -> bool:
        """Solo atiende a peticiones dirigidas a este ordenador (protege de webs ajenas
        que intenten usar el servidor local mediante «DNS rebinding»)."""
        host = (self.headers.get("Host") or "").rsplit(":", 1)[0].strip("[]").lower()
        if host not in LOCALES:
            self.send_error(403)
            return False
        return True

    def do_GET(self):
        if not self._local():
            return
        if self.path.startswith("/api/datos"):
            # ?compartida=1 → vista previa de la versión compartida (http://localhost:8765/?compartida)
            ruta = A.CONTENIDO_COMPARTIDA if "compartida" in urlparse(self.path).query else A.CONTENIDO
            if ruta.exists():
                return self._json(json.loads(ruta.read_text(encoding="utf-8")))
            return self._json({"secciones": [], "actualizado": None})
        if self.path.startswith("/api/estado"):
            ajustes = A.cargar_config().get("ajustes", {})
            proxima = ultimo_hito(ajustes) + timedelta(days=1)
            return self._json({**estado, "proxima_automatica": proxima.isoformat(timespec="minutes")})
        return super().do_GET()

    def do_POST(self):
        if not self._local():
            return
        if self.path.startswith("/api/actualizar"):
            # Solo peticiones de la propia app (evita que otra web la dispare).
            origen = self.headers.get("Origin", "")
            if origen and (urlparse(origen).hostname or "") not in LOCALES:
                return self._json({"error": "origen no permitido"}, 403)
            iniciada = lanzar_actualizacion(automatica=False)
            return self._json({"iniciada": iniciada, **estado}, 202 if iniciada else 409)
        self.send_error(404)


class Servidor(ThreadingHTTPServer):
    # En Windows, SO_REUSEADDR deja que dos copias escuchen a la vez en el mismo puerto
    # (y responda la antigua); sin él, la segunda falla y se detecta que ya está abierto.
    allow_reuse_address = sys.platform != "win32"


def main():
    ajustes = A.cargar_config().get("ajustes", {})
    puerto = int(ajustes.get("puerto", 8765))
    try:
        servidor = Servidor(("127.0.0.1", puerto), Manejador)
    except OSError:
        print(f"El puerto {puerto} ya está en uso: probablemente Mi Quiosco ya está abierto.")
        if "--sin-navegador" not in sys.argv:
            webbrowser.open(f"http://localhost:{puerto}")
        return

    url = f"http://localhost:{puerto}"
    print(f"Mi Quiosco funcionando en {url}  (cierra esta ventana para apagarlo)")
    if not A.CONTENIDO.exists():
        print("Primer arranque: recopilando contenido…")
        lanzar_actualizacion(automatica=False)
    threading.Thread(target=programador, daemon=True).start()
    if "--sin-navegador" not in sys.argv:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        servidor.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    main()
