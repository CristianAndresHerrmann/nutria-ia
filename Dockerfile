FROM python:3.12-slim AS base

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app
COPY run.py .

# Solo para `npm run test:ia` (servicio ia-test del compose): suma las
# herramientas de desarrollo y los tests sobre la misma base que el runtime.
FROM base AS test

COPY requirements-dev.txt .
RUN pip install --no-cache-dir -r requirements-dev.txt

COPY pyproject.toml .
COPY tests ./tests
COPY contracts ./contracts
COPY scripts ./scripts
COPY corpus ./corpus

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
