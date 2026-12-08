#!/usr/bin/env python3
"""
Prueba de concepto (Cap. 4.1): el flujo completo sobre una submuestra del piloto.

No mide exactitud, porque aun no existe el patron de referencia. Mide lo que si
se puede medir sin el: que cada enfoque produzca registros validos, cuantos
campos llena, que proporcion de sus valores esta anclada en el documento, que
alertas genera la verificacion, y cuanto tarda y consume.

Seleccion: 4 documentos digitales y 4 escaneados (clase de confianza alta del
manifiesto, hasta 10 paginas), elegidos al azar con semilla fija.

Uso (desde la raiz del repositorio):
    python3 04_Experimentos/poc/ejecutar.py            # extrae y resume
    python3 04_Experimentos/poc/ejecutar.py --solo-resumen
"""

import argparse
import csv
import json
import random
import subprocess
import sys
from pathlib import Path

AQUI = Path(__file__).resolve().parent
RAIZ = AQUI.parents[1]
sys.path.insert(0, str(AQUI.parent / "comun"))
from esquema import CAMPOS_ARTICULO  # noqa: E402
from evaluar import anclaje  # noqa: E402
from texto import cuerpo, leer  # noqa: E402
from verificar import verificar  # noqa: E402

SEMILLA = 42
POR_CLASE = 4
TEXTO = RAIZ / "03_Datos" / "texto"
RESULTADOS = AQUI / "resultados"

# (nombre de la configuracion, comando relativo a 04_Experimentos)
CONFIGURACIONES = [
    ("E1_reglas", ["e1_reglas/extraer.py"]),
    ("E2_sonnet_libre", ["llm/extraer.py", "--modelo", "sonnet", "--modo", "libre"]),
    ("E3_sonnet_esquema", ["llm/extraer.py", "--modelo", "sonnet", "--modo", "esquema"]),
    ("E3_haiku_esquema", ["llm/extraer.py", "--modelo", "haiku", "--modo", "esquema"]),
]


def seleccionar() -> list:
    with (RAIZ / "03_Datos" / "manifiesto" / "corpus.csv").open(encoding="utf-8") as f:
        filas = list(csv.DictReader(f))
    azar = random.Random(SEMILLA)
    elegidos = []
    for clase in ("digital", "escaneado"):
        candidatos = sorted(r["archivo"] for r in filas
                            if r["clase"] == clase and r["confianza"] == "alta" and int(r["paginas"]) <= 10)
        elegidos += [(Path(a).stem, clase) for a in azar.sample(candidatos, POR_CLASE)]
    return elegidos


def ejecutar(docs: list) -> None:
    rutas = [str(TEXTO / f"{d}.txt") for d, _ in docs]
    for nombre, cmd in CONFIGURACIONES:
        print(f"== {nombre}", flush=True)
        subprocess.run([sys.executable, str(AQUI.parent / cmd[0]), *rutas, *cmd[1:],
                        "--salida", str(RESULTADOS / nombre)], check=True)


def resumir(docs: list) -> dict:
    resumen = {}
    for nombre, _ in CONFIGURACIONES:
        filas = []
        for doc, clase in docs:
            reg = json.loads((RESULTADOS / nombre / f"{doc}.json").read_text(encoding="utf-8"))
            meta = reg.get("_meta", {})
            carreras = reg.get("carreras", [])
            llenos = sum(1 for c in carreras for k in CAMPOS_ARTICULO if c.get(k) is not None)
            anc = anclaje(reg, cuerpo(leer(TEXTO / f"{doc}.txt")))
            ver = verificar(reg)
            filas.append({
                "documento": doc, "clase": clase,
                "valido": meta.get("error") is None,
                "carreras": len(carreras),
                "campos_llenos": llenos,
                "campos_posibles": len(carreras) * len(CAMPOS_ARTICULO),
                "con_tabla": sum(1 for c in carreras if c.get("tabla_resumen")),
                "anclaje": anc,
                "alertas": {r: sum(1 for v in ver for x in v if x["regla"] == r and x["estado"] == "alerta")
                            for r in ("R1", "R2", "R3")},
                "detalle_alertas": [x for v in ver for x in v if x["estado"] == "alerta"],
                "latencia_s": meta.get("latencia_s"),
                "tokens_entrada": meta.get("tokens_entrada"),
                "tokens_salida": meta.get("tokens_salida"),
                "costo_lista_usd": meta.get("costo_lista_usd", meta.get("costo_usd")),
                "modelo_exacto": meta.get("modelo_exacto"),
            })
        resumen[nombre] = filas
    return resumen


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--solo-resumen", action="store_true")
    args = ap.parse_args()

    docs = seleccionar()
    (AQUI / "seleccion.json").write_text(json.dumps(docs, indent=2), encoding="utf-8")
    if not args.solo_resumen:
        ejecutar(docs)
    resumen = resumir(docs)
    (AQUI / "resumen.json").write_text(json.dumps(resumen, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Resumen en {AQUI / 'resumen.json'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
