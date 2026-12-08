#!/usr/bin/env python3
"""
Evaluacion de la extraccion contra el patron de referencia (seccion 1.6).

Metricas por campo, acumuladas sobre todas las carreras:
  - precision, exhaustividad (recall), F1 y coincidencia exacta;
  - tasa de alucinacion, con la definicion aprobada (seccion 1.3): valores
    emitidos que NO CONSTAN en el documento, sobre el total de valores emitidos;
  - McNemar pareado y ajuste de Holm (con p ajustados); IC por remuestreo de
    documentos, estratificado si se indican estratos.

Conteo de un campo, con valores normalizados (esquema.normalizar):
  patron null,  prediccion null                 -> verdadero negativo (tn)
  patron null,  prediccion valor                -> FP + alucinacion (H1: valor inventado)
  patron valor, prediccion null                 -> FN
  patron valor, prediccion igual                -> VP
  patron valor, prediccion otra, ANCLADA        -> FP + FN («error»: copio otro fragmento del texto)
  patron valor, prediccion otra, NO ANCLADA     -> FP + FN + alucinacion (H2: «sustitucion»)
Una prediccion esta «anclada» si aparece en el texto de entrada como palabras
completas. Sin el texto no se puede distinguir H2 y se cuenta como «error».

Emparejamiento de carreras (cada resolucion aprueba ~3,4): primero por
denominacion identica (desempatando por campos coincidentes), luego por la
mayor similitud de denominacion >= 0,80; lo que no se empareja es una carrera
omitida (patron sin prediccion) o inventada (prediccion sin patron). Nunca se
empareja «por orden»: eso cruzaba carreras ante un solo error de OCR.

Uso:
    python3 evaluar.py --patron 03_Datos/anotados --prediccion resultados/e3_sonnet
"""

import argparse
import json
import random
import sys
from difflib import SequenceMatcher
from math import comb
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from esquema import CAMPOS_ARTICULO, normalizar  # noqa: E402

CAMPOS = CAMPOS_ARTICULO + ["itinerarios"]
SIMILITUD_CARRERA = 0.80


def _sim(a, b) -> float:
    a, b = normalizar(a), normalizar(b)
    if not a or not b:
        return 0.0
    return 1.0 if a == b else SequenceMatcher(None, a, b).ratio()


def _coincidencias(g: dict, p: dict) -> int:
    return sum(1 for c in CAMPOS if normalizar(g.get(c)) is not None and normalizar(g.get(c)) == normalizar(p.get(c)))


def emparejar(patron: list, prediccion: list) -> list:
    """[(carrera_patron, carrera_prediccion)] en el orden del patron, luego las inventadas.

    Las carreras omitidas salen como (g, {}) y las inventadas como ({}, p). El
    orden estable (indice del patron) permite parear configuraciones en McNemar.
    """
    asignado = {}                                   # indice patron -> indice prediccion
    libres = set(range(len(prediccion)))
    # 1) Denominacion identica; con duplicados, la que comparte mas campos.
    for i, g in enumerate(patron):
        candidatos = [j for j in libres if normalizar(g.get("carrera"))
                      and normalizar(prediccion[j].get("carrera")) == normalizar(g.get("carrera"))]
        if candidatos:
            j = max(candidatos, key=lambda j: _coincidencias(g, prediccion[j]))
            asignado[i] = j
            libres.discard(j)
    # 2) Mayor similitud de denominacion, de forma voraz, por encima del umbral.
    pendientes = [i for i in range(len(patron)) if i not in asignado]
    candidatos = sorted(((_sim(patron[i].get("carrera"), prediccion[j].get("carrera"))
                          + 0.01 * _coincidencias(patron[i], prediccion[j]), i, j)
                         for i in pendientes for j in libres), reverse=True)
    for puntaje, i, j in candidatos:
        if puntaje < SIMILITUD_CARRERA:
            break
        if i in asignado or j not in libres:
            continue
        asignado[i] = j
        libres.discard(j)
    pares = [(g, prediccion[asignado[i]] if i in asignado else {}) for i, g in enumerate(patron)]
    return pares + [({}, prediccion[j]) for j in sorted(libres)]


def anclado(valor, texto_normalizado: str) -> bool:
    """El valor aparece en el texto como palabras completas (no como subcadena)."""
    v = normalizar(valor)
    return bool(v) and f" {v} " in f" {texto_normalizado} "


def clasificar(gold, pred, texto_normalizado: str | None = None) -> str:
    g, p = normalizar(gold), normalizar(pred)
    if g is None:
        return "tn" if p is None else "alucinacion"
    if p is None:
        return "fn"
    if g == p:
        return "vp"
    if texto_normalizado is not None and not anclado(pred, texto_normalizado):
        return "sustitucion"
    return "error"


def resultado_campo(gold, pred) -> str:
    """Compatibilidad: clasificacion sin texto (no distingue la sustitucion)."""
    return clasificar(gold, pred)


def evaluar(pares_docs: list) -> dict:
    """pares_docs: [(patron, prediccion)] o [(patron, prediccion, texto_de_entrada)] por documento."""
    claves = ("vp", "fn", "error", "sustitucion", "alucinacion", "tn")
    cuenta = {c: dict.fromkeys(claves, 0) for c in CAMPOS}
    for item in pares_docs:
        patron, pred = item[0], item[1]
        texto = normalizar(item[2]) or "" if len(item) > 2 and item[2] is not None else None
        for g, p in emparejar(patron.get("carreras", []), pred.get("carreras", [])):
            for c in CAMPOS:
                cuenta[c][clasificar(g.get(c), p.get(c), texto)] += 1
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
                       # F1 = 0 (no None) cuando hay casos pero ningun acierto: si no, un campo
                       # que nunca se extrae desapareceria de la media y la inflaria.
                       "f1": 2 * k["vp"] / denominador if denominador else None,
                       "exacta": (k["vp"] + k["tn"]) / total if total else None,
                       "exacta_sin_nulos": k["vp"] / (total - k["tn"]) if total - k["tn"] else None,
                       "alucinacion": (k["alucinacion"] + k["sustitucion"]) / emitidos if emitidos else None,
                       "alucinacion_inventada": k["alucinacion"] / emitidos if emitidos else None,
                       "emitidos": emitidos}
    return metricas


def anclaje(registro: dict, documento: str) -> dict:
    """Proporcion de valores emitidos presentes en el documento como palabras completas."""
    doc = normalizar(documento) or ""
    emitidos = anclados = 0
    no_anclados = []
    for carrera in registro.get("carreras", []):
        for c in CAMPOS_ARTICULO:
            v = carrera.get(c)
            if v is None or c == "tipo_tramite":     # tipo_tramite es una categoria, no un literal
                continue
            emitidos += 1
            if anclado(v, doc):
                anclados += 1
            else:
                no_anclados.append({"campo": c, "valor": v})
    return {"emitidos": emitidos, "anclados": anclados,
            "tasa_anclaje": anclados / emitidos if emitidos else None, "no_anclados": no_anclados}


def mcnemar(aciertos_a: list, aciertos_b: list) -> dict:
    """McNemar exacto (binomial) sobre aciertos pareados de igual longitud.

    Devuelve p bilateral y los discordantes: b = solo A acierta, c = solo B acierta.
    """
    if len(aciertos_a) != len(aciertos_b):
        raise ValueError("McNemar exige vectores pareados de la misma longitud")
    b = sum(1 for x, y in zip(aciertos_a, aciertos_b) if x and not y)
    c = sum(1 for x, y in zip(aciertos_a, aciertos_b) if y and not x)
    n = b + c
    p = 1.0 if n == 0 else min(1.0, 2 * sum(comb(n, i) for i in range(0, min(b, c) + 1)) / 2 ** n)
    return {"p": p, "b": b, "c": c}


def holm(p_valores: dict, alfa: float = 0.05) -> dict:
    """Holm (1979): p ajustados (monotonos) y decision, para {nombre: p}."""
    orden = sorted(p_valores.items(), key=lambda kv: kv[1])
    m, previo, salida = len(orden), 0.0, {}
    for i, (nombre, p) in enumerate(orden):
        previo = max(previo, min(1.0, (m - i) * p))
        salida[nombre] = {"p": p, "p_holm": previo, "significativo": previo <= alfa}
    return salida


def ic_f1(pares_docs: list, campo: str, repeticiones: int = 2000, semilla: int = 42,
          estratos: list | None = None) -> tuple:
    """IC al 95 % de la F1 de un campo por remuestreo de DOCUMENTOS (no de articulos:
    los articulos de una resolucion no son independientes). Con `estratos`
    (una etiqueta por documento) se remuestrea dentro de cada estrato."""
    azar = random.Random(semilla)
    grupos = {}
    for i, e in enumerate(estratos or [None] * len(pares_docs)):
        grupos.setdefault(e, []).append(pares_docs[i])
    valores = []
    for _ in range(repeticiones):
        muestra = [azar.choice(g) for g in grupos.values() for _ in g]
        f1 = evaluar(muestra)[campo]["f1"]
        if f1 is not None:
            valores.append(f1)
    valores.sort()
    if not valores:
        return (None, None)
    return valores[int(0.025 * len(valores))], valores[int(0.975 * len(valores)) - 1]


def aciertos_por_ranura(docs: list, campos: list) -> dict:
    """{(documento, indice de la carrera en el patron, campo): acierto} para McNemar.

    docs: [(id_documento, patron, prediccion)]. Solo cuentan las ranuras del
    patron, de modo que dos configuraciones producen exactamente las mismas
    claves; una carrera omitida cuenta como fallo y las inventadas se reportan
    aparte (como alucinacion), no aqui.
    """
    salida = {}
    for doc_id, patron, pred in docs:
        pares = emparejar(patron.get("carreras", []), pred.get("carreras", []))
        for i, (g, p) in enumerate(pares[:len(patron.get("carreras", []))]):
            for c in campos:
                salida[(doc_id, i, c)] = clasificar(g.get(c), p.get(c)) in ("vp", "tn")
    return salida


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--patron", required=True, help="carpeta con un JSON anotado por documento")
    ap.add_argument("--prediccion", required=True, help="carpeta con la salida de un enfoque")
    args = ap.parse_args()

    pares = []
    for ruta in sorted(Path(args.patron).glob("*.json")):
        pred = Path(args.prediccion) / ruta.name
        if pred.exists():
            pares.append((json.loads(ruta.read_text(encoding="utf-8")),
                          json.loads(pred.read_text(encoding="utf-8"))))
    if not pares:
        print("No hay documentos en comun entre patron y prediccion.", file=sys.stderr)
        return 1
    print(json.dumps(evaluar(pares), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
