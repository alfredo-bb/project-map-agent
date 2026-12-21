"""Español e inglés. Los textos del informe van en parejas `t("Mapa", "Map")`; aquí está lo que viene de los hechos."""
from __future__ import annotations

import re

LANGS = ("es", "en")
# Lo que escriben los extractores en español -> inglés. Admite grupos: nombres, rutas, etc.
FACTS = [(re.compile(rf"^{a}$", re.S), b) for a, b in [
    (r"HTTP externo", "External HTTP"), (r"Base de datos", "Database"), (r"Búsqueda y vectores", "Search and vectors"),
    (r"Nube", "Cloud"), (r"Mensajería y correo", "Messaging and email"), (r"Sistema \(procesos\)", "System (processes)"),
    (r"Archivos", "Files"), (r"Servidor MCP", "MCP server"),
    (r"no se ha encontrado Edge ni Chrome", "neither Edge nor Chrome was found"), (r"el navegador no ha creado el archivo", "the browser did not create the file"),
    (r"no se puede sustituir (.+): ciérralo si lo tienes abierto", r"\1 cannot be replaced: close it if you have it open"),
    (r"el navegador no ha terminado \((\w+)\)", r"the browser did not finish (\1)"),
    (r"el modelo ha respondido (\d+): (.*)", r"the model returned \1: \2"), (r"respuesta no utilizable \((.*)\)", r"unusable response (\1)"),
    (r"el modelo no ha devuelto JSON", "the model did not return JSON"),
    (r"Tool de Claude Code", "Claude Code tool"), (r"Tool de un servidor MCP", "Tool from an MCP server"),
    (r"valor por defecto de (.+)", r"default value of \1"), (r"se decide en ejecución", "decided at run time"),
    (r"Ejecuta las tools que pide el modelo\.", "Runs the tools the model asks for."),
    (r"Claude Code en esta carpeta", "Claude Code in this folder"),
    (r"comando", "command"), (r"comando (.+)", r"command \1"), (r"inline en (.+)", r"inline in \1"), (r"(.+) \(instrucciones\)", r"\1 (instructions)"),
    (r"nodo_(\d+)", r"node_\1"), (r"condición", "condition"), (r"grafo", "graph"), (r"expresión", "expression"),
    (r"LangChain/LangGraph prefabricado", "a LangChain/LangGraph prebuilt agent"), (r"SDK de Agentes de OpenAI", "the OpenAI Agents SDK"),
    (r"SDK de OpenAI o compatible", "the OpenAI SDK (or compatible)"), (r"SDK de Anthropic", "the Anthropic SDK"),
    (r"lanza (.+) por terminal", r"launches \1 from the terminal"),
    (r"No se ha podido leer \((\w+)\)\.", r"Could not be read (\1)."),
    (r"No se ha podido leer \((\w+)\)\. Puede usar sintaxis más nueva que Python ([\d.]+), con el que se ha analizado\.",
     r"Could not be read (\1). It may use newer syntax than Python \2, which ran this analysis."),
    (r"El repo usa (.+), que esta versión no reconoce: sus agentes no aparecen en el informe\.",
     r"The repo uses \1, which this version does not recognise: its agents are missing from this report."),
    (r"Lista de tools construida en ejecución: puede haber más de las que aparecen\.",
     "Tool list built at run time: there may be more than the ones shown."),
    (r"No se ha podido saber a qué nodos lleva (.+)\.", r"Could not tell which nodes \1 leads to."),
    (r"Llamada a un LLM con `\*\*parámetros`: puede llevar tools y ser un agente, pero no se ve en el código\.",
     "LLM call with `**kwargs`: it may carry tools and be an agent, but the code does not show it."),
    (r"Usa la dirección de la API de (.+) sin pasar por su SDK: esas llamadas no se analizan\.",
     r"Uses the \1 API address without its SDK: those calls are not analysed."),
]]


class Lang:
    def __init__(self, code: str):
        if code not in LANGS:
            raise ValueError(code)
        self.code, self.en = code, code == "en"

    def __call__(self, es: str, en: str) -> str:
        return en if self.en else es

    def fact(self, text: str) -> str:
        """Traduce un texto fijo de los extractores. Lo escrito por los autores del repo se queda como está."""
        if self.en:
            for rule, out in FACTS:
                if rule.match(text or ""):
                    return rule.sub(out, text)
        return text

    def count(self, n, es_one, es_many, en_one, en_many):
        one = n == 1
        return f"{self.number(n)} {(en_one if one else en_many) if self.en else (es_one if one else es_many)}"

    def number(self, n, digits=0):
        text = f"{n:,.{digits}f}"
        return text if self.en else text.translate(str.maketrans(",.", ".,"))

    def join(self, items):
        items = list(items)
        return items[0] if len(items) == 1 else ", ".join(items[:-1]) + self(" y ", " and ") + items[-1] if items else ""
