"""Clasificación rápida del mensaje con un modelo pequeño."""
from openai import OpenAI

client = OpenAI()


def classify(message: str) -> str:
    """Devuelve 'soporte' o 'devolucion'."""
    answer = client.chat.completions.create(
        model="gpt-small-example",
        messages=[
            {"role": "system", "content": "Clasifica el mensaje. Responde solo soporte o devolucion."},
            {"role": "user", "content": message},
        ],
    )
    return answer.choices[0].message.content
