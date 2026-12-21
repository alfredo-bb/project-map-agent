# project-map-agent

[English](README.md) · **Español**

Apúntalo a un proyecto de IA que no conoces y te explica cómo funciona: por dónde entra una petición, qué agentes hay, qué tools y prompts usa cada uno, qué datos toca y qué archivos parecen sin uso. Cada dato lleva su archivo y su línea.

Lee el código sin ejecutarlo. Sin la opción del LLM, nada sale de tu máquina.

## Uso

Necesita Python 3.12 o superior y no tiene dependencias.

```bash
git clone https://github.com/alfredo-bb/project-map-agent
cd project-map-agent
pip install -e .
project-map-agent examples/support_bot                                   # carpeta local
project-map-agent https://github.com/langchain-ai/open_deep_research     # repo público
```

El informe trae español e inglés, con un botón para cambiar. `--lang en` lo abre en inglés. Se traducen los textos de la herramienta, no las descripciones ni los prompts del repo.

Añade `--pdf` para crear también `report.pdf` y `report.en.pdf` (usa el Edge o Chrome que ya tengas). Sin esa opción, el informe trae un botón para guardarlo en PDF desde el navegador.

Deja tres archivos en `project-map-out/`:

- `report.html`: el informe, en un solo archivo que funciona sin conexión.
- `facts.json`: los hechos extraídos, para usarlos desde otro programa.
- `run.json`: tiempos, tokens, coste y afirmaciones descartadas de esa ejecución.

### Añadir un LLM (opcional)

El LLM redacta un resumen encima de los datos. Cualquier API compatible con OpenAI sirve, y también la de Anthropic. La clave se lee de `PROJECT_MAP_API_KEY`.

```bash
project-map-agent . --llm-model MODELO --base-url http://localhost:11434/v1     # Ollama, en local
project-map-agent . --llm-model MODELO --provider anthropic --price-in X --price-out Y
```

**Qué se envía:** nombres, rutas, descripciones y los primeros 420 caracteres de cada prompt. No se envían archivos completos, y se ocultan las claves que se reconocen por su formato. Ese filtro puede fallar: con código de empresa, usa un modelo que tu empresa haya aprobado.

## Qué reconoce

| | |
|---|---|
| Agentes | `StateGraph` de LangGraph, `create_react_agent`, `create_agent` y `create_deep_agent`, `Agent` del SDK de Agentes de OpenAI (con traspasos), y funciones que llaman al SDK de OpenAI o Anthropic con `tools=` |
| Tools | `@tool`, funciones, clases y esquemas en diccionario que se entregan a un modelo |
| Entradas | rutas de FastAPI y Flask, comandos de Click y Typer, `__main__`, Streamlit, `langgraph.json` y scripts de `pyproject.toml` |
| Claude Code | agentes, comandos y skills en Markdown, hooks, servidores MCP y scripts que lanzan `claude`. Las skills salen aparte: no son agentes |
| Resto | modelos, prompts, bases de datos, HTTP, variables de entorno (solo nombres) y telemetría |

El código, solo en Python. Si el repo usa otro framework conocido (CrewAI, PydanticAI, AutoGen y otros), el informe avisa de que sus agentes no aparecen.

**Equipos de Claude Code.** El informe agrupa los agentes por carpeta y dibuja quién nombra a quién en sus instrucciones. Que un agente nombre a otro no demuestra que lo ponga en marcha. Los nombres que también son palabras corrientes (`datos`, `riesgo`) solo cuentan si van marcados, por ejemplo entre comillas invertidas, así que alguna relación puede faltar.

## Cómo está hecho

```
código ──> índice (ast) ──> extractores ──> hechos (JSON) ──> informe HTML
                                                 └──> LLM opcional ──> verificador ──┘
```

- **Los hechos salen de `ast`, no de un LLM.** Son repetibles, gratis y se pueden probar con tests.
- **El JSON intermedio separa extraer de explicar.** Añadir un framework no obliga a tocar el informe.
- **El LLM solo ve hechos numerados y tiene que citarlos.** El verificador descarta lo que no cita nada, cita algo inexistente o nombra código que no sale en lo citado. No puede saber si una frase bien citada es falsa.
- **Lo que no se puede determinar se dice.** El informe tiene un apartado para eso.

### Añadir otro framework

Escribe una clase con `name` y `extract(ctx)`, y regístrala en tu paquete. `extractors/openai_agents.py` es un ejemplo corto.

```toml
[project.entry-points."project_map_agent.extractors"]
mi_framework = "mi_paquete:MiExtractor"
```

## Evaluación

`python evals/run.py` compara el extractor con ocho repos públicos anotados, cada uno en un commit fijo. Los de **desarrollo** se usaron para programar. Los de **examen** se anotaron antes de pasar la herramienta.

| | Agentes | Tools | Inventados |
|---|---|---|---|
| Desarrollo (5 repos) | 12 de 12 | 17 de 18 | 0 |
| Examen, primera pasada (3 repos) | 6 de 7 | 6 de 13 | 0 |
| Examen, versión actual | 6 de 7 | 7 de 13 | 0 |

La tool ganada en el examen se debe a un arreglo hecho después de ver el fallo (`tools.append(...)`), así que la cifra honesta para código nuevo es la de la primera pasada. Son pocos repos: orienta, no demuestra.

**Dónde falla:** `anthropics/claude-quickstarts/agents` define las tools como clases propias y llama al modelo con `**params`. El extractor no ve ni el agente ni sus 6 tools, aunque avisa de la llamada.

**Prueba de resistencia.** Además se ha pasado por 21 repos públicos sin anotar, de 1 a 2.824 archivos de Python. Sirvió para corregir un fallo que rompía el informe, y de ahí salieron el extractor del SDK de Agentes y los avisos. Comprueba que no se rompe, no que acierte en todo. Los repos de más de 1.000 archivos tardan entre 13 y 40 segundos; los demás, alrededor de un segundo o menos.

**Ejecutar no es nombrar.** Una entrada "puede ejecutar" un agente si su código llega hasta una llamada como `agente.invoke(...)` o `Runner.run(agente)`. Si solo lo nombra, por ejemplo para listarlo, sale aparte. Es análisis estático: puede perder ejecuciones muy indirectas, y no sabe qué rama se tomará.

La evaluación mide agentes y tools. No mide todavía si las entradas llegan de verdad a cada agente, ni los modelos, los prompts, las relaciones entre agentes de Claude Code ni la calidad del texto del LLM.

## Tests

```bash
pip install -e ".[dev]"
pytest
```

## Licencia

[MIT](LICENSE)
