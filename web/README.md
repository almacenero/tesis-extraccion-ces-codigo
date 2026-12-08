# Aplicación web del TFM

Herramienta de investigación para **extraer y verificar** resoluciones del CES, **anotar** el
patrón de referencia (doble anotación ciega + adjudicación), medir el **acuerdo**, lanzar
**experimentos** y **consultar** la oferta extraída. Reutiliza sin cambios el código de
`04_Experimentos/` (esquema, E1, instrucción LLM, verificación R1–R3, evaluación), así que lo que
se ve aquí es lo mismo que se mide en el Cap. 4.

**Es temporal:** se elimina después de la defensa (ver «Eliminar todo»).

## Arquitectura (AWS us-east-1, pila `TesisCes`)

```
Navegador ──► Lambda web (Function URL, FastAPI)  ──► Bedrock Converse
                 │  ├─ DynamoDB  (documentos, anotaciones, patrón, experimentos)
                 │  ├─ S3        (PDF y texto; los PDF se suben directo con POST prefirmado)
                 │  └─ SQS ──► Lambda trabajador (1 configuración × 1 documento por mensaje)
              Cognito (login gestionado; grupos admin / anotador / lector)
```

Todo es serverless: en reposo el costo es prácticamente cero. Lo que cuesta es Bedrock, por
tokens. La infraestructura está en `infra/` (CDK, Python).

## Roles

| Grupo | Puede |
|---|---|
| `admin` | todo: marcar el patrón, asignar anotadores, lanzar experimentos |
| `anotador` | anotar lo asignado, adjudicar lo que le toca, extraer, ver resultados |
| `lector` | tutor y tribunal: extraer, ver corpus, acuerdo, resultados, oferta y «Mi institución» |

Crear usuarios (Cognito envía la contraseña temporal por correo):

```bash
web/scripts/crear_usuario.sh correo@dominio "Nombre Apellido" admin
web/scripts/crear_usuario.sh correo@dominio "Nombre Apellido" anotador
```

Un usuario puede estar en varios grupos (p. ej. `admin` y `anotador`): repetir el comando
`aws cognito-idp admin-add-user-to-group` con el otro grupo.

## Flujo del patrón de referencia

1. **Corpus** → (admin) seleccionar documentos → «Marcar en el patrón».
2. **Corpus** → (admin) «Asignar parejas rotativas» con los tres correos: cada documento queda
   con dos anotadores y el tercero como adjudicador.
3. **Anotar**: cada quien anota lo suyo. Es ciega (no se ven la otra anotación ni los modelos)
   y queda cerrada al enviar.
4. **Acuerdo**: κ por campo antes de adjudicar. Un campo con κ < 0,80 vuelve a la guía.
5. **Anotar → Por adjudicar**: el tercero ve los desacuerdos resaltados con los valores A y B.
6. **Exportar** el patrón (ZIP de JSON) y versionarlo en `03_Datos/anotados/`.

## Mi institución

La vista pensada para un docente o coordinador académico: se elige una universidad o instituto
y se ven todas las resoluciones del CES sobre sus carreras y programas (creaciones, rediseños,
ajustes, cierres), a partir del inventario de la Gaceta. En una resolución compartida por varias
instituciones muestra solo el fragmento que le corresponde. Si la resolución ya fue procesada
(patrón adjudicado o un experimento), añade los datos estructurados y las alertas R1–R3.

## Recolección de la Gaceta (admin)

1. **Inventario:** recorre todas las páginas de resultados y guarda solo metadatos en DynamoDB
   (~20 min para ~10.900 resoluciones). Clasifica cada resolución por su descripción
   (`carrera`, `programa`, `cierre_o_estado`, `normativa`, `no_aprobacion`, `otra`): ese
   criterio, en `app/recolector.py`, es el del marco muestral del Cap. 3.
2. **Descarga:** baja a S3 la categoría elegida (o una muestra con semilla), extrae el texto,
   clasifica la calidad y crea el documento en el Corpus. Máximo 4 descargas simultáneas.

Tras cambiar el criterio: `.venv/bin/python scripts/recategorizar.py` (con `TABLA` exportada).

## Experimentos

**Experimentos** → (admin) elegir conjunto y configuraciones → Lanzar. El trabajador procesa la
cola con máximo 3 invocaciones simultáneas (la cuenta tiene 10 de concurrencia de Lambda). La
página del experimento muestra F1, alucinación y coincidencia exacta en los campos críticos
frente al patrón, F1 por clase de documento y McNemar contra E1 con ajuste de Holm. El CSV
tiene una fila por carrera extraída.

Modelos configurados (`app/config.py`), verificados con esquema forzado el 2026-10-24:

| Familia | Modelo | Pesos |
|---|---|---|
| Anthropic | Claude Sonnet 4.6, Haiku 4.5 | cerrados |
| OpenAI | gpt-oss-120b, gpt-oss-20b | abiertos |
| Qwen | Qwen3-32B | abiertos |
| Amazon | Nova 2 Lite | cerrados |

- **Claude requiere un trámite único:** enviar el *Anthropic use case form* en la consola de
  Bedrock (Model catalog → un modelo de Anthropic). Hasta entonces devuelve
  `Model use case details have not been submitted`.
- Claude 5.x y GPT-5.x existen en Bedrock pero requieren aceptar su acuerdo de Marketplace en la
  consola; luego se agregan en `MODELOS`.
- Llama 3.3 y 4 no admiten el esquema forzado (`toolChoice`) y quedaron fuera de E3.

## Desarrollo local

```bash
cd web && python3 -m venv .venv && .venv/bin/pip install -r requirements.txt uvicorn
# Contra los recursos desplegados, sin login (USUARIO_DEV solo existe en local):
export TABLA=... BUCKET=... COLA=...      # valores de infra/salidas.json
USUARIO_DEV=tu@correo .venv/bin/uvicorn app.main:app --reload --port 8765
```

## Desplegar cambios

```bash
cd infra && python3 -m venv .venv && .venv/bin/pip install -r requirements.txt   # una vez
npx aws-cdk@2 deploy --outputs-file salidas.json      # requiere Docker en marcha
web/.venv/bin/python web/scripts/cargar_corpus.py     # (re)cargar el corpus local
```

## Eliminar todo (después de la defensa)

1. **Exportar** lo que se quiera conservar: el patrón (Anotar → «Descargar el patrón») y el CSV
   de cada experimento. `cdk destroy` borra la tabla y el bucket con sus datos.
2. `cd infra && npx aws-cdk@2 destroy TesisCes`
3. Opcional, si no se usará más CDK en la cuenta: eliminar la pila `CDKToolkit` en
   CloudFormation y su bucket `cdk-hnb659fds-assets-<CUENTA>-us-east-1`.
