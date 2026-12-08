#!/usr/bin/env python3
"""
Clasifica por causa los desacuerdos entre las dos anotaciones de la calibracion.

Respalda los parrafos de la seccion 4.2 que siguen a la Tabla 15 y las propuestas
D6-D15 de la guia de anotacion. Solo lee la tabla; las carreras se alinean por
posicion, igual que en la pagina «Acuerdo» de la aplicacion. La clasificacion es
una comparacion de cadenas: igual; vacio en un solo anotador; diferencia solo de
espacios; solo de mayusculas, tildes o puntuacion; codigo numerico delante; un
valor contenido en el otro; pocas ediciones (texto literal frente a corregido,
hasta el 25 % de la longitud); y valores distintos.

Uso:  TABLA=<tabla de infra/salidas.json> ../../web/.venv/bin/python desacuerdos.py
"""
import os
import boto3, json, re, unicodedata
from collections import Counter, defaultdict
t = boto3.resource("dynamodb", region_name="us-east-1").Table(os.environ["TABLA"])
items, kw = [], {}
while True:
    r = t.scan(**kw); items += r["Items"]
    if "LastEvaluatedKey" not in r: break
    kw = {"ExclusiveStartKey": r["LastEvaluatedKey"]}
meta, anots = {}, defaultdict(dict)
for i in items:
    if not i["pk"].startswith("DOC#"): continue
    did = i["pk"][4:]
    if i["sk"] == "META" and i.get("particion") == "calibracion": meta[did] = i
    elif i["sk"].startswith("ANOT#") and i.get("estado") == "enviada":
        anots[did][i["sk"][5:]] = (json.loads(i["registro"]), i.get("calidad"))
def norm(s):
    s = unicodedata.normalize("NFKD", s); s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"[\s\.,;:\-]+", " ", s).strip().lower()
def lev(a, b):
    p = list(range(len(b)+1))
    for i, x in enumerate(a, 1):
        q = [i]
        for j, y in enumerate(b, 1): q.append(min(p[j]+1, q[j-1]+1, p[j-1]+(x != y)))
        p = q
    return p[-1]
def tipo(a, b):
    if a == b: return "igual"
    if a in (None, "") or b in (None, ""): return "uno_vacio"
    if isinstance(a, list) or isinstance(b, list): return "distinto"
    a, b = str(a), str(b)
    if re.sub(r"\s+", " ", a).strip() == re.sub(r"\s+", " ", b).strip(): return "solo_espacios"
    if norm(a) == norm(b): return "mayus_tildes_puntuacion"
    na, nb = norm(a), norm(b)
    if re.sub(r"^\(?\d+\)?\s*", "", na) == re.sub(r"^\(?\d+\)?\s*", "", nb): return "codigo_delante"
    if na in nb or nb in na: return "uno_contiene_al_otro"
    if lev(na, nb) <= max(2, 0.25*max(len(na), len(nb))): return "ocr_literal_vs_corregido"
    return "distinto"
CAMPOS = ["articulo","tipo_tramite","institucion","carrera","titulo","nivel","tipo_formacion","campo_amplio","campo_especifico","campo_detallado","modalidad","lugar","codigo_carrera","itinerarios"]
tab = defaultdict(Counter); ncar = Counter(); tr = Counter(); cal = Counter(); res = defaultdict(Counter)
quien_vacio = defaultdict(Counter)
for did, m in meta.items():
    us = [u for u in m.get("asignados", []) if u in anots[did]]
    if len(us) < 2: continue
    (ra, ca), (rb, cb) = anots[did][us[0]], anots[did][us[1]]
    cal["igual" if ca == cb else f"{ca} vs {cb}"] += 1
    for k in ("codigo_resolucion", "fecha"): res[k][tipo(ra.get(k), rb.get(k))] += 1
    A, B = ra.get("carreras") or [], rb.get("carreras") or []
    ncar["igual" if len(A) == len(B) else "distinto_numero"] += 1
    for x, y in zip(A, B):
        for c in CAMPOS:
            tp = tipo(x.get(c), y.get(c)); tab[c][tp] += 1
            if tp == "uno_vacio": quien_vacio[c][us[0].split("@")[0][:6] if x.get(c) in (None, "") else us[1].split("@")[0][:6]] += 1
        ta, tb = x.get("tabla_resumen"), y.get("tabla_resumen")
        tr["ambos" if ta and tb else "ninguno" if not ta and not tb else "solo_uno"] += 1
cols = ["igual","uno_vacio","solo_espacios","mayus_tildes_puntuacion","codigo_delante","uno_contiene_al_otro","ocr_literal_vs_corregido","distinto"]
print("docs:", sum(ncar.values()), "| nº carreras:", dict(ncar), "| calidad:", dict(cal))
print("resolucion:", {k: dict(v) for k, v in res.items()})
print("tabla resumen por carrera alineada:", dict(tr))
print(f"{'campo':18}" + "".join(f"{c[:9]:>10}" for c in cols))
for c in CAMPOS: print(f"{c:18}" + "".join(f"{tab[c][k]:>10}" for k in cols))
print("quién dejó vacío:", {c: dict(v) for c, v in quien_vacio.items()})
