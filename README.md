# Extracción automática de información estructurada de resoluciones del CES

Código y materiales del trabajo de fin de máster «Extracción automática de información estructurada
de resoluciones administrativas del CES mediante modelos de lenguaje», Maestría en Inteligencia
Artificial Aplicada (UIDE / EIG), Grupo 2: Yasser Quintana Cárdenas, Christian Junta Andagana y
Walter Maldonado de la Cruz.

Este repositorio acompaña el Anexo B del documento. Contiene solo el código y los datos de soporte.
El texto de la tesis no está aquí.

## Contenido

| Carpeta | Qué hay |
|---|---|
| `web/` | Herramienta web «Extracción CES»: corpus, anotación y verificación, acuerdo entre anotadores, laboratorio de experimentos y consulta por institución (FastAPI). |
| `infra/` | Infraestructura en AWS con CDK: Lambda, DynamoDB, S3, SQS y Cognito. |
| `04_Experimentos/` | Código común (corpus, esquema, evaluación, verificación de reglas R1 a R3), el enfoque de reglas (E1), la instrucción de los modelos de lenguaje (E2 y E3) y la prueba de concepto. |
| `01_Documento/Guia_anotacion.md` | Guía de anotación aplicada en la calibración y la prueba. |
| `03_Datos/manifiesto/` | Manifiesto del corpus: archivos de la Gaceta del CES con su suma SHA-256, páginas y estrato de calidad. Los PDF no se incluyen; se descargan de nuevo desde el manifiesto. |
| `gaceta_ces/` | Cliente de descarga de la Gaceta Oficial del CES. |
| `evaluacion/tablas/` | Programas que calculan las cifras de las tablas del capítulo 4 y sus resultados en JSON (`calibracion.json`, `cal_ergo.json`, `prueba.json`). |

## Experimentos que respaldan las cifras

Los identificadores son los del laboratorio de la herramienta y los del Anexo B.

- Calibración con la instrucción 2: `20261113T231901-3896`.
- Prueba final: `20261206T134427-5560` (resultados en `evaluacion/tablas/prueba.json`).

## Reproducir

Cada carpeta tiene su README con los pasos. Para recalcular las tablas hace falta la pila desplegada,
porque las anotaciones y las salidas de los modelos se guardan en DynamoDB y S3. Las variables
`TABLA`, `BUCKET` y `COLA` son las salidas de la pila de CDK (`infra/`).
