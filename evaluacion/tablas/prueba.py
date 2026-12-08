#!/usr/bin/env python3
"""
Vuelca a `prueba.json` las cifras del experimento final (protocolo congelado sobre la prueba):
Tablas 16, 17 y 18 de la seccion 4.2. Usa calcular_experimento de la aplicacion, con 2.000
replicas, mediante calculo_rapido.py (resultado identico, validado).

Uso (desde web/): TABLA=... BUCKET=... COLA=x .venv/bin/python ../evaluacion/tablas/prueba.py <exp_id>
"""
import json, subprocess, sys
from pathlib import Path

AQUI = Path(__file__).resolve().parent
sys.path.insert(0, str(AQUI.parents[1] / "web"))
from app import datos, main  # noqa: E402

exp_id = sys.argv[1]
tmp = AQUI / "_calculo_prueba.json"
subprocess.run([sys.executable, str(AQUI / "calculo_rapido.py"), exp_id, str(tmp), "2000"], check=True)
calculo = json.loads(tmp.read_text())
exp, res = main.resultados(exp_id)
golds = main.patrones()
docs = {d["id"]: d for d in datos.documentos()}
reales = [d for d in {r["doc"] for r in res} if d in golds and docs[d].get("particion") == "prueba"]
salida = {"experimento": {k: exp.get(k) for k in ("id", "nombre", "creado", "version_codigo", "configs", "protocolo")}
                         | {"instruccion": int(exp["instruccion"]), "total": int(exp["total"]), "hechos": len(res)},
          "patron": {"resoluciones": len(reales), "articulos": sum(len(golds[d].get("carreras", [])) for d in reales)},
          "costo_total": sum(f["costo_total"] or 0 for f in calculo["filas"]),
          "calculo": calculo}
(AQUI / "prueba.json").write_text(json.dumps(salida, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
tmp.unlink()
print(f"prueba.json: {len(res)}/{exp['total']} ejecuciones, {len(reales)} resoluciones, mejor {calculo['mejor']}")
