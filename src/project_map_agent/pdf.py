"""Informe en PDF con el Edge o Chrome que ya tenga el equipo, sin instalar nada."""
from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path


class PDFError(RuntimeError):
    pass


def find_browser() -> str | None:
    for name in ("msedge", "google-chrome", "chrome", "chromium", "chromium-browser", "microsoft-edge"):
        if path := shutil.which(name):
            return path
    places = [Path(base, rel) for var in ("ProgramFiles(x86)", "ProgramFiles", "LocalAppData") if (base := os.getenv(var))
              for rel in ("Microsoft/Edge/Application/msedge.exe", "Google/Chrome/Application/chrome.exe")]
    places += [Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"),
               Path("/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge")]
    return next((str(p) for p in places if p.is_file()), None)


def write_pdf(html: str, dest: Path, timeout=60):
    browser = find_browser()
    if not browser:
        raise PDFError("no se ha encontrado Edge ni Chrome")
    dest = dest.resolve()
    try:
        dest.unlink(missing_ok=True)
    except OSError as e:
        raise PDFError(f"no se puede sustituir {dest.name}: ciérralo si lo tienes abierto") from e
    # Perfil temporal: así funciona aunque el navegador esté abierto.
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        page = Path(tmp, "report.html")
        page.write_text(html, encoding="utf-8")
        cmd = [browser, "--headless=new", "--disable-gpu", "--no-first-run", "--no-pdf-header-footer",
               f"--user-data-dir={Path(tmp, 'perfil')}", f"--print-to-pdf={dest}", page.as_uri()]
        if hasattr(os, "geteuid") and os.geteuid() == 0:
            cmd.insert(1, "--no-sandbox")
        end = time.monotonic() + timeout
        try:
            subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=timeout)
        except (OSError, subprocess.TimeoutExpired) as e:
            raise PDFError(f"el navegador no ha terminado ({type(e).__name__})") from e
        # En Windows el proceso puede volver antes de acabar de escribir.
        while not _complete(dest) and time.monotonic() < end:
            time.sleep(0.3)
    if not _complete(dest):
        raise PDFError("el navegador no ha creado el archivo")


def _complete(path: Path) -> bool:
    try:
        return b"%%EOF" in path.read_bytes()[-64:]
    except OSError:
        return False
