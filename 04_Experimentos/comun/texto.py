#!/usr/bin/env python3
"""
Preparacion del texto de entrada, comun a todos los enfoques.

Todos los enfoques reciben exactamente el mismo texto: el cuerpo de la
resolucion, sin anexos. Es una condicion de la comparacion (seccion 3: mismas
instrucciones, mismo esquema, misma entrada). Los anexos se excluyen porque
contienen la malla curricular, que esta fuera del alcance, y porque en algunos
documentos ocupan decenas de paginas.
"""

import re
from pathlib import Path

# El texto viene de `pdftotext -layout`, que alinea columnas con espacios. Un hueco
# de dos o mas espacios separa columnas: se marca con « | » para que la tabla
# resumen conserve sus columnas (al colapsarlo, las celdas de distintas columnas
# quedaban mezcladas). Un espacio simple es separacion de palabras.
_COLUMNA_RE = re.compile(r"[ \t]{2,}")
_ESPACIOS_RE = re.compile(r"[ \t]+")
SEPARADOR = " | "

# Primer anexo tras la parte resolutiva. Se exige que vaya solo en su linea
# para no cortar en menciones del tipo "constan en el ANEXO 1 y en el CD".
_ANEXO_RE = re.compile(r"^\s*ANEXO\s*(\d+|[IVX]+|[ÚU]NICO)?\s*:?\s*$", re.M | re.I)
_RESUELVE_RE = re.compile(r"R\s*E\s*S\s*U\s*E\s*L\s*V\s*E", re.I)

# Tope de seguridad: el cuerpo mas largo de la muestra piloto ronda los 25.000
# caracteres; uno mayor casi siempre es un anexo que no se detecto.
MAX_CARACTERES = 60_000


_PROSA_RE = re.compile(r"^(Que,|Art[ií]culo|DISPOSICI|Dada en|RESUELVE|En ejercicio)", re.I)


def compactar(texto: str) -> str:
    """Marca las columnas de las tablas con « | », colapsa los demas espacios y quita lineas vacias.

    Una linea es de tabla si tiene dos o mas huecos de columna, o si tiene uno y
    esta a dos lineas o menos de una linea de tabla sin empezar como prosa. Asi la
    sangria de «Que,   el 18 de mayo...» no se confunde con una columna.
    """
    lineas = [l.strip() for l in texto.splitlines() if l.strip()]
    huecos = [len(_COLUMNA_RE.findall(l)) for l in lineas]
    multi = [h >= 2 for h in huecos]
    salida = []
    for i, l in enumerate(lineas):
        vecina = any(multi[j] for j in range(max(0, i - 2), min(len(lineas), i + 3)))
        es_tabla = multi[i] or (huecos[i] == 1 and vecina and not _PROSA_RE.match(l))
        salida.append(_ESPACIOS_RE.sub(" ", _COLUMNA_RE.sub(SEPARADOR, l) if es_tabla else l).strip())
    return "\n".join(salida)


def sin_columnas(texto: str) -> str:
    """El mismo texto sin las marcas de columna (lo usa la linea base de reglas)."""
    return texto.replace(SEPARADOR, " ")


def cuerpo(texto: str) -> str:
    """Texto de la resolucion hasta el primer anexo posterior a RESUELVE."""
    texto = compactar(texto)
    resuelve = _RESUELVE_RE.search(texto)
    desde = resuelve.end() if resuelve else 0
    anexo = _ANEXO_RE.search(texto, desde)
    if anexo:
        texto = texto[:anexo.start()]
    return texto[:MAX_CARACTERES]


def parte_resolutiva(texto: str) -> str:
    """Desde RESUELVE hasta las disposiciones generales (o el final del cuerpo)."""
    c = cuerpo(texto)
    resuelve = _RESUELVE_RE.search(c)
    if not resuelve:
        return c
    resto = c[resuelve.end():]
    fin = re.search(r"DISPOSICI[OÓ]N(ES)?\s+(GENERAL|TRANSITORIA|FINAL)", resto, re.I)
    return resto[:fin.start()] if fin else resto


def leer(ruta: Path) -> str:
    return ruta.read_text(encoding="utf-8", errors="replace")
