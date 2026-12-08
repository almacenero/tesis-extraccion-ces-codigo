#!/usr/bin/env python3
"""
Esquema de extraccion: la definicion formal del registro curricular.

Es la unica fuente de verdad del registro. La usan los tres enfoques (E1 reglas,
E2 LLM sin esquema, E3 LLM con salida restringida), la guia de anotacion, la
verificacion R1-R3 y la evaluacion. Si se cambia un campo aqui, cambia en todo.

Unidad de extraccion: el articulo resolutivo, es decir, una carrera aprobada.
Una resolucion produce una lista de carreras.

Convencion de ausencia: un dato que no consta en el documento se registra como
null, nunca como cadena vacia ni como "no especificado". Es la condicion que
permite medir la tasa de alucinacion (valor emitido donde el patron dice null).

Uso:
    python3 esquema.py            # imprime el JSON Schema
"""

import json
import re
import unicodedata

TIPOS_TRAMITE = ["creacion", "rediseno", "ajuste_sustantivo", "otro"]

# Campos que declara el articulo en prosa. El orden es el de la resolucion tipo.
CAMPOS_ARTICULO = [
    "tipo_tramite",
    "institucion",
    "carrera",
    "titulo",
    "nivel",
    "tipo_formacion",
    "campo_amplio",
    "campo_especifico",
    "campo_detallado",
    "modalidad",
    "lugar",
    "codigo_carrera",
]

# Campos de la tabla resumen. Son los que la regla R1 compara con la prosa.
CAMPOS_TABLA = ["institucion", "carrera", "titulo", "nivel", "modalidad", "lugar"]

# Campos criticos de la hipotesis (seccion 1.4): sobre ellos se fijan los
# umbrales F1 >= 0,90 y alucinacion <= 2 %.
CAMPOS_CRITICOS = ["institucion", "carrera", "titulo", "nivel", "modalidad"]

_TEXTO = {"type": ["string", "null"]}

ESQUEMA = {
    "type": "object",
    "properties": {
        "codigo_resolucion": {
            **_TEXTO,
            "description": "Codigo de la resolucion, p. ej. RPC-SO-24-No.405-2016",
        },
        "fecha": {
            **_TEXTO,
            "description": "Fecha de aprobacion en formato AAAA-MM-DD",
        },
        "carreras": {
            "type": "array",
            "description": "Una entrada por cada carrera aprobada en la parte resolutiva",
            "items": {
                "type": "object",
                "properties": {
                    "articulo": {**_TEXTO, "description": "Articulo que la aprueba, p. ej. 'Artículo 1'"},
                    "tipo_tramite": {"type": ["string", "null"], "enum": TIPOS_TRAMITE + [None]},
                    "institucion": _TEXTO,
                    "carrera": {**_TEXTO, "description": "Denominación de la carrera tal como figura, sin «Carrera de»"},
                    "titulo": {**_TEXTO, "description": "Título que otorga, tal como figura"},
                    "nivel": {**_TEXTO, "description": "Nivel de formación, tal como figura"},
                    "tipo_formacion": {**_TEXTO, "description": "Tipo de formación, tal como figura"},
                    "campo_amplio": _TEXTO,
                    "campo_especifico": _TEXTO,
                    "campo_detallado": _TEXTO,
                    "modalidad": _TEXTO,
                    "lugar": {**_TEXTO, "description": "Sede o extensión donde se imparte, tal como figura"},
                    "codigo_carrera": {**_TEXTO, "description": "Código de la carrera tal como figura; si hay varios, el de la tabla resumen"},
                    "itinerarios": {
                        "type": ["array", "null"],
                        "items": {"type": "string"},
                    },
                    "tabla_resumen": {
                        "type": ["object", "null"],
                        "description": "Valores de la tabla resumen de esta carrera, tal como figuran; null si no hay tabla",
                        "properties": {c: _TEXTO for c in CAMPOS_TABLA},
                        "required": CAMPOS_TABLA,
                        "additionalProperties": False,
                    },
                },
                "required": ["articulo"] + CAMPOS_ARTICULO + ["itinerarios", "tabla_resumen"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["codigo_resolucion", "fecha", "carreras"],
    "additionalProperties": False,
}


def normalizar(valor) -> str | None:
    """Forma canonica para comparar valores: minusculas, sin tildes ni signos.

    Es la misma normalizacion para la evaluacion y para la regla R1, de modo
    que una diferencia de mayusculas o de tildes no cuenta como error.
    """
    if valor is None:
        return None
    if isinstance(valor, list):
        return " | ".join(sorted(filter(None, (normalizar(v) for v in valor)))) or None
    texto = unicodedata.normalize("NFKD", str(valor))
    texto = "".join(c for c in texto if not unicodedata.combining(c)).lower()
    texto = re.sub(r"[^a-z0-9/ ]+", " ", texto)
    texto = re.sub(r"\s+", " ", texto).strip()
    return texto or None


def completar_nulos(registro) -> dict:
    """Normalizacion documentada antes de validar: un campo omitido equivale a null.

    En Bedrock la salida «con esquema» es un uso forzado de herramienta, no una
    decodificacion restringida: varios modelos omiten los campos que valdrian
    null. Omitir y declarar null significan lo mismo, asi que no se cuenta como
    violacion. Todo lo demas (valores fuera de la lista, campos extra, tipos
    incorrectos) si lo es.
    """
    import copy
    r = copy.deepcopy(registro) if isinstance(registro, dict) else {}
    for k in ("codigo_resolucion", "fecha"):
        r.setdefault(k, None)
    r.setdefault("carreras", [])
    for c in r["carreras"] if isinstance(r["carreras"], list) else []:
        if isinstance(c, dict):
            for k in ["articulo"] + CAMPOS_ARTICULO + ["itinerarios", "tabla_resumen"]:
                c.setdefault(k, None)
            if isinstance(c.get("tabla_resumen"), dict):
                for k in CAMPOS_TABLA:
                    c["tabla_resumen"].setdefault(k, None)
    return r


def sanear(registro: dict) -> tuple:
    """(registro evaluable, carreras descartadas).

    Una carrera que no es un objeto (p. ej. el modelo la devolvio como texto) no
    se puede evaluar campo a campo: se descarta, y sus campos cuentan como no
    extraidos. Los valores que no son texto se convierten a texto.
    """
    r = completar_nulos(registro)
    carreras = r["carreras"] if isinstance(r["carreras"], list) else []
    validas = [c for c in carreras if isinstance(c, dict)]
    for c in validas:
        for k in ["articulo"] + CAMPOS_ARTICULO:
            if c.get(k) is not None and not isinstance(c[k], str):
                c[k] = str(c[k])
        if c.get("itinerarios") is not None and not isinstance(c["itinerarios"], list):
            c["itinerarios"] = [str(c["itinerarios"])]
        if c.get("tabla_resumen") is not None and not isinstance(c["tabla_resumen"], dict):
            c["tabla_resumen"] = None
    r["carreras"] = validas
    return r, len(carreras) - len(validas)


def registro_vacio() -> dict:
    """Una carrera con todos los campos en null; punto de partida de E1."""
    return {"articulo": None, **{c: None for c in CAMPOS_ARTICULO},
            "itinerarios": None, "tabla_resumen": None}


if __name__ == "__main__":
    print(json.dumps(ESQUEMA, ensure_ascii=False, indent=2))
