# Prueba de concepto (Cap. 4.1)

Flujo completo —texto → extracción → verificación → métricas sin patrón— sobre 8 resoluciones
del piloto. **No mide exactitud**: todavía no existe el patrón de referencia. Mide validez del
formato, campos llenos, anclaje literal, alertas R1–R3, latencia y tokens.

| Campo | Valor |
|---|---|
| Comando | `python3 04_Experimentos/poc/ejecutar.py` (desde la raíz del repositorio) |
| Fecha | 2026-10-24 (UTC) |
| Semilla | 42 — 4 documentos `digital` + 4 `escaneado`, confianza alta, ≤ 10 páginas (`seleccion.json`) |
| Equipo | MacBook Air M4, 16 GB |
| Modelos | `claude-sonnet-5-5`, `claude-haiku-5-5` vía Claude Code CLI 2.1.310 (`claude -p`), plan Max |
| Salidas | `resultados/<configuración>/<documento>.json`, agregado en `resumen.json` |

## Configuraciones

| Nombre | Enfoque | Modelo | Modo |
|---|---|---|---|
| `E1_reglas` | E1 | — | reglas |
| `E2_sonnet_libre` | E2 | Sonnet | JSON pedido en la instrucción |
| `E3_sonnet_esquema` | E3 | Sonnet | `--json-schema` (generación restringida) |
| `E3_haiku_esquema` | E3 | Haiku | `--json-schema` |

## Resultados agregados (8 documentos, 7 carreras reales)

| Configuración | Formato válido | Carreras | Campos llenos | Anclaje literal | Latencia media | Tokens entrada / salida | Costo de lista medio |
|---|---|---|---|---|---|---|---|
| E1 reglas | 8/8 | 7 (1 falsa, 1 omitida) | 23 % | 100 % | < 0,01 s | — | 0 |
| E2 Sonnet libre | 8/8 | 7 | 61 % | 80 % | 5,6 s | 5.933 / 591 | 0,0245 USD |
| E3 Sonnet esquema | 8/8 | 7 | 63 % | 74 % | 4,1 s | 6.373 / 413 | 0,0223 USD |
| E3 Haiku esquema | 8/8 | 7 | 67 % | 73 % | 9,6 s | 6.371 / 2.008 | 0,0020 USD |

## Hallazgos para el diseño

1. **E1 no generaliza a los formatos de ajuste sustantivo de 2023 y 2025**, que declaran los
   parámetros solo en la tabla: llena 1 y 3 de 12 campos (0174_07, 0029_01), frente a 6 de 12 en
   la creación de 2022 con etiquetas en prosa (0071_08). Además registra como aprobada la
   resolución 0090_09, que es una **no aprobación** («No aprobar el proyecto…»): los tres LLM
   devuelven correctamente 0 carreras. Y no encuentra el artículo en 0018_02 (escaneado).
2. **Reconstrucción silenciosa del OCR.** En 0090_08 el texto dice «Ingenierlas», «lngenierla»,
   «Tecnologla». E3 (Sonnet y Haiku) los devuelve corregidos pese a la regla 1 de la
   instrucción; E2 los copia literalmente. Es el mecanismo de la *inconsistencia enmascarada*
   (sección 1.6): conviene medirlo por modo, no solo por modelo.
3. **El anclaje literal subestima**: buena parte de los valores «no anclados» son celdas de la
   tabla resumen partidas en varias líneas por `pdftotext -layout` («Licenciado/a en / Diseño
   Gráfico»). Sirve como señal, no como medida de alucinación.
4. **Falsa alerta R1 por criterio de comparación**: «Puyo, Sede Matriz» (prosa) frente a «Puyo»
   (tabla). El umbral de similitud 0,85 no absorbe un valor contenido en otro; calibrar R1 sobre
   el patrón antes de fijarlo.
5. **Falsa alerta R1 inducida por la extracción**: E2 mezcló columnas de la tabla y produjo
   «Universidad lngeniería Estatal Amazónica» como institución.

## Limitaciones de esta corrida

- n = 8: sirve para validar el flujo, no para inferir nada sobre el desempeño.
- Una sola familia de modelos (Claude). La CLI no permite fijar la temperatura.
- La latencia incluye el arranque de la CLI (~1–2 s). Los tokens de entrada incluyen ~1.100
  tokens fijos de la CLI. Los de salida de Haiku incluyen razonamiento interno.
- El costo es el de lista que reporta la CLI; la ejecución se cubrió con la suscripción.
