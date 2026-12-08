#!/usr/bin/env python3
"""
E2 / E3 — Extraccion con modelos de lenguaje, sin ejemplos (zero-shot).

  E2  modo `libre`:   la instruccion pide el JSON y describe el esquema en texto;
                      la salida se parsea y puede no ajustarse al esquema.
  E3  modo `esquema`: generacion restringida por el JSON Schema de
                      comun/esquema.py; la salida se ajusta por construccion.

Ambos modos reciben la MISMA instruccion y el MISMO texto de entrada (el cuerpo
de la resolucion, comun/texto.py). Lo unico que cambia es la restriccion.

Proveedores:
  claude   via la CLI de Claude Code en modo no interactivo (`claude -p`), con
           herramientas, servidores MCP y configuracion de usuario desactivados,
           para que la llamada contenga solo instruccion + documento.
  Otros proveedores (modelo de pesos abiertos local, segunda y tercera familia)
  se anaden como funciones `llamar_<proveedor>` con la misma firma.

Por cada documento se guarda la salida, la latencia, los tokens de entrada y
salida y la identificacion exacta del modelo, para que el Cap. 4 se pueda
regenerar (convencion de 04_Experimentos/README.md).

Uso:
    python3 extraer.py 03_Datos/texto/ces_resoluciones_0025_02.txt --modelo sonnet --modo esquema
    python3 extraer.py 03_Datos/texto/*.txt --modelo sonnet --modo libre --salida resultados/e2_sonnet/
"""

import argparse
import json
import re
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "comun"))
from esquema import ESQUEMA, TIPOS_TRAMITE  # noqa: E402
from texto import cuerpo, leer  # noqa: E402

INSTRUCCION = f"""Eres un sistema de extracción de información de resoluciones del Consejo de Educación Superior (CES) del Ecuador.

Recibirás el texto de una resolución. Extrae un registro por cada carrera que la parte resolutiva (después de "RESUELVE") aprueba o autoriza. Ignora las carreras que solo se mencionan en los considerandos.

Reglas:
1. Copia los valores tal como aparecen en el documento; no los corrijas, no los completes ni los traduzcas.
2. Si un dato no consta en el documento, usa null. No deduzcas valores que no estén escritos.
3. Si el texto está dañado por el reconocimiento óptico y un valor es ilegible, usa null; no lo reconstruyas.
4. tipo_tramite es uno de: {", ".join(TIPOS_TRAMITE)}.
5. fecha es la fecha de aprobación de la resolución, en formato AAAA-MM-DD.
6. tabla_resumen recoge los valores de la tabla resumen de esa carrera, si la resolución la incluye; si no hay tabla, null.
7. Responde solo con el JSON."""

DESCRIPCION_LIBRE = ("\n\nEl JSON debe ajustarse a este esquema:\n"
                     + json.dumps(ESQUEMA, ensure_ascii=False))

def _json_de(texto: str):
    """Primer objeto JSON de una respuesta libre (puede venir entre ```)."""
    m = re.search(r"\{.*\}", texto, re.S)
    if not m:
        return None
    try:
        return json.loads(m.group(0))
    except json.JSONDecodeError:
        return None


def llamar_claude(modelo: str, modo: str, documento: str) -> dict:
    sistema = INSTRUCCION + (DESCRIPCION_LIBRE if modo == "libre" else "")
    cmd = ["claude", "-p", "--model", modelo, "--output-format", "json",
           "--tools", "", "--strict-mcp-config", "--mcp-config", '{"mcpServers":{}}',
           "--setting-sources", "", "--disable-slash-commands", "--no-session-persistence",
           "--system-prompt", sistema]
    if modo == "esquema":
        cmd += ["--json-schema", json.dumps(ESQUEMA, ensure_ascii=False)]

    inicio = time.perf_counter()
    proc = subprocess.run(cmd, input=documento, capture_output=True, text=True, timeout=600)
    latencia = time.perf_counter() - inicio
    try:
        resp = json.loads(proc.stdout)
    except json.JSONDecodeError:
        return {"salida": None, "error": (proc.stderr or proc.stdout)[:500],
                "latencia_s": round(latencia, 2)}

    uso = resp.get("usage", {})
    modelo_exacto = next(iter(resp.get("modelUsage", {})), modelo)
    if modo == "esquema":
        salida = resp.get("structured_output")
    else:
        salida = _json_de(resp.get("result", ""))
    return {
        "salida": salida,
        "error": None if salida is not None else "salida no parseable o vacia",
        "latencia_s": round(latencia, 2),
        "latencia_api_ms": resp.get("duration_api_ms"),
        "modelo_exacto": modelo_exacto,
        "tokens_entrada": (uso.get("input_tokens", 0) + uso.get("cache_creation_input_tokens", 0)
                           + uso.get("cache_read_input_tokens", 0)),
        "tokens_salida": uso.get("output_tokens", 0),
        "costo_lista_usd": resp.get("total_cost_usd"),
    }


PROVEEDORES = {"claude": llamar_claude}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("textos", nargs="+")
    ap.add_argument("--proveedor", default="claude", choices=sorted(PROVEEDORES))
    ap.add_argument("--modelo", required=True, help="alias o identificador del modelo")
    ap.add_argument("--modo", choices=["libre", "esquema"], required=True)
    ap.add_argument("--salida", default=None)
    args = ap.parse_args()

    enfoque = "E3" if args.modo == "esquema" else "E2"
    for ruta in map(Path, args.textos):
        documento = cuerpo(leer(ruta))
        r = PROVEEDORES[args.proveedor](args.modelo, args.modo, documento)
        registro = r.pop("salida") or {"codigo_resolucion": None, "fecha": None, "carreras": []}
        registro["_meta"] = {"enfoque": enfoque, "documento": ruta.stem,
                             "proveedor": args.proveedor, "modelo": args.modelo,
                             "caracteres_entrada": len(documento),
                             "fecha_ejecucion": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                             **r}
        texto = json.dumps(registro, ensure_ascii=False, indent=2)
        if args.salida:
            destino = Path(args.salida)
            destino.mkdir(parents=True, exist_ok=True)
            (destino / f"{ruta.stem}.json").write_text(texto, encoding="utf-8")
            print(f"{ruta.stem}: {r['latencia_s']} s, {len(registro['carreras'])} carrera(s)"
                  + (f", ERROR {r['error']}" if r.get("error") else ""))
        else:
            print(texto)
    return 0


if __name__ == "__main__":
    sys.exit(main())
