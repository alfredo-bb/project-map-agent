"""Descarta lo que el LLM diga sin poder señalarlo en el código.

Comprueba tres cosas: que la cita existe, que el archivo y la línea existen de verdad,
y que todo `identificador` entre comillas invertidas sale en los hechos citados.
No garantiza que la frase sea cierta: eso se mide en `evals/`.
"""
from __future__ import annotations

import re
from pathlib import Path


def verify(claims: list, facts: dict[str, dict], root: Path):
    ok, dropped = [], []
    for c in claims:
        reason = _problem(c, facts, root)
        if reason:
            dropped.append({"text": str(c.get("text", ""))[:300] if isinstance(c, dict) else str(c)[:300], "reason": reason})
        else:
            ok.append({"text": c["text"].strip(), "refs": list(dict.fromkeys(c["refs"]))})
    return ok, dropped


def _problem(c, facts, root):
    if not isinstance(c, dict) or not isinstance(c.get("text"), str) or not c["text"].strip():
        return "formato no válido"
    refs = c.get("refs")
    if not isinstance(refs, list) or not refs:
        return "sin cita"
    for r in refs:
        if not isinstance(r, str) or r not in facts:
            return f"cita inexistente: {r}"
        f = facts[r]
        path = (root / f["file"]).resolve()
        if not path.is_relative_to(root.resolve()) or not path.is_file():
            return f"archivo inexistente: {f['file']}"
        if f["line"] > max(1, len(path.read_text(encoding="utf-8", errors="replace").splitlines())):
            return f"línea inexistente: {f['file']}:{f['line']}"
    cited = " ".join(facts[r]["text"] + " " + facts[r]["file"] for r in refs)
    for name in re.findall(r"`([^`]+)`", c["text"]):
        if name.strip("()") not in cited:
            return f"menciona `{name}`, que no sale en lo que cita"
    return None
