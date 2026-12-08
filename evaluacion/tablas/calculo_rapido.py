"""
calcular_experimento de la aplicacion, con dos aceleraciones que no cambian el resultado:

1. Las configuraciones se calculan en procesos paralelos (cada IC usa su propia semilla fija, 42).
2. evaluar() suma conteos por documento; el remuestreo repite los mismos documentos, asi que
   el conteo de cada documento se calcula una vez y se reutiliza.

Se valido el 6-dic-2026 contra calcular_experimento en serie sobre la corrida de calibracion
20261113T231901-3896: el JSON resultante es identico. Con 2.000 replicas pasa de mas de tres
horas a menos de dos minutos.

Uso (desde web/): TABLA=... BUCKET=... COLA=x .venv/bin/python <ruta>/calculo_rapido.py <exp_id> <salida.json> [replicas]
"""
import json, sys, time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "web"))

def _acelerar():
    """Memoriza el conteo por documento: evaluar() suma conteos por documento y el remuestreo
    repite los mismos documentos; el resultado es identico, sin volver a normalizar el texto."""
    import evaluar as ev
    from app import analisis
    from esquema import normalizar
    claves = ("vp", "fn", "error", "sustitucion", "alucinacion", "tn")
    cache = {}
    def conteo(item):
        k = id(item)
        if k not in cache:
            patron, pred = item[0], item[1]
            texto = normalizar(item[2]) or "" if len(item) > 2 and item[2] is not None else None
            cuenta = {c: dict.fromkeys(claves, 0) for c in ev.CAMPOS}
            for g, p in ev.emparejar(patron.get("carreras", []), pred.get("carreras", [])):
                for c in ev.CAMPOS:
                    cuenta[c][ev.clasificar(g.get(c), p.get(c), texto)] += 1
            cache[k] = (item, cuenta)
        return cache[k][1]
    original = ev.evaluar
    def evaluar(pares_docs):
        total = {c: dict.fromkeys(claves, 0) for c in ev.CAMPOS}
        for item in pares_docs:
            for c, d in conteo(item).items():
                for x, n in d.items():
                    total[c][x] += n
        # Reutiliza el calculo de metricas original sobre conteos: se le pasa un documento sintetico.
        return _metricas(total, claves)
    ev.evaluar = evaluar
    analisis.evaluar = evaluar

def _metricas(cuenta, claves):
    metricas = {}
    for c, k in cuenta.items():
        fp = k["error"] + k["sustitucion"] + k["alucinacion"]
        fn = k["fn"] + k["error"] + k["sustitucion"]
        prec = k["vp"] / (k["vp"] + fp) if k["vp"] + fp else None
        rec = k["vp"] / (k["vp"] + fn) if k["vp"] + fn else None
        denominador = 2 * k["vp"] + fp + fn
        emitidos = k["vp"] + k["error"] + k["sustitucion"] + k["alucinacion"]
        total = sum(k.values())
        metricas[c] = {**{f"n_{x}": k[x] for x in claves},
                       "precision": prec, "recall": rec,
                       "f1": 2 * k["vp"] / denominador if denominador else None,
                       "exacta": (k["vp"] + k["tn"]) / total if total else None,
                       "exacta_sin_nulos": k["vp"] / (total - k["tn"]) if total - k["tn"] else None,
                       "alucinacion": (k["alucinacion"] + k["sustitucion"]) / emitidos if emitidos else None,
                       "alucinacion_inventada": k["alucinacion"] / emitidos if emitidos else None,
                       "emitidos": emitidos}
    return metricas

def una(args):
    exp_id, config, rep = args
    from app import main
    _acelerar()
    exp, res = main.resultados(exp_id)
    todas = list(exp["configs"])
    exp["configs"] = [config]
    # Mismos documentos comunes que con todas las configuraciones.
    por = {}
    for r in res: por.setdefault(r["config"], set()).add(r["doc"])
    comunes = set.intersection(*(por.get(c, set()) for c in todas))
    res = [r for r in res if r["config"] == config and r["doc"] in comunes]
    t = time.time()
    c = main.calcular_experimento(exp, res, repeticiones=rep)
    print(f"  {config}: {time.time()-t:.0f}s", flush=True)
    return json.loads(json.dumps(c["filas"][0], default=str))

if __name__ == "__main__":
    exp_id, salida = sys.argv[1], sys.argv[2]
    rep = int(sys.argv[3]) if len(sys.argv) > 3 else 2000
    from app import main
    exp, res = main.resultados(exp_id)
    t = time.time()
    base = main.calcular_experimento(exp, res, repeticiones=0)   # todo lo que no es remuestreo
    print(f"base: {time.time()-t:.0f}s", flush=True)
    with ProcessPoolExecutor(max_workers=min(8, len(exp["configs"]))) as ex:
        filas = list(ex.map(una, [(exp_id, c, rep) for c in exp["configs"]]))
    por_config = {f["config"]: f for f in filas}
    for f in base["filas"]:
        p = por_config[f["config"]]
        for k in ("ic", "control"):
            if k in p: f[k] = p[k]
    base["repeticiones"] = rep
    open(salida, "w").write(json.dumps(base, ensure_ascii=False, default=str))
    print("listo", salida, f"{time.time()-t:.0f}s")
