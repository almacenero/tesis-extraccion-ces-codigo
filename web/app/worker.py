"""
Trabajador de la cola de experimentos: un mensaje = una configuracion aplicada
a un documento. Lo invoca SQS (lote de 1) con concurrencia limitada, para no
superar las cuotas de Bedrock.

Es idempotente: si el resultado ya existe (reintento de SQS), no vuelve a
llamar al modelo.
"""

import json

from . import analisis, datos, extraccion, laboratorio

from esquema import sanear  # noqa: E402


def procesar(mensaje: dict) -> None:
    exp_id, config, doc_id = mensaje["exp"], mensaje["config"], mensaje["doc"]
    pk, sk = f"EXP#{exp_id}", f"RES#{config}#{doc_id}"
    if datos.obtener(pk, sk) is not None:
        return
    doc = datos.documento(doc_id)
    version = mensaje.get("instr")
    instr = laboratorio.instruccion(version) if version else None
    texto_instr = instr["texto"] if instr else None
    original, meta = extraccion.extraer(config, datos.texto_de(doc), texto_instr)
    meta["instruccion"] = version
    meta["instruccion_sha"] = instr["sha256"] if instr else None
    meta["esquema_valido"], meta["violacion"] = analisis.validar(original)
    registro, meta["carreras_descartadas"] = sanear(original)
    datos.guardar({"pk": pk, "sk": sk, "tipo": "RES", "config": config, "doc": doc_id,
                   "creado": datos.ahora(), "registro": registro, "meta": meta,
                   "original": original}, "registro", "meta", "original")


def handler(event, context):
    fallidos = []
    for r in event.get("Records", []):
        try:
            procesar(json.loads(r["body"]))
        except Exception:                            # SQS reintenta solo este mensaje
            fallidos.append({"itemIdentifier": r["messageId"]})
    return {"batchItemFailures": fallidos}
