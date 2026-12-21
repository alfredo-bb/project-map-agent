"""LangGraph / LangChain: StateGraph, agentes prefabricados, ToolNode y bind_tools."""
from __future__ import annotations

import ast

from ..index import FUNCS, dotted
from .base import Context, kwarg

PREBUILT = {"create_react_agent", "create_agent", "create_tool_calling_agent",
            "create_openai_tools_agent", "create_deep_agent"}
START, END = "__start__", "__end__"


class LangGraphExtractor:
    name = "langgraph"

    def extract(self, ctx: Context):
        for m in ctx.code():
            calls = sorted((n for n in m.nodes if isinstance(n, ast.Call)),
                           key=lambda n: (n.end_lineno, n.end_col_offset))
            self._tools(ctx, m, calls)
            self._prebuilt(ctx, m, calls)
            self._graphs(ctx, m, calls)

    def _tools(self, ctx, m, calls):
        for c in calls:
            attr = dotted(c.func).split(".")[-1] or (c.func.attr if isinstance(c.func, ast.Attribute) else "")
            if attr in {"bind_tools", "ToolNode"}:
                arg = c.args[0] if c.args else kwarg(c, "tools")
                if arg is not None:
                    ctx.attach_tools(m, c, arg)
        for sym, node in m.symbols.items():
            if isinstance(node, FUNCS) and any(
                    dotted(d.func if isinstance(d, ast.Call) else d).split(".")[-1] in {"tool", "function_tool"}
                    for d in node.decorator_list):
                ctx.function_tool(m, sym, node)

    def _prebuilt(self, ctx, m, calls):
        for c in calls:
            fn = dotted(c.func)
            if fn.split(".")[-1] not in PREBUILT:
                continue
            if not ctx.p.origin(m, c.func).startswith(("langgraph", "langchain", "deepagents")):
                continue
            arg = lambda i, *names: kwarg(c, *names) or (c.args[i] if len(c.args) > i else None)
            tools, model = arg(1, "tools"), arg(0, "model", "llm")
            prompt = arg(2, "prompt", "system_prompt", "state_modifier", "instructions")
            if tools is not None:
                ctx.attach_tools(m, c, tools)
            if ctx.p.text(m, model):
                ctx.model(m, c, model)
            if prompt is not None:
                ctx.prompt(m, c, prompt)
            scope = m.scope_of(c)
            target = next((t.id for a in m.nodes if isinstance(a, ast.Assign) and a.value is c
                           for t in a.targets if isinstance(t, ast.Name)), "")
            name = ctx.p.text(m, kwarg(c, "name")) or target or scope
            symbols = [scope] if not scope.startswith("<") else [target] if target else []
            ctx.agent(m, name, c, "LangChain/LangGraph prefabricado", [], [c], symbols, pattern="prebuilt")

    # ---------- StateGraph ----------
    def _graphs(self, ctx, m, calls):
        p = ctx.p
        builders = {}  # (ámbito, variable) o id(llamada) -> llamada StateGraph
        for c in calls:
            if dotted(c.func).split(".")[-1] in {"StateGraph", "MessageGraph"}:
                builders[id(c)] = c
        if not builders:
            return
        assigns = [(a, a.targets if isinstance(a, ast.Assign) else [a.target]) for a in m.nodes
                   if isinstance(a, (ast.Assign, ast.AnnAssign)) and a.value is not None]
        assigns.sort(key=lambda a: a[0].lineno)
        variables: dict[tuple[str, str], int] = {}

        def owner(expr):
            """El StateGraph del que cuelga una cadena `x.add_node(..).add_edge(..)`."""
            while True:
                if id(expr) in builders:
                    return id(expr)
                if isinstance(expr, ast.Call) and isinstance(expr.func, ast.Attribute):
                    expr = expr.func.value
                elif isinstance(expr, ast.Name):
                    scope = m.scope_of(expr)
                    for key in ((scope, expr.id), (expr.id, expr.id), ("<module>", expr.id)):
                        if key in variables:
                            return variables[key]
                    return None
                else:
                    return None

        human = {}
        for a, targets in assigns:
            root = owner(a.value)
            for t in targets:
                if isinstance(t, ast.Name) and root:
                    variables[(m.scope_of(a), t.id)] = root
                elif isinstance(t, ast.Attribute) and t.attr == "name" and owner(t.value):
                    human[owner(t.value)] = p.text(m, a.value)

        for gid, g in builders.items():
            names = [v for (_, v), r in variables.items() if r == gid]
            scope = m.scope_of(g)
            inside_fn = isinstance(m.symbols.get(scope), FUNCS)
            mine = [c for c in calls if isinstance(c.func, ast.Attribute) and owner(c.func.value) == gid]
            for c in mine:
                if c.func.attr == "compile":
                    human[gid] = p.text(m, kwarg(c, "name")) or human.get(gid)
            name = human.get(gid) or (scope if inside_fn else names[-1] if names else "grafo")
            if name in {"graph", "app", "agent", "workflow", "builder", "grafo"}:
                parts = [x for x in m.path[:-3].split("/") if x not in {"src", "graph", "agent", "app"}]
                name = f"{parts[-1]}.{name}" if parts else name
            symbols = [scope] if inside_fn else names
            nodes, exprs, edges = self._nodes_and_edges(ctx, m, mine)
            agent = ctx.agent(m, name, g, "LangGraph", [], exprs, symbols, pattern="graph", variable=names[-1] if names else "")
            for n, (node, call) in nodes.items():
                comp = ctx.facts.add("node", n, m.path, call.lineno, key=f"{agent.id}:{n}", **self._node_detail(ctx, m, node))
                ctx.facts.link(agent.id, comp.id, "contains", m.path, call.lineno)
            for src, dst, line, label in edges:
                known = {*nodes, START, END}
                if src in known and dst in known:
                    ctx.facts.link(f"node:{agent.id}:{src}", f"node:{agent.id}:{dst}", "flow", m.path, line, label)

    def _node_detail(self, ctx, m, expr):
        hit = ctx.p.symbol(m, dotted(expr)) if dotted(expr) else None
        if hit and isinstance(hit[2], FUNCS):
            doc = (ast.get_docstring(hit[2]) or "").strip().split("\n\n")[0]
            return {"function": hit[1], "defined_at": f"{hit[0].path}:{hit[2].lineno}", "description": " ".join(doc.split())}
        if isinstance(expr, ast.Call) and dotted(expr.func).endswith("ToolNode"):
            return {"function": "ToolNode", "description": "Ejecuta las tools que pide el modelo."}
        return {"function": dotted(expr) or "expresión"}

    def _nodes_and_edges(self, ctx, m, calls):
        p = ctx.p
        nodes, exprs, edges = {}, [], []

        def label(e):
            d = dotted(e).split(".")[-1]
            return START if d == "START" else END if d == "END" else p.text(m, e)

        def many(e):
            return [label(x) for x in e.elts] if isinstance(e, (ast.List, ast.Tuple)) else [label(e)]

        for c in calls:
            a, attr = c.args, c.func.attr
            if attr == "add_node" and (a or c.keywords):
                first = a[0] if a else kwarg(c, "node")
                fn = a[1] if len(a) > 1 else kwarg(c, "action") or first
                name = p.text(m, first) or dotted(first).split(".")[-1] or f"nodo_{c.lineno}"
                nodes[name] = (fn, c)
                exprs.append(fn)
            elif attr == "add_sequence" and a and isinstance(a[0], (ast.List, ast.Tuple)):
                prev = None
                for e in a[0].elts:
                    fn = e.elts[1] if isinstance(e, ast.Tuple) else e
                    name = label(e.elts[0]) if isinstance(e, ast.Tuple) else dotted(e).split(".")[-1]
                    nodes[name] = (fn, c)
                    exprs.append(fn)
                    if prev:
                        edges.append((prev, name, c.lineno, ""))
                    prev = name
            elif attr == "add_edge" and len(a) > 1:
                edges += [(s, d, c.lineno, "") for s in many(a[0]) for d in many(a[1])]
            elif attr in {"set_entry_point", "set_conditional_entry_point"} and a and attr == "set_entry_point":
                edges.append((START, label(a[0]), c.lineno, ""))
            elif attr == "set_finish_point" and a:
                edges.append((label(a[0]), END, c.lineno, ""))
            elif attr in {"add_conditional_edges", "set_conditional_entry_point"}:
                if attr == "set_conditional_entry_point":
                    a = [ast.Name("START", ast.Load()), *a]
                if len(a) < 2:
                    continue
                exprs.append(a[1])
                mapping = a[2] if len(a) > 2 else kwarg(c, "path_map")
                router = dotted(a[1]).split(".")[-1] or "condición"
                if isinstance(mapping, ast.Dict):
                    targets = [(label(v), f"{router}: {p.text(m, k) or ast.unparse(k)}") for k, v in zip(mapping.keys, mapping.values) if k]
                elif isinstance(mapping, (ast.List, ast.Tuple)):
                    targets = [(t, router) for t in many(mapping)]
                elif router == "tools_condition":
                    targets = [("tools", router), (END, router)]
                else:
                    targets = [(t, router) for t in self._destinations(ctx, m, a[1], router=True)]
                    if not targets:
                        ctx.facts.unknown(m.path, c.lineno, f"No se ha podido saber a qué nodos lleva `{router}`.")
                edges += [(label(a[0]), t, c.lineno, lb) for t, lb in targets]
        for name, (fn, c) in nodes.items():  # Command(goto=...) dentro de cada nodo
            edges += [(name, t, c.lineno, "Command") for t in self._destinations(ctx, m, fn, router=False)]
        return nodes, exprs, edges

    def _destinations(self, ctx, m, expr, router):
        """Destinos declarados en la anotación `Literal[...]` o devueltos en el cuerpo."""
        hit = ctx.p.symbol(m, dotted(expr)) if dotted(expr) else None
        if not hit or not isinstance(hit[2], FUNCS):
            return []
        fm, _, fn = hit
        found = []

        def add(e):
            if isinstance(e, (ast.List, ast.Tuple)):
                for x in e.elts:
                    add(x)
            elif isinstance(e, ast.ListComp):
                add(e.elt)
            elif isinstance(e, ast.IfExp):
                add(e.body)
                add(e.orelse)
            elif isinstance(e, ast.Call) and dotted(e.func).endswith("Send") and e.args:
                add(e.args[0])
            elif e is not None:
                v = END if dotted(e).split(".")[-1] == "END" else ctx.p.text(fm, e)
                if v and v not in found:
                    found.append(v)

        annotated = router or (fn.returns is not None and "Command" in ast.dump(fn.returns))
        for n in ast.walk(fn.returns) if fn.returns and annotated else ():
            if isinstance(n, ast.Subscript) and dotted(n.value).endswith("Literal"):
                add(n.slice)
        if not found:
            for n in ast.walk(fn):
                if router and isinstance(n, ast.Return):
                    add(n.value)
                elif isinstance(n, ast.Call) and dotted(n.func).endswith("Command"):
                    add(kwarg(n, "goto"))
        return found
