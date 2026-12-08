#!/usr/bin/env python3
"""
Recalcula la categoria de todo el inventario con el criterio vigente de
app/recolector.py e imprime el tamano del marco muestral, por categoria y por
anio. Ejecutar despues de cambiar el criterio y antes de descargar.

Uso (desde web/, con TABLA exportada; ver web/README.md):
    .venv/bin/python scripts/recategorizar.py
"""

import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import datos, recolector  # noqa: E402

cats = datos.por_tipo("CAT")
cambios = 0
for c in cats:
    nueva = recolector.categoria(c["descripcion"])
    if nueva != c["categoria"]:
        c["categoria"] = nueva
        datos.guardar(c)
        cambios += 1

total = Counter(c["categoria"] for c in cats)
print(f"{len(cats)} resoluciones inventariadas · {cambios} recategorizadas")
for nombre, n in total.most_common():
    print(f"  {nombre:16s} {n:6d}")
por_anio = Counter(c.get("anio") for c in cats if c["categoria"] == "carrera")
print("Marco de carreras por año:", dict(sorted(por_anio.items())))
