"""Diagramas SVG propios, para que el informe funcione sin conexión."""
from __future__ import annotations

import re
from html import escape as h

from .model import Facts

START, END = "__start__", "__end__"


def cut(s, n):
    return s if len(s) <= n else s[: n - 1] + "…"


def box(x, y, w, ht, title, sub="", dashed=False, fill="var(--card)"):
    dash = ' stroke-dasharray="5 4"' if dashed else ""
    n = int((w - 20) / 7.2)
    ty = y + ht / 2 + 4.5 if not sub else y + 20
    out = (f'<g><title>{h(title + (chr(10) + sub if sub else ""))}</title><rect x="{x}" y="{y}" width="{w}" height="{ht}" rx="6" fill="{fill}" stroke="var(--line)"{dash}/>'
           f'<text x="{x + 10}" y="{ty}" fill="var(--ink)" font-weight="600">{h(cut(title, n))}</text>')
    if sub:
        out += f'<text x="{x + 10}" y="{y + 37}" fill="var(--mute)" font-size="11.5">{h(cut(sub, int((w - 20) / 6)))}</text>'
    return out + "</g>"


def arrow_defs(i):
    return (f'<defs><marker id="{i}" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="7" markerHeight="7" orient="auto-start-reverse">'
            '<path d="M0 0L8 4L0 8z" fill="var(--mute)"/></marker></defs>')


def is_big(facts: Facts) -> bool:
    """Con más piezas que estas, un dibujo con una caja y una flecha por cosa no se lee."""
    return sum(len(facts.of(k)) for k in ("agent", "skill", "llm_call")) > 10 or len(facts.of("tool")) > 16


def map_svg(facts: Facts, t, anchors: dict) -> str:
    return board_svg(facts, t, anchors) if is_big(facts) else columns_svg(facts, t)


def columns_svg(facts: Facts, t) -> str:
    """Proyecto pequeño. Columnas: entradas | agentes, skills y llamadas | tools y scripts | lo que tocan."""
    linked = {e.src for e in facts.edges if e.kind == "reaches"}
    entries = [e for e in facts.of("entry") if e.id in linked]
    middle = _order(facts.of("agent") + facts.of("skill") + facts.of("llm_call"), entries, facts, ("reaches",))
    tools = _order(facts.of("tool"), middle, facts, ("uses_tool", "may_use_tool"))
    touched = list(dict.fromkeys(x for c in tools for x in c.detail.get("touches") or []))
    scripts = list(dict.fromkeys(s for c in middle for s in c.detail.get("scripts") or []))

    def subtitle(c):
        if c.kind == "skill":
            return t.fact(c.detail["type"])
        models = [m.name for m in facts.out(c.id, "uses_model")]
        if models:
            return models[0] + (t(f" y {len(models) - 1} más", f" and {len(models) - 1} more") if len(models) > 1 else "")
        if c.detail.get("pattern") == "claude_code":
            return c.detail.get("group") or t("modelo de la sesión", "session model")
        return t("sin modelo propio", "no model of its own")

    cols = [(t("Entradas", "Entry points"), [(c.id, t.fact(c.name), "") for c in entries], 190),
            (t("Agentes, skills y llamadas", "Agents, skills and calls") if facts.of("skill") else t("Agentes y llamadas a LLM", "Agents and LLM calls"),
             [(c.id, c.name, subtitle(c)) for c in middle], 224),
            (t("Tools y scripts", "Tools and scripts") if scripts else "Tools",
             [(c.id, c.name, "") for c in tools] + [(f"py:{s}", s.rsplit("/", 1)[-1], "") for s in scripts], 184),
            (t("Qué tocan", "What they touch"), [(f"svc:{x}", t.fact(x), "") for x in touched], 164)]
    cols = [(n, i if len(i) <= 18 else i[:17] + [(f"mas:{n}", t(f"y {len(i) - 17} más", f"and {len(i) - 17} more"), "")], w) for n, i, w in cols if i]
    if not cols:
        return ""
    gap, top, pos, body, x = 46, 34, {}, [], 4
    heights = [sum(50 if sub else 34 for *_, sub in items) + 14 * (len(items) - 1) for _, items, _ in cols]
    total = max(heights)
    for (title, items, w), ht in zip(cols, heights):
        body.append(f'<text x="{x}" y="14" fill="var(--mute)" font-size="12">{title}</text>')
        y = top + (total - ht) / 2
        for cid, name, sub in items:
            bh = 50 if sub else 34
            pos[cid] = (x, y, w, bh)
            unused = cid.startswith("tool:") and not any(e.dst == cid for e in facts.edges)
            body.append(box(x, y, w, bh, name, sub, dashed=unused, fill="var(--soft)" if cid.startswith(("agent:", "skill:")) else "var(--card)"))
            y += bh + 14
        x += w + gap
    lines = []

    def curve(a, b, dashed=False):
        if a not in pos or b not in pos:
            return
        (ax, ay, aw, ah), (bx, by, _, bh) = pos[a], pos[b]
        y1, y2 = ay + ah / 2, by + bh / 2
        dash = ' stroke-dasharray="4 4"' if dashed else ""
        if ax == bx:  # agente -> subagente, por la izquierda
            d = f"M{ax} {y1 + 8}C{ax - 24} {y1 + 8} {ax - 24} {y2 - 8} {bx - 2} {y2 - 8}"
        else:
            mid = (ax + aw + bx) / 2
            d = f"M{ax + aw} {y1}C{mid} {y1} {mid} {y2} {bx - 2} {y2}"
        lines.append(f'<path d="{d}" fill="none" stroke="var(--mute)" stroke-width="1.3"{dash} marker-end="url(#m{t.code})"/>')

    named = {e.dst for e in facts.edges if e.kind == "names"}
    tops = {a.id for a, _, above in team_tree(facts) if above is None}
    sure = {(e.src, e.dst) for e in facts.edges if e.kind == "uses_tool"}
    for e in facts.edges:
        if e.src == "entry:claude:session" and e.dst in named - tops:
            continue  # a este lo llama otro agente: se ve en el árbol
        if e.kind in ("reaches", "uses_tool", "subagent", "uses_skill") or (e.kind == "may_use_tool" and (e.src, e.dst) not in sure):
            curve(e.src, e.dst, e.kind == "may_use_tool")
    for c in middle:
        for s in c.detail.get("scripts") or []:
            curve(c.id, f"py:{s}")
    for c in tools:
        for s in c.detail.get("touches") or []:
            curve(c.id, f"svc:{s}")
    w, ht = x - gap + 8, top + total + 8
    return (f'<svg width="{w}" height="{ht}" viewBox="0 0 {w} {ht}" role="img" aria-label="{t("Mapa del proyecto", "Project map")}">'
            f'{arrow_defs("m" + t.code)}{"".join(lines + body)}</svg>')


# ---------- proyecto grande: una ficha por equipo
CW, GAP, LEFT, PAD = 296, 18, 26, 14


def _teams(facts: Facts, t):
    """[(título, [componentes])], con el equipo que coordina delante si lo hay. Devuelve también si lo hay."""
    agents, rows = facts.of("agent"), team_tree(facts)
    claude = [a for a in agents if a.detail.get("pattern") == "claude_code"]
    teams: dict[str, list] = {}
    if claude and not any(a.detail.get("group") for a in claude) and rows:
        # sin subcarpetas: cada rama del árbol hace de equipo
        head, branch = rows[0][0], {}
        for i, (a, depth, above) in enumerate(rows):
            leads = depth == 1 and any(r[2] == i for r in rows)
            key = head.name if above is None and i == 0 else a.name if leads else branch.get(above)
            branch[i] = key if depth else None
            teams.setdefault(key or t("Sueltos", "On their own"), []).append(a)
        placed = {a.id for a, *_ in rows}
        for a in claude:
            if a.id not in placed:
                teams.setdefault(t("Sueltos", "On their own"), []).append(a)
        first = head.name
    else:
        for a in claude:
            teams.setdefault(a.detail.get("group") or t("Sin carpeta", "No folder"), []).append(a)
        first = (rows[0][0].detail.get("group") or t("Sin carpeta", "No folder")) if rows else None
    for c in [a for a in agents if a not in claude] + facts.of("llm_call"):
        parts = c.file.split("/")
        teams.setdefault("/".join(parts[:-1][-2:]) or parts[0], []).append(c)
    for name in (t("Sin carpeta", "No folder"), t("Sueltos", "On their own")):
        if name in teams:
            teams[name] = teams.pop(name)  # al final
    if first:
        teams = {first: teams.pop(first), **teams}
    return list(teams.items()), bool(first)


def board_svg(facts: Facts, t, anchors: dict) -> str:
    teams, led = _teams(facts, t)
    home = {c.id: name for name, cs in teams for c in cs}
    names = [(e.src, e.dst) for e in facts.edges if e.kind in ("names", "subagent")]
    active = {a for a, _ in names}
    skills = facts.of("skill")
    home |= {c.id: t("Skills y comandos", "Skills and commands") for c in skills}
    hidden = max(0, len(teams) - 24)
    teams = teams[:24]

    def footer(cs):
        out = []
        tools = list(dict.fromkeys(x.name for c in cs for k in ("uses_tool", "may_use_tool") for x in facts.out(c.id, k)))
        scripts = list(dict.fromkeys(s.rsplit("/", 1)[-1] for c in cs for s in c.detail.get("scripts") or []))
        for label, items in (("Tools", tools), ("Scripts", scripts)):
            if items:
                text, shown = f"{label}: ", 0
                for n in items:
                    if shown and len(text) + len(n) > 34:
                        break
                    text += (", " if shown else "") + n
                    shown += 1
                left = len(items) - shown
                out.append(cut(text, 38 if left else 46) + (t(f" y {left} más", f" and {left} more") if left else ""))
        callers = list(dict.fromkeys(home[a] for a, b in names if b in {c.id for c in cs} and home.get(a) not in (None, home[b])))
        if callers:
            out.append(cut(t("Lo nombran desde: ", "Mentioned from: ") + ", ".join(callers), 46))
        return out

    def card(x, y, w, title, cs, ht=None):
        """Dibuja la ficha y devuelve (svg, alto). Con ht=None solo mide."""
        inner, cx, cy, chips = w - 2 * PAD, 0, 0, []
        top = 24 if w == CW else 60
        shown = cs[:top]
        for c in [*shown, *([None] if len(cs) > top else [])]:
            label = cut(c.name, 32) if c else t(f"y {len(cs) - top} más", f"and {len(cs) - top} more")
            cw = min(inner, len(label) * 7 + 18)
            if cx and cx + cw > inner:
                cx, cy = 0, cy + 31
            chips.append((c, label, cx, cy, cw))
            cx += cw + 6
        notes = footer(cs)
        need = 42 + cy + 26 + (12 + 17 * len(notes) if notes else 0) + 12
        if ht is None:
            return "", need
        out = [f'<rect x="{x}" y="{y}" width="{w}" height="{ht}" rx="8" fill="var(--card)" stroke="var(--line)"/>',
               f'<text x="{x + PAD}" y="{y + 25}" fill="var(--ink)" font-size="14" font-weight="700">{h(cut(title, int(w / 9)))}</text>',
               f'<text x="{x + w - PAD}" y="{y + 25}" text-anchor="end" fill="var(--mute)" font-size="12">{len(cs)}</text>']
        for c, label, px, py, cw in chips:
            bx, by = x + PAD + px, y + 40 + py
            fill = "var(--soft)" if c and c.id in active else "var(--bg)"
            one = (f'<rect x="{bx}" y="{by}" width="{cw}" height="25" rx="5" fill="{fill}" stroke="var(--line)"/>'
                   f'<text x="{bx + cw / 2}" y="{by + 17}" text-anchor="middle" fill="var(--ink)" font-size="12.5"'
                   f'{" font-weight=\"600\"" if c and c.id in active else ""}>{h(label)}</text>')
            link = anchors.get(c.id) if c else None
            out.append(f'<a href="#{link}"><title>{h(c.name)}</title>{one}</a>' if link else one)
        for k, note in enumerate(reversed(notes)):
            out.append(f'<text x="{x + PAD}" y="{y + ht - 13 - 17 * k}" fill="var(--mute)" font-size="11.5">{h(note)}</text>')
        return "".join(out), need

    width = LEFT + 3 * CW + 2 * GAP + 2
    body, lines, y = [], [], 2
    line = lambda d: lines.append(f'<path d="{d}" fill="none" stroke="var(--acc)" stroke-width="1.5" opacity=".6"/>')
    rest = teams
    if led:
        title, cs = teams[0]
        rest = teams[1:]
        w = 2 * CW + GAP
        ht = card(0, 0, w, title, cs)[1]
        body.append(card(2, y, w, title, cs, ht)[0])
        trunk, y = y + ht, y + ht + 34
    reached = {home[b] for a, b in names if led and home.get(a) == teams[0][0]}
    ends = []
    for r in range(0, len(rest), 3):
        row = rest[r:r + 3]
        ht = max(card(0, 0, CW, n, cs)[1] for n, cs in row)
        for k, (n, cs) in enumerate(row):
            x = LEFT + k * (CW + GAP)
            body.append(card(x, y, CW, n, cs, ht)[0])
            if n in reached:
                line(f"M12 {y - 14}H{x + CW / 2}V{y}")
                ends.append(y - 14)
        y += ht + 32
    if ends:
        line(f"M12 {trunk}V{max(ends)}")
    if hidden:
        body.append(f'<text x="{LEFT}" y="{y - 6}" fill="var(--mute)">{t(f"y {hidden} grupos más", f"and {hidden} more groups")}</text>')
        y += 20
    if skills:
        title, w = t("Skills y comandos", "Skills and commands"), 3 * CW + 2 * GAP
        ht = card(0, 0, w, title, skills)[1]
        body.append(card(LEFT, y, w, title, skills, ht)[0])
        y += ht + 32
    ht = y - 28
    return (f'<svg width="{width}" height="{ht}" viewBox="0 0 {width} {ht}" role="img" aria-label="{t("Mapa del proyecto", "Project map")}">'
            f'{"".join(lines + body)}</svg>')


BOSS = re.compile(r"direct|orquest|orchestr|coordin|manager|gestor|jefe|lead|supervis|planner|planific", re.I)


def team_tree(facts: Facts):
    """Árbol de quién nombra a quién: [(agente, nivel, posición del padre)]. Cada agente sale una vez.

    Arriba va quien por su nombre coordina (director, orquestador…) y nombra a otros. Si no hay ninguno,
    quien nombra a otros sin ser nombrado; y si hay ciclos, quien más nombra respecto a lo que le nombran.
    """
    edges = [(e.src, e.dst) for e in facts.edges if e.kind == "names"]
    agents = {a.id: a for a in facts.of("agent")}
    out, into = {i: [] for i in agents}, dict.fromkeys(agents, 0)
    for a, b in edges:
        out[a].append(b)
        into[b] += 1
    left, rows = [i for i in agents if out[i] or into[i]], []
    seen = set()
    boss = {i for i, a in agents.items() if out[i] and BOSS.search(a.name)}
    under = {b for i in boss for b in out[i] if b in boss and i not in out[b]}  # un jefe bajo otro jefe
    while todo := [i for i in left if i not in seen]:
        root = max(todo, key=lambda i: (i in boss - under, i in boss, into[i] == 0, len(out[i]) - into[i], len(out[i])))
        parent, queue = {root: None}, [root]
        seen.add(root)
        while queue:  # en anchura: cada uno cuelga del más alto que lo nombra
            cur = queue.pop(0)
            for b in out[cur]:
                if b not in seen:
                    seen.add(b)
                    parent[b] = cur
                    queue.append(b)
        kids = {}
        for c, p in parent.items():
            kids.setdefault(p, []).append(c)

        def walk(i, depth, above):
            rows.append((agents[i], depth, above))
            here = len(rows) - 1
            for k in sorted(kids.get(i, []), key=lambda k: (agents[k].detail.get("group") or "", agents[k].name)):
                walk(k, depth + 1, here)

        walk(root, 0, None)
    return rows


def team_svg(facts: Facts, t) -> str:
    rows = team_tree(facts)
    if not rows:
        return ""
    bw, bh, step, indent = 250, 32, 42, 44
    body = []
    for i, (a, depth, above) in enumerate(rows):
        x, y = 4 + depth * indent, 4 + i * step
        body.append(box(x, y, bw, bh, a.name, fill="var(--soft)" if above is None or any(r[2] == i for r in rows) else "var(--card)"))
        if a.detail.get("group"):
            body.append(f'<text x="{x + bw + 12}" y="{y + 20}" fill="var(--mute)" font-size="12">{h(a.detail["group"])}</text>')
        if above is not None:
            px, py = 4 + rows[above][1] * indent + 20, 4 + above * step + bh
            body.append(f'<path d="M{px} {py}V{y + bh / 2}H{x}" fill="none" stroke="var(--mute)" stroke-width="1.3"/>')
    w = 4 + max(r[1] for r in rows) * indent + bw + 170
    ht = 8 + len(rows) * step
    return f'<svg width="{w}" height="{ht}" viewBox="0 0 {w} {ht}" role="img" aria-label="{t("Quién nombra a quién", "Who mentions whom")}">{"".join(body)}</svg>'


def _order(items, before, facts, kinds):
    rank = {c.id: i for i, c in enumerate(before)}
    score = {c.id: min([rank[e.src] for e in facts.edges if e.dst == c.id and e.kind in kinds and e.src in rank] or [999]) for c in items}
    return sorted(items, key=lambda c: score[c.id])


def flow_svg(facts: Facts, agent, t) -> str:
    """Grafo interno de un agente de LangGraph, de arriba abajo."""
    names = [c.name for c in facts.out(agent.id, "contains")]
    pre = f"node:{agent.id}:"
    edges = {}
    for e in facts.edges:
        if e.kind == "flow" and e.src.startswith(pre):
            key = (e.src[len(pre):], e.dst[len(pre):])
            edges[key] = edges.get(key, True) and bool(e.label)
    if not names or not edges:
        return ""
    used = {n for k in edges for n in k}
    nodes = [START] * (START in used) + names + [END] * (END in used)
    rank = {nodes[0]: 0}
    queue = [nodes[0]]
    while queue:
        cur = queue.pop(0)
        for a, b in edges:
            if a == cur and b not in rank and b != END:
                rank[b] = rank[a] + 1
                queue.append(b)
    for n in nodes:
        rank.setdefault(n, max(rank.values()) + 1)
    if END in rank:
        rank[END] = max(v for k, v in rank.items() if k != END) + 1
    rows = {}
    for n in nodes:
        rows.setdefault(rank[n], []).append(n)
    order = sorted(rows)
    level = {n: i for i, r in enumerate(order) for n in rows[r]}
    w, bh, gx, gy = 178, 34, 18, 40
    wide = max(len(r) for r in rows.values())
    inner = wide * w + (wide - 1) * gx
    side = [(a, b) for a, b in edges if a != b and level[b] != level[a] + 1]
    left = [e for e in side if level[e[1]] <= level[e[0]]]
    right = [e for e in side if level[e[1]] > level[e[0]]]
    ox = 14 + 14 * len(left)
    pos, body, lines = {}, [], []
    for i, r in enumerate(order):
        row = rows[r]
        x = ox + (inner - len(row) * w - (len(row) - 1) * gx) / 2
        for n in row:
            y = 4 + i * (bh + gy)
            pos[n] = (x, y)
            if n in (START, END):
                body.append(f'<text x="{x + w / 2}" y="{y + 22}" text-anchor="middle" fill="var(--mute)">{t("inicio", "start") if n == START else t("final", "end")}</text>')
            else:
                body.append(box(x, y, w, bh, n, fill="var(--soft)"))
            x += w + gx

    def path(d, cond):
        dash = ' stroke-dasharray="4 4"' if cond else ""
        lines.append(f'<path d="{d}" fill="none" stroke="var(--mute)" stroke-width="1.3"{dash} marker-end="url(#f{t.code})"/>')

    def edge_x(n, right_side):
        # inicio y final son texto suelto: la línea llega hasta el texto, no hasta una caja invisible
        x = pos[n][0]
        if n in (START, END):
            return x + w / 2 + (24 if right_side else -24)
        return x + w if right_side else x

    for (a, b), cond in edges.items():
        if a == b:
            x, y = pos[a][0] + w, pos[a][1]
            path(f"M{x} {y + 9}h9v16h-7", cond)
        elif (a, b) in left:
            lane = ox - 12 - 14 * left.index((a, b))
            path(f"M{edge_x(a, False)} {pos[a][1] + 12}H{lane}V{pos[b][1] + 22}H{edge_x(b, False) - 2}", cond)
        elif (a, b) in right:
            lane = ox + inner + 16 + 14 * right.index((a, b))
            path(f"M{edge_x(a, True)} {pos[a][1] + 24}H{lane}V{pos[b][1] + 17}H{edge_x(b, True) + 2}", cond)
        else:
            (ax, ay), (bx, by) = pos[a], pos[b]
            y1 = ay + (28 if a == START else bh)
            y2 = by + (8 if b == END else 0)
            path(f"M{ax + w / 2} {y1}L{bx + w / 2} {y2 - 2}", cond)
    width = ox + inner + 24 + 14 * len(right)
    height = 8 + len(order) * (bh + gy) - gy + 4
    note = '<text x="4" y="{}" fill="var(--mute)" font-size="11.5">{}</text>'.format(height + 14, t("Discontinua: depende de una condición", "Dashed: depends on a condition")) if any(edges.values()) else ""
    height += 22 if note else 0
    width = max(width, 230)
    return f'<svg width="{width}" height="{height}" viewBox="0 0 {width} {height}" role="img" aria-label="{t("Pasos de", "Steps of")} {h(agent.name)}">{arrow_defs("f" + t.code)}{"".join(lines + body)}{note}</svg>'
