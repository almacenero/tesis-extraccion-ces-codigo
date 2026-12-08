"""
Adaptador de extraccion para la web: los mismos enfoques de 04_Experimentos,
con Bedrock en lugar de la CLI de Claude Code.

Se reutilizan sin cambios el esquema, la preparacion del texto, la
instruccion, la linea base E1 y la verificacion, de modo que lo que se ve en la
web es exactamente lo que se mide en el Cap. 4.
"""

import importlib.util
import os
import time
from datetime import datetime, timezone

import boto3
from botocore.config import Config

from . import config as cfg
from esquema import ESQUEMA  # noqa: E402  (ruta anadida en config)
from texto import cuerpo  # noqa: E402
from verificar import verificar  # noqa: E402


def _cargar(nombre: str, ruta):
    spec = importlib.util.spec_from_file_location(nombre, ruta)
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


# Los dos modulos se llaman extraer.py; se cargan con nombres distintos.
e1 = _cargar("e1_reglas", cfg.DIR_EXP / "e1_reglas" / "extraer.py")
llm = _cargar("llm_extraer", cfg.DIR_EXP / "llm" / "extraer.py")

# El trabajador puede esperar; la web responde a una persona y tiene 3 minutos.
_EN_WEB = os.environ.get("AWS_LAMBDA_FUNCTION_NAME", "").startswith("TesisCes-Web")
_bedrock = boto3.client("bedrock-runtime", region_name=cfg.REGION,
                        config=Config(retries={"max_attempts": 3 if _EN_WEB else 8, "mode": "adaptive"},
                                      read_timeout=90 if _EN_WEB else 300))
TEMPERATURA, MAX_TOKENS = 0, 8000

# Fallos de la plataforma, no del modelo: se relanzan para que la cola reintente en
# lugar de guardar un registro vacio que contaria como error del modelo.
_TRANSITORIOS = {"ThrottlingException", "ServiceUnavailableException", "InternalServerException",
                 "ModelNotReadyException", "ModelTimeoutException", "ServiceQuotaExceededException"}


class FalloTransitorio(Exception):
    """Error de la plataforma que se debe reintentar."""


def _es_transitorio(exc: Exception) -> bool:
    from botocore.exceptions import ClientError, ConnectionError as BotoConnectionError, ReadTimeoutError
    if isinstance(exc, (ReadTimeoutError, BotoConnectionError)):
        return True
    return isinstance(exc, ClientError) and exc.response.get("Error", {}).get("Code") in _TRANSITORIOS


def _bedrock_extraer(modelo: str, enfoque: str, documento: str, instruccion: str) -> tuple:
    info = cfg.MODELOS[modelo]
    sistema = instruccion + (llm.DESCRIPCION_LIBRE if enfoque == "E2" else "")
    # Los modelos de razonamiento no admiten temperatura y necesitan mas tokens de salida.
    temperatura = None if info.get("sin_temperatura") else TEMPERATURA
    max_tokens = info.get("max_tokens", MAX_TOKENS)
    inferencia = {"maxTokens": max_tokens}
    if temperatura is not None:
        inferencia["temperature"] = temperatura
    peticion = {
        "modelId": info["id"],
        "system": [{"text": sistema}],
        "messages": [{"role": "user", "content": [{"text": documento}]}],
        "inferenceConfig": inferencia,
    }
    if enfoque == "E3":
        peticion["toolConfig"] = {
            "tools": [{"toolSpec": {"name": "registrar_resolucion",
                                    "description": "Registra los datos extraidos de la resolucion",
                                    "inputSchema": {"json": ESQUEMA}}}],
            "toolChoice": {"tool": {"name": "registrar_resolucion"}},
        }
    inicio = time.perf_counter()
    r = _bedrock.converse(**peticion)
    latencia = time.perf_counter() - inicio

    contenido = r["output"]["message"]["content"]
    if enfoque == "E3":
        salida = next((c["toolUse"]["input"] for c in contenido if "toolUse" in c), None)
    else:
        texto = "".join(c.get("text", "") for c in contenido)
        salida = llm._json_de(texto)
    uso = r.get("usage", {})
    meta = {"modelo_exacto": info["id"], "latencia_s": round(latencia, 2),
            "stop_reason": r.get("stopReason"), "temperatura": temperatura, "max_tokens": max_tokens,
            "latencia_api_ms": r.get("metrics", {}).get("latencyMs"),
            "tokens_entrada": uso.get("inputTokens"), "tokens_salida": uso.get("outputTokens"),
            "error": None if isinstance(salida, dict) else "salida no parseable o vacia"}
    return salida if isinstance(salida, dict) else None, meta


def extraer(configuracion: str, texto_crudo: str, instruccion: str | None = None) -> tuple:
    """(registro, meta) para una configuracion: 'E1', 'E2:<modelo>' o 'E3:<modelo>'.

    `instruccion` es el texto de una version del laboratorio; por omision, la
    instruccion base de 04_Experimentos/llm/extraer.py. E1 la ignora.
    """
    documento = cuerpo(texto_crudo)
    meta = {"config": configuracion, "caracteres_entrada": len(documento),
            "fecha_ejecucion": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    try:
        if configuracion == "E1":
            inicio = time.perf_counter()
            registro = e1.extraer(texto_crudo)
            meta.update({"latencia_s": round(time.perf_counter() - inicio, 4), "error": None})
        else:
            enfoque, modelo = configuracion.split(":", 1)
            registro, m = _bedrock_extraer(modelo, enfoque, documento, instruccion or llm.INSTRUCCION)
            meta.update(m)
    except Exception as exc:
        if _es_transitorio(exc):
            raise FalloTransitorio(f"{type(exc).__name__}: {str(exc)[:200]}") from exc
        # Un fallo determinista (p. ej. el modelo rechaza la peticion) se registra como del modelo.
        registro, meta["error"] = None, f"{type(exc).__name__}: {str(exc)[:300]}"
    registro = registro or {"codigo_resolucion": None, "fecha": None, "carreras": []}
    registro.setdefault("carreras", [])
    return registro, meta


def alertas(registro: dict) -> list:
    return verificar(registro)

