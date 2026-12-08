#!/usr/bin/env python3
"""
Vuelca a `calibracion.json` las cifras de la seccion 4.2 sobre la calibracion.

Usa el mismo calculo que la pagina del experimento de la aplicacion
(`calcular_experimento`) y el mismo acuerdo que la pagina «Acuerdo», de modo que
el Word no lleva ninguna cifra transcrita a mano. `contenido.py` lee el JSON: las
celdas que dependen del patron quedan como «pendiente» mientras la calibracion no
este adjudicada.

Uso (con el entorno de la aplicacion y las variables de infra/salidas.json):
    export TABLA=... BUCKET=... COLA=...
    ../../web/.venv/bin/python calibracion.py <id-del-experimento>
"""

import json
import sys
from collections import Counter
from pathlib import Path

AQUI = Path(__file__).resolve().parent
sys.path.insert(0, str(AQUI.parents[1] / "web"))

from app import analisis, datos, main  # noqa: E402


def volcar(exp_id: str) -> dict:
    exp, res = main.resultados(exp_id)
    calculo = main.calcular_experimento(exp, res, repeticiones=2000)
    docs = {d["id"]: d for d in datos.documentos() if d.get("particion") == "calibracion"}
    golds = {d: g for d, g in main.patrones().items() if d in docs}
    pares = main.pares_anotacion("calibracion")
    calidad = main.calidades_anotadas("calibracion")
    emitidas = Counter()
    for r in res:
        emitidas[r["config"]] += len(r["registro"].get("carreras") or [])
    for fila in calculo["filas"]:
        fila["carreras_emitidas"] = emitidas[fila["config"]]
    return {
        "experimento": {k: exp.get(k) for k in ("id", "nombre", "creado", "version_codigo", "configs")}
                       | {"instruccion": int(exp["instruccion"]), "total": int(exp["total"]), "hechos": len(res)},
        "documentos": len(docs),
        "patron": {"resoluciones": len(golds),
                   "articulos": sum(len(g.get("carreras", [])) for g in golds.values())},
        "acuerdo": {"resoluciones": len(pares), "por_campo": analisis.acuerdo(pares) if pares else {},
                    "calidad_kappa": analisis.kappa(list(calidad.values())) if calidad else None,
                    "calidad_n": len(calidad)},
        "calculo": calculo,
    }


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    salida = AQUI / "calibracion.json"
    salida.write_text(json.dumps(volcar(sys.argv[1]), ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    datos_ = json.loads(salida.read_text(encoding="utf-8"))
    print(f"{salida.name}: {datos_['experimento']['hechos']}/{datos_['experimento']['total']} ejecuciones, "
          f"{datos_['patron']['resoluciones']} resoluciones adjudicadas, "
          f"{datos_['acuerdo']['resoluciones']} con doble anotación")
