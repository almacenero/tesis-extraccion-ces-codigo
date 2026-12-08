# Verificación local del criterio C5

Un modelo de pesos abiertos ejecutado en el equipo del proyecto con el mismo flujo del experimento:
instrucción versionada de la aplicación, mismo JSON Schema y una resolución de calibración por
estrato de calidad (la primera por identificador), en los modos E2 y E3. **No mide exactitud.**

| Campo | Valor |
|---|---|
| Comando | `web/.venv/bin/python 04_Experimentos/local/ejecutar.py --instruccion 2` (con `TABLA`, `BUCKET`, `COLA` y `ollama serve` en marcha) |
| Fecha | 2026-11-13 (UTC) |
| Equipo | MacBook Air M4, 16 GB, sin ventilador, macOS 26.5.1 |
| Modelo | `qwen3:8b` en Ollama 0.40.16 (identificador `500a1f067a9f`, 8,2B, Q4_K_M, 5,2 GB en disco) |
| Parámetros | temperatura 0, semilla 42, `num_ctx` 16384, `num_predict` 8000, `think: false` |
| Salidas | `resultados/<modo>/<documento>.json`, agregado en `resumen.json` |

En Ollama el modo E3 (`format` con el esquema) **sí** es decodificación restringida, a diferencia
del uso forzado de herramienta de Bedrock.

## Resultados

| Documento | Estrato | Modo | Latencia (s) | Tokens entrada / salida | Tokens/s | Cumple el esquema | Carreras |
|---|---|---|---|---|---|---|---|
| ces_220426 | digital | E2 | 167,4 | 4.993 / 351 | 5,7 | sí | 1 |
| ces_220426 | digital | E3 | 135,1 | 4.237 / 342 | 6,0 | sí | 1 |
| ces_218529 | óptico legible | E2 | 301,3 | 6.068 / 1.017 | 5,3 | no (campo extra) | 3 |
| ces_218529 | óptico legible | E3 | 290,8 | 5.312 / 1.155 | 6,1 | sí | 3 |
| ces_227882 | óptico degradado | E2 | 303,4 | 11.646 / 324 | 4,9 | sí | 1 |
| ces_227882 | óptico degradado | E3 | 248,7 | 10.890 / 355 | 6,0 | sí | 1 |

Memoria del modelo cargado: 6,9 GB, 100 % en GPU (`ollama ps`). Latencia media: 241 s.

## Intento previo con gpt-oss-20b: no viable

`gpt-oss:20b` (13 GB en disco) cargó ocupando 14 GB (20 % CPU / 80 % GPU), dejó el equipo sin
respuesta y se interrumpió antes de completar la primera resolución. **No relanzarlo en este
equipo.** El modelo se eliminó de Ollama.

## Limitaciones

- n = 3 resoluciones: establece viabilidad, no desempeño.
- El modelo local (Qwen3-8B) es de la familia de Qwen3-32B, no el mismo que se evalúa en Bedrock.
- Las salidas no deben mostrarse a los anotadores mientras la calibración esté en curso.
