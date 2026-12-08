# Imagen unica para las dos Lambdas: la web (app.main.handler) y el trabajador
# de la cola (app.worker.handler). Contexto de construccion: la raiz del repo,
# para copiar el codigo de 04_Experimentos sin duplicarlo.
FROM public.ecr.aws/lambda/python:3.12

# pdftotext para los PDF subidos desde la web (mismo extractor que el corpus).
RUN dnf install -y poppler-utils && dnf clean all

COPY web/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY 04_Experimentos/comun/esquema.py 04_Experimentos/comun/texto.py \
     04_Experimentos/comun/verificar.py 04_Experimentos/comun/evaluar.py \
     04_Experimentos/comun/corpus.py ${LAMBDA_TASK_ROOT}/exp/comun/
COPY gaceta_ces/gaceta_client.py ${LAMBDA_TASK_ROOT}/exp/gaceta/
COPY 04_Experimentos/e1_reglas/extraer.py ${LAMBDA_TASK_ROOT}/exp/e1_reglas/
COPY 04_Experimentos/llm/extraer.py ${LAMBDA_TASK_ROOT}/exp/llm/
COPY 04_Experimentos/comun/datos ${LAMBDA_TASK_ROOT}/exp/comun/datos
COPY 01_Documento/Guia_anotacion.md ${LAMBDA_TASK_ROOT}/exp/Guia_anotacion.md
COPY web/app ${LAMBDA_TASK_ROOT}/app

CMD ["app.main.handler"]
