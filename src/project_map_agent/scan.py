"""Orquesta el análisis: índice -> extractores -> datos generales del repo."""
from __future__ import annotations

import ast
import json
import re
import sys
import tomllib
from importlib.metadata import entry_points
from pathlib import Path

from .extractors.base import MODEL_CLASSES, PROMPT_NAME, Context, kwarg, short
from .extractors.claude_code import ClaudeCodeExtractor
from .extractors.langgraph import LangGraphExtractor
from .extractors.openai_agents import OpenAIAgentsExtractor
from .extractors.sdk import SdkExtractor
from .index import FUNCS, Project, dotted
from .model import Facts

SERVICES = {
    "HTTP externo": {"requests", "httpx", "aiohttp", "urllib3"},
    "Base de datos": {"sqlalchemy", "sqlite3", "psycopg", "psycopg2", "pyodbc", "pymysql", "asyncpg", "pymongo",
                      "redis", "supabase", "duckdb", "aiosqlite"},
    "Búsqueda y vectores": {"chromadb", "pinecone", "qdrant_client", "weaviate", "faiss", "elasticsearch",
                            "langchain_elasticsearch", "langchain_pinecone", "langchain_mongodb", "langchain_chroma",
                            "tavily", "langchain_tavily", "exa_py", "opensearchpy"},
    "Nube": {"boto3", "azure", "google"},
    "Mensajería y correo": {"slack_sdk", "twilio", "telegram", "smtplib", "discord"},
    "Sistema (procesos)": {"subprocess"},
    "MCP": {"mcp", "langchain_mcp_adapters", "fastmcp"},
}
TELEMETRY = {"langfuse", "langsmith", "opentelemetry", "phoenix", "mlflow", "wandb", "sentry_sdk",
             "prometheus_client", "openllmetry", "traceloop", "logfire", "helicone"}
# Frameworks de agentes que aún no tienen extractor: se avisa en vez de callar.
UNSUPPORTED = {"crewai": "CrewAI", "pydantic_ai": "PydanticAI", "autogen": "AutoGen", "autogen_agentchat": "AutoGen",
               "smolagents": "smolagents", "llama_index": "LlamaIndex", "semantic_kernel": "Semantic Kernel",
               "haystack": "Haystack", "agno": "Agno", "dspy": "DSPy", "strands": "Strands", "swarm": "Swarm",
               "claude_agent_sdk": "Claude Agent SDK", "litellm": "LiteLLM", "google.adk": "Google ADK", "google.genai": "Google GenAI"}
HTTP_VERBS = {"get", "post", "put", "delete", "patch", "websocket", "route"}


def extractors():
    """Los incluidos, más los que registren otros paquetes instalados."""
    found = {c.name: c for c in (LangGraphExtractor, OpenAIAgentsExtractor, SdkExtractor, ClaudeCodeExtractor)}
    for ep in entry_points(group="project_map_agent.extractors"):
        found.setdefault(ep.name, None)
        if found[ep.name] is None:
            found[ep.name] = ep.load()
    return [c() for c in found.values()]


def scan(root: Path, name: str | None = None) -> Facts:
    root = Path(root).resolve()
    project = Project(root)
    facts = Facts(repo=name or root.name)
    ctx = Context(project, facts)
    for path, line, err in project.errors:
        facts.unknown(path, line, f"No se ha podido leer ({err})."
                      + (f" Puede usar sintaxis más nueva que Python {sys.version_info[0]}.{sys.version_info[1]}, con el que se ha analizado." if err == "SyntaxError" else ""))
    _models(ctx)
    _prompts(ctx)
    for ex in extractors():
        ex.extract(ctx)
    ctx.finish()
    _tool_services(ctx)
    entries = _entries(ctx)
    _services_env_telemetry(ctx)
    _unreferenced(ctx, entries)
    facts.stats = {"python_files": len(project.modules) + len(project.errors),
                   "lines": sum(len(m.lines) for m in project.modules.values()),
                   "test_files": sum(m.is_test for m in project.modules.values()),
                   "unreadable": len(project.errors)}
    return facts


def _models(ctx):
    """Constructores de LangChain y funciones propias que los envuelven."""
    wrappers = set()
    pick = lambda c: kwarg(c, "model", "model_name", "azure_deployment", "deployment_name") or (c.args[0] if c.args else None)
    for m in ctx.code():
        for c in m.nodes:
            if not isinstance(c, ast.Call) or not MODEL_CLASSES.search(dotted(c.func)):
                continue
            expr, scope = pick(c), m.scope_of(c)
            fn = m.symbols.get(scope)
            params = {a.arg for a in fn.args.args + fn.args.kwonlyargs} if isinstance(fn, FUNCS) else set()
            origin = ctx.p.origin(m, c.func).split(".")[-1]
            if expr is None and kwarg(c, "configurable_fields") is not None:
                continue  # el modelo se fija luego con .with_config()
            from_param = False
            if isinstance(expr, ast.Name) and not ctx.p.text(m, expr):
                traced = ctx.names_in(m, [expr])[2]
                names = [n for e in traced for n in ast.walk(e)]
                known = any(isinstance(n, ast.Attribute) and "model" in n.attr and ctx._field_default(m, n.attr) for n in names)
                from_param = not known and any(isinstance(n, ast.Name) and n.id in params for n in names)
            if from_param:
                wrappers.add((m.path, scope))
            else:
                ctx.model(m, c, expr, "" if origin == "init_chat_model" else origin)
    for m in ctx.code():
        for c in m.nodes:
            if isinstance(c, ast.Call):
                if isinstance(c.func, ast.Attribute) and c.func.attr == "with_config" and c.args:
                    conf = c.args[0]
                    if isinstance(conf, ast.Name):
                        conf = (ctx.local_values(m, conf) or [conf])[0]
                    if isinstance(conf, ast.Dict):
                        for k, v in zip(conf.keys, conf.values):
                            if isinstance(k, ast.Constant) and k.value == "model":
                                ctx.model(m, c, v)
                hit = ctx.p.resolve(m, dotted(c.func))
                if hit and (hit[0].path, hit[1]) in wrappers:
                    ctx.model(m, c, pick(c) or (c.keywords[0].value if c.keywords else None))


def _prompts(ctx):
    for m in ctx.code():
        for sym, value in m.symbols.items():
            if PROMPT_NAME.search(sym) and isinstance(value, (ast.Constant, ast.JoinedStr, ast.BinOp, ast.Call)):
                ctx.prompt(m, value, _named(sym, value))
        for n in m.nodes:
            if isinstance(n, ast.Dict):
                d = {k.value: v for k, v in zip(n.keys, n.values) if isinstance(k, ast.Constant)}
                if ctx.p.text(m, d.get("role")) in {"system", "developer"} and "content" in d:
                    ctx.prompt(m, n, d["content"])
            elif isinstance(n, ast.Call) and dotted(n.func).split(".")[-1] == "SystemMessage":
                arg = kwarg(n, "content") or (n.args[0] if n.args else None)
                if arg is not None:
                    ctx.prompt(m, n, arg)


def _named(sym, value):
    return ast.copy_location(ast.Name(sym, ast.Load()), value)


def _tool_services(ctx):
    """Qué toca cada tool: se mira qué librerías alcanza la función que la implementa."""
    for t in ctx.facts.of("tool"):
        sym = t.detail.get("symbol")
        file = t.detail.get("impl_file") or t.file
        if not sym or file not in ctx.p.modules or not file.endswith(".py"):
            continue
        libs = set()
        for path, s in ctx.p.reach([(file, sym)], stop=set(ctx.agent_symbols)):
            libs |= ctx.p.modules[path].libs.get(s, set())
        t.detail["touches"] = sorted({cat for cat, names in SERVICES.items() if libs & names})


def _entries(ctx):
    p, facts, found = ctx.p, ctx.facts, []

    def entry(name, m, line, starts, kind):
        doc = (ast.get_docstring(m.tree) or "").strip().split("\n\n")[0] if kind == "script" else ""
        comp = facts.add("entry", name, m.path, line, type=kind, description=short(doc, 160))
        found.append((comp, m, set(starts)))

    imported = set().union(*_imports(p).values()) if p.modules else set()
    for m in ctx.code():
        if m.main_line:
            entry(f"python {m.path}", m, m.main_line, [(m.path, "<main>")], "script")
        elif m.path not in imported and _is_script(m):
            entry(f"python {m.path}", m, 1, [(m.path, "<module>")], "script")
        if "streamlit" in {b.split(".")[0] for b, _ in m.imports.values()} and "<module>" in m.libs \
                and "streamlit" in m.libs["<module>"]:
            entry(f"streamlit run {m.path}", m, 1, [(m.path, "<module>")], "web")
        for sym, fn in m.symbols.items():
            for d in fn.decorator_list if isinstance(fn, FUNCS) else ():
                if not isinstance(d, ast.Call) or not isinstance(d.func, ast.Attribute):
                    continue
                verb, route = d.func.attr, p.text(m, d.args[0]) if d.args else None
                if verb in HTTP_VERBS and (route or "").startswith("/"):
                    entry(f"{'HTTP' if verb == 'route' else verb.upper()} {route}", m, fn.lineno, [(m.path, sym)], "API")
                elif verb == "command":
                    entry(f"comando {route or sym}", m, fn.lineno, [(m.path, sym)], "CLI")
    for path in p.files("langgraph.json"):
        try:
            graphs = json.loads(path.read_text(encoding="utf-8")).get("graphs", {})
        except (ValueError, OSError, AttributeError):
            continue
        for name, target in graphs.items() if isinstance(graphs, dict) else ():
            target = target.get("path", "") if isinstance(target, dict) else str(target)
            file, _, sym = target.partition(":")
            rel = (path.parent / file).resolve()
            rel = rel.relative_to(p.root).as_posix() if rel.is_relative_to(p.root) else ""
            if rel in p.modules:
                node = p.modules[rel].symbols.get(sym)
                entry(f"langgraph.json: {name}", p.modules[rel], getattr(node, "lineno", 1), [(rel, sym)], "LangGraph")
    toml = p.root / "pyproject.toml"
    if toml.is_file():
        try:
            scripts = tomllib.loads(toml.read_text(encoding="utf-8")).get("project", {}).get("scripts", {})
        except (ValueError, OSError):
            scripts = {}
        for name, target in scripts.items():
            mod, _, sym = target.partition(":")
            m = p.module(mod)
            if m and sym in m.symbols:
                entry(f"comando {name}", m, m.symbols[sym].lineno, [(m.path, sym)], "CLI")

    llm = {(c.file, c.detail["symbol"]): c.id for c in facts.of("llm_call")}
    targets = {**llm, **ctx.agent_symbols}
    # Llamar a la función basta para ejecutar estos; un grafo o un Agent hay que lanzarlo.
    direct = set(llm) | {s for s, a in ctx.agent_symbols.items() if facts.get(a).detail["pattern"] in {"loop", "single"}}
    launched = _launches(ctx, set(targets))
    for comp, m, starts in found:
        reached = p.reach(starts, stop=set(targets))
        runs = {}  # componente -> camino hasta donde se ejecuta
        # langgraph.json lanza el grafo, sea el propio símbolo o lo que devuelva la función que lo monta
        platform = comp.detail["type"] == "LangGraph"
        built = platform and not starts & set(targets)
        for s in reached:
            if s in targets and (s in direct or (platform and (built or s in starts))):
                runs.setdefault(targets[s], _path(reached, s))
            for t in launched.get(s, ()):
                if t in targets:
                    runs.setdefault(targets[t], _path(reached, s) + [t[1]])
        for cid, path in runs.items():
            facts.link(comp.id, cid, "reaches", m.path, comp.line, " → ".join(dict.fromkeys(path)))
        for s in reached:
            if s in targets and targets[s] not in runs:
                facts.link(comp.id, targets[s], "mentions", m.path, comp.line)
    # Llamadas a LLM que hace un agente por debajo (p. ej. un nodo que usa el SDK)
    for agent, starts, exprs in ctx.pending:
        am = p.modules[agent.file]
        others = {s for s, a in ctx.agent_symbols.items() if a != agent.id}
        for s in p.reach(starts | ctx.names_in(am, exprs)[0], stop=others):
            if s in llm:
                facts.link(agent.id, llm[s], "reaches", agent.file, agent.line)
                for model in facts.out(llm[s], "uses_model"):
                    facts.link(agent.id, model.id, "uses_model", model.file, model.line)
    return found


RUN = {"invoke", "ainvoke", "stream", "astream", "astream_events", "stream_events", "batch", "abatch",
       "run", "arun", "run_sync", "run_streamed"}


def _launches(ctx, targets):
    """Dónde se ejecuta cada agente: {ámbito que contiene `x.invoke(...)` o `Runner.run(x)`: {símbolos}}."""
    out, runners = {}, set()

    def note(m, call, exprs):
        names = ctx.names_in(m, exprs)[0]
        hit = {s for s in ctx.p.reach(names, stop=targets) if s in targets} if names else set()
        if hit:
            out.setdefault((m.path, m.scope_of(call)), set()).update(hit)

    calls = [(m, c) for m in ctx.code() for c in m.nodes if isinstance(c, ast.Call)]
    for m, c in calls:
        if not isinstance(c.func, ast.Attribute) or c.func.attr not in RUN:
            continue
        exprs = [c.func.value, *c.args[:1], *[k.value for k in c.keywords if k.arg in {"agent", "starting_agent"}]]
        note(m, c, exprs)
        fn = m.symbols.get(m.scope_of(c))
        if isinstance(fn, FUNCS):  # def lanzar(agente): agente.invoke() -> cuenta quien llama a `lanzar(x)`
            params = {a.arg for a in fn.args.args + fn.args.kwonlyargs} - {"self", "cls"}
            if any(isinstance(e, ast.Name) and e.id in params for e in exprs):
                runners.add((m.path, m.scope_of(c)))
    for m, c in calls:
        hit = ctx.p.resolve(m, dotted(c.func))
        if hit and (hit[0].path, hit[1]) in runners:
            note(m, c, [*c.args, *[k.value for k in c.keywords]])
    return out


def _path(reached, s):
    path = []
    while s is not None:
        if not s[1].startswith("<") and not s[1].endswith("__init__"):
            path.append(s[1])
        s = reached[s]
    return path[::-1]


def _services_env_telemetry(ctx):
    services, env, telemetry, unsupported = {}, {}, {}, {}
    for m in ctx.code():
        for n in m.nodes:
            libs = [a.name for a in n.names] if isinstance(n, ast.Import) else \
                [n.module or ""] if isinstance(n, ast.ImportFrom) and not n.level else []
            for full in libs:
                for key, label in UNSUPPORTED.items():
                    if (full == key or full.startswith(key + ".")) and not ctx.p.module(full):
                        unsupported.setdefault(label, (m.path, n.lineno))
            for lib in (x.split(".")[0] for x in libs):
                for cat, names in SERVICES.items():
                    if lib in names:
                        services.setdefault((cat, lib), (m.path, n.lineno))
                if lib in TELEMETRY:
                    telemetry.setdefault(lib, (m.path, n.lineno))
            name = None
            if isinstance(n, ast.Call) and dotted(n.func).endswith(("getenv", "environ.get")) and n.args:
                name = ctx.p.text(m, n.args[0])
            elif isinstance(n, ast.Subscript) and dotted(n.value).endswith("environ"):
                name = ctx.p.text(m, n.slice)
            if name:
                env.setdefault(name, (m.path, n.lineno))
                if re.match(r"(LANGSMITH|LANGCHAIN)_TRACING", name):
                    telemetry.setdefault("langsmith", (m.path, n.lineno))
    for label, (f, ln) in unsupported.items():
        ctx.facts.unknown(f, ln, f"El repo usa {label}, que esta versión no reconoce: sus agentes no aparecen en el informe.")
    ctx.facts.services += [{"category": c, "library": lib, "file": f, "line": ln}
                          for (c, lib), (f, ln) in sorted(services.items())]
    ctx.facts.env_vars = [{"name": k, "file": f, "line": ln} for k, (f, ln) in sorted(env.items())]
    for lib, (f, ln) in telemetry.items():
        ctx.facts.add("telemetry", lib, f, ln, key=lib)


def _imports(p):
    """Qué archivos del proyecto importa cada archivo."""
    graph = {}
    for m in p.modules.values():
        found = (p.module(name) for base, attr in m.imports.values()
                 for name in filter(None, (f"{base}.{attr}" if attr else None, base)))
        graph[m.path] = {t.path for t in found if t}
    return graph


def _is_script(m):
    """Archivo sin `__main__` pensado para lanzarse: hace cosas al cargarse o su cabecera dice cómo usarlo."""
    if "python" in (doc := ast.get_docstring(m.tree) or "") and Path(m.path).name in doc:
        return True
    return any(isinstance(st, (ast.For, ast.While)) or isinstance(st, ast.Expr) and isinstance(st.value, ast.Call)
               and dotted(st.value.func).split(".")[-1] in {"main", "run", "print", "exit"} for st in m.tree.body)


def _unreferenced(ctx, entries):
    """Módulos a los que no se llega desde ninguna entrada siguiendo imports."""
    named = {s for c in ctx.facts.components for s in c.detail.get("scripts") or ()}  # los nombra un agente o un hook
    if not entries and not named:
        return
    p = ctx.p
    graph = _imports(p)
    seen, todo = set(), [m.path for _, m, _ in entries] + sorted(named)
    while todo:
        cur = todo.pop()
        if cur not in seen:
            seen.add(cur)
            todo += graph[cur]
    for m in ctx.code():
        if m.path not in seen and Path(m.path).name not in {"__init__.py", "setup.py"} and m.symbols:
            doc = ast.get_docstring(m.tree)
            ctx.facts.unreferenced.append({"file": m.path, "line": 1, "description": short(doc, 160)})
