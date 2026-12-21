"""Índice del proyecto: archivos, símbolos, imports y quién referencia a quién.

Solo se parsea (`ast`). Nunca se importa ni se ejecuta código del repo analizado.
"""
from __future__ import annotations

import ast
import os
import warnings
from dataclasses import dataclass, field
from pathlib import Path

SKIP = {".git", ".hg", "node_modules", "venv", ".venv", "env", "__pycache__", "build", "dist",
        "site-packages", ".tox", ".mypy_cache", ".pytest_cache", ".eggs"}
MAX_BYTES = 1_000_000
FUNCS = (ast.FunctionDef, ast.AsyncFunctionDef)


def dotted(expr) -> str:
    """`a.b.c` para una cadena de atributos; '' si no lo es."""
    parts = []
    while isinstance(expr, ast.Attribute):
        parts.append(expr.attr)
        expr = expr.value
    if isinstance(expr, ast.Name):
        return ".".join([expr.id, *reversed(parts)])
    return ""


@dataclass
class Module:
    path: str
    tree: ast.Module
    lines: list[str]
    symbols: dict[str, ast.AST] = field(default_factory=dict)
    imports: dict[str, tuple[str, str | None]] = field(default_factory=dict)
    # nodo ast -> ámbito: "funcion", "Clase.metodo", "VARIABLE", "<module>" o "<main>"
    scope: dict[int, str] = field(default_factory=dict)
    nodes: list[ast.AST] = field(default_factory=list)
    refs: dict[str, set[tuple[str, str]]] = field(default_factory=dict)
    libs: dict[str, set[str]] = field(default_factory=dict)
    attrs: dict[str, set[str]] = field(default_factory=dict)
    main_line: int | None = None

    @property
    def is_test(self):
        p = Path(self.path)
        return bool({"tests", "test"} & set(p.parts)) or p.name.startswith("test_") or p.name == "conftest.py"

    def scope_of(self, node):
        return self.scope.get(id(node), "<module>")


class Project:
    def __init__(self, root: Path):
        self.root = root.resolve()
        self.modules: dict[str, Module] = {}
        self.errors: list[tuple[str, int, str]] = []
        self.by_name: dict[str, list[str]] = {}
        self._load()
        for m in self.modules.values():
            self._index(m)
        for m in self.modules.values():
            self._references(m)

    # ---------- carga ----------
    def files(self, suffix):
        for base, dirs, names in os.walk(self.root, followlinks=False):
            dirs[:] = sorted(d for d in dirs if d not in SKIP and not d.endswith(".egg-info"))
            for n in sorted(names):
                p = Path(base, n)
                if n.endswith(suffix) and not p.is_symlink():
                    yield p

    def _load(self):
        for p in self.files(".py"):
            rel = p.relative_to(self.root).as_posix()
            try:
                if p.stat().st_size > MAX_BYTES:
                    raise ValueError("archivo de más de 1 MB")
                text = p.read_text(encoding="utf-8-sig")
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore")  # avisos del repo analizado, no nuestros
                    tree = ast.parse(text)
            except (SyntaxError, ValueError, OSError, RecursionError) as e:
                self.errors.append((rel, getattr(e, "lineno", None) or 1, type(e).__name__))
                continue
            self.modules[rel] = Module(rel, tree, text.splitlines())
            parts = list(Path(rel).with_suffix("").parts)
            if parts[-1] == "__init__":
                parts.pop()
            # Se indexan todos los sufijos: así `src/pkg/a.py` se encuentra como `pkg.a`.
            for i in range(len(parts)):
                self.by_name.setdefault(".".join(parts[i:]), []).append(rel)

    # ---------- símbolos ----------
    def _index(self, m: Module):
        def mark(node, scope):
            for n in ast.walk(node):
                m.scope[id(n)] = scope

        def walk_body(body):
            for st in body:
                if isinstance(st, FUNCS):
                    m.symbols[st.name] = st
                    mark(st, st.name)
                elif isinstance(st, ast.ClassDef):
                    m.symbols[st.name] = st
                    mark(st, st.name)
                    for sub in st.body:
                        if isinstance(sub, FUNCS):
                            m.symbols[f"{st.name}.{sub.name}"] = sub
                            mark(sub, f"{st.name}.{sub.name}")
                elif isinstance(st, (ast.Assign, ast.AnnAssign)):
                    targets = st.targets if isinstance(st, ast.Assign) else [st.target]
                    names = [t.id for t in targets if isinstance(t, ast.Name)]
                    if names and st.value is not None:
                        for n in names:
                            m.symbols[n] = st.value
                        mark(st, names[0])
                elif isinstance(st, ast.If) and "__main__" in ast.dump(st.test):
                    m.main_line = st.lineno
                    mark(st, "<main>")
                elif isinstance(st, (ast.If, ast.Try, ast.With)):
                    walk_body(st.body)
                    walk_body(getattr(st, "orelse", []))
                    for h in getattr(st, "handlers", []):
                        walk_body(h.body)

        walk_body(m.tree.body)
        m.nodes = list(ast.walk(m.tree))
        package = list(Path(m.path).parent.parts)
        for n in m.nodes:
            if isinstance(n, ast.Import):
                for a in n.names:
                    m.imports[a.asname or a.name.split(".")[0]] = (
                        a.name if a.asname else a.name.split(".")[0], None)
            elif isinstance(n, ast.ImportFrom):
                base = n.module or ""
                if n.level:
                    up = package[: len(package) - (n.level - 1)]
                    base = ".".join([*up, *([n.module] if n.module else [])])
                for a in n.names:
                    m.imports[a.asname or a.name] = (base, a.name)

    def module(self, name: str) -> Module | None:
        hits = self.by_name.get(name)
        return self.modules[min(hits, key=lambda p: (p.count("/"), p))] if hits else None

    def resolve(self, m: Module, name: str, depth=0):
        """(módulo, símbolo) del proyecto al que apunta `name`, siguiendo imports; o None."""
        if depth > 6 or not name:
            return None
        if name in m.symbols:
            value = m.symbols[name]
            if isinstance(value, ast.Name) and value.id != name:
                return self.resolve(m, value.id, depth + 1) or (m, name)
            return m, name
        head, _, rest = name.partition(".")
        if head not in m.imports:
            return None
        base, attr = m.imports[head]
        if attr:
            target = self.module(base)
            if target and target is not m:
                found = self.resolve(target, f"{attr}.{rest}" if rest else attr, depth + 1)
                if found:
                    return found
            base = f"{base}.{attr}" if base else attr
        if rest:  # `import pkg.mod as x; x.f` o `from pkg import mod; mod.f`
            bits = rest.split(".")
            for i in range(len(bits) - 1, -1, -1):
                target = self.module(".".join([base, *bits[:i]]))
                if target and target is not m:
                    found = self.resolve(target, ".".join(bits[i:]), depth + 1)
                    if found:
                        return found
        return None

    def origin(self, m: Module, expr) -> str:
        """Nombre completo externo: `ChatOpenAI` -> `langchain_openai.ChatOpenAI`."""
        name = dotted(expr)
        head, _, rest = name.partition(".")
        if head not in m.imports:
            return name
        base, attr = m.imports[head]
        return ".".join(x for x in (base, attr, rest) if x)

    def symbol(self, m, name):
        hit = self.resolve(m, name)
        return (hit[0], hit[1], hit[0].symbols[hit[1]]) if hit else None

    # ---------- referencias ----------
    def _references(self, m: Module):
        for n in m.nodes:
            if not isinstance(n, (ast.Name, ast.Attribute)) or not isinstance(n.ctx, ast.Load):
                continue
            name, scope = dotted(n), m.scope_of(n)
            if isinstance(n, ast.Attribute):
                m.attrs.setdefault(scope, set()).add(n.attr)
            if not name:
                continue
            if name.startswith("self.") and "." in scope:
                name = scope.split(".")[0] + name[4:]
            hit = self.resolve(m, name)
            if hit and (hit[0].path, hit[1]) != (m.path, scope):
                m.refs.setdefault(scope, set()).add((hit[0].path, hit[1]))
            elif not hit and name.split(".")[0] in m.imports:
                m.libs.setdefault(scope, set()).add(m.imports[name.split(".")[0]][0].split(".")[0])

    def reach(self, starts, stop=(), limit=400):
        """Recorrido en anchura: {(archivo, símbolo): anterior}.

        De una clase no se siguen todos los métodos: solo los que alguien del recorrido nombra
        (`servidor.guardar`) y, si hereda de una librería que puede llamarlos, los públicos.
        """
        seen = {s: None for s in starts}
        queue, classes, attrs = list(seen), [], set()
        while queue and len(seen) < limit:
            while queue and len(seen) < limit:
                cur = queue.pop(0)
                if cur in stop and seen[cur] is not None:
                    continue
                m = self.modules.get(cur[0])
                if not m:
                    continue
                attrs |= m.attrs.get(cur[1], set())
                following = set(m.refs.get(cur[1], ()))
                cls = cur[1].rpartition(".")[0]
                if cls and f"{cls}.__init__" in m.symbols:  # lo que se guarda en self se prepara ahí
                    following.add((m.path, f"{cls}.__init__"))
                if isinstance(m.symbols.get(cur[1]), ast.ClassDef):
                    classes.append((cur, seen[cur]))
                for nxt in sorted(following):
                    if nxt not in seen:
                        seen[nxt] = cur
                        queue.append(nxt)
            for cur, user in classes:
                m = self.modules[cur[0]]
                hooks = self._library_calls(m, cur[1], user)
                for s in m.symbols:
                    if not s.startswith(cur[1] + ".") or (m.path, s) in seen:
                        continue
                    method = s.rpartition(".")[2]
                    if method in attrs or method.startswith("__") or (hooks and not method.startswith("_")):
                        seen[(m.path, s)] = cur
                        queue.append((m.path, s))
        return seen

    PLAIN = {"object", "BaseModel", "BaseSettings", "TypedDict", "Enum", "StrEnum", "Protocol", "ABC", "Generic",
             "NamedTuple", "Exception", "MessagesState", "dict", "str", "int"}

    def _library_calls(self, m, cls, user):
        """¿Puede una librería externa llamar a los métodos de esta clase en este recorrido?"""
        bases = [dotted(b.value if isinstance(b, ast.Subscript) else b) for b in m.symbols[cls].bases]
        if all(self.resolve(m, b) or b.split(".")[-1] in self.PLAIN for b in bases):
            return False
        um = self.modules.get(user[0]) if user else None
        fn = um.symbols.get(user[1]) if um else None
        if not isinstance(fn, FUNCS):
            return True
        # Si quien la usa lo hace con un parámetro tipado, se sabe qué métodos pide.
        typed = {a.arg for a in fn.args.args + fn.args.kwonlyargs
                 if a.annotation is not None and self.resolve(um, dotted(a.annotation)) == (m, cls)}
        if not typed:
            return True
        return any(isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id in typed
                   and f"{cls}.{n.attr}" not in m.symbols for n in ast.walk(fn))

    # ---------- valores ----------
    def text(self, m: Module, expr, depth=0) -> str | None:
        """Mejor esfuerzo para saber qué cadena vale una expresión."""
        if expr is None or depth > 6:
            return None
        if isinstance(expr, ast.Constant):
            return expr.value if isinstance(expr.value, str) else None
        if isinstance(expr, ast.JoinedStr):
            return "".join(str(v.value) if isinstance(v, ast.Constant) else "{…}" for v in expr.values)
        if isinstance(expr, ast.BinOp) and isinstance(expr.op, ast.Add):
            a, b = self.text(m, expr.left, depth + 1), self.text(m, expr.right, depth + 1)
            return (a or "{…}") + (b or "{…}") if a or b else None
        if isinstance(expr, (ast.Name, ast.Attribute)):
            hit = self.symbol(m, dotted(expr))
            return self.text(hit[0], hit[2], depth + 1) if hit else None
        if isinstance(expr, ast.Call):
            fn = dotted(expr.func)
            if fn.endswith(("getenv", "environ.get")) and len(expr.args) > 1:
                return self.text(m, expr.args[1], depth + 1)
            if isinstance(expr.func, ast.Attribute) and expr.func.attr in {"format", "strip", "dedent"}:
                target = expr.args[0] if expr.func.attr == "dedent" and expr.args else expr.func.value
                return self.text(m, target, depth + 1)
            if fn == "dedent" and expr.args:
                return self.text(m, expr.args[0], depth + 1)
        return None

    def items(self, m: Module, expr, depth=0):
        """Elementos de una lista como [(módulo, expr)], y si se pudo resolver entera."""
        if depth > 6:
            return [], False
        if isinstance(expr, (ast.List, ast.Tuple, ast.Set)):
            out, ok = [], True
            for e in expr.elts:
                if isinstance(e, ast.Starred):
                    more, fine = self.items(m, e.value, depth + 1)
                    out += more
                    ok &= fine
                else:
                    out.append((m, e))
            return out, ok
        if isinstance(expr, ast.BinOp) and isinstance(expr.op, ast.Add):
            a, x = self.items(m, expr.left, depth + 1)
            b, y = self.items(m, expr.right, depth + 1)
            return a + b, x and y
        if isinstance(expr, (ast.Name, ast.Attribute)):
            hit = self.symbol(m, dotted(expr))
            if hit and not isinstance(hit[2], (*FUNCS, ast.ClassDef)):
                return self.items(hit[0], hit[2], depth + 1)
            # variable local: se busca su asignación dentro de la misma función
            if isinstance(expr, ast.Name):
                local = [n.value for n in m.nodes if isinstance(n, ast.Assign)
                         and m.scope_of(n) == m.scope_of(expr)
                         and any(isinstance(t, ast.Name) and t.id == expr.id for t in n.targets)]
                if len(local) == 1 and local[0] is not expr:
                    return self.items(m, local[0], depth + 1)
        return [], False
