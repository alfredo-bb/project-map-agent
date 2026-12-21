"""Contrato de los extractores y utilidades comunes (tools, modelos, prompts).

Un extractor es una clase con `name` y `extract(ctx)`. Para soportar otro framework
basta con escribir una y registrarla en el grupo `project_map_agent.extractors`.
"""
from __future__ import annotations

import ast
import re

from ..index import FUNCS, Module, Project, dotted
from ..model import Component, Facts

# Constructores de modelo conocidos: nombre -> argumentos donde puede ir el modelo.
MODEL_CLASSES = re.compile(r"(^|\.)(init_chat_model|Chat(OpenAI|Anthropic|Google\w*|Ollama|Groq|Mistral\w*|Bedrock\w*|Vertex\w*|Cohere|Fireworks|Together|DeepSeek|XAI|LiteLLM))$|(^|\.)AzureChatOpenAI$")
PROMPT_NAME = re.compile(r"prompt|system_?message|instruction", re.I)
SECRET = re.compile(r"(sk-[\w-]{12,}|AKIA[0-9A-Z]{16}|gh[pousr]_\w{20,}|xox[abprs]-[\w-]{10,}|"
                    r"-----BEGIN[^-]*PRIVATE KEY-----|(?<=://)[^/\s:@]+:[^@\s]+(?=@)|"
                    r"(?i:(?:api[_-]?key|token|password|secret)\s*[=:]\s*)[\"']?[^\s\"']{8,})")


def redact(text: str) -> str:
    return SECRET.sub("[OCULTO]", text or "")


def short(text, n=280):
    text = redact(re.sub(r"\s+", " ", text or "").strip())
    return text[: n - 1] + "…" if len(text) > n else text


def kwarg(call: ast.Call, *names):
    return next((k.value for k in call.keywords if k.arg in names), None)


class Context:
    def __init__(self, project: Project, facts: Facts):
        self.p, self.facts = project, facts
        # (módulo, nodo ast, tipo de arista, id): qué se usa y dónde aparece
        self.attached: list[tuple[Module, ast.AST, str, str]] = []
        self.agent_symbols: dict[tuple[str, str], str] = {}
        self.pending: list[tuple[Component, set, list]] = []
        self.agent_nodes: dict[int, str] = {}  # llamada que crea el agente -> id
        self.dynamic: list[tuple[Module, ast.AST, ast.AST]] = []

    def code(self):
        return [m for m in self.p.modules.values() if not m.is_test]

    def attach(self, m, node, kind, comp):
        self.attached.append((m, node, kind, comp.id))

    # ---------- tools ----------
    def tool(self, m: Module, expr) -> Component | None:
        p = self.p
        if isinstance(expr, ast.Dict):
            return self._schema_tool(m, expr)
        if isinstance(expr, ast.Call):
            fn = p.origin(m, expr.func)
            inner = kwarg(expr, "func", "coroutine")
            if inner is None and expr.args and fn.split(".")[-1] in {"tool", "cast", "partial", "StructuredTool", "function_tool"}:
                inner = expr.args[-1] if fn.endswith("cast") else expr.args[0]
            if inner is not None:
                return self.tool(m, inner)
            hit = p.symbol(m, dotted(expr.func))
            if hit and isinstance(hit[2], FUNCS):
                return None  # fábrica propia: no se sabe qué devuelve
            name = p.text(m, kwarg(expr, "name")) or fn.split(".")[-1]
            return self.facts.add("tool", name, m.path, expr.lineno, key=f"ext:{name}", external=fn)
        name = dotted(expr)
        if not name:
            return None
        hit = p.symbol(m, name)
        if hit:
            tm, sym, node = hit
            if isinstance(node, FUNCS):
                return self.function_tool(tm, sym, node)
            if isinstance(node, ast.ClassDef):
                return self.facts.add("tool", sym, tm.path, node.lineno, key=f"{tm.path}:{sym}",
                                      description=short(ast.get_docstring(node)), schema=True)
            return self.tool(tm, node)
        local = self.local_values(m, expr) if isinstance(expr, ast.Name) else []
        if len(local) == 1 and local[0] is not expr:
            return self.tool(m, local[0])
        head = name.split(".")[0]
        if head in m.imports:
            return self.facts.add("tool", name.split(".")[-1], m.path, expr.lineno,
                                  key=f"ext:{name}", external=p.origin(m, expr))
        return None

    def function_tool(self, m, sym, node):
        name, desc = sym.split(".")[-1], ast.get_docstring(node)
        for d in node.decorator_list:
            if isinstance(d, ast.Call) and dotted(d.func).split(".")[-1] in {"tool", "function_tool"}:
                name = self.p.text(m, d.args[0] if d.args else kwarg(d, "name", "name_override")) or name
                desc = self.p.text(m, kwarg(d, "description", "description_override")) or desc
        args = [a.arg for a in node.args.args + node.args.kwonlyargs if a.arg not in {"self", "cls"}]
        return self.facts.add("tool", name, m.path, node.lineno, key=f"{m.path}:{sym}",
                              description=short(desc), args=args, symbol=sym)

    def _schema_tool(self, m, d: ast.Dict):
        items = {self.p.text(m, k): v for k, v in zip(d.keys, d.values) if k is not None}
        if isinstance(items.get("function"), ast.Dict):
            return self._schema_tool(m, items["function"])
        name = self.p.text(m, items.get("name"))
        if not name and "type" in items:  # tools alojadas por el proveedor: {"type": "web_search"}
            name = self.p.text(m, items["type"])
        if not name:
            return None
        impl = next(((c.path, name) for c in self.code()
                     if isinstance(c.symbols.get(name), FUNCS)), None)
        return self.facts.add("tool", name, m.path, d.lineno, key=f"{m.path}:schema:{name}", schema=True,
                              description=short(self.p.text(m, items.get("description"))),
                              implementation=f"{impl[0]}:{self.p.modules[impl[0]].symbols[name].lineno}" if impl else "",
                              symbol=name if impl else "", impl_file=impl[0] if impl else "")

    def attach_tools(self, m, call, expr):
        """Registra las tools de `tools=...` y avisa si la lista no se puede leer entera."""
        items, complete = self.p.items(m, expr)
        if isinstance(expr, ast.Name):  # lista que crece después: tools.append(X), tools.extend(...)
            for n in m.nodes:
                if isinstance(n, ast.Call) and dotted(n.func) in {f"{expr.id}.append", f"{expr.id}.extend"} \
                        and m.scope_of(n) in {m.scope_of(call), expr.id, "<module>"} and n.args:
                    more, fine = (([(m, n.args[0])], True) if n.func.attr == "append" else self.p.items(m, n.args[0]))
                    items, complete = items + more, complete and fine
        for im, e in items:
            if isinstance(e, ast.Call) and isinstance(e.func, ast.Attribute) and e.func.attr == "as_tool":
                continue  # un agente usado como tool: se enlaza como subagente
            t = self.tool(im, e)
            if t:
                self.attach(m, call, "uses_tool", t)
            else:
                complete = False
        if not complete:
            self.dynamic.append((m, call, expr))
            self.facts.unknown(m.path, call.lineno, "Lista de tools construida en ejecución: puede haber más de las que aparecen.")

    # ---------- modelos ----------
    def model(self, m, node, expr, provider="") -> Component:
        name = self.p.text(m, expr)
        source = "literal"
        if not name:
            label = dotted(expr) if expr is not None else ""
            if label and "." not in label:  # model = context.model; load(model)
                traced = [dotted(n) for e in self.names_in(m, [expr])[2] for n in ast.walk(e)
                          if isinstance(n, ast.Attribute) and "model" in n.attr and dotted(n)]
                label = next((t for t in traced if self._field_default(m, t.split(".")[-1])), label)
            default = self._field_default(m, label.split(".")[-1]) if "." in label else None
            if default:
                name, source = default, f"valor por defecto de `{label}`"
            else:
                name, source = (f"configurable: {label}" if label else "configurable"), "se decide en ejecución"
        comp = self.facts.add("model", name, m.path, node.lineno, key=f"{provider}:{name}",
                              provider=provider, source=source)
        self.attach(m, node, "uses_model", comp)
        return comp

    def _field_default(self, m0, field):
        """`context.model` -> valor por defecto del campo `model` si solo hay uno en el repo."""
        found, near = set(), set()
        for m in self.code():
            for c in m.nodes:
                if not isinstance(c, ast.ClassDef):
                    continue
                for st in c.body:
                    target = st.target if isinstance(st, ast.AnnAssign) else None
                    if not (isinstance(target, ast.Name) and target.id == field and st.value is not None):
                        continue
                    v = st.value
                    if isinstance(v, ast.Call):
                        v = kwarg(v, "default") or (v.args[0] if v.args else None)
                    value = self.p.text(m, v)
                    if value:
                        found.add(value)
                        # con varias clases de configuración, manda la que importa este módulo
                        if self.p.resolve(m0, c.name) == (m, c.name):
                            near.add(value)
        found = near or found
        return found.pop() if len(found) == 1 else None

    def local_values(self, m, name: ast.Name):
        """Expresiones asignadas a una variable local en la función donde se usa."""
        scope = m.scope_of(name)
        return [a.value for a in m.nodes if isinstance(a, (ast.Assign, ast.AnnAssign)) and a.value is not None
                and m.scope_of(a) == scope
                and any(isinstance(t, ast.Name) and t.id == name.id
                        for x in (a.targets if isinstance(a, ast.Assign) else [a.target])
                        for t in (x.elts if isinstance(x, ast.Tuple) else [x]))]

    def self_values(self, m, attr: ast.Attribute):
        """Expresiones asignadas a `self.x` en cualquier método de la misma clase."""
        cls = m.scope_of(attr).rpartition(".")[0]
        return [a.value for a in m.nodes if isinstance(a, (ast.Assign, ast.AnnAssign)) and a.value is not None
                and m.scope_of(a).rpartition(".")[0] == cls
                and any(dotted(t) == dotted(attr) for t in (a.targets if isinstance(a, ast.Assign) else [a.target]))]

    # ---------- prompts ----------
    def prompt(self, m, node, expr):
        hit = self.p.symbol(m, dotted(expr)) if dotted(expr) else None
        if isinstance(expr, ast.Call) and isinstance(expr.func, ast.Attribute) and expr.func.attr == "format":
            return self.prompt(m, node, expr.func.value)
        if hit and not isinstance(hit[2], (*FUNCS, ast.ClassDef)):
            pm, name, value = hit
            text = self.p.text(pm, value)
            key = f"{pm.path}:{name}"
        else:
            pm, name, text, value = m, f"inline en {m.scope_of(node)}", self.p.text(m, expr), expr
            key = f"{m.path}:{node.lineno}"
        if text and len(text.strip()) > 15:
            comp = self.facts.add("prompt", name, pm.path, value.lineno, key=key,
                                  excerpt=short(text, 420), chars=len(text))
            self.attach(m, node, "uses_prompt", comp)

    # ---------- agentes ----------
    def agent(self, m, name, node, kind, starts, exprs, symbols, **detail):
        """Declara un agente. Sus tools, modelos y prompts se enlazan al final (`finish`)."""
        comp = self.facts.add("agent", name, m.path, node.lineno,
                              key=f"{m.path}:{node.lineno}:{node.col_offset}", framework=kind, **detail)
        self.agent_nodes[id(node)] = comp.id
        for s in symbols:
            self.agent_symbols[(m.path, s)] = comp.id
        self.pending.append((comp, set(starts), list(exprs)))
        return comp

    def names_in(self, m, exprs):
        """Símbolos del proyecto usados en unas expresiones, y las variables locales de las que salen."""
        out, todo, seen, visited = set(), list(exprs), set(), []
        while todo:
            e = todo.pop()
            if e is None or id(e) in seen:
                continue
            seen.add(id(e))
            visited.append(e)
            for n in ast.walk(e):
                if not isinstance(n, (ast.Name, ast.Attribute)):
                    continue
                name = dotted(n)
                scope = m.scope_of(n)
                if name.startswith("self.") and "." in scope:
                    name = scope.split(".")[0] + name[4:]
                hit = self.p.resolve(m, name)
                if hit:
                    out.add((hit[0].path, hit[1]))
                elif isinstance(n, ast.Attribute) and dotted(n).startswith("self.") and "." in scope:
                    todo += self.self_values(m, n)
                elif isinstance(n, ast.Name) and scope not in {"<module>", n.id}:
                    todo += self.local_values(m, n)
        return out, seen, visited

    def _unused_default(self, s, via, accessed):
        """Un prompt al que solo se llega por ser el valor por defecto de un campo que nadie lee."""
        cls = self.p.modules[via[0]].symbols.get(via[1]) if via else None
        if not isinstance(cls, ast.ClassDef):
            return False
        cm = self.p.modules[via[0]]
        fields = {st.target.id for st in cls.body if isinstance(st, ast.AnnAssign) and st.value is not None
                  and isinstance(st.target, ast.Name)
                  and any(self.p.resolve(cm, dotted(n)) == (self.p.modules[s[0]], s[1]) for n in ast.walk(st.value)
                          if isinstance(n, (ast.Name, ast.Attribute)))}
        return bool(fields) and not fields & accessed

    def finish(self):
        """Une cada agente con lo que alcanza su código, parando en la frontera de otros agentes."""
        # Lista de tools hecha en ejecución: se apuntan como «posibles» las que alcanza su fábrica.
        for m, call, expr in self.dynamic:
            for path, sym in self.p.reach(self.names_in(m, [expr])[0], stop=set(self.agent_symbols)):
                t = self.facts.get(f"tool:{path}:{sym}")
                if t:
                    self.attach(m, call, "may_use_tool", t)
                fm = self.p.modules[path]  # y las que la fábrica crea con `tool(X)`
                for n in fm.nodes:
                    if isinstance(n, ast.Call) and dotted(n.func) == "tool" and n.args and fm.scope_of(n) == sym:
                        t = self.tool(fm, n)
                        if t:
                            self.attach(m, call, "may_use_tool", t)
        by_scope: dict[tuple[str, str], list] = {}
        for m, node, kind, cid in self.attached:
            by_scope.setdefault((m.path, m.scope_of(node)), []).append((m, node, kind, cid))
        for comp, starts, exprs in self.pending:
            m = self.p.modules[comp.file]
            names, seen_exprs, _ = self.names_in(m, exprs)
            own = {s for s, a in self.agent_symbols.items() if a == comp.id}
            others = {s for s, a in self.agent_symbols.items() if a != comp.id}
            reached = self.p.reach(starts | names, stop=others)
            inside = {id(x) for e in exprs if e is not None for x in ast.walk(e)}
            inside |= {id(x) for a in m.nodes if id(a) in seen_exprs for x in ast.walk(a)}
            accessed = set().union(*(self.p.modules[f].attrs.get(sym, set()) for f, sym in reached))
            for s in reached:
                if self._unused_default(s, reached[s], accessed):
                    continue
                if s in others:
                    self.facts.link(comp.id, self.agent_symbols[s], "subagent", comp.file, comp.line)
                elif s not in own or s in starts:
                    for am, node, kind, cid in by_scope.get(s, ()):
                        self.facts.link(comp.id, cid, kind, am.path, node.lineno)
            near = {self.agent_nodes[i] for i in inside if i in self.agent_nodes} - {comp.id}
            for other in near:  # otro agente creado en una variable local de la misma función
                self.facts.link(comp.id, other, "subagent", comp.file, comp.line)
            for am, node, kind, cid in self.attached:
                if am is m and id(node) in inside and self.agent_nodes.get(id(node), comp.id) == comp.id:
                    self.facts.link(comp.id, cid, kind, am.path, node.lineno)
