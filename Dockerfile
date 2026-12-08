FROM python:3.12-slim AS base

WORKDIR /app

# Modelo de embeddings del RAG dentro de la imagen, sin volumen (T48; DA-55, punto 7):
# `intfloat/multilingual-e5-small` en ONNX fp32 y su tokenizador, de la revisión fijada
# (`614241f`). `--checksum` verifica el SHA-256 y corta el build si no coincide. Va
# antes de las dependencias para que la capa quede en cache: solo se vuelve a bajar
# si cambia la revisión. app/rag/embeddings.py lo lee de este directorio.
ARG E5_REVISION=614241f622f53c4eeff9890bdc4f31cfecc418b3
ADD --checksum=sha256:ca456c06b3a9505ddfd9131408916dd79290368331e7d76bb621f1cba6bc8665 --chmod=644     https://huggingface.co/intfloat/multilingual-e5-small/resolve/${E5_REVISION}/onnx/model.onnx     /modelos/multilingual-e5-small/model.onnx
ADD --checksum=sha256:0b44a9d7b51c3c62626640cda0e2c2f70fdacdc25bbbd68038369d14ebdf4c39 --chmod=644     https://huggingface.co/intfloat/multilingual-e5-small/resolve/${E5_REVISION}/onnx/tokenizer.json     /modelos/multilingual-e5-small/tokenizer.json

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app
COPY run.py .
# La ingesta del corpus (`python -m app.rag.ingesta`, servicio ia-rag) lee el
# manifiesto con corpus/manifiesto.py. Sin Docling: eso queda en la etapa `corpus`.
COPY corpus ./corpus

# Solo para `npm run test:ia` (servicio ia-test del compose): suma las
# herramientas de desarrollo y los tests sobre la misma base que el runtime.
FROM base AS test

COPY requirements-dev.txt .
RUN pip install --no-cache-dir -r requirements-dev.txt

COPY pyproject.toml .
COPY tests ./tests
COPY contracts ./contracts
COPY scripts ./scripts

CMD ["pytest"]

# Solo para `npm run corpus:extraer` y `corpus:procesar` (servicio ia-corpus del
# compose): extracción del corpus del RAG con Docling (T82, DA-55 punto 9). No
# parte de `base` ni se despliega: la imagen del servicio no lleva Docling ni
# PyTorch. Los modelos de Docling y EasyOCR se bajan en el build, así la extracción
# no depende de la red.
FROM python:3.12-slim AS corpus

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/*

COPY requirements-corpus.txt .
RUN pip install --no-cache-dir --extra-index-url https://download.pytorch.org/whl/cpu \
    -r requirements-corpus.txt

ENV DOCLING_ARTIFACTS_PATH=/modelos
RUN docling-tools models download layout tableformer easyocr -o /modelos

COPY corpus ./corpus

# Última etapa = target por defecto: la que construyen el compose y la CI, sin
# dependencias de desarrollo.
FROM base AS runtime

EXPOSE 8000

CMD ["python", "run.py"]
