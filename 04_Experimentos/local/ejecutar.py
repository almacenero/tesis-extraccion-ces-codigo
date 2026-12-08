#!/usr/bin/env python3
"""
Verificacion del criterio C5: un modelo de pesos abiertos ejecutado en el equipo
del proyecto (MacBook Air M4, 16 GB) con el mismo flujo que el experimento.

Toma una resolucion de calibracion por estrato de calidad (la primera por
identificador), la misma instruccion versionada de la aplicacion y el mismo JSON
Schema, y llama al modelo local en Ollama (Qwen3-8B, sin razonamiento) en los modos E2 (salida libre) y E3
(parametro `format` con el esquema: en Ollama es decodificacion restringida, a
diferencia del uso forzado de herramienta de Bedrock). No mide exactitud: mide si
el modelo corre, cuanto tarda, cuanta memoria ocupa y si su salida cumple el
esquema. Las salidas no se muestran a los anotadores.

Uso (con el entorno de la aplicacion y Ollama en marcha):
    export TABLA=... BUCKET=... COLA=...
    web/.venv/bin/python 04_Experimentos/local/ejecutar.py [--instruccion 2]
"""

import argparse
import json
import platform
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ / "web"))

from app import analisis, datos, extraccion, laboratorio  # noqa: E402
from esquema import ESQUEMA  # noqa: E402
from texto import cuerpo  # noqa: E402

MODELO = "qwen3:8b"
OLLAMA = "http://localhost:11434"
AQUI = Path(__file__).resolve().parent


def _post(ruta: str, cuerpo_json: dict, espera: int = 1800) -> dict:
    req = urllib.request.Request(OLLAMA + ruta, json.dumps(cuerpo_json).encode(),
                                 {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=espera) as r:
        return json.loads(r.read())


def llamar(modo: str, instruccion: str, documento: str) -> tuple:
    sistema = instruccion + (extraccion.llm.DESCRIPCION_LIBRE if modo == "E2" else "")
    peticion = {"model": MODELO, "stream": False, "think": False,
                "messages": [{"role": "system", "content": sistema}, {"role": "user", "content": documento}],
                "options": {"temperature": 0, "seed": 42, "num_ctx": 16384, "num_predict": 8000}}
    if modo == "E3":
        peticion["format"] = ESQUEMA
    inicio = time.perf_counter()
    r = _post("/api/chat", peticion)
    latencia = time.perf_counter() - inicio
    texto = r.get("message", {}).get("content", "")
    salida = extraccion.llm._json_de(texto)
    valido, violacion = analisis.validar(salida) if isinstance(salida, dict) else (False, "salida no parseable")
    meta = {"latencia_s": round(latencia, 1), "tokens_entrada": r.get("prompt_eval_count"),
            "tokens_salida": r.get("eval_count"), "fin": r.get("done_reason"),
            "tokens_por_s": round(r["eval_count"] / (r["eval_duration"] / 1e9), 1) if r.get("eval_duration") else None,
            "esquema_valido": bool(valido), "violacion": violacion,
            "carreras": len((salida or {}).get("carreras") or []) if isinstance(salida, dict) else None}
    return salida, meta


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--instruccion", type=int, default=None)
    args = ap.parse_args()
    version = args.instruccion or int(laboratorio.instrucciones()[-1]["version"])
    instruccion = laboratorio.instruccion(version)["texto"]
    cal = sorted((d for d in datos.documentos() if d.get("particion") == "calibracion"), key=lambda d: d["id"])
    elegidos = [next(d for d in cal if d.get("estrato") == e) for e in laboratorio.ESTRATOS]
    detalle = _post("/api/show", {"model": MODELO})
    resumen = {"modelo": MODELO, "digest": subprocess.run(["ollama", "list"], capture_output=True, text=True).stdout.split("\n")[1].split()[1],
               "cuantizacion": detalle.get("details", {}).get("quantization_level"),
               "parametros": detalle.get("details", {}).get("parameter_size"),
               "ollama": subprocess.run(["ollama", "--version"], capture_output=True, text=True).stdout.strip(),
               "equipo": f"{platform.machine()} · macOS {platform.mac_ver()[0]} · 16 GB",
               "instruccion": version, "fecha": datetime.now(timezone.utc).isoformat(timespec="seconds"),
               "ejecuciones": []}
    for d in elegidos:
        documento = cuerpo(datos.texto_de(d))
        for modo in ("E2", "E3"):
            salida, meta = llamar(modo, instruccion, documento)
            ps = subprocess.run(["ollama", "ps"], capture_output=True, text=True).stdout.strip().split("\n")[-1]
            meta.update({"doc": d["id"], "estrato": d.get("estrato"), "modo": modo,
                         "caracteres_entrada": len(documento), "ollama_ps": " ".join(ps.split())})
            resumen["ejecuciones"].append(meta)
            destino = AQUI / "resultados" / modo
            destino.mkdir(parents=True, exist_ok=True)
            (destino / f"{d['id']}.json").write_text(json.dumps(salida, ensure_ascii=False, indent=1), encoding="utf-8")
            print(json.dumps(meta, ensure_ascii=False), flush=True)
    (AQUI / "resumen.json").write_text(json.dumps(resumen, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
