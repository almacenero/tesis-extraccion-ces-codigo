"""
Laboratorio del grupo, dentro del protocolo aprobado (secciones 1.3, 1.6 y Cap. 3).

Que se puede ajustar: la instruccion (una sola, identica para todos los modelos),
el modo (E2 libre / E3 esquema) y la seleccion de modelos. No se entrena, no se
ajusta ningun modelo y no se ponen ejemplos en la instruccion: la hipotesis es
sin ejemplos.

Particiones (seccion 1.6):
  calibracion  30 articulos ajenos al corpus de evaluacion: guia de anotacion y
               desarrollo de la instruccion. Aqui se experimenta libremente.
  prueba       los 300 articulos del patron de referencia. Bloqueada: solo se
               evalua sobre ella con un protocolo congelado, una vez por protocolo.

Un protocolo congelado fija la version de la instruccion, las configuraciones y
el identificador exacto de cada modelo. Su corrida sobre la prueba es la cifra
que va al Cap. 4.
"""

import hashlib
import json
import random
from collections import Counter

from . import config as cfg
from . import datos, extraccion

from esquema import CAMPOS_ARTICULO, normalizar  # noqa: E402
from evaluar import emparejar, resultado_campo  # noqa: E402

ESTRATOS = ("digital", "optico_legible", "optico_degradado")
CUOTAS_PRUEBA = {"digital": 100, "optico_legible": 100, "optico_degradado": 100}   # documentos sorteados
CUOTA_ARTICULOS = 100        # articulos adjudicados por estrato: 300 en total, como el protocolo aprobado
POR_ESTRATO_CALIBRACION = 10


# ── Estratos y muestra ──────────────────────────────────────────────────────

def _senales(doc: dict) -> dict:
    s = doc.get("senales")
    return json.loads(s) if isinstance(s, str) else (s or {})


def estrato(doc: dict) -> str:
    """Estrato de calidad del texto. Provisional hasta calibrar el criterio (κ ≥ 0,80).

    Un documento escaneado es «degradado» si las formulas del CES aparecen
    mutiladas (menos del 60 % intactas) o si mas del 1 % de sus palabras tiene
    patrones de error de OCR; si no, «legible». Los umbrales se fijan en la
    segunda ronda de calibracion (Cap. 3) y se cambian aqui.
    """
    if doc.get("clase") == "digital":
        return "digital"
    s = _senales(doc)
    canonicos = float(s.get("canonicos_hallados", 1))
    sospechoso = float(s.get("ratio_sospechoso", 0))
    return "optico_degradado" if canonicos < 0.6 or sospechoso >= 0.01 else "optico_legible"


def candidatos() -> list:
    """Documentos de carreras (los del piloto y los recolectados de esa categoria)."""
    from . import recolector
    return [d for d in datos.documentos()
            if (d.get("categoria") or recolector.categoria(d.get("descripcion", ""))) == "carrera"]


def generar_muestra(semilla: int = 42) -> dict:
    """Asigna particion y estrato. Solo se ejecuta si aun no hay muestra."""
    docs = candidatos()
    if any(d.get("particion") for d in datos.documentos()):
        raise ValueError("La muestra ya existe: regenerarla invalidaria las anotaciones hechas.")
    azar = random.Random(semilla)
    por_estrato = {e: sorted((d for d in docs if estrato(d) == e), key=lambda d: d["id"]) for e in ESTRATOS}
    resumen = Counter()
    for e, lista in por_estrato.items():
        azar.shuffle(lista)
        cal = lista[:POR_ESTRATO_CALIBRACION]
        pru = lista[POR_ESTRATO_CALIBRACION:POR_ESTRATO_CALIBRACION + CUOTAS_PRUEBA[e]]
        for particion, grupo in (("calibracion", cal), ("prueba", pru)):
            for d in grupo:
                d.update(particion=particion, estrato=e, en_patron=True)
                datos.guardar(d)
                resumen[(particion, e)] += 1
    datos.guardar({"pk": "CONFIG", "sk": "MUESTRA", "tipo": "CONFIG", "creado": datos.ahora(),
                   "semilla": semilla, "disponibles": {e: len(v) for e, v in por_estrato.items()},
                   "resumen": {f"{p}|{e}": n for (p, e), n in resumen.items()}}, "disponibles", "resumen")
    return {f"{p}|{e}": n for (p, e), n in resumen.items()}


# ── Cuota de articulos y anotacion por lotes ────────────────────────────────
#
# La unidad del protocolo es el articulo resolutivo (300), pero se sortean
# resoluciones, y cada una aprueba en promedio unas 3,4 carreras. Por eso los
# documentos de prueba se anotan en un orden aleatorio fijado de antemano y cada
# estrato se cierra al llegar a 100 articulos adjudicados. El orden es previo a
# cualquier resultado, asi que detenerse en la cuota no introduce sesgo.

def ordenar_prueba(semilla: int = 42) -> int:
    """Asigna el orden de anotacion a los documentos de prueba que no lo tienen."""
    hechos = 0
    for e in ESTRATOS:
        docs = sorted((d for d in datos.documentos() if d.get("particion") == "prueba" and d.get("estrato") == e),
                      key=lambda d: d["id"])
        if all("orden" in d for d in docs):
            continue
        random.Random(f"{semilla}-{e}").shuffle(docs)
        for i, d in enumerate(docs):
            d["orden"] = i
            datos.guardar(d)
            hechos += 1
    return hechos


def _prefijos() -> dict:
    """Por estrato: los documentos de prueba en su orden aleatorio y el corte de la cuota.

    El corte k* es la primera posicion del orden en que la suma de articulos
    adjudicados llega a la cuota, contando SOLO el tramo inicial sin huecos: un
    documento asignado pero sin adjudicar detiene la cuenta hasta que se adjudique.
    Asi la muestra analizada es exactamente el prefijo del orden fijado de antemano
    y ningun documento dificil o largo queda fuera en silencio. La unica salvedad son los
    documentos marcados «excluido» (con su motivo), que se reportan aparte en el Cap. 3.
    """
    golds = {g["pk"][4:]: json.loads(g["registro"]) for g in datos.por_tipo("GOLD")}
    salida = {}
    for e in ESTRATOS:
        docs = sorted((d for d in datos.documentos() if d.get("particion") == "prueba" and d.get("estrato") == e),
                      key=lambda d: d.get("orden", 0))
        prefijo, articulos, bloqueante = [], 0, None
        for d in docs:
            if articulos >= CUOTA_ARTICULOS:
                break
            if d.get("excluido"):          # exclusion declarada (p. ej. texto extraido vacio): no cuenta ni bloquea
                continue
            if d["id"] not in golds:
                bloqueante = d["id"]
                break
            prefijo.append(d["id"])
            articulos += len(golds[d["id"]].get("carreras", []))
        salida[e] = {"docs": docs, "prefijo": prefijo, "articulos": articulos, "bloqueante": bloqueante,
                     "golds": golds}
    return salida


def progreso() -> dict:
    """Por estrato: documentos asignados y adjudicados, y articulos del prefijo frente a la cuota."""
    salida = {}
    for e, x in _prefijos().items():
        salida[e] = {"documentos": len(x["docs"]),
                     "asignados": sum(1 for d in x["docs"] if d.get("asignados")),
                     "adjudicados": sum(1 for d in x["docs"] if d["id"] in x["golds"]),
                     "articulos": x["articulos"], "en_corte": len(x["prefijo"]),
                     "bloqueante": x["bloqueante"], "completo": x["articulos"] >= CUOTA_ARTICULOS}
    return salida


def documentos_analizados() -> list:
    """Los documentos de prueba que entran en la evaluacion: el prefijo de cada estrato."""
    return [d for x in _prefijos().values() for d in x["prefijo"]]


def siguiente_lote(por_estrato: int) -> list:
    """Los siguientes documentos sin asignar, en orden, de los estratos que no cumplen la cuota."""
    estado = progreso()
    lote = []
    for e in ESTRATOS:
        if estado[e]["completo"]:
            continue
        pendientes = sorted((d for d in datos.documentos() if d.get("particion") == "prueba"
                             and d.get("estrato") == e and not d.get("asignados") and not d.get("excluido")),
                            key=lambda d: d["orden"])
        lote += pendientes[:por_estrato]
    return lote


def asignar(docs: list, anotadores: list) -> int:
    """Parejas rotativas: dos anotan y el tercero adjudica. Continua la rotacion previa."""
    n = len(anotadores)
    previos = sum(1 for d in datos.documentos() if d.get("asignados"))
    for i, d in enumerate(docs, start=previos):
        d.update(asignados=[anotadores[i % n], anotadores[(i + 1) % n]], adjudicador=anotadores[(i + 2) % n])
        datos.guardar(d)
    return len(docs)


def asignar_verificacion(docs: list, anotadores: list) -> int:
    """Verificacion asistida (desviacion declarada en el Cap. 3): una sola persona por
    documento. Parte de una preanotacion (DOC#<id>/PRE), la verifica contra el PDF y, al
    enviarla, su anotacion pasa a ser el patron. Rota entre los anotadores."""
    n = len(anotadores)
    previos = sum(1 for d in datos.documentos() if d.get("modo") == "verificada")
    for i, d in enumerate(docs, start=previos):
        d.update(asignados=[anotadores[i % n]], modo="verificada")
        d.pop("adjudicador", None)
        datos.guardar(d)
    return len(docs)


def aplanar(registro: dict) -> dict:
    """{clave: valor} con las claves del editor: «fecha», «<i>.<campo>», «<i>.tabla_resumen.<campo>»."""
    plano = {k: registro.get(k) for k in ("codigo_resolucion", "fecha")}
    for i, c in enumerate(registro.get("carreras", [])):
        for k, v in c.items():
            if k == "tabla_resumen":
                for kt, vt in (v or {}).items():
                    plano[f"{i}.tabla_resumen.{kt}"] = vt
            else:
                plano[f"{i}.{k}"] = v
    return plano


def cambios_verificacion(pre: dict, final: dict) -> list:
    """Campos que la persona cambio respecto de la preanotacion (comparacion exacta, salvo
    espacios en los extremos). Las carreras se alinean por contenido, no por posicion."""
    def limpio(v):
        if isinstance(v, list):
            return [str(x).strip() for x in v] or None
        return (str(v).strip() or None) if v is not None else None
    salida = []
    for k in ("codigo_resolucion", "fecha"):
        if limpio(pre.get(k)) != limpio(final.get(k)):
            salida.append({"clave": k, "antes": pre.get(k), "despues": final.get(k)})
    for i, (cf, cp) in enumerate(emparejar(final.get("carreras", []), pre.get("carreras", []))):
        if not cf or not cp:
            salida.append({"clave": f"{i}._carrera", "antes": "presente" if cp else None,
                           "despues": "presente" if cf else None})
            continue
        pf, pp = aplanar({"carreras": [cf]}), aplanar({"carreras": [cp]})
        for k in sorted(set(pf) | set(pp)):
            if k in ("codigo_resolucion", "fecha"):
                continue
            if limpio(pf.get(k)) != limpio(pp.get(k)):
                salida.append({"clave": f"{i}.{k[2:]}", "antes": pp.get(k), "despues": pf.get(k)})
    return salida


# ── Instrucciones versionadas ───────────────────────────────────────────────

def instrucciones() -> list:
    lista = sorted(datos.por_tipo("INSTR"), key=lambda i: i["version"])
    if not lista:                                   # la v1 es la instruccion de la prueba de concepto
        crear_instruccion(extraccion.llm.INSTRUCCION, "sistema", "Instrucción de la prueba de concepto (4.1)")
        lista = datos.por_tipo("INSTR")
    return lista


def instruccion(version: int) -> dict | None:
    return datos.obtener("INSTR", f"V#{version:04d}")


def prueba_iniciada() -> bool:
    """Ya hay al menos un documento de prueba adjudicado."""
    prueba = {d["id"] for d in datos.documentos() if d.get("particion") == "prueba"}
    return any(g["pk"][4:] in prueba for g in datos.por_tipo("GOLD"))


def crear_instruccion(texto: str, autor: str, nota: str) -> int:
    # Escritura condicional: dos guardados simultaneos no pueden quedarse con el mismo numero.
    for _ in range(5):
        version = int(max((i["version"] for i in datos.por_tipo("INSTR")), default=0)) + 1
        try:
            datos.tabla().put_item(Item={
                "pk": "INSTR", "sk": f"V#{version:04d}", "tipo": "INSTR", "creado": datos.ahora(),
                "version": version, "texto": texto.strip(), "autor": autor, "nota": nota.strip(),
                "sha256": hashlib.sha256(texto.strip().encode()).hexdigest()[:12]},
                ConditionExpression="attribute_not_exists(pk)")
            return version
        except datos.tabla().meta.client.exceptions.ConditionalCheckFailedException:
            continue
    raise RuntimeError("No se pudo asignar un número de versión; reintentar.")


# ── Protocolos congelados ───────────────────────────────────────────────────

def protocolos() -> list:
    return sorted(datos.por_tipo("PROT"), key=lambda p: p["creado"], reverse=True)


def congelar(version: int, configs: list, usuario: str, nota: str) -> str:
    instr = instruccion(version)
    if instr is None:
        raise ValueError("Versión de instrucción inexistente.")
    clave = hashlib.sha256(json.dumps([instr["sha256"], sorted(configs)]).encode()).hexdigest()[:10]
    if datos.obtener(f"PROT#{clave}", "META") is not None:
        raise ValueError("Ese protocolo ya fue congelado y evaluado sobre la prueba; no se repite.")
    modelos = {c: cfg.MODELOS[c.split(":", 1)[1]]["id"] for c in configs if ":" in c}
    datos.guardar({"pk": f"PROT#{clave}", "sk": "META", "tipo": "PROT", "id": clave, "creado": datos.ahora(),
                   "usuario": usuario, "instruccion": version, "instruccion_sha": instr["sha256"],
                   "configs": configs, "modelos": modelos, "nota": nota,
                   "version_codigo": cfg.VERSION_CODIGO}, "configs", "modelos")
    return clave


# ── Analisis de errores ─────────────────────────────────────────────────────

def errores(resultados: list, golds: dict, campo: str | None = None) -> list:
    """Cada discrepancia con el patron: documento, carrera, campo, valor correcto y extraido."""
    salida = []
    for r in resultados:
        gold = golds.get(r["doc"])
        if gold is None:
            continue
        for i, (g, p) in enumerate(emparejar(gold.get("carreras", []), r["registro"].get("carreras", []))):
            for c in ([campo] if campo else CAMPOS_ARTICULO):
                tipo = resultado_campo(g.get(c), p.get(c))
                if tipo in ("fn", "error", "alucinacion"):
                    salida.append({"doc": r["doc"], "carrera": i + 1, "campo": c, "tipo": tipo,
                                   "correcto": g.get(c), "extraido": p.get(c)})
    return salida


def tipos_de_error(lista: list) -> dict:
    return dict(Counter(e["tipo"] for e in lista))
