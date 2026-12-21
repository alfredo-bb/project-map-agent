"""Exportaba los pedidos a CSV. Nadie lo importa ya."""
import csv


def export(rows, path):
    with open(path, "w") as f:
        csv.writer(f).writerows(rows)
