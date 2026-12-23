<div align="center">

# 🗺️ project-map-agent

**Understand any AI codebase in minutes.**<br>
Static analysis that maps agents, tools, prompts and entry points, with file and line for every fact.

![Python](https://img.shields.io/badge/python-3.12%2B-3776AB?logo=python&logoColor=white)
![Dependencies](https://img.shields.io/badge/dependencies-none-brightgreen)
![LangGraph](https://img.shields.io/badge/LangGraph-supported-1C3C3C?logo=langchain&logoColor=white)
![OpenAI Agents SDK](https://img.shields.io/badge/OpenAI%20Agents%20SDK-supported-412991?logo=openai&logoColor=white)
![Claude Code](https://img.shields.io/badge/Claude%20Code-supported-D97757?logo=anthropic&logoColor=white)
![MCP](https://img.shields.io/badge/MCP-supported-555555)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)

**English** · [Español](README.es.md)

![Report for the example project: a request to POST /chat can reach two agents and one LLM call, each linked to its tools](docs/report.png)

</div>

Point it at an AI project you have never seen and it explains how it works: where a request comes in, which agents there are, which tools and prompts each one uses, what data it touches and which files look unused. Every fact comes with its file and line.

It reads the code without running it. Unless you turn on the LLM option, nothing leaves your machine.

## Usage

Requires Python 3.12 or later. No dependencies.

```bash
git clone https://github.com/alfredo-bb/project-map-agent
cd project-map-agent
pip install -e .
project-map-agent examples/support_bot --lang en                                   # local folder
project-map-agent https://github.com/langchain-ai/open_deep_research --lang en     # public repo
```

The report is in English and Spanish, with a button to switch. It opens in Spanish by default; `--lang en` opens it in English. Only the tool's own text is translated, not the repo's descriptions or prompts.

Add `--pdf` to also create `report.pdf` (Spanish) and `report.en.pdf`, using the Edge or Chrome you already have. Without it, the report has a button to save it as PDF from the browser.

The output goes to `project-map-out/`:

- `report.html`: the report, a single file that works offline.
- `facts.json`: the extracted facts, for use by other programs.
- `run.json`: timings, tokens, cost and dropped claims for that run.

### Adding an LLM (optional)

The LLM writes a summary on top of the facts. Any OpenAI-compatible API works, and so does Anthropic's. The key is read from `PROJECT_MAP_API_KEY`.

```bash
project-map-agent . --llm-model MODEL --base-url http://localhost:11434/v1     # Ollama, local
project-map-agent . --llm-model MODEL --provider anthropic --price-in X --price-out Y
```

**What is sent:** names, paths, descriptions and the first 420 characters of each prompt. Whole files are never sent, and keys with a recognisable format are masked. That filter can miss some, so for company code use a model your company has approved.

## What it recognises

| | |
|---|---|
| Agents | LangGraph `StateGraph`; `create_react_agent`, `create_agent` and `create_deep_agent`; `Agent` from the OpenAI Agents SDK, with handoffs; functions that call the OpenAI or Anthropic SDK with `tools=` |
| Tools | `@tool`, functions, classes and dictionary schemas that are given to a model |
| Entry points | FastAPI and Flask routes, Click and Typer commands, `__main__`, Streamlit, `langgraph.json` and `pyproject.toml` scripts |
| Claude Code | agents, commands and skills in Markdown, hooks, MCP servers and scripts that launch `claude`. Skills are listed separately, because they are not agents |
| Everything else | models, prompts, databases, HTTP, environment variables (names only) and telemetry |

Code analysis is Python only. If the repo uses another known framework (CrewAI, PydanticAI, AutoGen and others), the report says that its agents are missing.

**Claude Code teams.** The report groups agents by folder and draws who mentions whom in their instructions. Mentioning an agent does not prove that it gets launched. Names that are also everyday words (`data`, `risk`) only count when marked up, for example in backticks, so some relationships may be missing.

## How it is built

```mermaid
flowchart LR
    C[Source code] --> I[Index<br/>Python ast]
    I --> X[Extractors<br/>LangGraph · OpenAI · Anthropic<br/>Agents SDK · Claude Code]
    X --> F[(facts.json)]
    F --> H[[HTML / PDF report<br/>EN · ES]]
    F -. optional .-> L[LLM summary]
    L --> V{Verifier<br/>every claim must cite a fact}
    V --> H
```

- **Facts come from `ast`, not from an LLM.** They are repeatable, free and testable.
- **The JSON in the middle separates extracting from explaining.** Adding a framework does not touch the report.
- **The LLM only sees numbered facts and has to cite them.** The verifier drops any claim that cites nothing, cites something that does not exist, or names code that is absent from what it cites. It cannot tell whether a well-cited sentence is false.
- **What cannot be determined is stated.** The report has a section for it.

**Running is not mentioning.** An entry point "can run" an agent if its code reaches a call such as `agent.invoke(...)` or `Runner.run(agent)`. If it only names the agent, for example to list it, that is shown separately. This is static analysis: it can miss very indirect calls, and it does not know which branch will be taken.

### Adding a framework

Write a class with `name` and `extract(ctx)`, and register it in your package. `extractors/openai_agents.py` is a short example.

```toml
[project.entry-points."project_map_agent.extractors"]
my_framework = "my_package:MyExtractor"
```

## Evaluation

`python evals/run.py` compares the extractor with eight labelled public repos, each at a fixed commit. The **development** repos were used while writing the tool. The **held-out** repos were labelled before the tool was run on them.

| | Agents | Tools | False positives |
|---|---|---|---|
| Development (5 repos) | 12 of 12 | 17 of 18 | 0 |
| Held-out, first run (3 repos) | 6 of 7 | 6 of 13 | 0 |
| Held-out, current version | 6 of 7 | 7 of 13 | 0 |

The extra held-out tool comes from a fix made after seeing the failure (`tools.append(...)`), so the honest figure for new code is the first run. Three repos are a hint, not proof.

**Where it fails:** `anthropics/claude-quickstarts/agents` defines its tools as custom classes and calls the model with `**params`. The extractor sees neither the agent nor its 6 tools, although it does flag the call.

**Stress test.** The tool has also been run on 21 unlabelled public repos, from 1 to 2,824 Python files. That exposed a bug that broke the report, and led to the OpenAI Agents SDK extractor and the warnings about unsupported frameworks. It shows that the tool does not crash, not that it gets everything right. Repos with over 1,000 files took 13 to 40 seconds; the rest took about a second or less.

The evaluation covers agents and tools. It does not yet measure entry points, models, prompts, relationships between Claude Code agents, or the quality of the LLM's text.

## Tests

```bash
pip install -e ".[dev]"
pytest
```

## Tech stack

<p>
  <img src="https://skillicons.dev/icons?i=python" alt="Python" />
</p>

Pure Python standard library (`ast`, `json`, `html`), no runtime dependencies · optional OpenAI-compatible or Anthropic LLM · pytest

## License

[MIT](LICENSE)
