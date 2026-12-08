"""
Configuracion de la aplicacion web, leida del entorno.

En AWS la fija la pila de infra/ (CDK). En local basta con exportar TABLA,
BUCKET y COLA apuntando a los recursos desplegados, y USUARIO_DEV para saltar
el login (solo en local: la Lambda nunca define esa variable).
"""

import os
import sys
from pathlib import Path

REGION = os.environ.get("AWS_REGION", "us-east-1")
TABLA = os.environ.get("TABLA", "")
BUCKET = os.environ.get("BUCKET", "")
COLA = os.environ.get("COLA", "")
COLA_RECOLECCION = os.environ.get("COLA_RECOLECCION", "")
FUNCION_RECOLECTOR = os.environ.get("FUNCION_RECOLECTOR", "")
SECRETO_SESION_ARN = os.environ.get("SECRETO_SESION_ARN", "")
PARAMETROS_COGNITO = os.environ.get("PARAMETROS_COGNITO", "/tesis-ces/cognito")
USUARIO_DEV = os.environ.get("USUARIO_DEV", "")
# Commit del codigo desplegado (lo fija infra/ al desplegar): se registra en cada corrida.
VERSION_CODIGO = os.environ.get("VERSION_CODIGO", "local")

# Codigo de los experimentos (04_Experimentos). En la imagen se copia a
# /var/task/exp; en local se usa el del repositorio.
_CANDIDATOS = [Path(__file__).resolve().parents[1] / "exp",
               Path(__file__).resolve().parents[2] / "04_Experimentos"]
DIR_EXP = next((p for p in _CANDIDATOS if (p / "comun" / "esquema.py").exists()), _CANDIDATOS[-1])
sys.path.insert(0, str(DIR_EXP / "comun"))

# Cliente de la Gaceta (gaceta_ces/). En la imagen se copia a /var/task/exp/gaceta.
DIR_GACETA = next((p for p in (DIR_EXP / "gaceta", Path(__file__).resolve().parents[2] / "gaceta_ces")
                   if (p / "gaceta_client.py").exists()), DIR_EXP / "gaceta")
sys.path.insert(0, str(DIR_GACETA))

# Modelos disponibles en Bedrock que aceptan la salida restringida por esquema
# (tool use forzado), verificado el 2026-10-24 en us-east-1. Llama 3.3 y 4 no
# admiten toolChoice forzado, y DeepSeek R1 no admite herramientas: quedan fuera de E3.
MODELOS = {
    "claude-sonnet-4-6": {"id": "us.anthropic.claude-sonnet-4-6", "familia": "Anthropic", "abierto": False},
    "claude-haiku-4-5": {"id": "us.anthropic.claude-haiku-4-5-20251001-v1:0", "familia": "Anthropic", "abierto": False},
    "gpt-oss-120b": {"id": "openai.gpt-oss-120b-1:0", "familia": "OpenAI", "abierto": True},
    "gpt-oss-20b": {"id": "openai.gpt-oss-20b-1:0", "familia": "OpenAI", "abierto": True},
    "qwen3-32b": {"id": "qwen.qwen3-32b-v1:0", "familia": "Qwen", "abierto": True},
    "deepseek-v3-2": {"id": "deepseek.v3.2", "familia": "DeepSeek", "abierto": True},
    "nova-2-lite": {"id": "us.amazon.nova-2-lite-v1:0", "familia": "Amazon", "abierto": False},
    # Publicado el 1-dic-2026; se incorporo antes de congelar el protocolo. Es un modelo de
    # razonamiento: Bedrock rechaza el campo temperature y el razonamiento consume ~10.000 tokens
    # de salida, por lo que se ejecuta sin temperatura y con un limite de 32.000 (ver extraccion.py).
    "ergo-1-0": {"id": "us.amazon.ergo-1.0", "familia": "Amazon", "abierto": True,
                 "sin_temperatura": True, "max_tokens": 32000},
}


# Precios de lista on-demand en USD por millon de tokens (entrada, salida), de la
# AWS Price List API (servicio AmazonBedrock, us-east-1), consultada el 2026-10-24.
# Claude se factura por AWS Marketplace y no figura en esa lista.
PRECIOS_USD_MTOK = {
    "gpt-oss-120b": (0.15, 0.60),
    "gpt-oss-20b": (0.07, 0.30),
    "qwen3-32b": (0.15, 0.60),
    "deepseek-v3-2": (0.62, 1.85),
    "nova-2-lite": (0.33, 2.75),
    "ergo-1-0": (1.00, 3.00),
}
FUENTE_PRECIOS = ("AWS Price List API, AmazonBedrock, us-east-1, 2026-10-24; Ergo 1.0: precio de lista "
                  "de Bedrock al 2026-12-06")


def costo_usd(config: str, tokens_entrada, tokens_salida) -> float | None:
    if ":" not in config:
        return 0.0
    precio = PRECIOS_USD_MTOK.get(config.split(":", 1)[1])
    if precio is None or tokens_entrada is None or tokens_salida is None:
        return None
    return (tokens_entrada * precio[0] + tokens_salida * precio[1]) / 1e6


# Tokens medios por documento medidos en la corrida exploratoria de calibracion
# (24-oct-2026): base para estimar el costo de una corrida antes de lanzarla.
TOKENS_TIPICOS = (5000, 1200)
COSTO_CONFIRMAR_USD = 5.0


def costo_estimado(configs: list, n_documentos: int) -> float:
    total = 0.0
    for c in configs:
        unitario = costo_usd(c, *TOKENS_TIPICOS)
        # Sin precio publicado (Claude): se toma el mas caro conocido para no subestimar.
        total += (unitario if unitario is not None else max(
            (e * TOKENS_TIPICOS[0] + s * TOKENS_TIPICOS[1]) / 1e6 for e, s in PRECIOS_USD_MTOK.values())) * n_documentos
    return total


def configuraciones() -> list:
    """Todas las configuraciones experimentales: E1 y E2/E3 por modelo."""
    return ["E1"] + [f"{e}:{m}" for m in MODELOS for e in ("E2", "E3")]


def describir(config: str) -> str:
    if config == "E1":
        return "E1 · reglas"
    enfoque, modelo = config.split(":", 1)
    modo = "salida libre" if enfoque == "E2" else "esquema"
    return f"{enfoque} · {modelo} · {modo}"
