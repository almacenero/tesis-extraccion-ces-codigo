#!/usr/bin/env python3
"""
E1 — Linea base de reglas y expresiones regulares.

Localiza cada articulo que aprueba o autoriza una carrera y busca sus campos por
las etiquetas fijas de la resolucion tipo ("Tipo de formacion:", "Campo amplio:",
"Modalidad de aprendizaje:"...). Es determinista, no tiene costo y no usa
ningun modelo.

Limitaciones deliberadas (son las que la literatura atribuye al enfoque y las
que la comparacion quiere medir):
  - depende de que las etiquetas aparezcan literales: el OCR degradado las rompe;
  - no reconstruye la tabla resumen, porque `pdftotext -layout` la entrega con
    las celdas partidas en varias lineas; `tabla_resumen` queda siempre en null
    y, por tanto, E1 no puede alimentar la regla R1.

Uso:
    python3 extraer.py 03_Datos/texto/ces_resoluciones_0025_02.txt
    python3 extraer.py 03_Datos/texto/*.txt --salida resultados/e1/
"""

import argparse
import json
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "comun"))
from esquema import registro_vacio  # noqa: E402
from texto import cuerpo, leer, parte_resolutiva, sin_columnas  # noqa: E402

CODIGO_RE = re.compile(r"RPC-S[EO]-\d{1,2}-No\.\s?\d{1,4}-\d{4}")
FECHA_RE = re.compile(
    r"\((\d{1,2})\)\s*d[ií]as?\s+del\s+mes\s+de\s+([a-záéíóú]+)\s+(?:del?\s+)?(?:a[ñn]o\s+)?(\d{4})", re.I)
MESES = {m: i for i, m in enumerate(
    "enero febrero marzo abril mayo junio julio agosto septiembre octubre noviembre diciembre".split(), 1)}
MESES["setiembre"] = 9

ARTICULO_RE = re.compile(r"(Art[ií]culo\s+(?:\d+|[ÚU]nico))\s*\.?\s*-", re.I)
APRUEBA_RE = re.compile(r"\b(aprobar|autorizar)\b", re.I)
NIEGA_RE = re.compile(r"\bno\s+(aprobar|autorizar)\b", re.I)    # «No aprobar el proyecto...»
CARRERA_RE = re.compile(
    r"carrera\s+(?:de\s+(?:tercer|cuarto)\s+nivel\s+(?:de\s+grado\s+|t[eé]cnico\s+|tecnol[oó]gico\s+)?)?"
    r"(?:de\s+)?(?:la\s+)?([^,\n]{3,120}?)\s*,\s*presentad[oa]\s+por\s+(?:la|el)\s+([^,\n]{3,150}?)\s*[,(]",
    re.I | re.S)

# Etiqueta de la resolucion tipo -> campo del esquema. Se toma el valor hasta
# el fin de linea; si la etiqueta y el valor quedaron en lineas distintas, se
# toma la siguiente.
ETIQUETAS = {
    "tipo_formacion": r"Tipo\s+de\s+formaci[oó]n",
    "campo_amplio": r"Campo\s+amplio",
    "campo_especifico": r"Campo\s+espec[ií]fico",
    "campo_detallado": r"Campo\s+detallado",
    "modalidad": r"Modalidad(?:\s+de\s+(?:aprendizaje|estudios?))?",
    "lugar": r"Lugar\s+(?:donde\s+se\s+impartir[aá]\s+la\s+carrera|de\s+ejecuci[oó]n)",
    "titulo": r"T[ií]tulo(?:\s+que\s+otorga)?|Titulaci[oó]n",
    "nivel": r"Nivel(?:\s+de\s+formaci[oó]n)?",
    "itinerarios": r"Itinerarios?",
}
CODIGO_CARRERA_RE = re.compile(r"\b\d{6}[A-Z]\d{2}(?:-[A-Z]-\d{3,5})?\b")
TITULO_RE = re.compile(
    r"\b((?:Licenciad[oa]|Ingenier[oa]|Tecn[oó]log[oa](?:\s+Superior)?|T[eé]cnic[oa](?:\s+Superior)?|"
    r"Mag[ií]ster|Especialista|Arquitect[oa]|Abogad[oa]|M[eé]dic[oa]|Odont[oó]log[oa]|Economista|"
    r"Psic[oó]log[oa])(?:/a)?[ \t]+(?:en|de)[ \t]+[^\n,;.]{3,80})")


def tramite_de(encabezado: str) -> str | None:
    bajo = encabezado.lower()
    if "ajuste" in bajo and "sustantivo" in bajo:
        return "ajuste_sustantivo"
    if "rediseño" in bajo or "rediseno" in bajo:
        return "rediseno"
    if "creación" in bajo or "creacion" in bajo or "proyecto de carrera" in bajo:
        return "creacion"
    return None


def nivel_de(texto: str) -> str | None:
    bajo = texto.lower()
    for clave, valor in (("tercer nivel", "Tercer Nivel"), ("cuarto nivel", "Cuarto Nivel"),
                         ("tecnológico superior", "Tecnológico Superior"),
                         ("técnico superior", "Técnico Superior")):
        if clave in bajo:
            return valor
    return None


def valor_etiqueta(bloque: str, patron: str) -> str | None:
    m = re.search(rf"(?:^|\n)\s*(?:{patron})\s*:\s*(.*)", bloque, re.I)
    if not m:
        return None
    valor = m.group(1).strip()
    if not valor:
        resto = bloque[m.end():].lstrip("\n").split("\n", 1)[0]
        valor = resto.strip()
    valor = valor.rstrip(".;, ")
    return valor or None


def extraer_articulo(nombre: str, bloque: str) -> dict:
    reg = registro_vacio()
    reg["articulo"] = nombre.strip()
    encabezado = bloque[:600]
    reg["tipo_tramite"] = tramite_de(encabezado)

    m = CARRERA_RE.search(encabezado)
    if m:
        reg["carrera"] = m.group(1).strip()
        reg["institucion"] = m.group(2).strip()

    for campo, patron in ETIQUETAS.items():
        valor = valor_etiqueta(bloque, patron)
        if valor is None:
            continue
        if campo == "itinerarios":
            reg[campo] = [v.strip() for v in re.split(r";|\s\d\.\s", valor) if v.strip()]
        else:
            reg[campo] = valor

    if reg["titulo"] is None:
        t = TITULO_RE.search(bloque)
        reg["titulo"] = t.group(1).strip() if t else None
    if reg["nivel"] is None:
        reg["nivel"] = nivel_de(encabezado)
    c = CODIGO_CARRERA_RE.search(bloque)
    reg["codigo_carrera"] = c.group(0) if c else None
    return reg


def extraer(texto: str) -> dict:
    # Recibe el mismo texto que los demas enfoques; las reglas trabajan sin las marcas de columna.
    completo = sin_columnas(cuerpo(texto))
    resolutiva = sin_columnas(parte_resolutiva(texto))

    codigo = CODIGO_RE.search(completo)
    fecha = None
    f = FECHA_RE.search(completo)
    if f and f.group(2).lower() in MESES:
        fecha = f"{f.group(3)}-{MESES[f.group(2).lower()]:02d}-{int(f.group(1)):02d}"

    carreras = []
    marcas = list(ARTICULO_RE.finditer(resolutiva))
    for i, m in enumerate(marcas):
        fin = marcas[i + 1].start() if i + 1 < len(marcas) else len(resolutiva)
        bloque = resolutiva[m.end():fin]
        if (APRUEBA_RE.search(bloque[:200]) and not NIEGA_RE.search(bloque[:200])
                and re.search(r"carrera", bloque[:400], re.I)):
            carreras.append(extraer_articulo(m.group(1), bloque))

    return {"codigo_resolucion": codigo.group(0) if codigo else None,
            "fecha": fecha, "carreras": carreras}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("textos", nargs="+", help="archivos .txt de 03_Datos/texto")
    ap.add_argument("--salida", default=None, help="carpeta donde guardar un JSON por documento")
    args = ap.parse_args()

    for ruta in map(Path, args.textos):
        inicio = time.perf_counter()
        registro = extraer(leer(ruta))
        registro["_meta"] = {"enfoque": "E1", "documento": ruta.stem,
                             "latencia_s": round(time.perf_counter() - inicio, 4),
                             "costo_usd": 0.0}
        if args.salida:
            destino = Path(args.salida)
            destino.mkdir(parents=True, exist_ok=True)
            (destino / f"{ruta.stem}.json").write_text(
                json.dumps(registro, ensure_ascii=False, indent=2), encoding="utf-8")
        else:
            print(json.dumps(registro, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
