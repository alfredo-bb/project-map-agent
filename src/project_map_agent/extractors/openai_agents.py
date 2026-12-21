"""SDK de Agentes de OpenAI (`from agents import Agent`): agentes, tools y traspasos."""
from __future__ import annotations

import ast

from ..index import FUNCS, dotted
from .base import Context, kwarg


class OpenAIAgentsExtractor:
    name = "openai_agents"

    def extract(self, ctx: Context):
        for m in ctx.code():
            for c in m.nodes:
                if not isinstance(c, ast.Call):
                    continue
                fn = c.func.value if isinstance(c.func, ast.Subscript) else c.func  # Agent[Contexto](...)
                # `agents` es un nombre corriente: si el repo tiene un módulo así, manda el suyo.
                if ctx.p.origin(m, fn) not in {"agents.Agent", "agents.SandboxAgent"}:
                    continue
                own = ctx.p.resolve(m, dotted(fn))
                if own and "src/agents/" not in f"/{own[0].path}":  # salvo en el repo del propio SDK
                    continue
                tools, model = kwarg(c, "tools"), kwarg(c, "model")
                if tools is not None:
                    ctx.attach_tools(m, c, tools)
                if model is not None:
                    ctx.model(m, c, model)
                prompt = kwarg(c, "instructions")
                if prompt is not None:
                    ctx.prompt(m, c, prompt)
                scope = m.scope_of(c)
                target = next((t.id for a in m.nodes if isinstance(a, ast.Assign) and a.value is c
                               for t in a.targets if isinstance(t, ast.Name)), "")
                name = ctx.p.text(m, kwarg(c, "name") or (c.args[0] if c.args else None)) or target or scope
                top = isinstance(m.symbols.get(scope), FUNCS)
                symbols = [scope] if top else [target] if target in m.symbols else []
                # Los traspasos salen solos: `handoffs=[otro]` referencia el símbolo de otro agente.
                more = [n.args[0] for n in m.nodes if target and isinstance(n, ast.Call) and n.args
                        and dotted(n.func) in {f"{target}.handoffs.append", f"{target}.handoffs.extend"}]
                more += [a.value for a in m.nodes if target and isinstance(a, ast.Assign)
                         and any(dotted(t) == f"{target}.handoffs" for t in a.targets)]
                ctx.agent(m, name, c, "SDK de Agentes de OpenAI", [], [c, *more], symbols, pattern="agents_sdk")
