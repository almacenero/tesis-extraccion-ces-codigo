"""
Persistencia: una tabla DynamoDB (diseno de tabla unica) y un bucket S3.

Elementos de la tabla (pk / sk):
  DOC#<id>  / META         documento del corpus
  DOC#<id>  / ANOT#<user>  anotacion de un anotador (borrador o enviada)
  DOC#<id>  / GOLD         anotacion adjudicada: el patron de referencia
  EXT#<uuid>/ META         extraccion suelta hecha desde la web
  EXP#<id>  / META         experimento (lote de configuraciones x documentos)
  EXP#<id>  / RES#<config>#<doc>   resultado de una configuracion en un documento

Los registros se guardan como cadena JSON para evitar los Decimal de DynamoDB.
El indice secundario `porTipo` (tipo, creado) lista cada clase de elemento.
"""

import json
from datetime import datetime, timezone

import boto3
from boto3.dynamodb.conditions import Key

from . import config as cfg

_dynamo = boto3.resource("dynamodb", region_name=cfg.REGION)
_s3 = boto3.client("s3", region_name=cfg.REGION)
_sqs = boto3.client("sqs", region_name=cfg.REGION)


def tabla():
    return _dynamo.Table(cfg.TABLA)


def ahora() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _cargar_json(item: dict | None, *campos) -> dict | None:
    if item is None:
        return None
    for c in campos:
        if isinstance(item.get(c), str):
            item[c] = json.loads(item[c])
    return item


def obtener(pk: str, sk: str, *campos_json) -> dict | None:
    return _cargar_json(tabla().get_item(Key={"pk": pk, "sk": sk}).get("Item"), *campos_json)


def guardar(item: dict, *campos_json) -> None:
    item = dict(item)
    for c in campos_json:
        if c in item and not isinstance(item[c], str):
            item[c] = json.dumps(item[c], ensure_ascii=False)
    tabla().put_item(Item=item)


def por_tipo(tipo: str) -> list:
    items, kwargs = [], {"IndexName": "porTipo", "KeyConditionExpression": Key("tipo").eq(tipo)}
    while True:
        r = tabla().query(**kwargs)
        items += r["Items"]
        if "LastEvaluatedKey" not in r:
            return items
        kwargs["ExclusiveStartKey"] = r["LastEvaluatedKey"]


def bajo(pk: str, prefijo: str, *campos_json) -> list:
    items, kwargs = [], {"KeyConditionExpression": Key("pk").eq(pk) & Key("sk").begins_with(prefijo)}
    while True:
        r = tabla().query(**kwargs)
        items += [_cargar_json(i, *campos_json) for i in r["Items"]]
        if "LastEvaluatedKey" not in r:
            return items
        kwargs["ExclusiveStartKey"] = r["LastEvaluatedKey"]


def contar(pk: str, prefijo: str) -> int:
    total, kwargs = 0, {"KeyConditionExpression": Key("pk").eq(pk) & Key("sk").begins_with(prefijo),
                        "Select": "COUNT"}
    while True:
        r = tabla().query(**kwargs)
        total += r["Count"]
        if "LastEvaluatedKey" not in r:
            return total
        kwargs["ExclusiveStartKey"] = r["LastEvaluatedKey"]


# ── Documentos ──────────────────────────────────────────────────────────────

def documentos() -> list:
    return sorted(por_tipo("DOC"), key=lambda d: d["id"])


def documento(doc_id: str) -> dict | None:
    return obtener(f"DOC#{doc_id}", "META")


def texto_de(doc: dict) -> str:
    return leer_s3(doc["txt_key"])


# ── S3 ──────────────────────────────────────────────────────────────────────

def leer_s3(clave: str) -> str:
    return _s3.get_object(Bucket=cfg.BUCKET, Key=clave)["Body"].read().decode("utf-8", "replace")


def escribir_s3(clave: str, contenido: bytes | str, tipo: str = "text/plain; charset=utf-8") -> None:
    if isinstance(contenido, str):
        contenido = contenido.encode("utf-8")
    _s3.put_object(Bucket=cfg.BUCKET, Key=clave, Body=contenido, ContentType=tipo)


def descargar_s3(clave: str, destino: str) -> None:
    _s3.download_file(cfg.BUCKET, clave, destino)


def url_lectura(clave: str, segundos: int = 900) -> str:
    return _s3.generate_presigned_url("get_object", Params={"Bucket": cfg.BUCKET, "Key": clave},
                                      ExpiresIn=segundos)


def formulario_subida(clave: str) -> dict:
    """POST prefirmado: el navegador sube el PDF directo a S3 (la Lambda admite 6 MB)."""
    return _s3.generate_presigned_post(
        cfg.BUCKET, clave, Conditions=[["content-length-range", 1, 80 * 1024 * 1024]], ExpiresIn=900)


# ── Cola de experimentos ────────────────────────────────────────────────────

def encolar(mensajes: list, cola: str | None = None) -> None:
    for i in range(0, len(mensajes), 10):
        lote = mensajes[i:i + 10]
        _sqs.send_message_batch(QueueUrl=cola or cfg.COLA, Entries=[
            {"Id": str(n), "MessageBody": json.dumps(m)} for n, m in enumerate(lote)])
