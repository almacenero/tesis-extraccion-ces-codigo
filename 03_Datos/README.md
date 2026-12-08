# Datos — qué se versiona y qué no

**Regla: en git va el manifiesto, no los PDFs.** El corpus se identifica por checksum y se
reconstruye desde la fuente; los blobs viven fuera del repositorio.

| Carpeta | ¿En git? | Qué contiene |
|---|---|---|
| `crudos/` | **No** | PDFs descargados de la Gaceta del CES (~4,6 GB) |
| `texto/` | **No** | Texto extraído con `pdftotext -layout` (~90 MB). Derivado: se regenera |
| `anonimizados/` | **No** | Solo si algún documento lo requiere |
| `manifiesto/` | **Sí** | `corpus.csv`: un registro por documento con su `sha256` |
| `anotados/` | **Sí** | *Gold standard*. Es el activo más valioso del proyecto y pesa KB |

## Por qué así

- Un repositorio con 4,6 GB de PDFs es inmanejable: los clones tardan, GitHub rechaza pushes
  grandes, y cada versión del binario se guarda entera.
- Los PDFs **no cambian nunca**: son documentos oficiales publicados. Versionarlos no aporta
  historia, solo peso.
- El `sha256` del manifiesto da lo que git daría: verificación de integridad y detección de
  cambios. Si un documento no coincide con su checksum, se sabe.
- El texto extraído es **determinista** a partir del PDF y del comando. No hace falta
  versionarlo: se regenera.

Lo que sí necesita historia —código, esquema de extracción, anotaciones, resultados— pesa
kilobytes y va en git con todo el detalle.

## Reconstruir el corpus

```bash
# 1. descargar los PDFs (script pendiente, ver 04_Experimentos/)
# 2. extraer texto y generar el manifiesto
python3 04_Experimentos/comun/corpus.py 03_Datos/crudos \
        --texto 03_Datos/texto \
        --manifiesto 03_Datos/manifiesto/corpus.csv

# 3. verificar contra el manifiesto versionado
git diff --stat 03_Datos/manifiesto/corpus.csv   # sin cambios = corpus íntegro
```

## Campos del manifiesto

| Campo | Qué es |
|---|---|
| `archivo`, `sha256`, `bytes`, `paginas` | Identidad e integridad del documento |
| `caracteres_texto`, `car_por_pagina` | Densidad del texto extraído |
| `imagenes`, `img_por_pagina`, `cobertura_imagen` | Proporción de páginas con imagen a página completa |
| `ratio_sospechoso` | Palabras con patrones típicos de error de OCR |
| `canonicos_hallados`, `canonicos_por_pagina` | Fórmulas del CES que deberían aparecer literales |
| `clase`, `confianza` | `digital` / `escaneado` / `dudoso` — **etiqueta heurística** |

## Sobre la clasificación digital/escaneado

Es **la variable experimental del trabajo**, así que la etiqueta no se acepta a ciegas.

El manifiesto guarda las **señales crudas** además de la etiqueta, precisamente para que la
clasificación se pueda recalibrar y auditar. Sobre la muestra inicial de 3 documentos:

| Documento | Cobertura | OCR | Canónicos/pág | Clase |
|---|---|---|---|---|
| `000000` | 0,0 | 0,002 | 5,41 | digital (alta) |
| `000001` | 1,0 | 0,013 | 2,20 | escaneado (alta) |
| `000002` | 0,5 | 0,004 | 2,50 | **dudoso** (baja) |

`000002` está efectivamente escaneado —contiene errores de OCR verificados a mano
(`artfculo`, `Conseio`, `Eouceclór`, `insütuciones`)— pero solo la mitad de sus páginas tienen
imagen a página completa. Es un **documento mixto**, y `dudoso` es la respuesta correcta:
lo marca para revisión humana en lugar de asignarle una etiqueta falsa.

> **Pendiente metodológico:** los umbrales están puestos a ojo sobre 3 documentos. Antes de
> usar esta variable en el Cap. 4 hay que **etiquetar a mano una muestra de ~100 documentos**
> y calibrar los umbrales contra ella, reportando precisión y exhaustividad de la
> clasificación. Sin esa calibración, la ablación por calidad de entrada no es defendible.
