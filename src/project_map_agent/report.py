"""Informe HTML en un solo archivo y en dos idiomas, sin recursos externos.

El único JavaScript es el de los botones: cambiar de idioma y guardar en PDF.
"""
from __future__ import annotations

import base64
import hashlib
import re
from collections import Counter, defaultdict
from html import escape as h
from urllib.parse import quote

from .diagrams import flow_svg, is_big, map_svg, team_svg
from .i18n import LANGS, Lang
from .model import Facts

CSS = """
:root{--bg:#f7f8f7;--card:#fff;--ink:#17211e;--mute:#5a6863;--line:#d5dcd8;--acc:#0b6e5b;--soft:#e2efeb;--warn:#8a4b08;--wsoft:#fbf0df}
@media screen and (prefers-color-scheme:dark){:root{--bg:#111614;--card:#191f1d;--ink:#e5ebe8;--mute:#9caaa4;--line:#303a36;--acc:#62c9b1;--soft:#1b332d;--warn:#e9b06c;--wsoft:#33271a}}
*{box-sizing:border-box}[hidden]{display:none!important}body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.6 system-ui,-apple-system,"Segoe UI",sans-serif}
main{max-width:1040px;margin:0 auto;padding:40px 24px 72px}h1{font-size:2.1rem;line-height:1.15;margin:0 0 10px;overflow-wrap:anywhere}
h2{font-size:1.35rem;margin:52px 0 6px}h3{font-size:1.1rem;margin:0;overflow-wrap:anywhere}p{margin:8px 0;max-width:72ch}.lead{font-size:1.12rem}
.mute{color:var(--mute)}code,.src{font:.86em ui-monospace,SFMono-Regular,Menlo,Consolas,monospace}code{background:var(--soft);padding:1px 5px;border-radius:4px;overflow-wrap:anywhere}
.src{color:var(--mute);overflow-wrap:anywhere}a.src{color:var(--acc);text-underline-offset:3px}
.bar{float:right;display:flex;gap:8px;margin:2px 0 12px 20px}.btn{font:inherit;font-size:.95rem;color:var(--acc);background:var(--card);border:1px solid var(--line);border-radius:6px;padding:7px 14px;cursor:pointer;text-decoration:none}
.btn:hover{background:var(--soft)}.btn-lang{display:inline-flex;align-items:center;gap:8px;background:var(--acc);border-color:var(--acc);color:var(--card);font-weight:600;font-size:1.05rem;padding:8px 18px}.btn-lang:hover{background:var(--ink);border-color:var(--ink)}.btn:focus-visible,a:focus-visible{outline:2px solid var(--acc);outline-offset:2px}
.fig{overflow-x:auto;margin:16px 0;background:var(--card);border:1px solid var(--line);border-radius:8px;padding:16px}.board{overflow-x:auto;margin:18px 0}svg{display:block;font:13px system-ui,sans-serif}svg a:hover rect{stroke:var(--acc)}
.agent{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:22px;margin:16px 0;scroll-margin-top:16px}.agent:target{border-color:var(--acc)}
.two{display:grid;grid-template-columns:auto minmax(0,1fr);gap:28px;align-items:start}.two>.fig{margin:14px 0 0;border:0;padding:0}
dl{display:grid;grid-template-columns:112px minmax(0,1fr);gap:8px 14px;margin:16px 0 0}dt{color:var(--mute)}dd{margin:0}dd>div+div{margin-top:4px}
.scroll{overflow-x:auto}td:first-child code{white-space:nowrap}table{border-collapse:collapse;width:100%;margin:12px 0;min-width:560px}th,td{text-align:left;vertical-align:top;padding:9px 14px 9px 0;border-bottom:1px solid var(--line)}th{font-weight:600;color:var(--mute);font-size:.9rem}
ol.steps{padding-left:22px;max-width:76ch}ol.steps li,ul li{margin:7px 0}details{margin:10px 0}summary{cursor:pointer}pre{white-space:pre-wrap;overflow-wrap:anywhere;background:var(--soft);padding:12px;border-radius:6px;font-size:.84rem;margin:8px 0}
.warn{background:var(--wsoft);border-radius:8px;padding:14px 20px;margin:14px 0}
footer{margin-top:64px;padding-top:18px;border-top:1px solid var(--line);color:var(--mute);font-size:.9rem}
@media screen and (max-width:760px){main{padding:24px 16px 48px}.bar{float:none;margin:0 0 18px}.two{display:block}dl{grid-template-columns:1fr;gap:2px}dd{margin-bottom:10px}}
@page{size:A4;margin:14mm}
@media print{*{print-color-adjust:exact;-webkit-print-color-adjust:exact}body{background:#fff;font-size:10.5pt}main{max-width:none;padding:0}.bar{display:none}h2{margin-top:26px}
.agent,.fig,.board,tr{break-inside:avoid}.fig.tall{break-inside:auto}h2,h3,summary{break-after:avoid}.fig,.board,.scroll{overflow:visible}.fig svg,.board svg{max-width:100%;height:auto}.fig.tall svg{max-height:225mm;width:auto}.fig.tall{border:0;padding:0}
table{min-width:0}.agent{padding:12px 16px;margin:10px 0}dl{gap:4px 12px;margin-top:8px}p{margin:5px 0}th,td{padding:5px 10px 5px 0}}
"""
JS = """const all=q=>document.querySelectorAll(q);
all('.btn-lang').forEach(b=>b.addEventListener('click',()=>{const to=b.dataset.to;
all('.lang').forEach(d=>d.hidden=d.lang!==to);document.documentElement.lang=to;
document.title=document.querySelector('.lang[lang='+to+']').dataset.title;
document.querySelector('.lang[lang='+to+'] .btn-lang').focus()}));
all('.btn-print').forEach(b=>b.addEventListener('click',()=>print()));
addEventListener('beforeprint',()=>all('details').forEach(d=>{d.dataset.was=d.open?'1':'';d.open=true}));
addEventListener('afterprint',()=>all('details').forEach(d=>{d.open=!!d.dataset.was}));"""


GLOBE = ('<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true">'
         '<circle cx="12" cy="12" r="9.5"/><path d="M2.5 12h19M12 2.5c3 3 4 6 4 9.5s-1 6.500-4 9.500c-3-3-4-6-4-9.500s1-6.500 4-9.500z"/></svg>')


def pdf_name(lang: str) -> str:
    return "report.pdf" if lang == "es" else f"report.{lang}.pdf"


def render(facts: Facts, text: dict | None, run: dict, link: str | None, mode: str = "html", lang: str = "es") -> str:
    """mode: "html" (el botón de PDF abre imprimir), "con_pdf" (enlaza los PDF ya creados) o "pdf" (un solo idioma, para convertir)."""
    pages = {code: Page(facts, text, run, link, mode, Lang(code)) for code in ([lang] if mode == "pdf" else LANGS)}
    titles = {code: f"{facts.repo}: {p.t('cómo funciona', 'how it works')}" for code, p in pages.items()}
    body = "".join(f'<div class="lang" lang="{code}" data-title="{h(titles[code])}"{"" if code == lang else " hidden"}>{p.html()}</div>'
                   for code, p in pages.items())
    script = allow = ""
    if mode == "pdf":
        body = body.replace("<details>", "<details open>")
    else:
        digest = base64.b64encode(hashlib.sha256(JS.encode()).digest()).decode()
        script, allow = f"<script>{JS}</script>", f"; script-src 'sha256-{digest}'"
    return (f'<!DOCTYPE html><html lang="{lang}"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f"<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; style-src 'unsafe-inline'{allow}\">"
            f"<title>{h(titles[lang])}</title><style>{CSS}</style></head><body><main>{body}</main>{script}</body></html>")


def rich(text):
    """Escapa y convierte `x` en código."""
    return re.sub(r"`([^`]+)`", r"<code>\1</code>", h(text or ""))


def code(text):
    return f"<code>{h(text)}</code>"


class Page:
    """El informe en un idioma. Cada método devuelve el HTML de un apartado, o "" si no hay nada que contar."""

    def __init__(self, facts, text, run, link, mode, t: Lang):
        self.f, self.text, self.run, self.link, self.mode, self.t = facts, text, run, link, mode, t
        self.agents, self.tools, self.entries, self.calls, self.skills = (
            facts.of(k) for k in ("agent", "tool", "entry", "llm_call", "skill"))
        self.names = [e for e in facts.edges if e.kind == "names"]
        self.anchor = {c.id: f"{t.code}-{i}" for i, c in enumerate(self.agents + self.skills)}

    def html(self):
        return "".join((self.head(), self.map(), self.team(), self.how(), self.agent_cards(), self.skill_cards(), self.llm_calls(),
                        self.tool_table(), self.prompts(), self.around(), self.warnings(), self.foot()))

    # ---------- piezas
    def src(self, file, line):
        label = h(f"{file}:{line}")
        if not self.link:
            return f'<span class="src">{label}</span>'
        return f'<a class="src" href="{h(self.link.format(file=quote(file), line=line))}">{label}</a>'

    def claims(self, key):
        """Frases del LLM que han pasado el verificador, con sus citas."""
        fl = self.text["facts"]
        return "".join(f"<li>{rich(c['text'])} {' '.join(self.src(fl[r]['file'], fl[r]['line']) for r in c['refs'][:3])}</li>"
                       for c in self.text["sections"][key])

    def has(self, key):
        return bool(self.text and self.text["sections"][key])

    @staticmethod
    def rows(pairs):
        return "<dl>" + "".join(f"<dt>{label}</dt><dd>{''.join(f'<div>{i}</div>' for i in items)}</dd>" for label, items in pairs if items) + "</dl>"

    @staticmethod
    def table(heads, rows):
        return (f"<div class='scroll'><table><tr>{''.join(f'<th>{x}</th>' for x in heads)}</tr>"
                + "".join(f"<tr>{''.join(f'<td>{c}</td>' for c in r)}</tr>" for r in rows) + "</table></div>")

    # ---------- apartados
    def head(self):
        t, f = self.t, self.f
        bar = ""
        if self.mode != "pdf":
            other, label = ("en", "English") if t.code == "es" else ("es", "Español")
            pdf = (f'<a class="btn" href="{pdf_name(t.code)}" download>{t("Descargar PDF", "Download PDF")}</a>' if self.mode == "con_pdf"
                   else f'<button class="btn btn-print" type="button">{t("Guardar en PDF", "Save as PDF")}</button>')
            bar = f'<div class="bar"><button class="btn btn-lang" type="button" data-to="{other}" lang="{other}">{GLOBE}{label}</button>{pdf}</div>'
        out = f'{bar}<h1>{h(f.repo)}</h1><p class="lead">{h(self.lead())}</p>'
        s = f.stats
        size = t.count(s["python_files"], "archivo de Python", "archivos de Python", "Python file", "Python files")
        tests = t(f", {s['test_files']} de tests que no se analizan", f", {s['test_files']} of them tests, not analysed") if s["test_files"] else ""
        out += f'<p class="mute">{size}{tests}. {t.count(s["lines"], "línea", "líneas", "line", "lines")}.</p>'
        return out + (f"<ul>{self.claims('summary')}</ul>" if self.has("summary") else "")

    def lead(self):
        t, f = self.t, self.f
        tools = t.count(len(self.tools), "tool", "tools", "tool", "tools")
        if self.agents or self.calls or self.skills:
            if self.agents:
                kinds = Counter(t.fact(a.detail["framework"]) for a in self.agents)
                lead = t("Tiene ", "It has ") + t.count(len(self.agents), "agente", "agentes", "agent", "agents")
                lead += (t(" con ", " built with ") + next(iter(kinds)) if len(kinds) == 1
                         else f" ({t.join(f'{n} {t('con', 'with')} {k}' for k, n in kinds.items())})")
                lead += t(" y ", " and ") + tools + "." if self.tools else "."
            else:
                lead = t("No tiene agentes separados", "It has no separate agents") + (t(", pero sí ", ", but it does have ") + tools if self.tools else "") + "."
            if self.skills:
                lead += t(" Tiene ", " It has ") + t.count(len(self.skills), "skill o comando de Claude Code", "skills y comandos de Claude Code",
                                                         "Claude Code skill or command", "Claude Code skills and commands") + "."
            if self.calls:
                lead += t(" Además hace ", " It also makes ") + t.count(len(self.calls), "llamada suelta a un LLM, sin tools", "llamadas sueltas a un LLM, sin tools",
                                                                      "one-off LLM call, without tools", "one-off LLM calls, without tools") + "."
            return lead
        lead = t("No se ha encontrado ningún agente ni llamada a un LLM de los tipos que reconoce esta versión (LangGraph, LangChain, el SDK de Agentes "
                 "de OpenAI y los SDK de OpenAI y Anthropic, en Python, y agentes de Claude Code en Markdown).",
                 "No agent or LLM call was found of the kinds this version recognises (LangGraph, LangChain, the OpenAI Agents SDK and the OpenAI "
                 "and Anthropic SDKs, in Python, and Claude Code agents in Markdown).")
        models = f.of("model")
        if models:
            lead += (t(" Sí usa ", " It does use ") + t.count(len(models), "modelo", "modelos", "model", "models") + ": "
                     + t.join(f"{t.fact(m.name)} ({m.file}:{m.line})" for m in models[:3]) + ".")
        elif not any("API de" in u["reason"] or "no reconoce" in u["reason"] for u in f.unknowns):
            lead += t(" Tampoco hay señales de otra librería de IA conocida, así que puede que el proyecto no use IA.",
                      " There is no sign of any other known AI library either, so the project may not use AI.")
        return lead

    def map(self):
        t = self.t
        drawing = map_svg(self.f, t, self.anchor)
        if not drawing:
            return ""
        title = f"<h2>{t('Mapa', 'Map')}</h2>"
        if not is_big(self.f):
            return title + (f'<p class="mute">{t("Por dónde se entra, qué agentes hay y qué usa cada uno. Línea discontinua: posible, no seguro.", "Where it starts, which agents there are and what each one uses. Dashed line: possible, not certain.")}</p>'
                            f'<div class="fig">{drawing}</div>')
        note = t("Una ficha por equipo.", "One card per team.")
        if self.names:
            note += t(" En verde, los agentes que nombran a otros. Las líneas salen del equipo que parece coordinar hacia los que nombra.",
                      " Agents that mention others are in green. Lines go from the team that seems to coordinate to the ones it mentions.")
        note += t(" Pulsa un agente para ver su detalle.", " Select an agent to see its details.") if self.mode != "pdf" else ""
        return f'{title}<p class="mute">{note}</p><div class="board">{drawing}</div>'

    def team(self):
        t = self.t
        tree = team_svg(self.f, t)
        if not tree:
            return ""
        name = lambda i: h(self.f.get(i).name)
        rows = []
        for a in self.agents:
            to, by = [name(e.dst) for e in self.names if e.src == a.id], [name(e.src) for e in self.names if e.dst == a.id]
            if to or by:
                rows.append((code(a.name), ", ".join(to) or "—", ", ".join(by) or "—"))
        out = (f"<h2>{t('Quién nombra a quién', 'Who mentions whom')}</h2><p>"
               + t("Según las instrucciones de cada agente. Arriba van los que por su nombre parecen coordinar, y cada agente sale una sola vez, bajo el más alto que lo nombra. "
                   "Que un agente nombre a otro no demuestra que lo ponga en marcha: puede estar citándolo.",
                   "Based on each agent's instructions. Agents whose name suggests they coordinate go first, and each agent appears once, under the highest one that mentions it. "
                   "Mentioning another agent does not prove it launches it: it may just be quoting it.") + "</p>"
               f"<details><summary>{t('Ver el árbol', 'Show the tree')}</summary><div class='fig tall'>{tree}</div></details>"
               f"<details><summary>{t('Todas las relaciones', 'All relationships')} ({len(self.names)})</summary>"
               + self.table((t("Agente", "Agent"), t("Nombra a", "Mentions"), t("Lo nombran", "Mentioned by")), rows) + "</details>")
        alone = [a.name for a in self.agents if a.detail["pattern"] == "claude_code" and not any(a.id in (e.src, e.dst) for e in self.names)]
        if alone:
            out += f"<p>{t('Ni nombran ni son nombrados por otro agente', 'Neither mention nor are mentioned by another agent')}: {t.join(map(code, alone))}.</p>"
        return out

    def how(self):
        t, f = self.t, self.f
        out = [f"<h2>{t('Cómo funciona', 'How it works')}</h2>"]
        if self.has("how"):
            out.append(f'<ol class="steps">{self.claims("how")}</ol>')
        useful, mentions, quiet = 0, [], []
        for e in self.entries:
            reached = [x for x in f.edges if x.src == e.id and x.kind == "reaches"]
            named = [f.get(x.dst).name for x in f.edges if x.src == e.id and x.kind == "mentions"]
            if named:
                mentions.append(f"<li>{code(t.fact(e.name))} {self.src(e.file, e.line)}: {t.join(map(h, named))}.</li>")
            if not reached:
                quiet.append(e)
                continue
            useful += 1
            out.append(f"<h3 style='margin-top:20px'>{code(t.fact(e.name))}</h3>{self.src(e.file, e.line)}")
            if e.detail["type"] == "Claude Code":
                kinds = Counter(f.get(x.dst).kind for x in reached)
                got = [t.count(kinds[k], *w) for k, w in (("agent", ("agente", "agentes", "agent", "agents")),
                       ("skill", ("skill o comando", "skills y comandos", "skill or command", "skills and commands"))) if kinds[k]]
                out.append(f"<p>{t('Al abrir Claude Code en la carpeta tiene a su alcance', 'Opening Claude Code in this folder gives it access to')} {t.join(got)}. "
                           + t("Claude elige cuál usar según lo que se le pide y la descripción de cada uno.",
                               "Claude picks which one to use from the request and each one's description.") + "</p>")
                continue
            out.append("<ol class='steps'>")
            for x in reached:
                c = f.get(x.dst)
                what = t("Puede ejecutar el agente", "Can run the agent") if c.kind == "agent" else t("Puede hacer una llamada suelta a un LLM en", "Can make a one-off LLM call in")
                steps = x.label.split(" → ")
                via = f" ({t('camino', 'path')}: {' → '.join(map(code, steps))})" if len(steps) > 1 else ""
                out.append(f"<li>{what} <b>{h(c.name)}</b>{via}. {self.src(c.file, c.line)}</li>")
            out.append("</ol>")
            if len(reached) > 1:
                out.append(f'<p class="mute">{t("Son destinos posibles. Cuáles se ejecutan, y en qué orden, depende de las condiciones del código.", "These are possible destinations. Which ones run, and in what order, depends on conditions in the code.")}</p>')
        if not useful:
            out.append(f"<p>{t('No se ha encontrado una entrada (API, comando o script) que lleve hasta un agente.', 'No entry point (API, command or script) was found that leads to an agent.')}</p>")
        scripts = [e for e in quiet if e.detail["type"] == "script"]
        other = [e for e in quiet if e.detail["type"] != "script"]
        if other:
            out.append(f"<p class='mute'>{t('Entradas en las que no se ve que se ejecute ningún agente', 'Entry points where no agent is seen running')}: {t.join(code(t.fact(e.name)) for e in other)}.</p>")
        if scripts:
            rows = [(code(e.file), rich(e.detail.get("description")) or t("Sin descripción", "No description")) for e in scripts]
            out.append(f"<details><summary>{t('Scripts que se lanzan a mano y no usan ningún agente', 'Scripts run by hand that use no agent')} ({len(scripts)})</summary>"
                       + self.table(("Script", t("Qué hace, según su cabecera", "What it does, from its header")), rows) + "</details>")
        if mentions:
            out.append(f"<details><summary>{t('Entradas que nombran agentes sin que se vea que los ejecuten', 'Entry points that mention agents without being seen running them')} ({len(mentions)})</summary><ul>{''.join(mentions)}</ul></details>")
        return "".join(out)

    def pattern(self, kind):
        return self.t(*{
            "graph": ("Grafo de LangGraph: los pasos y sus transiciones están declarados.", "LangGraph graph: its steps and transitions are declared."),
            "prebuilt": ("Agente prefabricado: el bucle entre modelo y tools lo pone la librería.", "Prebuilt agent: the library provides the loop between model and tools."),
            "agents_sdk": ("Agente del SDK de Agentes de OpenAI: el bucle y los traspasos los lleva la librería.", "OpenAI Agents SDK agent: the library runs the loop and the handoffs."),
            "claude_code": ("Los de Claude Code están escritos en Markdown, y Claude decide cuándo usar cada uno por su descripción.",
                            "Claude Code agents are written in Markdown, and Claude decides when to use each one from its description."),
            "loop": ("Bucle escrito a mano: llama al modelo, ejecuta las tools que pide y repite.", "Hand-written loop: calls the model, runs the tools it asks for and repeats."),
            "single": ("Llama al modelo con tools, pero no se ve un bucle en la misma función.", "Calls the model with tools, but no loop is visible in the same function."),
        }[kind])

    def agent_cards(self):
        if not self.agents:
            return ""
        out = f"<h2>{self.t('Agentes', 'Agents')}</h2>"
        if any(a.detail["pattern"] == "claude_code" for a in self.agents):
            out += f"<p class='mute'>{self.pattern('claude_code')}</p>"
        return out + "".join(map(self.agent_card, self.agents))

    def agent_card(self, a):
        t, f = self.t, self.f
        described = lambda c: f"{code(c.name)} {rich(t.fact(c.detail.get('description') or ''))}"
        sure = f.out(a.id, "uses_tool")
        inherits = a.detail.get("inherits")
        models = [code(t.fact(m.name)) + (f" <span class='mute'>{rich(t.fact(m.detail['source']))}</span>" if m.detail.get("source") not in (None, "literal") else "")
                  for m in f.out(a.id, "uses_model")]
        by = [h(f.get(e.src).name) for e in self.names if e.dst == a.id]
        body = self.rows([
            (t("Modelo", "Model"), models),
            (t("Para qué sirve", "What it is for"), [rich(a.detail["description"])] if a.detail.get("description") else []),
            ("Tools", [t("No limita sus tools: hereda todas las de la sesión.", "Does not restrict its tools: it inherits all of the session's.")] if inherits else [described(c) for c in sure]),
            (t("Además nombra", "Also lists"), [described(c) for c in sure] if inherits else []),
            (t("Posibles tools", "Possible tools"), [code(c.name) for c in f.out(a.id, "may_use_tool") if c not in sure]),
            (t("Carpeta", "Folder"), [h(a.detail["group"])] if a.detail.get("group") else []),
            (t("Nombra a", "Mentions"), [f"{h(f.get(e.dst).name)} {self.src(e.file, e.line)}" for e in self.names if e.src == a.id]),
            (t("Lo nombran", "Mentioned by"), [", ".join(by)] if by else []),
            (t("Scripts que nombra", "Scripts it names"), [code(s) for s in a.detail.get("scripts") or []]),
            (t("Subagentes", "Subagents"), [h(c.name) for c in f.out(a.id, "subagent")]),
            ("Prompts", [f"{code(t.fact(p.name))} {self.src(p.file, p.line)}" for p in f.out(a.id, "uses_prompt")]),
            (t("Pasos", "Steps"), [described(n) for n in f.out(a.id, "contains")]),
            (t("Decisiones", "Decisions"), self.decisions(a)),
        ])
        svg = flow_svg(f, a, t)
        body = f'<div class="two"><div class="fig">{svg}</div>{body}</div>' if svg else body
        kind = "" if a.detail["pattern"] == "claude_code" else f"<p>{self.pattern(a.detail['pattern'])}</p>"
        return f'<section class="agent" id="{self.anchor[a.id]}"><h3>{h(a.name)}</h3>{self.src(a.file, a.line)}{kind}{body}</section>'

    def decisions(self, a):
        t, routes = self.t, defaultdict(list)
        for e in self.f.edges:
            if e.kind == "flow" and e.src.startswith(f"node:{a.id}:") and e.label:
                routes[(e.src.rsplit(":", 1)[-1], e.label.split(":")[0], e.file, e.line)].append(e.dst.rsplit(":", 1)[-1])
        ends = {"__end__": t("el final", "the end"), "__start__": t("el inicio", "the start")}
        out = []
        for (node, router, file, line), targets in routes.items():
            who = t("el propio nodo", "the node itself") if router == "Command" else code(t.fact(router))
            verb = t("elige entre", "chooses between") if len(targets) > 1 else t("puede llevar a", "may lead to")
            out.append(f"{t('Tras', 'After')} {code(node)}, {who} {verb} {t.join(ends.get(d) or code(d) for d in targets)}. {self.src(file, line)}")
        return out

    def skill_cards(self):
        if not self.skills:
            return ""
        t, f = self.t, self.f
        out = (f"<h2>{t('Skills y comandos', 'Skills and commands')}</h2><p class='mute'>"
               + t("Instrucciones que Claude Code carga cuando hacen falta. No son agentes aparte: las sigue la misma sesión, salvo que se indique otra cosa.",
                   "Instructions Claude Code loads when needed. They are not separate agents: the same session follows them, unless stated otherwise.") + "</p>")
        for c in self.skills:
            fork = f"<p>{t('Se ejecuta en un subagente propio', 'Runs in its own subagent')} (<code>context: fork</code>).</p>" if c.detail.get("forked") else ""
            out += f'<section class="agent" id="{self.anchor[c.id]}"><h3>{h(c.name)}</h3>{self.src(c.file, c.line)}{fork}' + self.rows([
                (t("Para qué sirve", "What it is for"), [rich(c.detail["description"])] if c.detail.get("description") else []),
                ("Scripts", [code(x) for x in c.detail.get("scripts") or []]),
                ("Tools", [code(x.name) for x in f.out(c.id, "uses_tool")]),
                (t("Agentes que nombra", "Agents it mentions"), [h(x.name) for x in f.out(c.id, "reaches")]),
                (t("Skills que nombra", "Skills it mentions"), [h(x.name) for x in f.out(c.id, "uses_skill")]),
            ]) + "</section>"
        return out

    def llm_calls(self):
        if not self.calls:
            return ""
        t = self.t
        out = (f"<h2>{t('Llamadas sueltas a un LLM', 'One-off LLM calls')}</h2><p class='mute'>"
               f"{t('Llamadas en las que no se ve que se le den tools.', 'Calls where no tools are seen being passed.')}</p><ul>")
        for c in self.calls:
            models = t.join(code(t.fact(m.name)) for m in self.f.out(c.id, "uses_model")) or t("modelo no determinado", "unknown model")
            how = c.detail.get("provider") or ""
            how = f" ({h(t.fact(how))})" if how.startswith("lanza") else ""
            out += f"<li>{code(c.name)}{how} {t('con', 'with')} {models} {self.src(c.file, c.line)}</li>"
        return out + "</ul>"

    def tool_table(self):
        if not self.tools:
            return ""
        t, rows = self.t, []
        for c in self.tools:
            users = t.join(h(self.f.get(e.src).name) + (t(" (posible)", " (possible)") if e.kind == "may_use_tool" else "")
                           for e in self.f.edges if e.dst == c.id and e.kind in ("uses_tool", "may_use_tool"))
            impl = f"<br><span class='src'>{t('código', 'code')}: {h(c.detail['implementation'])}</span>" if c.detail.get("implementation") else ""
            only = f"<span class='mute'>{t('solo se ve el esquema', 'only its schema is visible')}</span>" if c.detail.get("schema") and not impl else "—"
            rows.append((code(c.name), rich(t.fact(c.detail.get("description") or c.detail.get("external") or "")) or t("Sin descripción", "No description"),
                         ", ".join(h(t.fact(x)) for x in c.detail.get("touches") or []) or only,
                         users or f"<span class='mute'>{t('nadie, que se vea', 'no one, as far as can be seen')}</span>", self.src(c.file, c.line) + impl))
        return "<h2>Tools</h2>" + self.table(("Tool", t("Qué hace", "What it does"), t("Qué toca", "What it touches"), t("La usa", "Used by"), t("Dónde", "Where")), rows)

    def prompts(self):
        prompts, t = self.f.of("prompt"), self.t
        if not prompts:
            return ""
        out = "<h2>Prompts</h2>"
        for p in prompts:
            size = t.count(p.detail["chars"], "carácter", "caracteres", "character", "characters") + (t(" (solo el principio)", " (beginning only)") if p.detail["chars"] > 420 else "")
            out += f"<details><summary>{code(t.fact(p.name))} {self.src(p.file, p.line)} <span class='mute'>{size}</span></summary><pre>{h(p.detail['excerpt'])}</pre></details>"
        return out

    def around(self):
        t, f = self.t, self.f
        out = f"<h2>{t('Datos, servicios y configuración', 'Data, services and configuration')}</h2>"
        if f.services:
            out += "<ul>" + "".join(f"<li>{h(t.fact(x['category']))}: {code(x['library'])} {self.src(x['file'], x['line'])}</li>" for x in f.services) + "</ul>"
        else:
            out += f"<p>{t('No se ha reconocido ninguna librería de base de datos, HTTP, vectores, nube o mensajería.', 'No database, HTTP, vector, cloud or messaging library was recognised.')}</p>"
        if f.env_vars:
            out += (f"<p>{t('Variables de entorno que lee', 'Environment variables it reads')}: {t.join(code(v['name']) for v in f.env_vars)}. "
                    f"{t('Solo se listan los nombres.', 'Only the names are listed.')}</p>")
        found = f.of("telemetry")
        return out + f"<p>{t('Telemetría', 'Telemetry')}: " + (
            t.join(f"{code(x.name)} {self.src(x.file, x.line)}" for x in found) + "." if found else
            t("no se ha encontrado ninguna librería conocida. Puede activarse por configuración sin que aparezca en el código.",
              "no known library was found. It can be enabled through configuration without showing up in the code.")) + "</p>"

    def warnings(self):
        t, f, out = self.t, self.f, ""
        if self.has("watch"):
            out += f"<h2>{t('Qué mirar primero', 'What to look at first')}</h2><ul>{self.claims('watch')}</ul>"
        if f.unreferenced:
            out += (f"<h2>{t('Archivos sin uso aparente', 'Files with no apparent use')}</h2><p>"
                    + t("No se llega a ellos desde ninguna entrada detectada. Compruébalo antes de borrar: podrían cargarse de forma dinámica o lanzarse a mano.",
                        "No detected entry point reaches them. Check before deleting: they may be loaded dynamically or run by hand.") + "</p><ul>"
                    + "".join(f"<li>{self.src(u['file'], u['line'])} {rich(u['description'])}</li>" for u in f.unreferenced) + "</ul>")
        if f.unknowns:
            out += (f'<h2>{t("Lo que no se ha podido determinar", "What could not be determined")}</h2><div class="warn"><ul>'
                    + "".join(f"<li>{rich(t.fact(u['reason']))} {self.src(u['file'], u['line'])}</li>" for u in f.unknowns) + "</ul></div>")
        return out

    def foot(self):
        t, run = self.t, self.run
        ms = sum(run["phases_ms"].values())
        parts = [t("Analizado en ", "Analysed in ") + (t.number(ms / 1000, 1) + " s" if ms >= 100 else t("menos de 0,1 s", "under 0.1 s"))]
        llm = run.get("llm")
        if llm and llm["ok"]:
            parts.append(f"{t.number(llm['tokens']['input'] + llm['tokens']['output'])} tokens {t('con', 'with')} {h(llm['model'])}")
            if llm["cost"] is not None:
                parts.append(t("coste ", "cost ") + t.number(llm["cost"], 4))
            parts.append(t.count(len(llm["claims_dropped"]), "afirmación descartada", "afirmaciones descartadas", "claim dropped", "claims dropped")
                         + t(" por no poder comprobarse", " because it could not be checked"))
        elif llm:
            parts.append(t("el redactor con LLM ha fallado (detalle en run.json)", "the LLM writer failed (details in run.json)"))
        else:
            parts.append(t("sin LLM", "no LLM"))
        return (f"<footer>{' · '.join(parts)} · project-map-agent {run['version']}<br>"
                f"{t('Análisis estático: se ha leído el código sin ejecutarlo.', 'Static analysis: the code was read, not run.')}</footer>")
