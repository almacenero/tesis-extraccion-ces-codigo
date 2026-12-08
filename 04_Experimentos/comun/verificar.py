#!/usr/bin/env python3
"""
Verificacion determinista del registro extraido: reglas R1, R2 y R3 (seccion 1.6).

Se aplica igual al patron de referencia (alertas reales) y a la salida de cada
enfoque (alertas observadas); la comparacion de ambos conjuntos es la
evaluacion separada de la verificacion (evaluar.py).

  R1  Consistencia interna: prosa vs. tabla resumen, campo a campo.
  R2  Campos de conocimiento: detallado ⊂ especifico ⊂ amplio, segun el
      catalogo de campos del Reglamento de Armonizacion de la Nomenclatura de
      Titulos del CES (organizado conforme a la CINE), en datos/campos_ces.csv,
      en la version vigente a la fecha de la resolucion.
  R3  Coherencia de nivel: el titulo corresponde al nivel y al tipo de formacion.

Una regla devuelve "no_aplica" cuando le falta alguno de los campos que compara;
esos casos se cuentan aparte y no como cumplimiento.

Uso:
    python3 verificar.py resultados/e3_sonnet/ces_resoluciones_0025_02.json
"""

import csv
import json
import re
import sys
from difflib import SequenceMatcher
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from esquema import CAMPOS_TABLA, normalizar  # noqa: E402

CATALOGO_CAMPOS = Path(__file__).resolve().parent / "datos" / "campos_ces.csv"

# Version del catalogo segun la fecha de la resolucion. La Gaceta no publica los
# anexos de 2021 ni de 2023; se transcribieron de las copias certificadas por la
# Secretaria General del CES (03_Datos/normativa/): el Anexo I de la codificacion
# de 2021 (RPC-SE-13-No.040-2021, reformada por ultima vez con
# RPC-SO-19-No.515-2021) y el Anexo I 2023 (RPC-SE-05-No.014-2023, Gaceta del
# 27-abr-2023). RPC-SO-03-No.047-2024 (17-ene-2024) sustituyo el Anexo I 2023 y su
# texto no se ha localizado: R2 queda «pendiente» desde esa fecha. El regimen
# transitorio (proyectos presentados antes del 21-may-2021 siguen con la norma
# anterior) se aproxima con la fecha de la resolucion.
VERSIONES_CAMPOS = [("2024-01-17", "2024"), ("2023-04-27", "2023"), ("2021-05-21", "2021"), ("2014-07-16", "2014")]
_CODIGO_INICIAL_RE = re.compile(r"^\s*\(?\s*\d+\s*\)?[\s.\-–]*")

# Dos cadenas normalizadas por debajo de esta similitud se consideran distintas.
# Absorbe diferencias de forma ("Sede Matriz - Guaranda" / "Sede Matriz, Guaranda")
# sin dejar pasar cambios de contenido. Se calibra sobre el patron de referencia.
UMBRAL_SIMILITUD = 0.85

# R3: prefijo del titulo -> marcas de nivel que lo CONTRADICEN. Se alerta solo
# ante una contradiccion: desde el RRA 2022 el tercer nivel incluye el tecnico-
# tecnologico y el de grado, asi que «Tercer Nivel» a secas no contradice a nadie.
# (Primera version: exigia «tecnologico» para un tecnologo y daba falsas alertas;
# detectado al revisar la corrida de calibracion, 24-oct-2026.)
# Tipo de formacion (seccion 1.6: el titulo debe corresponder al nivel Y al tipo de formacion):
# palabras que, en ese campo, indican un nivel incompatible con cada familia de titulos.
CONTRADICCIONES_TIPO = [
    ("licenciatura", "ingenieria", "maestria", "especializacion", "doctorado"),
    ("tecnic", "tecnolog", "maestria", "especializacion", "doctorado"),
    ("licenciatura", "ingenieria", "tecnic", "tecnolog"),
]

CONTRADICCIONES_R3 = [
    (("tecnico superior", "tecnica superior", "tecnico/a superior", "tecnologo", "tecnologa", "tecnologo/a"),
     ("grado", "cuarto nivel", "posgrado", "maestria")),
    (("licenciad", "ingenier", "arquitect", "abogad", "medic", "odontolog", "economista", "psicolog",
      "bioquimic", "quimic", "veterinari", "enfermer"),
     ("tecnico", "tecnologico", "cuarto nivel", "posgrado", "maestria")),
    (("magister", "especialista", "doctor"),
     ("tercer nivel", "grado", "tecnico", "tecnologico")),
]


def _similares(a: str, b: str) -> bool:
    return a == b or SequenceMatcher(None, a, b).ratio() >= UMBRAL_SIMILITUD


def _palabra_en(palabra: str, otras: list) -> bool:
    """La palabra esta en la otra cadena, admitiendo una errata de OCR (similitud >= 0,8)."""
    return any(palabra == o or (len(palabra) > 3 and SequenceMatcher(None, palabra, o).ratio() >= 0.8) for o in otras)


def _equivalentes(a: str, b: str) -> bool:
    """R1: dos valores dicen lo mismo si las palabras del mas corto estan todas en el mas
    largo (admite «Puyo» frente a «Puyo, Sede Matriz» y erratas de OCR), pero no si
    difieren en una palabra con contenido («Educacion Inicial» frente a «Educacion Basica»)."""
    corta, larga = sorted((a.split(), b.split()), key=len)
    return bool(corta) and all(_palabra_en(w, larga) for w in corta)


def r1(carrera: dict) -> dict:
    tabla = carrera.get("tabla_resumen")
    if not tabla:
        return {"regla": "R1", "estado": "no_aplica", "detalle": "sin tabla resumen"}
    discrepancias, comparados = [], 0
    for campo in CAMPOS_TABLA:
        prosa, celda = normalizar(carrera.get(campo)), normalizar(tabla.get(campo))
        if prosa is None or celda is None:
            continue
        comparados += 1
        if not _equivalentes(prosa, celda):
            discrepancias.append({"campo": campo, "prosa": carrera.get(campo), "tabla": tabla.get(campo)})
    if comparados == 0:
        return {"regla": "R1", "estado": "no_aplica", "detalle": "ningún campo consta en el texto y en la tabla"}
    return {"regla": "R1", "estado": "alerta" if discrepancias else "cumple",
            "comparados": comparados, "discrepancias": discrepancias}


def _catalogo() -> dict:
    """{version: [(amplio, especifico, detallado)]} con los nombres normalizados."""
    if not CATALOGO_CAMPOS.exists():
        return {}
    catalogo = {}
    with CATALOGO_CAMPOS.open(encoding="utf-8") as f:
        for r in csv.DictReader(f):
            catalogo.setdefault(r["version"], []).append(
                (normalizar(r["amplio"]), normalizar(r["especifico"]), normalizar(r["detallado"])))
    return catalogo


def _iso(fecha: str | None) -> str | None:
    """AAAA-MM-DD a partir de AAAA-MM-DD, AAAA/MM/DD o DD/MM/AAAA."""
    if not fecha:
        return None
    m = re.match(r"^\s*(\d{4})[-/](\d{1,2})[-/](\d{1,2})", str(fecha))
    if m:
        return f"{m[1]}-{int(m[2]):02d}-{int(m[3]):02d}"
    m = re.match(r"^\s*(\d{1,2})[-/](\d{1,2})[-/](\d{4})", str(fecha))
    return f"{m[3]}-{int(m[2]):02d}-{int(m[1]):02d}" if m else None


def _version(fecha: str | None) -> str | None:
    fecha = _iso(fecha)
    if not fecha:
        return None
    return next((v for desde, v in VERSIONES_CAMPOS if fecha >= desde), None)


def _sin_codigo(valor) -> str | None:
    """«(10) Servicios» -> «servicios»: las resoluciones anteponen a veces el codigo."""
    return normalizar(_CODIGO_INICIAL_RE.sub("", str(valor))) if valor is not None else None


def r2(carrera: dict, catalogo: dict, fecha: str | None) -> dict:
    terna = tuple(_sin_codigo(carrera.get(c)) for c in ("campo_amplio", "campo_especifico", "campo_detallado"))
    if None in terna:
        return {"regla": "R2", "estado": "no_aplica", "detalle": "falta algún campo de conocimiento"}
    version = _version(fecha)
    if version is None:
        detalle = ("anterior al catálogo de 2014: no hay catálogo transcrito para esa fecha" if _iso(fecha)
                   else "sin fecha de resolución")
        return {"regla": "R2", "estado": "no_aplica", "detalle": detalle}
    filas = catalogo.get(version)
    if not filas:
        return {"regla": "R2", "estado": "pendiente", "detalle": f"falta el catálogo de campos de la versión {version}"}
    # El detallado debe existir bajo ese especifico y ese amplio; se tolera redaccion distinta.
    for a, e, d in filas:
        if _similares(terna[2], d) and _similares(terna[1], e) and _similares(terna[0], a):
            return {"regla": "R2", "estado": "cumple", "version": version}
    detallado_existe = any(_similares(terna[2], d) for _, _, d in filas)
    return {"regla": "R2", "estado": "alerta", "version": version, "terna": terna,
            "detalle": ("el campo detallado existe en el catálogo, pero no bajo ese campo específico o amplio"
                        if detallado_existe else "el campo detallado no figura en el catálogo vigente a la fecha de la resolución")}


def r3(carrera: dict) -> dict:
    titulo, nivel = normalizar(carrera.get("titulo")), normalizar(carrera.get("nivel"))
    tipo = normalizar(carrera.get("tipo_formacion"))
    if titulo is None or (nivel is None and tipo is None):
        return {"regla": "R3", "estado": "no_aplica", "detalle": "falta el título, o el nivel y el tipo de formación"}
    for (prefijos, contradicen), contradice_tipo in zip(CONTRADICCIONES_R3, CONTRADICCIONES_TIPO):
        if titulo.startswith(prefijos):
            choque = [f"un nivel que mencione «{c}»" for c in contradicen if nivel and c in nivel]
            choque += [f"un tipo de formación que mencione «{c}»" for c in contradice_tipo if tipo and c in tipo]
            return {"regla": "R3", "estado": "alerta" if choque else "cumple",
                    "titulo": carrera.get("titulo"), "nivel": carrera.get("nivel"),
                    "tipo_formacion": carrera.get("tipo_formacion"),
                    **({"detalle": f"el título no corresponde a {choque[0]}"} if choque else {})}
    return {"regla": "R3", "estado": "no_aplica", "detalle": "el título no tiene un prefijo reconocible"}


def verificar(registro: dict) -> list:
    """Una lista de resultados por carrera: [[R1, R2, R3], ...]."""
    catalogo = _catalogo()
    fecha = registro.get("fecha")
    return [[r1(c), r2(c, catalogo, fecha), r3(c)] for c in registro.get("carreras", [])]


if __name__ == "__main__":
    for ruta in sys.argv[1:]:
        registro = json.loads(Path(ruta).read_text(encoding="utf-8"))
        print(Path(ruta).stem, json.dumps(verificar(registro), ensure_ascii=False, indent=2))
