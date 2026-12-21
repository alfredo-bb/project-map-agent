"""Modelo intermedio: lo único que comparten extractores, redactor e informe."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field


@dataclass
class Component:
    id: str
    kind: str  # agent | skill | node | tool | model | prompt | entry | llm_call | telemetry
    name: str
    file: str
    line: int
    detail: dict = field(default_factory=dict)


@dataclass
class Edge:
    src: str
    dst: str
    kind: str  # uses_tool | uses_model | uses_prompt | contains | flow | reaches | subagent | names
    file: str
    line: int
    label: str = ""


@dataclass
class Facts:
    repo: str
    components: list[Component] = field(default_factory=list)
    edges: list[Edge] = field(default_factory=list)
    services: list[dict] = field(default_factory=list)
    env_vars: list[dict] = field(default_factory=list)
    unreferenced: list[dict] = field(default_factory=list)
    unknowns: list[dict] = field(default_factory=list)
    stats: dict = field(default_factory=dict)

    def add(self, kind, name, file, line, key=None, **detail) -> Component:
        """Añade un componente, o devuelve el existente si es el mismo."""
        cid = f"{kind}:{key or f'{file}:{line}:{name}'}"
        found = self.get(cid)
        if found:
            found.detail.update({k: v for k, v in detail.items() if v and not found.detail.get(k)})
            return found
        comp = Component(cid, kind, name, file, line, detail)
        self.components.append(comp)
        return comp

    def get(self, cid):
        return next((c for c in self.components if c.id == cid), None)

    def link(self, src, dst, kind, file, line, label=""):
        if not any((e.src, e.dst, e.kind, e.label) == (src, dst, kind, label) for e in self.edges):
            self.edges.append(Edge(src, dst, kind, file, line, label))

    def of(self, kind):
        return [c for c in self.components if c.kind == kind]

    def out(self, cid, kind):
        return [self.get(e.dst) for e in self.edges if e.src == cid and e.kind == kind and self.get(e.dst)]

    def unknown(self, file, line, reason):
        item = {"file": file, "line": line, "reason": reason}
        if item not in self.unknowns:
            self.unknowns.append(item)

    def to_dict(self):
        return asdict(self)
