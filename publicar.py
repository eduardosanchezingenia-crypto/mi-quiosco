"""Sube a GitHub los cambios de fuentes.toml, la web y el recopilador, para que la versión
compartida siga tu misma configuración. Si no has cambiado nada, no hace nada.

Se ejecuta solo cada mañana (tras la actualización automática) y también a mano:
    python publicar.py
"""
from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent


def _git(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=BASE, capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=120,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def publicar(mensaje: str = "Cambios en la configuración") -> str:
    if not (BASE / ".git").exists() or not shutil.which("git"):
        return "no hay repositorio de GitHub configurado"
    try:
        if _git("status", "--porcelain").stdout.strip():
            _git("add", "-A")
            r = _git("commit", "-q", "-m", mensaje)
            if r.returncode:
                return "error al guardar los cambios: " + (r.stderr or r.stdout).strip()
        # Sube también lo que hubiera quedado pendiente de otra vez (p. ej. sin conexión).
        if not _git("log", "-1", "--format=%H", "origin/main..HEAD").stdout.strip():
            return "sin cambios"
        r = _git("push", "-q", "origin", "HEAD:main")
        return "publicado" if r.returncode == 0 else "error al subir: " + r.stderr.strip()
    except (OSError, subprocess.SubprocessError) as e:
        return f"error: {e}"


def lanzar_compartida() -> str:
    """Pide a GitHub que recopile y publique ya la versión compartida. Su tarea programada
    (cron) llega con entre 5 y 17 horas de retraso; una petición directa arranca al momento."""
    gh = shutil.which("gh") or r"C:\Program Files\GitHub CLI\gh.exe"
    if not (BASE / ".git").exists() or not Path(gh).exists():
        return "no hay GitHub CLI configurado"
    try:
        r = subprocess.run([gh, "workflow", "run", "publicar.yml", "--ref", "main"], cwd=BASE,
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError) as e:
        return f"error al avisar a GitHub: {e}"
    return "actualización lanzada en GitHub" if r.returncode == 0 else "error al avisar a GitHub: " + r.stderr.strip()


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    print(publicar(" ".join(sys.argv[1:]) or "Cambios en la configuración"))
