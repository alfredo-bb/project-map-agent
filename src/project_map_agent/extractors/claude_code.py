"""Claude Code: agentes, comandos y skills en Markdown, hooks, servidores MCP y scripts que lanzan `claude`."""
from __future__ import annotations

import ast
import json
import re
from pathlib import Path, PurePosixPath

from ..index import FUNCS, dotted
from .base import Context, redact, short

AGENT_DIRS = {"agents", "agentes", "subagents", "subagentes"}
TOUCHES = {"Bash": "Sistema (procesos)", "PowerShell": "Sistema (procesos)", "WebFetch": "HTTP externo", "WebSearch": "HTTP externo",
           "Write": "Archivos", "Edit": "Archivos", "MultiEdit": "Archivos", "NotebookEdit": "Archivos", "Read": "Archivos",
           "Grep": "Archivos", "Glob": "Archivos"}
CLIS = {"claude": "Claude Code", "codex": "Codex", "gemini": "Gemini CLI"}
HOSTS = {"api.openai.com": "OpenAI", "api.anthropic.com": "Anthropic", "generativelanguage.googleapis.com": "Gemini",
         "api.groq.com": "Groq", "openrouter.ai": "OpenRouter", "api.mistral.ai": "Mistral", "api.deepseek.com": "DeepSeek",
         "localhost:11434": "Ollama", "127.0.0.1:11434": "Ollama"}


def frontmatter(text: str):
    """(campos, cuerpo, línea del cuerpo). Lee solo el YAML sencillo que usan estos archivos."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}, text, 1
    end = next((i for i, ln in enumerate(lines[1:], 1) if ln.strip() == "---"), None)
    if end is None:
        return {}, text, 1
    data, key = {}, None
    for ln in lines[1:end]:
        m = re.match(r"([\w-]+):\s*(.*)$", ln)
        if m:
            key, value = m[1].lower(), m[2].strip()
            data[key] = "" if value in {"|", ">", "|-", ">-", "|+", ">+"} else value.strip("\"'")
        elif key and ln.strip():
            item = ln.strip()
            data[key] += (", " + item[2:].strip("\"' ")) if item.startswith("- ") else " " + item
    return {k: v.strip(" ,") for k, v in data.items()}, "\n".join(lines[end + 1:]), end + 2


def split_tools(value: str):
    """`Read, Bash(git:*)` -> [Read, Bash]: se quitan los permisos entre paréntesis."""
    value = re.sub(r"\([^)]*\)", "", value.strip("[]"))
    return list(dict.fromkeys(t.strip("\"' ") for t in re.split(r"[,\s]+", value) if t.strip("\"' ")))


def names_agent(text: str, name: str, team: tuple = ()) -> int | None:
    """Línea (desde 0) donde el texto nombra a ese agente, o None.

    `lector_docs` cuenta en cualquier sitio. Un nombre que también es palabra corriente («datos»,
    «riesgo») solo cuenta si va marcado: `datos`, **datos**, @datos, «agente datos», → datos, datos.md,
    o en una lista junto a otro agente del equipo (`team`) de nombre inconfundible.
    """
    if name.lower().replace("_", "-") not in text.lower().replace("_", "-"):
        return None  # lo normal en un equipo grande: se evita pasar las expresiones
    n = r"[-_]".join(map(re.escape, re.split(r"[-_]", name)))
    word = rf"(?<![\w/.-]){n}(?![\w/-])(?!\.(?!md\b)\w)"
    if re.search(r"[-_]", name):
        patterns = [word]
    else:
        patterns = [rf"`{word}`", rf"\*\*{word}\*\*", rf"\"{word}\"|«{word}»|\[{word}\]", rf"@{word}", rf"(?:sub)?agent[es]{{0,2}}\s+(?:de\s+)?{word}", rf"(?<![\w-]){n}\.md\b",
                    rf"(?:→|->|=>)\s*{word}", rf"{word}\s*(?:→|->|=>)",
                    rf"(?:sub)?agent[es]{{1,2}}\b[^\n.]{{0,200}}?(?:[,:(]|\by\b|\band\b)\s*{word}(?=\s*(?:[,).;]|y\b|and\b|$))"]
        # solo los compañeros que el texto nombra de verdad: con cientos de agentes la lista sería enorme
        low = text.lower()
        near = "|".join(re.escape(t) for t in team if re.search(r"[-_]", t) and t.lower() in low)
        if near:
            sep = r"[`*]{0,2}\s*(?:,|/|\by\b|\be\b|\band\b)\s*(?:y\s+|and\s+)?"
            patterns += [rf"(?<![\w-])(?:{near}){sep}{word}", rf"{word}{sep}[`*]{{0,2}}(?:{near})(?![\w-])"]
    for p in patterns:
        for m in re.finditer(p, text, re.I | re.M):
            before = text[max(0, m.start() - 14):m.start()]
            if not re.search(r"(?i)skills?\W*$", before) and not m.group(0).lower().startswith("/"):
                return text.count("\n", 0, m.end())
    return None


class ClaudeCodeExtractor:
    name = "claude_code"

    def extract(self, ctx: Context):
        self.scripts = {}
        for path in ctx.p.modules:
            self.scripts.setdefault(PurePosixPath(path).name, []).append(path)
        agents, commands, self.bodies = [], [], {}
        for path in ctx.p.files(".md"):
            rel = path.relative_to(ctx.p.root).as_posix()
            parts = PurePosixPath(rel).parts
            if "worktrees" in parts:  # copias de trabajo de Claude Code
                continue
            is_agent = AGENT_DIRS & {x.lower() for x in parts[:-1]}
            is_command = "commands" in parts[:-1] and (".claude" in parts or "plugins" in parts)
            is_skill = path.name == "SKILL.md"
            try:
                meta, body, line = frontmatter(path.read_text(encoding="utf-8-sig", errors="replace"))
            except OSError:
                continue
            # fuera de una carpeta agents/ se exige la cabecera completa de un agente
            is_agent = is_agent or (meta.get("name") and meta.get("description") and (meta.get("tools") or meta.get("model")))
            if not (is_agent or is_command or is_skill):
                continue
            if is_skill or is_command:
                commands.append((rel, "skill" if is_skill else "comando", meta, body, line))
            elif (meta.get("name") and meta.get("description")) or ".claude" in parts and path.stem.lower() != "readme":
                agents.append((self._agent(ctx, rel, path.stem, meta, body, line), ".claude" in parts))
        self._entries(ctx, agents, commands)
        self._settings(ctx)
        self._launchers(ctx)

    def _agent(self, ctx, rel, stem, meta, body, line):
        f = ctx.facts
        listed = split_tools(meta.get("tools", ""))
        folders = PurePosixPath(rel).parts[:-1]
        base = max((i for i, x in enumerate(folders) if x.lower() in AGENT_DIRS), default=len(folders) - 2)
        a = f.add("agent", meta.get("name") or stem, rel, 1, group="/".join(folders[base + 1:]), framework="Claude Code", pattern="claude_code",
                  description=short(meta.get("description"), 400), scripts=self._scripts_in(body),
                  inherits=not listed or "*" in listed)
        for t in listed:
            if t == "*":
                continue
            f.link(a.id, self._tool(ctx, t, rel).id, "uses_tool", rel, 1)
        self.bodies[a.id] = (body, line, meta.get("description", ""))
        model = meta.get("model", "")
        if model and model != "inherit":
            f.link(a.id, f.add("model", model, rel, 1, key=f"claude:{model}", source="literal").id, "uses_model", rel, 1)
        if body.strip():
            p = f.add("prompt", f"{a.name} (instrucciones)", rel, line, excerpt=short(body, 420), chars=len(body))
            f.link(a.id, p.id, "uses_prompt", rel, line)
        return a

    def _scripts_in(self, text):
        """Scripts del repo que nombra el texto, para saber qué código usa cada agente."""
        found = []
        for name in dict.fromkeys(re.findall(r"[\w./\\-]+\.py\b", text)):
            hits = self.scripts.get(name.replace("\\", "/").rsplit("/", 1)[-1], [])
            exact = [h for h in hits if h.endswith(name.replace("\\", "/").lstrip("./"))]
            found += [h for h in (exact or hits)[:1] if h not in found]
        return found

    def _entries(self, ctx, agents, commands):
        f, skills = ctx.facts, []
        for rel, kind, meta, body, line in commands:
            folder = PurePosixPath(rel).parent
            name = meta.get("name") or (folder.name if kind == "skill" else PurePosixPath(rel).stem)
            scripts = self._scripts_in(body)
            if kind == "skill":  # los scripts que van dentro de la carpeta de la skill son suyos
                scripts += [p for p in ctx.p.modules if p.startswith(f"{folder}/") and p not in scripts]
            c = f.add("skill", name, rel, 1, type=kind, description=short(meta.get("description"), 400), scripts=scripts,
                      forked=meta.get("context", "") == "fork")
            for t in split_tools(meta.get("allowed-tools", "")):
                if t != "*":
                    f.link(c.id, self._tool(ctx, t, rel).id, "uses_tool", rel, 1)
            if body.strip():
                p = f.add("prompt", f"{name} (instrucciones)", rel, line, excerpt=short(body, 420), chars=len(body))
                f.link(c.id, p.id, "uses_prompt", rel, line)
            skills.append((c, ".claude" in PurePosixPath(rel).parts, body))
        team = tuple(a.name for a, _ in agents)
        for a, _ in agents:
            body, line, about = self.bodies[a.id]
            for b, _ in agents:
                if a is b or a.name == b.name:
                    continue
                at = names_agent(body, b.name, team)
                if at is not None or names_agent(about, b.name, team) is not None:
                    f.link(a.id, b.id, "names", a.file, line + at if at is not None else 1)
        for c, _, body in skills:
            for a, _ in agents:
                if names_agent(body, a.name, team) is not None:
                    f.link(c.id, a.id, "reaches", c.file, 1)
            for other, _, _ in skills:
                if other is not c and self._names(body, other.name, r"skills?|/"):
                    f.link(c.id, other.id, "uses_skill", c.file, 1)
        live = [a for a, inside in agents if inside] + [c for c, inside, _ in skills if inside]
        if live:
            root = next((x for x in ("CLAUDE.md", ".claude/CLAUDE.md") if (ctx.p.root / x).is_file()), live[0].file)
            e = f.add("entry", "Claude Code en esta carpeta", root, 1, key="claude:session", type="Claude Code")
            for c in live:
                f.link(e.id, c.id, "reaches", c.file, 1)

    @staticmethod
    def _names(text, name, intro):
        """¿El texto nombra a esta skill? Tiene que presentarla: «la skill datos» o /datos."""
        if name.lower() not in text.lower():
            return False
        loose = rf"(?:{intro})[\s`\"'«:*]{{0,4}}"
        return re.search(rf"(?i){loose}(?<![\w-]){re.escape(name)}(?![\w-])", text) is not None

    def _tool(self, ctx, t, rel):
        mcp = t.startswith("mcp__")
        return ctx.facts.add("tool", t, rel, 1, key=f"claude:{t}", description="Tool de un servidor MCP" if mcp else "Tool de Claude Code",
                             touches=["MCP"] if mcp else [TOUCHES[t]] if t in TOUCHES else [])

    def _settings(self, ctx):
        f = ctx.facts
        for path in ctx.p.files("settings.json"):
            if path.parent.name == ".claude":
                hooks = self._json(path).get("hooks")
                rel = path.relative_to(ctx.p.root).as_posix()
                for event, groups in hooks.items() if isinstance(hooks, dict) else ():
                    for g in groups if isinstance(groups, list) else ():
                        for hk in (g.get("hooks") or []) if isinstance(g, dict) else ():
                            cmd = str(hk.get("command", "")) if isinstance(hk, dict) else ""
                            if cmd:
                                f.add("entry", f"hook {event}: {short(cmd, 60)}", rel, 1, type="hook", scripts=self._scripts_in(cmd))
        for path in ctx.p.files(".mcp.json"):
            servers = self._json(path).get("mcpServers")
            for name in servers if isinstance(servers, dict) else ():
                f.services.append({"category": "Servidor MCP", "library": redact(str(name)),
                                   "file": path.relative_to(ctx.p.root).as_posix(), "line": 1})

    @staticmethod
    def _json(path: Path) -> dict:
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def _launchers(self, ctx):
        """Código Python que lanza un agente de terminal: subprocess.run(["claude", "-p", ...])."""
        for m in ctx.code():
            for n in m.nodes:
                if isinstance(n, ast.Constant) and isinstance(n.value, str):
                    for host, who in HOSTS.items():
                        if host in n.value and "\n" not in n.value.strip():
                            ctx.facts.unknown(m.path, n.lineno, f"Usa la dirección de la API de {who} sin pasar por su SDK: "
                                                                "esas llamadas no se analizan.")
                first, rest = None, []
                if isinstance(n, ast.List) and n.elts:
                    first, rest = n.elts[0], n.elts[1:]
                elif isinstance(n, ast.Call) and dotted(n.func).split(".")[-1] in {
                        "create_subprocess_exec", "create_subprocess_shell", "run", "Popen", "call", "check_output", "check_call", "system"} and n.args:
                    first, rest = n.args[0], n.args[1:]
                if first is None or isinstance(first, ast.List):
                    continue
                cli = self._cli(ctx, m, first)
                if not cli or isinstance(n, ast.List) and not any((ctx.p.text(m, e) or "").startswith("-") for e in rest):
                    continue
                scope = m.scope_of(n)
                name = scope if isinstance(m.symbols.get(scope), FUNCS) else PurePosixPath(m.path).name
                c = ctx.facts.add("llm_call", name, m.path, n.lineno, provider=f"lanza {CLIS[cli]} por terminal", symbol=scope)
                flags = [ctx.p.text(m, e) for e in rest]
                if "--model" in flags[:-1]:
                    model = ctx.model(m, n, rest[flags.index("--model") + 1], CLIS[cli])
                    ctx.facts.link(c.id, model.id, "uses_model", m.path, n.lineno)

    def _cli(self, ctx, m, expr):
        """`claude`, `C:/x/claude.cmd` o una variable que venga de shutil.which("claude")."""
        exprs = [expr, *(ctx.local_values(m, expr) if isinstance(expr, ast.Name) else [])]
        hit = ctx.p.symbol(m, dotted(expr)) if dotted(expr) else None
        if hit and isinstance(hit[2], ast.expr):
            exprs.append(hit[2])
        for e in exprs:
            for x in ast.walk(e) if isinstance(e, (ast.BoolOp, ast.IfExp, ast.Call)) else [e]:
                text = ctx.p.text(m, x)
                if text and text.strip():
                    word = re.split(r"[\\/]", text.strip().split(" ")[0])[-1].lower()
                    if re.sub(r"\.(cmd|exe|ps1|bat)$", "", word) in CLIS:
                        return re.sub(r"\.(cmd|exe|ps1|bat)$", "", word)
        return None
