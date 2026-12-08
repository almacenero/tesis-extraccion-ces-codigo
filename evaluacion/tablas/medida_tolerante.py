"""F1 complementaria tolerante a la corrección del reconocimiento óptico (Cap. 4, análisis de errores).
Uso: TABLA=... BUCKET=... COLA=x AWS_REGION=us-east-1 ../../web/.venv/bin/python medida_tolerante.py <exp_id> (desde web/)."""
import sys, copy
sys.path.insert(0, ".")
from difflib import SequenceMatcher
from app import main, analisis, datos
from esquema import normalizar, CAMPOS_CRITICOS
from evaluar import emparejar
docs = {d["id"]: d for d in datos.documentos()}; golds = main.patrones(); cache = {}
def texto(d):
    if d not in cache: cache[d] = main.cuerpo(datos.texto_de(docs[d]))
    return cache[d]
def cerca(a, b, u):
    a, b = (normalizar(a) or "").replace(" ", ""), (normalizar(b) or "").replace(" ", "")
    return bool(a) and bool(b) and (a == b or SequenceMatcher(None, a, b).ratio() >= u)
def tolerar(gold, pred, u):
    """Si el valor del modelo esta a menos de (1-u) de distancia del patron, se cuenta como el del patron."""
    pred = copy.deepcopy(pred)
    pares = emparejar(gold.get("carreras", []), pred.get("carreras", []))
    nuevas = []
    for g, p in pares:
        if not p: continue
        for k in CAMPOS_CRITICOS:
            if g and cerca(g.get(k), p.get(k), u): p[k] = g[k]
        nuevas.append(p)
    pred["carreras"] = nuevas
    return pred
for exp_id in sys.argv[1:]:
    exp, res = main.resultados(exp_id); por = {}
    for r in res: por.setdefault(r["config"], {})[r["doc"]] = r
    print("==", exp.get("nombre"))
    for config in exp["configs"]:
        rs = por[config]; reales = sorted(d for d in rs if d in golds)
        out = [config.ljust(18)]
        for nombre, u in (("estricta", None), ("sin espacios", 1.0), ("tolerante 0,90", 0.90), ("tolerante 0,85", 0.85)):
            pares = [(golds[d], tolerar(golds[d], rs[d]["registro"], u) if u else rs[d]["registro"], texto(d)) for d in reales]
            m = analisis.resumen_config(pares)
            out.append(f"{nombre}: {m['f1_critico']:.2f}/{m['f1_minimo']:.2f}")
        print("  ".join(out))
