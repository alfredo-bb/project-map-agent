"""Llamadas directas a los SDK de OpenAI y Anthropic (y compatibles)."""
from __future__ import annotations

import ast

from ..index import FUNCS, dotted
from .base import Context, kwarg

ENDPOINTS = {f"{base}.{verb}": provider
             for base, provider in (("chat.completions", "OpenAI o compatible"), ("responses", "OpenAI o compatible"),
                                    ("messages", "Anthropic"))
             for verb in ("create", "parse", "stream")}


class SdkExtractor:
    name = "sdk"

    def extract(self, ctx: Context):
        for m in ctx.code():
            uses_sdk = any(b.split(".")[0] in {"openai", "anthropic"} for b, _ in m.imports.values())
            per_scope = {}
            for c in m.nodes:
                if not isinstance(c, ast.Call) or not isinstance(c.func, ast.Attribute):
                    continue
                chain, e = [], c.func
                while isinstance(e, ast.Attribute):
                    chain.append(e.attr)
                    e = e.value
                path = ".".join(reversed(chain))
                provider = next((p for k, p in ENDPOINTS.items() if path == k or path.endswith("." + k)), None)
                # `messages.create` también existe en otros SDK (Twilio): se exige model= o import conocido.
                if provider and (kwarg(c, "model") is not None or (uses_sdk and any(k.arg is None for k in c.keywords))):
                    per_scope.setdefault(m.scope_of(c), []).append((c, provider))
            for scope, calls in per_scope.items():
                self._scope(ctx, m, scope, calls)

    def _scope(self, ctx, m, scope, calls):
        with_tools = []
        for c, provider in calls:
            ctx.model(m, c, kwarg(c, "model"), provider)
            tools = kwarg(c, "tools")
            if tools is not None:
                ctx.attach_tools(m, c, tools)
                with_tools.append(c)
            elif any(k.arg is None for k in c.keywords):
                ctx.facts.unknown(m.path, c.lineno, "Llamada a un LLM con `**parámetros`: puede llevar tools y ser un agente, "
                                                    "pero no se ve en el código.")
            for prompt in (kwarg(c, "system"), kwarg(c, "instructions")):
                if prompt is not None:
                    ctx.prompt(m, c, prompt)
        fn = m.symbols.get(scope)
        is_fn = isinstance(fn, FUNCS)
        name = scope if is_fn else calls[0][0].func.attr if scope.startswith("<") else scope
        if with_tools:
            c = with_tools[0]
            loop = is_fn and any(isinstance(x, (ast.While, ast.For, ast.AsyncFor)) and any(y is c for y in ast.walk(x))
                                 for x in ast.walk(fn))
            starts = [(m.path, scope)] if is_fn else []
            ctx.agent(m, name, c, f"SDK de {calls[0][1]}", starts, [] if is_fn else [c], [scope] if is_fn else [],
                      pattern="loop" if loop else "single")
        else:
            c, provider = calls[0]
            comp = ctx.facts.add("llm_call", name, m.path, c.lineno, provider=provider, calls=len(calls), symbol=scope)
            for am, node, kind, cid in ctx.attached:
                if am is m and any(node is x for x, _ in calls):
                    ctx.facts.link(comp.id, cid, kind, m.path, node.lineno)
