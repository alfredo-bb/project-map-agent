import http.server
import json
import re
import threading
from pathlib import Path

import pytest

from project_map_agent.cli import main
from project_map_agent.diagrams import map_svg, team_tree
from project_map_agent.extractors.base import redact
from project_map_agent.i18n import Lang
from project_map_agent.pdf import find_browser
from project_map_agent.scan import scan
from project_map_agent.verify import verify
from project_map_agent.writer import fact_list

EXAMPLE = Path(__file__).parents[1] / "examples" / "support_bot"


def project(tmp_path, **files):
    for name, text in files.items():
        p = tmp_path / (name.replace("__", "/") + ".py")
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    return scan(tmp_path)


def names(items):
    return {i.name for i in items}


@pytest.fixture(scope="module")
def facts():
    return scan(EXAMPLE)


def agent(facts, name):
    return next(a for a in facts.of("agent") if a.name == name)


def test_agents_and_what_they_use(facts):
    assert names(facts.of("agent")) == {"Soporte", "refund_agent"}
    support, refund = agent(facts, "Soporte"), agent(facts, "refund_agent")
    assert names(facts.out(support.id, "uses_tool")) == {"get_order", "track_shipment"}
    assert names(facts.out(support.id, "uses_prompt")) == {"SUPPORT_PROMPT"}
    assert names(facts.out(support.id, "uses_model")) == {"gpt-large-example"}
    assert names(facts.out(refund.id, "uses_tool")) == {"create_refund"}
    assert refund.detail["pattern"] == "loop"


def test_flow_between_nodes(facts):
    pairs = {(e.src.rsplit(":", 1)[-1], e.dst.rsplit(":", 1)[-1]) for e in facts.edges if e.kind == "flow"}
    assert pairs == {("__start__", "call_model"), ("call_model", "tools"), ("call_model", "__end__"), ("tools", "call_model")}


def test_entry_reaches_agents_and_calls(facts):
    chat = next(e for e in facts.of("entry") if e.name == "POST /chat")
    assert names(facts.out(chat.id, "reaches")) == {"Soporte", "refund_agent", "classify"}


def test_tool_side_effects_unused_files_and_telemetry(facts):
    touches = {t.name: t.detail.get("touches") for t in facts.of("tool")}
    assert touches["get_order"] == ["Base de datos"] and touches["track_shipment"] == ["HTTP externo"]
    assert [u["file"] for u in facts.unreferenced] == ["app/old_export.py"]
    assert names(facts.of("telemetry")) == {"langfuse"}


def test_every_fact_points_to_a_real_line(facts):
    for f in fact_list(facts).values():
        assert 1 <= f["line"] <= max(1, len((EXAMPLE / f["file"]).read_text().splitlines()))


def test_never_executes_the_analyzed_code(tmp_path):
    flag = tmp_path / "ejecutado"
    project(tmp_path, evil=f"open({str(flag)!r}, 'w').write('x')")
    assert not flag.exists()


def test_runtime_tool_list_is_reported_not_hidden(tmp_path):
    f = project(tmp_path, a="from openai import OpenAI\nc = OpenAI()\ndef run(tools):\n    while True:\n"
                            "        c.chat.completions.create(model='m', messages=[], tools=tools)\n")
    assert names(f.of("agent")) == {"run"} and len(f.unknowns) == 1


def test_appended_tools(tmp_path):
    f = project(tmp_path, a="from openai import OpenAI\nc = OpenAI()\ndef a(): pass\ndef b(): pass\ndef run():\n    tools = [a]\n"
                            "    tools.append(b)\n    c.responses.create(model='m', input='', tools=tools)\n")
    assert names(f.of("tool")) == {"a", "b"}


def test_hidden_kwargs_are_reported(tmp_path):
    f = project(tmp_path, a="import anthropic\nc = anthropic.Anthropic()\ndef run(**p):\n    c.messages.create(**p)\n")
    assert names(f.of("llm_call")) == {"run"} and "parámetros" in f.unknowns[0]["reason"]


def test_messages_create_from_other_sdks_is_ignored(tmp_path):
    f = project(tmp_path, a="from twilio.rest import Client\nClient().messages.create(to='1', body='x')\n")
    assert not f.components


def test_broken_file_does_not_stop_the_scan(tmp_path):
    f = project(tmp_path, bad="def (:", good="from langgraph.graph import StateGraph\ng = StateGraph(dict)\n")
    assert len(f.of("agent")) == 1 and f.unknowns[0]["file"] == "bad.py"


def test_secrets_are_redacted():
    assert "abcdefghijklmnop" not in redact("usa sk-abcdefghijklmnop y ya")
    assert "hunter2" not in redact("postgres://user:hunter2@host/db")


def test_verifier_rejects_what_it_cannot_check(facts):
    fl = fact_list(facts)
    ref = next(k for k, v in fl.items() if v["text"].startswith("Tool `get_order`"))
    claims = [{"text": "`get_order` busca pedidos", "refs": [ref]}, {"text": "Sin cita", "refs": []},
              {"text": "Cita falsa", "refs": ["F9999"]}, {"text": "`delete_everything` borra", "refs": [ref]}, "basura"]
    ok, dropped = verify(claims, fl, EXAMPLE)
    assert [c["text"] for c in ok] == ["`get_order` busca pedidos"] and len(dropped) == 4


def fake_llm(reply, status=200):
    seen = {}

    class H(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            seen["body"] = self.rfile.read(int(self.headers["Content-Length"])).decode()
            self.send_response(status)
            self.end_headers()
            self.wfile.write(json.dumps(reply).encode())

        def log_message(self, *a):
            pass

    srv = http.server.HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, seen


def test_cli_with_llm(tmp_path):
    text = json.dumps({"summary": [{"text": "Es una tienda <script>", "refs": ["F1"]}, {"text": "Inventado", "refs": ["F999"]}]})
    srv, seen = fake_llm({"choices": [{"message": {"content": text}}], "usage": {"prompt_tokens": 1000, "completion_tokens": 100}})
    try:
        main([str(EXAMPLE), "-o", str(tmp_path), "--llm-model", "falso", "--base-url", f"http://127.0.0.1:{srv.server_port}/v1",
              "--price-in", "1", "--price-out", "10"])
    finally:
        srv.shutdown()
    run = json.loads((tmp_path / "run.json").read_text())
    page = (tmp_path / "report.html").read_text()
    assert run["llm"]["cost"] == 0.002 and len(run["llm"]["claims_dropped"]) == 1
    assert "Es una tienda &lt;script&gt;" in page and "Inventado" not in page
    assert "sqlite3.connect" not in seen["body"]  # se envían hechos, no el código


def test_cli_survives_llm_failure(tmp_path):
    srv, _ = fake_llm({"error": "x"}, status=500)
    try:
        assert main([str(EXAMPLE), "-o", str(tmp_path), "--llm-model", "falso", "--base-url", f"http://127.0.0.1:{srv.server_port}"]) == 0
    finally:
        srv.shutdown()
    assert (tmp_path / "report.html").exists() and not json.loads((tmp_path / "run.json").read_text())["llm"]["ok"]


def test_openai_agents_sdk_with_handoffs(tmp_path):
    f = project(tmp_path, a="from agents import Agent, function_tool\n@function_tool\ndef buscar(q: str):\n    'Busca.'\n"
                            "ventas = Agent(name='Ventas', instructions='Vendes cosas a clientes', model='m', tools=[buscar])\n"
                            "jefe = Agent[dict](name='Jefe', tools=[ventas.as_tool('v', 'x')])\n"
                            "recepcion = Agent(name='Recepcion')\nrecepcion.handoffs = [ventas]\nventas.handoffs.append(recepcion)\n")
    links = {(f.get(e.src).name, f.get(e.dst).name) for e in f.edges if e.kind == "subagent"}
    assert links == {("Jefe", "Ventas"), ("Recepcion", "Ventas"), ("Ventas", "Recepcion")}
    assert names(f.out(agent(f, "Ventas").id, "uses_tool")) == {"buscar"}
    assert not f.out(agent(f, "Jefe").id, "uses_tool")


def test_local_agents_do_not_share_tools(tmp_path):
    f = project(tmp_path, a="from langgraph.prebuilt import create_react_agent\ndef t1(): pass\ndef t2(): pass\ndef run():\n"
                            "    uno = create_react_agent('m', [t1], name='uno')\n    dos = create_react_agent('m', [t2], name='dos')\n")
    assert names(f.out(agent(f, "uno").id, "uses_tool")) == {"t1"}
    assert names(f.out(agent(f, "dos").id, "uses_tool")) == {"t2"}


def test_unsupported_framework_is_reported(tmp_path):
    f = project(tmp_path, a="from crewai import Agent\nx = Agent(role='r')\n")
    assert not f.of("agent") and "CrewAI" in f.unknowns[0]["reason"]


def test_report_without_agents(tmp_path):
    (tmp_path / "a.py").write_text("if __name__ == '__main__':\n    print(1)\n")
    assert main([str(tmp_path), "-o", str(tmp_path / "o")]) == 0


SERVER = """
from fastapi import FastAPI, Depends
from agents import Agent, Runner
app = FastAPI()
uno = Agent(name='Uno')

def elegir(nombre):
    return {'uno': uno}[nombre]

class Servidor:
    def listar(self):
        return [uno.name]
    async def responder(self, texto):
        return await Runner.run(elegir('uno'), texto)

servidor = Servidor()

def dame():
    return servidor

@app.get('/lista')
def lista(s: Servidor = Depends(dame)):
    return s.listar()

@app.post('/chat')
async def chat(s: Servidor = Depends(dame)):
    return await s.responder('hola')
"""


def test_running_an_agent_is_not_the_same_as_naming_it(tmp_path):
    f = project(tmp_path, a=SERVER)
    ids = {e.name: e.id for e in f.of("entry")}
    assert names(f.out(ids["POST /chat"], "reaches")) == {"Uno"}
    assert not f.out(ids["GET /lista"], "reaches") and names(f.out(ids["GET /lista"], "mentions")) == {"Uno"}


def test_agent_launched_through_a_helper(tmp_path):
    f = project(tmp_path, a="from agents import Agent, Runner\nuno = Agent(name='Uno')\ndef lanzar(agente):\n"
                            "    return Runner.run_sync(agente, 'x')\nif __name__ == '__main__':\n    lanzar(uno)\n")
    assert names(f.out(f.of("entry")[0].id, "reaches")) == {"Uno"}


def test_langgraph_json_with_a_factory(tmp_path):
    (tmp_path / "langgraph.json").write_text('{"graphs": {"g": "./a.py:graph"}}')
    f = project(tmp_path, a="from langgraph.graph import StateGraph\ndef montar():\n    b = StateGraph(dict)\n    return b.compile()\ngraph = montar()\n")
    assert names(f.out(f.of("entry")[0].id, "reaches")) == {"montar"}


def test_claude_code_project(tmp_path):
    def w(name, text):
        p = tmp_path / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    w(".claude/agents/analista.md", "---\nname: analista-riesgo\ndescription: Mide el riesgo\ntools: Read, Bash(python:*)\nmodel: opus\n---\nEjecuta `python limites.py` siempre antes.")
    w(".claude/agents/libre.md", "---\nname: libre\ndescription: >\n  Hace de\n  todo\ntools:\n  - Read\n  - mcp__broker__ordenes\n---\nTexto del agente.")
    w(".claude/commands/revisar.md", "Usa el agente analista-riesgo.")
    w(".claude/settings.json", '{"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "python avisar.py"}]}]}}')
    w(".claude/worktrees/x/.claude/agents/copia.md", "---\nname: copia\ndescription: x\n---\nx")
    w("docs/agents/nota.md", "Solo una nota.")
    w("limites.py", "MAX = 1\n")
    w("avisar.py", "X = 1\n")
    w("viejo.py", "Y = 1\n")
    w("lanzar.py", "import shutil, subprocess\nCLI = shutil.which('claude') or 'claude'\ndef lanzar(p):\n"
                   "    subprocess.run([CLI, '-p', p, '--model', 'opus'])\nif __name__ == '__main__':\n    lanzar('x')\n")
    f = scan(tmp_path)
    assert names(f.of("agent")) == {"analista-riesgo", "libre"}
    a, b = agent(f, "analista-riesgo"), agent(f, "libre")
    assert names(f.out(a.id, "uses_tool")) == {"Read", "Bash"} and a.detail["scripts"] == ["limites.py"]
    assert names(f.out(b.id, "uses_tool")) == {"Read", "mcp__broker__ordenes"} and b.detail["description"] == "Hace de todo"
    command = next(e for e in f.of("skill") if e.name == "revisar")
    assert names(f.out(command.id, "reaches")) == {"analista-riesgo"}
    assert names(f.of("llm_call")) == {"lanzar"}
    assert [u["file"] for u in f.unreferenced] == ["viejo.py"]
    assert main([str(tmp_path), "-o", str(tmp_path / "o")]) == 0


def test_project_built_on_skills(tmp_path):
    base = tmp_path / ".claude" / "skills"
    for name, text in {"datos": "Descarga y pasa el resultado a la skill `objetivos`.", "objetivos": "Mira los objetivos y los datos."}.items():
        (base / name).mkdir(parents=True)
        (base / name / "SKILL.md").write_text(f"---\nname: {name}\ndescription: Hace {name}\nallowed-tools: Bash\n---\n{text}", encoding="utf-8")
    (base / "datos" / "curar.py").write_text("X = 1\n")
    (tmp_path / "suelto.py").write_text('"""Resume.\n\nUso: python suelto.py\n"""\nX = 1\n')
    f = scan(tmp_path)
    datos, objetivos = (next(s for s in f.of("skill") if s.name == n) for n in ("datos", "objetivos"))
    assert datos.detail["scripts"] == [".claude/skills/datos/curar.py"]
    assert names(f.out(datos.id, "uses_skill")) == {"objetivos"} and not f.out(objetivos.id, "uses_skill")
    session = next(e for e in f.of("entry") if e.detail["type"] == "Claude Code")
    assert names(f.out(session.id, "reaches")) == {"datos", "objetivos"}
    assert not f.unreferenced and "python suelto.py" in names(f.of("entry"))
    assert main([str(tmp_path), "-o", str(tmp_path / "o")]) == 0
    assert "Skills y comandos" in (tmp_path / "o" / "report.html").read_text(encoding="utf-8")


@pytest.mark.skipif(not find_browser(), reason="sin navegador")
def test_pdf(tmp_path):
    main([str(EXAMPLE), "-o", str(tmp_path / "con espacio"), "--pdf"])
    assert (tmp_path / "con espacio" / "report.pdf").read_bytes().startswith(b"%PDF")
    assert 'href="report.pdf"' in (tmp_path / "con espacio" / "report.html").read_text(encoding="utf-8")


def test_without_browser_the_report_is_still_written(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr("project_map_agent.pdf.find_browser", lambda: None)
    assert main([str(EXAMPLE), "-o", str(tmp_path), "--pdf"]) == 0
    assert "Guardar en PDF" in (tmp_path / "report.html").read_text(encoding="utf-8")
    assert "No se ha podido crear el PDF" in capsys.readouterr().err


def test_team_hierarchy(tmp_path):
    texts = {"mando/director": "Encarga el trabajo al `orquestador`.",
             "mando/orquestador": "Reparte entre los agentes: datos, riesgo y lector_docs. Avisa a **director**.",
             "data/datos": "Limpia los datos. El riesgo de equivocarse es alto. **Riesgo de caída** alto. **Riesgo:** medio. Usa la skill `riesgo`.",
             "gestion/riesgo": "Pide a @datos lo que falte. Lanza `datos.py`.",
             "ideas/lector_docs": "Busca libros.", "solo": "No necesita a nadie.",
             "ideas/lector": "Trabaja con lector_docs, curioso y datos sueltos.", "ideas/curioso": "Mira."}
    for name, text in texts.items():
        p = tmp_path / ".claude" / "agents" / f"{name}.md"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(f"---\nname: {p.stem}\ndescription: x\n---\n{text}", encoding="utf-8")
    f = scan(tmp_path)
    links = {(f.get(e.src).name, f.get(e.dst).name) for e in f.edges if e.kind == "names"}
    assert links == {("director", "orquestador"), ("orquestador", "datos"), ("orquestador", "riesgo"),
                     ("orquestador", "lector_docs"), ("orquestador", "director"), ("riesgo", "datos"),
                     ("lector", "lector_docs"), ("lector", "curioso")}
    assert [(a.name, depth) for a, depth, _ in team_tree(f)][0] == ("orquestador", 0)
    assert agent(f, "datos").detail["group"] == "data" and agent(f, "solo").detail["group"] == ""
    assert main([str(tmp_path), "-o", str(tmp_path / "o")]) == 0


def test_english_report_has_no_spanish_left(tmp_path):
    """Todos los textos propios, incluidos los que escriben los extractores, tienen versión inglesa."""
    (tmp_path / "a.py").write_text(
        "from openai import OpenAI\nfrom langgraph.graph import StateGraph\nfrom langgraph.prebuilt import create_react_agent\nimport crewai, requests, sqlite3, boto3, smtplib, subprocess\n"
        "import os\nfrom fastapi import FastAPI\nc = OpenAI()\napp = FastAPI()\nK = os.getenv('KEY')\nURL = 'https://api.groq.com/v1'\n"
        "def look(q):\n    'Look it up.'\n    return requests.get(q)\n"
        "@app.post('/x')\ndef run(tools, **kw):\n    c.chat.completions.create(**kw)\n    c.chat.completions.create(model=kw['m'], tools=tools)\n    return bot.invoke('x')\n"
        "bot = create_react_agent('m', [look])\ng = StateGraph(dict)\ng.add_node('one', look)\ng.add_conditional_edges('one', unknown)\n"
        "def ask():\n    subprocess.run(['claude', '-p', 'x'])\n", encoding="utf-8")
    (tmp_path / "bad.py").write_text("def (:")
    (tmp_path / "old.py").write_text("X = 1\n")
    for name, body in {"lead": "Ask `helper`.", "helper": "Work.", "solo": "Work."}.items():
        p = tmp_path / ".claude" / "agents" / f"{name}.md"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(f"---\nname: {name}\ndescription: Helps\n{'tools: Read' if name == 'solo' else ''}\n---\n{body}")
    skill = tmp_path / ".claude" / "skills" / "tidy" / "SKILL.md"
    skill.parent.mkdir(parents=True)
    skill.write_text("---\nname: tidy\ndescription: Tidies\ncontext: fork\n---\nTidy up.")
    assert main([str(tmp_path), "-o", str(tmp_path / "o"), "--lang", "en"]) == 0
    page = (tmp_path / "o" / "report.html").read_text(encoding="utf-8")
    assert '<html lang="en">' in page
    english = re.search(r'<div class="lang" lang="en".*?</footer></div>', page, re.S).group(0)
    english = re.sub(r"<[^>]+>", " ", english.replace("Español<", "<"))
    left = re.findall(r"(?i)[^.]{0,30}(?:[áéíóúñ¿¡]|\b(?:de|el|los|las|una|que|con|por|sin|agentes?|carpeta|usa|puede|llamada|modelo|nadie|y)\b)[^.]{0,30}", english)
    assert not left, left


def test_board_for_big_projects(tmp_path):
    for i in range(14):
        p = tmp_path / ".claude" / "agents" / f"team{i % 3}" / f"worker_{i}.md"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(f"---\nname: worker_{i}\ndescription: x\n---\nTell worker_{(i + 1) % 14}.")
    f = scan(tmp_path)
    svg = map_svg(f, Lang("es"), {a.id: f"es-{i}" for i, a in enumerate(f.of("agent"))})
    assert all(f">{'team' + str(i)}<" in svg for i in range(3)) and svg.count("<a href") == 14
    assert float(re.search(r'height="([\d.]+)"', svg).group(1)) < 700


def test_english_messages(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr("project_map_agent.pdf.find_browser", lambda: None)
    main([str(EXAMPLE), "-o", str(tmp_path), "--lang", "en", "--pdf"])
    out = capsys.readouterr()
    assert "2 agents" in out.out and "Report:" in out.out
    assert "Could not create the PDF: neither Edge nor Chrome was found" in out.err
