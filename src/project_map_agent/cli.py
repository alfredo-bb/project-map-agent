"""Línea de comandos: project-map-agent <carpeta | https://github.com/usuario/repo>"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from . import __version__
from .pdf import PDFError, write_pdf
from .i18n import LANGS, Lang
from .report import pdf_name, render
from .scan import scan
from .verify import verify
from .writer import LLMError, ask, fact_list

GITHUB = re.compile(r"https://github\.com/([\w.-]+)/([\w.-]+?)(?:\.git)?/?$")


class Run:
    """Telemetría de una ejecución. Se guarda en local y no se envía a ningún sitio."""

    def __init__(self):
        self.data = {"version": __version__, "started_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                     "phases_ms": {}, "llm": None}

    @contextmanager
    def phase(self, name):
        t = time.perf_counter()
        try:
            yield
        finally:
            self.data["phases_ms"][name] = round((time.perf_counter() - t) * 1000)


def git(*args, cwd=None):
    r = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, timeout=300)
    if r.returncode:
        raise SystemExit(f"git ha fallado: {r.stderr.strip()[-300:]}")
    return r.stdout.strip()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="project-map-agent", description="Explains how an AI project works by reading its code, without running it.")
    ap.add_argument("--version", action="version", version=__version__)
    ap.add_argument("target", help="local folder or URL of a public GitHub repo")
    ap.add_argument("-o", "--out", default="project-map-out", help="output folder (default: project-map-out)")
    ap.add_argument("--llm-model", help="write a summary with this model; without this option no LLM is called")
    ap.add_argument("--provider", choices=["openai", "anthropic"], default="openai", help="API format")
    ap.add_argument("--base-url", help="API URL (Ollama: http://localhost:11434/v1)")
    ap.add_argument("--price-in", type=float, help="price per million input tokens")
    ap.add_argument("--price-out", type=float, help="price per million output tokens")
    ap.add_argument("--lang", choices=LANGS, default="es", help="language for the messages, for the LLM and for opening the report, which has both (default: es)")
    ap.add_argument("--pdf", action="store_true", help="also create report.pdf and report.en.pdf (uses the installed Edge or Chrome)")
    a = ap.parse_args(argv)
    run, t = Run(), Lang(a.lang)

    with tempfile.TemporaryDirectory() as tmp:
        gh, link = GITHUB.match(a.target), None
        if gh:
            root = Path(tmp, gh[2])
            with run.phase("descarga"):
                git("clone", "--quiet", "--depth", "1", "--", f"https://github.com/{gh[1]}/{gh[2]}.git", str(root))
            sha = git("rev-parse", "HEAD", cwd=root)
            link = f"https://github.com/{gh[1]}/{gh[2]}/blob/{sha}/{{file}}#L{{line}}"
            run.data["commit"] = sha
        elif "://" in a.target:
            raise SystemExit(t("Solo se admiten URLs del tipo https://github.com/usuario/repo", "Only URLs like https://github.com/user/repo are supported"))
        else:
            root = Path(a.target).resolve()
            if not root.is_dir():
                raise SystemExit(t("No existe la carpeta ", "Folder not found: ") + a.target)

        with run.phase("análisis"):
            facts = scan(root)
        text = None
        if a.llm_model:
            text = _write(a, facts, root, run, t)
        run.data["found"] = {k: len(facts.of(k)) for k in ("agent", "skill", "tool", "model", "prompt", "entry", "llm_call")}
        run.data["repo"] = {"name": facts.repo, **facts.stats}

        out = Path(a.out)
        out.mkdir(parents=True, exist_ok=True)
        with run.phase("informe"):
            page = render(facts, text, run.data, link, lang=a.lang)
        if a.pdf:
            try:
                with run.phase("pdf"):
                    for code in LANGS:
                        write_pdf(render(facts, text, run.data, link, mode="pdf", lang=code), out / pdf_name(code))
                page = render(facts, text, run.data, link, mode="con_pdf", lang=a.lang)
            except PDFError as e:
                a.pdf = False
                print(t(f"No se ha podido crear el PDF: {t.fact(str(e))}. Puedes usar el botón del informe.", f"Could not create the PDF: {t.fact(str(e))}. You can use the button in the report."), file=sys.stderr)
        (out / "report.html").write_text(page, encoding="utf-8")
        (out / "facts.json").write_text(json.dumps(facts.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
        (out / "run.json").write_text(json.dumps(run.data, ensure_ascii=False, indent=2), encoding="utf-8")
    f = run.data["found"]
    print(f"project-map-agent {__version__} · {facts.repo}: "
          + t(f"{f['agent']} agentes, {f['skill']} skills, {f['tool']} tools, {f['model']} modelos, {f['entry']} entradas",
              f"{f['agent']} agents, {f['skill']} skills, {f['tool']} tools, {f['model']} models, {f['entry']} entry points"))
    print(t("Informe: ", "Report: ") + str(out / "report.html"))
    if a.pdf:
        print(f"PDF: {out / pdf_name('es')} {t('y', 'and')} {out / pdf_name('en')}")
    return 0


def _write(a, facts, root, run, t):
    base = a.base_url or ("https://api.anthropic.com" if a.provider == "anthropic" else "https://api.openai.com/v1")
    cfg = {"model": a.llm_model, "provider": a.provider, "base_url": base, "key": os.getenv("PROJECT_MAP_API_KEY", ""), "lang": a.lang}
    listed = fact_list(facts)
    print(t(f"Enviando {len(listed)} hechos (nombres, descripciones e inicio de los prompts) a {base}",
            f"Sending {len(listed)} facts (names, descriptions and the start of each prompt) to {base}"), file=sys.stderr)
    info = run.data["llm"] = {"model": a.llm_model, "provider": a.provider, "ok": False}
    try:
        with run.phase("redacción"):
            sections, tokens = ask(cfg, listed)
    except LLMError as e:
        info["error"] = str(e)
        print(t(f"El redactor ha fallado: {e}. El informe sale sin esa parte.", f"The LLM writer failed: {t.fact(str(e))}. The report will not include that part."), file=sys.stderr)
        return None
    text, dropped = {}, []
    with run.phase("verificación"):
        for k, claims in sections.items():
            text[k], bad = verify(claims, listed, root)
            dropped += bad
    kept = sum(map(len, text.values()))
    info.update(ok=True, tokens=tokens, claims_kept=kept, claims_dropped=dropped, cost=None)
    if a.price_in is not None and a.price_out is not None:
        info["cost"] = round((tokens["input"] * a.price_in + tokens["output"] * a.price_out) / 1e6, 6)
    return {"sections": text, "facts": listed} if kept else None
