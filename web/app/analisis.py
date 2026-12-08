"""
Calculos que la web muestra: acuerdo entre anotadores y metricas de los
experimentos frente al patron de referencia. Reutiliza evaluar.py, de modo que
las cifras de la web son las mismas que produce la linea de comandos.

Criterios de la hipotesis (seccion 1.4), tal como se implementan:
  superioridad   McNemar exacto por campo critico y por subconjunto (completo y
                 optico degradado), cada configuracion frente a E1, con Holm sobre
                 TODA la familia (configuraciones x campos x subconjuntos).
  suficiencia    en CADA campo critico: F1 >= umbral y alucinacion <= 2 %, con
                 umbral = min(0,90; F1 entre anotadores del campo).
  reproduccion   sensibilidad y precision de las alertas >= 0,90 (propagacion).
"""

import random
from collections import Counter
from difflib import SequenceMatcher

import jsonschema

from esquema import CAMPOS_ARTICULO, CAMPOS_CRITICOS, ESQUEMA, completar_nulos, normalizar  # noqa: E402
from evaluar import (aciertos_por_ranura, anclado, emparejar, evaluar, holm,  # noqa: E402
                     ic_f1, mcnemar)
from verificar import verificar  # noqa: E402

CAMPOS = CAMPOS_ARTICULO + ["itinerarios"]
UMBRAL_F1, UMBRAL_ALUCINACION = 0.90, 0.02
SUBCONJUNTOS = ("completo", "optico_degradado")
# Campos con un conjunto acotado de valores: ademas de la coincidencia, kappa.
CATEGORICOS = ["tipo_tramite", "nivel", "modalidad", "tipo_formacion"]

_VALIDADOR = jsonschema.Draft202012Validator(ESQUEMA)
_TIPOS_VIOLACION = {"enum": "valor fuera de lista", "additionalProperties": "campo extra",
                    "type": "tipo incorrecto", "anyOf": "tipo incorrecto", "required": "campo faltante"}


def validar(registro) -> tuple:
    """(cumple el esquema, tipo de la primera violacion) tras completar los nulos omitidos."""
    # La violacion mas superficial describe mejor el fallo (p. ej. una carrera que es texto).
    errores = sorted(_VALIDADOR.iter_errors(completar_nulos(registro)), key=lambda e: len(e.path))
    if not errores:
        return True, None
    return False, _TIPOS_VIOLACION.get(errores[0].validator, errores[0].validator)


def kappa(pares: list) -> float | None:
    """Kappa de Cohen para pares (a, b) de etiquetas (None cuenta como una etiqueta)."""
    n = len(pares)
    if n == 0:
        return None
    observado = sum(1 for a, b in pares if a == b) / n
    ca, cb = Counter(a for a, _ in pares), Counter(b for _, b in pares)
    esperado = sum(ca[k] * cb[k] for k in set(ca) | set(cb)) / n ** 2
    return 1.0 if esperado == 1 else (observado - esperado) / (1 - esperado)


# ── Acuerdo entre anotadores ────────────────────────────────────────────────

def acuerdo(anotaciones_por_doc: dict) -> dict:
    """anotaciones_por_doc: {doc_id: (registro_a, registro_b)} con las dos anotaciones enviadas.

    Por campo, como en la seccion 1.6: F1 de una anotacion respecto de la otra
    (la que fija el umbral de suficiencia), coincidencia exacta y, en los campos
    categoricos, kappa de Cohen; ademas, kappa de presencia (consta / no consta).
    """
    pares_docs = [(a, b) for a, b in anotaciones_por_doc.values()]
    f1 = evaluar(pares_docs) if pares_docs else {}
    valores = {c: [] for c in CAMPOS}
    for a, b in pares_docs:
        for ca, cb in emparejar(a.get("carreras", []), b.get("carreras", [])):
            for c in CAMPOS:
                valores[c].append((normalizar(ca.get(c)), normalizar(cb.get(c))))
    salida = {}
    for c, pares in valores.items():
        con_dato = [(a, b) for a, b in pares if a is not None or b is not None]
        salida[c] = {
            "n": len(pares),
            "f1": f1.get(c, {}).get("f1"),
            "exacta": (sum(1 for a, b in con_dato if a == b) / len(con_dato)) if con_dato else None,
            "kappa": kappa(pares) if c in CATEGORICOS else None,
            "kappa_presencia": kappa([(a is not None, b is not None) for a, b in pares]),
            "critico": c in CAMPOS_CRITICOS,
        }
    return salida


def umbrales(acuerdo_prueba: dict | None) -> dict:
    """Umbral de F1 por campo critico: min(0,90; F1 entre anotadores), seccion 1.4."""
    salida = {}
    for c in CAMPOS_CRITICOS:
        iaa = (acuerdo_prueba or {}).get(c, {}).get("f1")
        salida[c] = {"umbral": min(UMBRAL_F1, iaa) if iaa is not None else UMBRAL_F1,
                     "ajustado": iaa is not None and iaa < UMBRAL_F1, "f1_anotadores": iaa}
    return salida


# ── Desempeno por configuracion ─────────────────────────────────────────────

def resumen_config(pares_docs: list, umbral: dict | None = None) -> dict:
    """Metricas de los campos criticos y criterio de suficiencia campo a campo."""
    m = evaluar(pares_docs)
    umbral = umbral or umbrales(None)
    por_campo = {}
    for c in CAMPOS_CRITICOS:
        x = m[c]
        cumple = (x["f1"] is not None and x["f1"] >= umbral[c]["umbral"]
                  and (x["alucinacion"] or 0) <= UMBRAL_ALUCINACION)
        por_campo[c] = {**x, "umbral": umbral[c]["umbral"], "cumple": cumple}
    f1s = [por_campo[c]["f1"] for c in CAMPOS_CRITICOS if por_campo[c]["f1"] is not None]
    aluc = [por_campo[c]["alucinacion"] for c in CAMPOS_CRITICOS if por_campo[c]["alucinacion"] is not None]
    exactas = [por_campo[c]["exacta"] for c in CAMPOS_CRITICOS if por_campo[c]["exacta"] is not None]
    return {
        "por_campo": por_campo,
        "f1_critico": sum(f1s) / len(f1s) if f1s else None,
        "f1_minimo": min(f1s) if f1s else None,
        "alucinacion_maxima": max(aluc) if aluc else None,
        "exacta_critica": sum(exactas) / len(exactas) if exactas else None,
        "suficiencia": bool(f1s) and all(por_campo[c]["cumple"] for c in CAMPOS_CRITICOS),
    }


def ic_por_campo(pares_docs: list, estratos: list, repeticiones: int = 500) -> dict:
    """IC al 95 % de la F1 de cada campo critico y de su media, remuestreando documentos por estrato."""
    salida = {c: ic_f1(pares_docs, c, repeticiones=repeticiones, estratos=estratos) for c in CAMPOS_CRITICOS}
    salida["_media"] = _ic_remuestreo(
        [pares_docs], lambda m: resumen_config(m[0])["f1_critico"], repeticiones, estratos)
    return salida


def _ic_remuestreo(listas: list, estadistico, repeticiones: int, estratos: list | None = None,
                   semilla: int = 42) -> tuple:
    """IC percentil al 95 %. `listas` son listas alineadas por documento (pareadas): se
    remuestrean los mismos indices en todas, dentro de cada estrato si se indica."""
    import random
    azar = random.Random(semilla)
    grupos = {}
    for i, e in enumerate(estratos or [None] * len(listas[0])):
        grupos.setdefault(e, []).append(i)
    valores = []
    for _ in range(repeticiones):
        idx = [azar.choice(g) for g in grupos.values() for _ in g]
        v = estadistico([[l[i] for i in idx] for l in listas])
        if v is not None:
            valores.append(v)
    if not valores:
        return (None, None)
    valores.sort()
    return valores[int(0.025 * len(valores))], valores[int(0.975 * len(valores)) - 1]


def control_pareado(original: list, degradado: list, umbral: dict, repeticiones: int = 500) -> dict:
    """Gemelos de control: diferencia de F1 critica media (degradado - digital) con IC por
    remuestreo pareado de documentos. El patron de un gemelo es el de su original (valor
    verdadero), no el texto degradado: mide cuanto se pierde del contenido real."""
    f1 = lambda m: resumen_config(m, umbral)["f1_critico"]
    f_o, f_d = f1(original), f1(degradado)
    dif = (lambda m: (f1(m[1]) - f1(m[0])) if f1(m[0]) is not None and f1(m[1]) is not None else None)
    return {"n": len(original), "f1_digital": f_o, "f1_degradado": f_d,
            "diferencia": (f_d - f_o) if f_o is not None and f_d is not None else None,
            "ic": _ic_remuestreo([original, degradado], dif, repeticiones)}


def superioridad(docs_por_config: dict, estrato_de: dict) -> dict:
    """McNemar de cada configuracion frente a E1, por campo critico y subconjunto, con Holm.

    docs_por_config: {config: [(doc_id, patron, prediccion)]} con los mismos documentos.
    Devuelve {config: {campo: {subconjunto: {p, p_holm, b, c, significativo, favorable}}},
    y el criterio: la configuracion supera a E1 en todos los campos criticos en
    ambos subconjuntos, con diferencia significativa y a su favor.
    """
    if "E1" not in docs_por_config:
        return {}
    pruebas, detalle = {}, {}
    for config, docs in docs_por_config.items():
        if config == "E1":
            continue
        for sub in SUBCONJUNTOS:
            filtro = (lambda d: True) if sub == "completo" else (lambda d, s=sub: estrato_de.get(d) == s)
            base = aciertos_por_ranura([x for x in docs_por_config["E1"] if filtro(x[0])], CAMPOS_CRITICOS)
            otra = aciertos_por_ranura([x for x in docs if filtro(x[0])], CAMPOS_CRITICOS)
            for c in CAMPOS_CRITICOS:
                claves = sorted(k for k in base if k[2] == c and k in otra)
                if not claves:
                    continue
                r = mcnemar([otra[k] for k in claves], [base[k] for k in claves])
                pruebas[(config, c, sub)] = r["p"]
                detalle[(config, c, sub)] = {**r, "favorable": r["b"] > r["c"], "n": len(claves)}
    ajustados = holm(pruebas)
    salida = {}
    for (config, c, sub), d in detalle.items():
        a = ajustados[(config, c, sub)]
        salida.setdefault(config, {}).setdefault(c, {})[sub] = {
            **d, "p_holm": a["p_holm"], "significativo": a["significativo"] and d["favorable"]}
    for config, campos in salida.items():
        campos["_criterio"] = all(campos.get(c, {}).get(s, {}).get("significativo")
                                  for c in CAMPOS_CRITICOS for s in SUBCONJUNTOS)
        # La hipotesis habla de modelos con salida guiada por esquema: solo E3 decide; E2 es contraste.
        campos["_decide"] = config.startswith("E3")
    return salida


def mejor_configuracion(filas: list) -> str | None:
    """Regla fijada antes de congelar: entre las E3, la de mayor F1 critica minima en el
    conjunto completo; desempata la F1 critica media."""
    e3 = [f for f in filas if f["config"].startswith("E3") and f.get("f1_minimo") is not None]
    return max(e3, key=lambda f: (f["f1_minimo"], f["f1_critico"] or 0))["config"] if e3 else None


# ── Reconstruccion silenciosa ───────────────────────────────────────────────

def _ediciones(a: str, b: str) -> int:
    """Distancia de Levenshtein (valores cortos: suficiente con programacion dinamica)."""
    previa = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        actual = [i]
        for j, cb in enumerate(b, 1):
            actual.append(min(previa[j] + 1, actual[j - 1] + 1, previa[j - 1] + (ca != cb)))
        previa = actual
    return previa[-1]


def reconstruccion(pares_con_texto: list) -> dict:
    """Valores que el modelo devolvio «corregidos»: distintos del patron, no anclados en
    el texto, pero a 1 o 2 ediciones del valor del patron (o similitud >= 0,9 en valores
    largos). Es el mecanismo de la inconsistencia enmascarada (seccion 1.6)."""
    emitidos = reconstruidos = 0
    for patron, pred, texto in pares_con_texto:
        doc = normalizar(texto) or ""
        for g, p in emparejar(patron.get("carreras", []), pred.get("carreras", [])):
            for c in CAMPOS_ARTICULO:
                v = p.get(c)
                if v is None or c == "tipo_tramite":
                    continue
                emitidos += 1
                nv, ng = normalizar(v), normalizar(g.get(c))
                if ng and nv != ng and not anclado(v, doc) and (
                        _ediciones(nv, ng) <= 2 or SequenceMatcher(None, nv, ng).ratio() >= 0.9):
                    reconstruidos += 1
    return {"emitidos": emitidos, "reconstruidos": reconstruidos,
            "tasa": reconstruidos / emitidos if emitidos else None}


# ── Propagacion del error a la verificacion (seccion 1.6) ───────────────────

def propagacion(pares_docs: list) -> dict:
    """Compara las alertas R1-R3 del patron (reales) con las del enfoque (observadas).

      detectada     alerta real que el enfoque tambien levanta
      falsa_alerta  el enfoque alerta donde el patron no tiene inconsistencia
      enmascarada   alerta real que el enfoque no levanta porque su valor la oculta
      omitida       alerta real que no se evalua porque el enfoque dejo vacio un campo
    R2 usa la fecha del patron para elegir la version del catalogo en ambos lados.
    Las reglas sin catalogo vigente («pendiente») se cuentan aparte.
    """
    cuenta = Counter()
    pares_alerta = []
    for patron, pred in pares_docs:
        fecha = patron.get("fecha")
        for g, p in emparejar(patron.get("carreras", []), pred.get("carreras", [])):
            vg = {x["regla"]: x["estado"] for x in verificar({"fecha": fecha, "carreras": [g]})[0]} if g else {}
            vp = {x["regla"]: x["estado"] for x in verificar({"fecha": fecha, "carreras": [p]})[0]} if p else {}
            for regla in ("R1", "R2", "R3"):
                eg, ep = vg.get(regla, "no_aplica"), vp.get(regla, "no_aplica")
                if "pendiente" in (eg, ep):
                    cuenta["pendiente"] += 1
                    continue
                if eg == "alerta":
                    cuenta["detectada" if ep == "alerta" else "enmascarada" if ep == "cumple" else "omitida"] += 1
                elif ep == "alerta":
                    cuenta["falsa_alerta"] += 1
                if eg != "no_aplica" or ep != "no_aplica":
                    pares_alerta.append((eg == "alerta", ep == "alerta"))
    reales = cuenta["detectada"] + cuenta["enmascarada"] + cuenta["omitida"]
    observadas = cuenta["detectada"] + cuenta["falsa_alerta"]
    sens = cuenta["detectada"] / reales if reales else None
    prec = cuenta["detectada"] / observadas if observadas else None
    return {**{k: cuenta[k] for k in ("detectada", "falsa_alerta", "enmascarada", "omitida", "pendiente")},
            "sensibilidad": sens, "precision": prec,
            "kappa": kappa(pares_alerta) if pares_alerta else None,
            "reproduccion": sens is not None and prec is not None and sens >= 0.9 and prec >= 0.9}


def anclaje_medio(registros_y_textos: list) -> float | None:
    from evaluar import anclaje
    em = an = 0
    for registro, texto in registros_y_textos:
        a = anclaje(registro, texto)
        em, an = em + a["emitidos"], an + a["anclados"]
    return an / em if em else None
