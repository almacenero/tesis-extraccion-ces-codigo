"""
Consolida la preanotacion asistida de un lote de prueba y la guarda como DOC#<id>/PRE.

Entradas, por documento, en la carpeta del lote:
  cuerpo/<doc>.txt   texto que ve el anotador (comun/texto.cuerpo)
  pre1/<doc>.json    primera lectura, desde el texto: el registro propuesto y sus «dudas»
  pre2/<doc>.json    segunda lectura, independiente, desde la imagen del PDF

Version 2 (5-dic-2026): solo se MARCAN los campos con una duda real; las diferencias que
son errores de lectura optica de un valor que esta en el texto quedan como AVISO, sin marca,
porque la regla de copia literal ya dice que se deja el texto. Un campo queda MARCADO si:
  a) su valor no se puede formar con palabras del texto (puede estar corregido o inventado);
  b) una lectura trae el dato y la otra no;
  c) las dos lecturas son muy distintas (similitud < DISTINTO): posible fila o columna cruzada;
  d) la primera lectura lo declaro dudoso y no hay lectura del PDF que lo contraste, si el campo
     es critico o la duda es sobre que dato es (no sobre como se unio una celda partida).
Queda como AVISO (texto gris, sin marca) si el valor esta en el texto y el PDF dice lo mismo
con otras letras (similitud entre DISTINTO y UMBRAL), o si la duda era de ese tipo.
Si las dos lecturas no coinciden en el numero de carreras, se revisa toda la resolucion.
Ademas, una de cada cinco resoluciones de cada estrato, elegida al azar con semilla fija,
es de CONTROL: se revisan todos sus campos, para estimar el error de los no marcados.

Uso:  TABLA=... python consolidar_preanotacion.py <carpeta_lote> [--escribir]
Sin --escribir solo muestra el resumen.
"""

import json
import os
import random
import re
import sys
from datetime import datetime, timezone
from difflib import SequenceMatcher
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "04_Experimentos" / "comun"))
from esquema import CAMPOS_ARTICULO, CAMPOS_TABLA, normalizar  # noqa: E402

CRITICOS = {"institucion", "carrera", "titulo", "nivel", "modalidad", "tipo_tramite"}
UMBRAL = 0.85
DISTINTO = 0.6
COMPARADOS = ["institucion", "carrera", "titulo", "nivel", "modalidad", "lugar", "codigo_carrera"]
CLAVES_CARRERA = ["articulo"] + CAMPOS_ARTICULO + ["itinerarios", "tabla_resumen"]
TRAMITES = {"creacion", "rediseno", "ajuste_sustantivo", "otro"}


def sim(a, b) -> float:
    a, b = normalizar(a), normalizar(b)
    if not a and not b:
        return 1.0
    if not a or not b:
        return 0.0
    return SequenceMatcher(None, a, b).ratio()


def contenido(a, b) -> float:
    """Parte del valor mas corto que aparece, en orden, dentro del mas largo."""
    a, b = normalizar(a), normalizar(b)
    if not a or not b:
        return 0.0
    corto, largo = sorted((a, b), key=len)
    return sum(m.size for m in SequenceMatcher(None, corto, largo).get_matching_blocks()) / len(corto)


def literal(valor: str, texto: str, texto_sin: str) -> bool:
    """El valor aparece en el texto: seguido, o repartido en trozos de una celda partida."""
    v = re.sub(r"\s+", " ", valor).strip()
    if v in texto or re.sub(r"\s+", "", v) in texto_sin:
        return True
    # Celda o codigo repartido en varias lineas: cada trozo debe estar en el texto.
    return all(t in texto for t in re.split(r"[ ]|(?<=-)", v) if t)


def formable(valor: str, palabras: set) -> bool:
    """Cada palabra del valor se forma uniendo palabras del texto (celdas y codigos partidos)."""
    for w in valor.split():
        n = len(w)
        ok = [True] + [False] * n
        for i in range(n):
            if ok[i]:
                for j in range(i + 1, n + 1):
                    if not ok[j] and w[i:j] in palabras:
                        ok[j] = True
        if not ok[n]:
            return False
    return True


def limpiar(pre1: dict) -> dict:
    registro = {"codigo_resolucion": pre1.get("codigo_resolucion") or None, "fecha": pre1.get("fecha") or None,
                "carreras": []}
    for c in pre1.get("carreras", []):
        fila = {k: (c.get(k) if c.get(k) not in ("", []) else None) for k in CLAVES_CARRERA}
        if fila["tipo_tramite"] not in TRAMITES:
            fila["tipo_tramite"] = None
        if isinstance(fila["tabla_resumen"], dict):
            fila["tabla_resumen"] = {k: (fila["tabla_resumen"].get(k) or None) for k in CAMPOS_TABLA}
        else:
            fila["tabla_resumen"] = None
        registro["carreras"].append(fila)
    return registro


def marcar(doc: str, lote: Path) -> dict:
    pre1 = json.loads((lote / "pre1" / f"{doc}.json").read_text(encoding="utf-8"))
    pre2 = json.loads((lote / "pre2" / f"{doc}.json").read_text(encoding="utf-8"))
    cuerpo = (lote / "cuerpo" / f"{doc}.txt").read_text(encoding="utf-8")
    texto = re.sub(r"\s+", " ", cuerpo.replace("|", " "))
    texto_sin = re.sub(r"\s+", "", texto)
    registro = limpiar(pre1)
    notas = {}

    def nota(clave, motivo):
        notas[clave] = (notas[clave] + "; " if clave in notas else "") + motivo

    todo = False
    avisos = {}
    palabras = set(re.split(r"[\s|]+", cuerpo))

    def aviso(clave, motivo):
        avisos[clave] = (avisos[clave] + "; " if clave in avisos else "") + motivo

    def en_texto(v):
        return isinstance(v, str) and (literal(v, texto, texto_sin) or formable(v, palabras))

    # a) el valor no se puede formar con el texto
    for i, c in enumerate(registro["carreras"]):
        pares = [(f"{i}.{k}", v) for k, v in c.items() if k not in ("tipo_tramite", "tabla_resumen", "itinerarios")]
        pares += [(f"{i}.tabla_resumen.{k}", v) for k, v in (c["tabla_resumen"] or {}).items()]
        pares += [(f"{i}.itinerarios", x) for x in (c["itinerarios"] or [])]
        for clave, v in pares:
            if isinstance(v, str) and not en_texto(v) and not clave.endswith(".nivel"):
                nota(clave, "este valor no está escrito así en el texto: búscalo y cópialo con ⇐")
    if registro["codigo_resolucion"] and not en_texto(registro["codigo_resolucion"]):
        nota("codigo_resolucion", "este valor no está escrito así en el texto")

    contrastados = set()

    def critico(clave):
        return clave.split(".")[-1] in CRITICOS

    def de_contenido(motivo):
        """Duda sobre QUE dato es (no sobre como se unio una celda partida)."""
        m = motivo.lower()
        return any(x in m for x in ("cruz", "podría", "no aparece", "no se lee", "ilegible", "null",
                                    " o es", "¿", "otra fila", "otra columna", "no consta"))
    def comparar(clave, propio, pdf, con_contenido=False):
        contrastados.add(clave)
        s_ = sim(propio, pdf)
        if con_contenido:
            s_ = max(s_, contenido(propio, pdf))
        if s_ >= UMBRAL:
            return
        if bool(normalizar(propio)) != bool(normalizar(pdf)):
            nota(clave, f"el PDF trae «{pdf}» y aquí está vacío" if pdf else "la lectura del PDF no encontró este dato: confirma que consta")
        elif s_ < DISTINTO:
            nota(clave, f"el PDF dice «{pdf}»: comprueba que sea la fila y la columna correctas")
        else:
            aviso(clave, f"el PDF dice «{pdf}»: es diferencia de lectura óptica, se deja el texto")

    # b) y c) comparacion con la lectura del PDF
    comparar("codigo_resolucion", registro["codigo_resolucion"], pre2.get("codigo_resolucion"))
    if normalizar(registro["fecha"]) != normalizar(pre2.get("fecha")):
        nota("fecha", f"la lectura del PDF dice «{pre2.get('fecha')}»")
    contrastados.add("fecha")
    c2 = pre2.get("carreras", [])
    if len(c2) != len(registro["carreras"]):
        todo = True
        nota("_carreras", f"la lectura del texto halló {len(registro['carreras'])} carreras y la del PDF {len(c2)}")
    else:
        for i, (a, b) in enumerate(zip(registro["carreras"], c2)):
            comparar(f"{i}.articulo", a.get("articulo"), b.get("articulo"))
            for k in COMPARADOS:
                tabla = (a["tabla_resumen"] or {}).get(k) if k in CAMPOS_TABLA else None
                if a.get(k) or b.get(k) or not tabla:
                    comparar(f"{i}.{k}", a.get(k) if (a.get(k) or not tabla) else tabla, b.get(k),
                             con_contenido=(k == "codigo_carrera"))
                    if not a.get(k) and tabla:   # el dato solo esta en la tabla: la prosa vacia es correcta
                        notas.pop(f"{i}.{k}", None)
                if tabla:
                    comparar(f"{i}.tabla_resumen.{k}", tabla, b.get(k))
    # d) dudas de la primera lectura
    for clave, motivo in (pre1.get("dudas") or {}).items():
        if clave == "_carreras":
            if todo:
                nota("_carreras", f"duda de la lectura del texto: {motivo}")
        elif clave in notas or (clave not in contrastados and (critico(clave) or de_contenido(motivo))):
            nota(clave, f"duda: {motivo}")
        else:
            aviso(clave, f"nota de la lectura: {motivo}")
    if pre2.get("observaciones"):
        nota("_pdf", str(pre2["observaciones"])[:600])
    return {"registro": registro, "notas": notas, "avisos": avisos, "todo": todo,
            "marcas": sorted(k for k in notas if not k.startswith("_"))}


def controles(orden_por_estrato: dict) -> set:
    """Una resolucion de control por cada bloque de cinco, en el orden del sorteo."""
    elegidos = set()
    for estrato, docs in orden_por_estrato.items():
        for b in range(0, len(docs), 5):
            bloque = docs[b:b + 5]
            elegidos.add(random.Random(f"control-{estrato}-{b // 5}").choice(bloque))
    return elegidos


def main():
    lote, escribir = Path(sys.argv[1]), "--escribir" in sys.argv
    import boto3
    from boto3.dynamodb.conditions import Key
    tabla = boto3.resource("dynamodb", region_name=os.environ.get("AWS_REGION", "us-east-1")).Table(os.environ["TABLA"])
    docs, kw = [], {"IndexName": "porTipo", "KeyConditionExpression": Key("tipo").eq("DOC")}
    while True:
        r = tabla.query(**kw)
        docs += r["Items"]
        if "LastEvaluatedKey" not in r:
            break
        kw["ExclusiveStartKey"] = r["LastEvaluatedKey"]
    orden = {}
    for d in sorted((d for d in docs if d.get("particion") == "prueba"), key=lambda d: int(d["orden"])):
        orden.setdefault(d["estrato"], []).append(d["id"])
    control = controles(orden)
    estrato = {d["id"]: d.get("estrato") for d in docs}

    listos = sorted(p.stem for p in (lote / "pre1").glob("*.json") if (lote / "pre2" / p.name).exists())
    total_campos = total_marcas = 0
    for doc in listos:
        x = marcar(doc, lote)
        es_control = doc in control or x["todo"]
        campos = 2 + sum(len(c) - 1 + len(c["tabla_resumen"] or {}) for c in x["registro"]["carreras"])
        total_campos += campos
        total_marcas += campos if es_control else len(x["marcas"])
        print(f"{doc:28s} {estrato.get(doc, '?'):17s} carreras {len(x['registro']['carreras']):3d}  campos {campos:4d}  "
              f"marcas {len(x['marcas']):3d}  {'CONTROL' if doc in control else ('TODO' if x['todo'] else '')}")
        if escribir:
            if "Item" in tabla.get_item(Key={"pk": f"DOC#{doc}", "sk": "GOLD"}):
                print("   ya tiene patrón: no se toca")
                continue
            tabla.put_item(Item={
                "pk": f"DOC#{doc}", "sk": "PRE", "tipo": "PRE",
                "creado": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "autor": "asistente (Claude): lectura del texto, lectura del PDF y comprobación de literalidad",
                "control": es_control, "sorteo_control": doc in control,
                "registro": json.dumps(x["registro"], ensure_ascii=False),
                "marcas": json.dumps(x["marcas"], ensure_ascii=False),
                "notas": json.dumps(x["notas"], ensure_ascii=False),
                "avisos": json.dumps(x["avisos"], ensure_ascii=False), "version_marcas": 2})
    print(f"{len(listos)} documentos · {total_campos} campos · {total_marcas} por revisar "
          f"({100 * total_marcas / max(total_campos, 1):.0f} %){' · GUARDADO' if escribir else ' · simulación'}")


if __name__ == "__main__":
    main()
