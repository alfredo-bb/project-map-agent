"""Mide el extractor contra repos públicos anotados a mano, en un commit fijo.

    python evals/run.py            # todo
    python evals/run.py --split examen

Agentes: acierta si coincide archivo y línea. Tools: si coincide el nombre.
Se cuentan solo las tools que el código entrega a un modelo (seguras o posibles).
"""
import argparse
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE.parent / "src"))
from project_map_agent.scan import scan  # noqa: E402


def checkout(gold, dest):
    if not dest.exists():
        dest.mkdir(parents=True)
        for cmd in (["init", "-q"], ["remote", "add", "origin", f"https://github.com/{gold['repo']}.git"],
                    ["fetch", "-q", "--depth", "1", "origin", gold["commit"]], ["checkout", "-q", "FETCH_HEAD"]):
            subprocess.run(["git", *cmd], cwd=dest, check=True)
    return dest / gold.get("subdir", "")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", choices=["desarrollo", "examen"])
    split = ap.parse_args().split
    totals = {}
    for path in sorted((HERE / "gold").glob("*.json")):
        gold = json.loads(path.read_text(encoding="utf-8"))
        if split and gold["split"] != split:
            continue
        facts = scan(checkout(gold, HERE / "repos" / path.stem))
        given = {e.dst for e in facts.edges if e.kind in ("uses_tool", "may_use_tool")}
        found = {"agentes": {f"{a.file}:{a.line}" for a in facts.of("agent")},
                 "tools": {t.name for t in facts.of("tool") if t.id in given}}
        want = {"agentes": set(gold["agents"]), "tools": set(gold["tools"])}
        print(f"\n{path.stem} ({gold['split']})")
        for k in found:
            hit, miss, extra = found[k] & want[k], want[k] - found[k], found[k] - want[k]
            t = totals.setdefault((gold["split"], k), [0, 0, 0])
            t[0] += len(hit); t[1] += len(want[k]); t[2] += len(extra)
            print(f"  {k}: {len(hit)} de {len(want[k])}" + (f" | se le escapan: {', '.join(sorted(miss))}" if miss else "")
                  + (f" | sobran: {', '.join(sorted(extra))}" if extra else ""))
    print("\nTotales")
    for (s, k), (hit, want, extra) in totals.items():
        print(f"  {s:<11} {k:<8} encuentra {hit} de {want}, inventa {extra}")


if __name__ == "__main__":
    main()
