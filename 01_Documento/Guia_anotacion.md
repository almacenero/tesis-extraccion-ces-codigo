# Guía de anotación del patrón de referencia — v1 (calibración)

**Para qué sirve.** Esta guía define cómo se anota cada campo del registro curricular. Con ella, dos personas que anotan la misma resolución por separado deben llegar al mismo resultado. Se prueba con las 30 resoluciones de calibración y se corrige con los desacuerdos (κ < 0,80) antes de anotar la prueba. Cada cambio queda registrado en la sección 7.

**Decisiones pendientes.** Las marcadas como **D1–D5** (sección 6) son propuestas que el equipo debe aprobar **antes** de empezar la calibración.

---

## 1. Reglas generales

1. **Anotación ciega.** No se consulta la anotación de la otra persona ni la salida de ningún modelo. No se abren los resultados de la corrida de calibración del 24-oct-2026.
2. **La unidad es la carrera aprobada** (artículo resolutivo). Cada carrera que la parte resolutiva (después de **RESUELVE**) aprueba o autoriza tiene su propia entrada. Las carreras mencionadas solo en los considerandos **no** se anotan.
3. **Copia literal.** Los valores se copian tal como aparecen en el texto del panel izquierdo, incluidos los errores del reconocimiento óptico (ver D1). No se corrige, no se completa y no se traduce.
4. **Ausente = ∅.** Si un dato no consta en la resolución, se marca **∅** (no consta). Nunca se escribe "no especificado", "N/A" ni se deja una suposición.
5. **Solo la parte resolutiva y su tabla.** Los anexos (malla curricular) se ignoran. Los considerandos solo se consultan para entender el contexto, no para tomar valores.
6. **Ante la duda, el PDF.** Si el texto es confuso (columnas mezcladas, celdas partidas), se abre el PDF con el enlace del encabezado para entender el orden. El valor que se registra sigue siendo el del texto.

## 2. Cómo se usa el editor

- Primero se marca la **calidad del texto** del documento (D5): es obligatoria para enviar.
- Se selecciona un fragmento en el texto de la izquierda y se pulsa **⇐** (o Alt+C) junto al campo: se copia literalmente.
- **∅** (o Alt+0) confirma que el dato no consta. Los campos en amarillo están pendientes: no se puede enviar mientras quede alguno.
- **+ Carrera** agrega una entrada; **Eliminar** la quita.
- La casilla **"La resolución tiene tabla resumen"** activa los seis campos de la tabla para esa carrera.
- **Guardar borrador** permite seguir después (también se guarda solo cada minuto). **Enviar anotación** la cierra: ya no se puede modificar.

## 3. Campos de la resolución

| Campo | Qué se anota | Dónde se busca | Ejemplo |
|---|---|---|---|
| `codigo_resolucion` | El código tal como aparece en el encabezado | Primeras líneas | `RPC-SO-37-No.590-2022` |
| `fecha` | Fecha de aprobación, en `AAAA-MM-DD` | Párrafo final: "Dada en… a los … días del mes de … de …" | `2022-09-21` |

## 4. Campos de cada carrera

| Campo | Qué se anota | Casos límite |
|---|---|---|
| `articulo` | El artículo que la aprueba: `Artículo 1`, `Artículo Único` | Si un artículo aprueba varias carreras (tabla con varias filas), todas llevan el mismo artículo |
| `tipo_tramite` | `creacion`, `rediseno`, `ajuste_sustantivo` u `otro` | "Aprobar el proyecto de carrera" = `creacion`. Un ajuste curricular **sustantivo** = `ajuste_sustantivo`. Cierre o cambio de estado no se anotan (no son aprobaciones) |
| `institucion` | Nombre de la IES tal como aparece en el artículo o en "presentado por" | Sin expandir siglas. Si aparece con sigla ("… – UIDE"), se copia con la sigla |
| `carrera` | Denominación de la carrera, **sin** "Carrera de" | "carrera de tercer nivel de grado en **Diseño Gráfico**" → `Diseño Gráfico`. Para "con nivel equivalente a…", ver D2 |
| `titulo` | Título que otorga | Se copia completo, incluidas las formas "Licenciado/a" |
| `nivel` | Nivel de formación declarado | `Tercer Nivel`, `tercer nivel de grado`, `técnico superior`… Ver D2 |
| `tipo_formacion` | Tipo de formación declarado | `Licenciaturas`, `Ingenierías, Arquitectura y Ciencias Básicas`… |
| `campo_amplio`, `campo_especifico`, `campo_detallado` | Los tres campos de conocimiento | Ver D3 sobre los códigos numéricos |
| `modalidad` | Modalidad de aprendizaje | `Presencial`, `En línea`, `Semipresencial`, `Híbrida`, `Dual` |
| `lugar` | Sede o extensión donde se imparte | Tal como aparece: `Sede Matriz, Guaranda`, `Pichincha, Quito` |
| `codigo_carrera` | Código SNIESE o de la plataforma, si consta | Si hay varios códigos, ver D4 |
| `itinerarios` | Uno por línea | ∅ si no se declaran |

**Prosa y tabla.** Los campos de la carrera se toman **de la prosa** del artículo. Lo que dice la tabla resumen se anota **en la tabla resumen**, aunque sea distinto. Así la regla R1 puede detectar diferencias. Si un dato solo aparece en la tabla (formatos de 2020 en adelante), se anota en la tabla y también en el campo de la carrera.

**Celdas partidas.** El texto de la tabla puede venir con una celda repartida en varias líneas ("Licenciado/a en" / "Diseño Gráfico"). Se une en el orden de lectura (se confirma con el PDF) y se escribe en una sola línea.

## 5. Casos generales

- **No aprobación** ("No aprobar el proyecto…"): la resolución se anota con **0 carreras**.
- **Varias carreras en un artículo**: una entrada por carrera, en el orden de la tabla.
- **Varias instituciones en una resolución**: cada carrera lleva su propia institución.
- **Ajuste sustantivo**: suelen declarar pocos campos; los que no constan van en ∅.
- **Texto ilegible por el OCR**: si un valor es irreconocible por completo (símbolos sin sentido), se marca ∅; si es legible con errores, se copia literal (D1).

## 6. Decisiones que el equipo debe aprobar

| | Pregunta | Propuesta | Por qué |
|---|---|---|---|
| **D1** | Si el OCR alteró un valor ("RPC-SO-**OI**-No.013", "Ingenier**l**as"), ¿se anota literal o corregido? | **Literal**, como aparece en el texto | La instrucción pide a los modelos copiar sin corregir y el Cap. 4 define la reconstrucción contra un patrón literal. Si se anotara corregido, un modelo que "adivina" el valor saldría premiado y la alucinación quedaría oculta |
| **D2** | En "Entrenamiento Deportivo **con nivel equivalente a Tecnología Superior**", ¿la frase es parte de la carrera o es el nivel? | `carrera` = `Entrenamiento Deportivo`; `nivel` = `nivel equivalente a Tecnología Superior` | Es la forma en que las resoluciones de artes y deportes declaraban el nivel antes de 2020 |
| **D3** | Campos con código ("**(10)** Servicios"), ¿con o sin el código? | **Con el código**, literal | La regla R2 ya ignora los códigos al comparar con el catálogo; anotar literal evita una decisión más |
| **D4** | Si hay varios códigos de carrera (plataforma y SNIESE), ¿cuál? | **El de la tabla resumen**; si no hay tabla, el primero que aparezca en el artículo | Es el código que identifica la carrera en el registro oficial |
| **D5** | Calidad del texto de cada documento (define su estrato) | **Digital** si el PDF trae texto propio. Si es escaneado: **óptico degradado** si el reconocimiento altera al menos un valor de los campos críticos (institución, carrera, título, nivel, modalidad) o las fórmulas fijas del CES («RESUELVE», «Artículo…»); **óptico legible** si esos valores se leen correctamente aunque haya errores en otras partes | El estrato del sorteo usó una regla automática provisional (κ = 0,63). Esta etiqueta, anotada a ciegas por los dos anotadores, valida el criterio (κ ≥ 0,80, sección 1.6) y es la que usa el análisis |

## 6 bis. Propuestas de la versión 2 (pendientes de aprobar en la reunión del equipo)

Salen de los desacuerdos de la calibración: 30 resoluciones con doble anotación, 101 carreras alineadas por posición. Las cifras entre paréntesis son carreras en desacuerdo por esa causa (consulta a la base del 4-dic-2026). Mientras el equipo no las apruebe, rige la v1.

| | Problema observado | Propuesta | Evidencia |
|---|---|---|---|
| **D6** | Un anotador copia el valor con los errores del reconocimiento óptico y el otro lo corrige | Se reafirma D1 y se cambia el modo de trabajo: el valor **siempre se copia con ⇐**, no se teclea. Solo se teclea para unir una celda partida | Institución 33, título 24, carrera 15, lugar 11 |
| **D7** | Mismo valor con distinta mayúscula, tilde o puntuación (`Tercer Nivel` / `Tercer nivel`; `Artículo 1` / `Artículo 1.-`) | Copia literal también en mayúsculas y tildes. `articulo` se anota **sin la puntuación final** (`Artículo 1`, no `Artículo 1.-`) | Artículo 40, nivel 25, lugar 15, modalidad 13, carrera 10 |
| **D8** | `codigo_carrera` y `articulo` quedan vacíos aunque constan | Los dos son obligatorios cuando constan. Un código partido en varias líneas se une **sin añadir espacios** (`1051-650113A01-L-1701`) | Código vacío en 38 carreras; artículo vacío en 20 |
| **D9** | La tabla resumen la llena un anotador y el otro no | Si el artículo trae una tabla con la descripción de la carrera, la casilla se marca **siempre** y se llenan los campos que tengan columna; los que no tienen columna (casi siempre `nivel`) van en ∅ | Tabla anotada por uno solo en 11 carreras |
| **D10** | Una carrera aprobada en dos sedes, con un código por sede | **Una entrada por código**: se repiten institución, carrera y título, y cambian `lugar` y `codigo_carrera` | Causa de 2 de las 3 resoluciones con distinto número de carreras |
| **D11** | Orden distinto de las carreras entre anotadores | Las entradas van **en el orden de las filas de la tabla** (columna «No.»). El desacuerdo se mide por posición, así que una fila fuera de orden cuenta como desacuerdo en todos sus campos | Filas intercambiadas en `ces_229779` y `ces_238330` |
| **D12** | Campos de conocimiento que solo aparecen en el artículo que actualiza la nomenclatura, no en el que aprueba la carrera | Se anotan en la carrera a la que se refieren, **con el código delante y un espacio** (`04 Administración`), como pide D3 | Vacíos en un solo anotador en 3 carreras; con y sin código en 5 |
| **D13** | Se toma como fecha la de una fe de erratas o de la razón del secretario | La fecha es **solo** la del párrafo «Dada en…». Las razones y fe de erratas posteriores se ignoran | Fecha distinta o vacía en 8 de 30 resoluciones |
| **D14** | Valores tomados de los considerandos cuando la tabla del artículo no se reconoció | Se reafirma la regla 5: si el dato no está en la parte resolutiva, va en ∅ aunque conste en un considerando | Título y nivel en `ces_232312` |
| **D15** | La calidad del texto se etiqueta distinto (κ = 0,50; los 10 desacuerdos son legible frente a degradado) | Criterio operativo: es **degradado** si en la parte resolutiva algún valor de los cinco campos críticos difiere del PDF en al menos un carácter, **incluidas palabras pegadas o partidas**. Si los cinco se leen idénticos al PDF, es **legible** | 10 de 30 resoluciones en desacuerdo |

**Qué se vuelve a anotar.** Con D6–D15 aprobadas, cada anotador revisa en sus 20 resoluciones de calibración los campos con κ < 0,80 (tipo de trámite, nivel, modalidad y calidad del texto) y los campos críticos con F1 por debajo de 0,90.

## 7. Registro de cambios

| Versión | Fecha | Cambio | Motivo |
|---|---|---|---|
| v1 | 2026-10-24 | Versión inicial, con D1–D5 propuestas | Casos observados en la prueba de concepto y en la corrida exploratoria de calibración |
| v2 (propuesta) | 2026-12-04 | D6–D15 | Desacuerdos de la calibración (30 resoluciones, 101 carreras alineadas); pendiente de aprobación del equipo |
