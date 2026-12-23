# nutria-ia

Servicio de inteligencia artificial de **NutrIA**, implementado en Python + FastAPI.
Recibe del backend un contexto mínimo y anonimizado, arma la solicitud al proveedor
externo de IA y devuelve una respuesta estructurada. No accede a la base de datos
operativa ni decide restricciones clínicas: el motor de reglas determinístico vive
en `nutria-backend`.

Qué expone el servicio y qué cambió en cada iteración no se documenta acá: el
contrato vigente se ve en la documentación automática de FastAPI (`/docs`).

## Estructura de carpetas raíz del proyecto

Este repositorio es uno de los tres repos que componen NutrIA (`nutria-frontend`, `nutria-backend`, `nutria-ia`) y debe clonarse como carpeta **hermana** de los otros dos, dentro de una misma carpeta raíz local:

```
NutrIA/
├── nutria-backend/
├── nutria-frontend/
└── nutria-ia/         (este repositorio)
```

Esta disposición es necesaria porque el `docker-compose.yml` de `nutria-backend` construye este servicio a partir de una ruta relativa (`../nutria-ia`).

## Estructura interna del repositorio

- `app/main.py` — instancia de la aplicación FastAPI y registro de routers.
- `app/api/` — un módulo por router.
- `app/schemas/` — contratos Pydantic de entrada y salida.
- `app/services/` — orquestación de cada generación (prompt, proveedor y validación de la respuesta). `recuperacion/` es la recuperación del RAG: consultas, almacén sobre `nutria_rag` y recuperador.
- `app/providers/` — interfaz común de proveedor y sus implementaciones: el simulado y los adaptadores de Gemini y OpenAI, más el JSON Schema de salida estructurada que se les pide.
- `app/prompts/templates/` — plantillas de prompt, un archivo por versión. Una versión publicada no se edita: un cambio de texto va en un archivo nuevo, y `tests/test_prompts.py` lo controla.
- `app/rag/` — RAG: `sql/`, el esquema versionado de la base del corpus (`NNNN_*.sql`), y `esquema.py`, que lo aplica (ver "Base del corpus del RAG"); `ingesta.py`, que carga el corpus procesado, con `fragmentado.py`, `oraciones.py` y `embeddings.py`, el modelo e5-small en ONNX (ver "Ingesta del corpus"); `calibracion.py`, que mide el recall de la recuperación (ver "Calibración de la recuperación").
- `run.py` — punto de entrada para levantar el servidor con un solo comando.
- `requirements.txt` — dependencias del servicio.
- `requirements-dev.txt` — herramientas de desarrollo y CI (pytest, jsonschema, ruff, pip-audit). No entran en la imagen de runtime.
- `tests/` — tests de pytest.
- `contracts/openapi.json` — contrato OpenAPI versionado; pytest verifica que coincida con el generado por FastAPI.
- `scripts/export_openapi.py` — exporta ese contrato para actualizar las copias de IA y backend.
- `pyproject.toml` — configuración de pytest y ruff (las dependencias no van acá).
- `corpus/` — preparación del corpus del RAG con Docling (ver "Corpus del RAG: extracción y corrección del OCR"). Entra en la imagen solo porque la ingesta lee el manifiesto con `corpus/manifiesto.py`; Docling queda en la etapa `corpus`.
- `requirements-corpus.txt` — dependencias de la etapa `corpus` (Docling, EasyOCR, PyTorch para CPU).
- `Dockerfile` — imagen de este servicio, en etapas: `runtime` (la última, la que usa el `docker-compose.yml` de `nutria-backend`), `base` (la misma sin arrancar el servidor, con el modelo de embeddings; la usa `ia-rag` para el esquema y la ingesta), `test`, que suma `requirements-dev.txt` y `tests/` para `npm run test:ia`, y `corpus`, con Docling, solo para `npm run corpus:*`.
- `.github/workflows/ci.yml` — integración continua (ver "Integración continua"); `cd-staging.yml` — despliegue a staging (ver "Despliegue en staging").

## Variables de entorno

Copiar `.env.example` a `.env` (no se versiona) antes de ejecutar:

```bash
cp .env.example .env
```

El servicio escucha en el puerto 8000, igual que el puerto interno configurado en
Docker y Traefik. Las claves de API van solo en `.env` (local o de la VM de staging) y
nunca se versionan con valor.

| Variable | Default | Uso |
|---|---|---|
| `AI_PROVIDER` | `fake` | Proveedor que responde las generaciones: `fake` (el simulado, sin llamadas externas), `gemini` u `openai`. Un valor desconocido impide que el servicio arranque. |
| `AI_PROVIDER_TIMEOUT_SECONDS` | `25` | Tiempo máximo de espera al proveedor. Pasado ese tiempo, la generación responde `504 PROVIDER_TIMEOUT`. El tiempo máximo del backend para esta llamada tiene que ser mayor. |
| `FAKE_PROVIDER_SCENARIO` | `ok` | Solo con `AI_PROVIDER=fake`. `invalid_output`, `invalid_citation` (cita un fragmento no enviado), `timeout` o `provider_error` hacen que cada generación termine en ese error controlado, para probar el manejo de errores del backend contra el stack real. |
| `AI_MODEL` | — | Obligatoria con `gemini` u `openai`: ID del modelo, por ejemplo `gemini-3.8-flash` o `gpt-6-luna`. |
| `AI_REASONING_LEVEL` | `low` | Nivel de razonamiento. `gemini`: `minimal`, `low`, `medium` o `high`. `openai`: `none`, `minimal`, `low`, `medium`, `high`, `xhigh` o `max`. Un valor fuera de esa lista impide que el servicio arranque; qué valores admite cada modelo lo decide su API. |
| `AI_PLAN_TEMPLATE` | `plan_proposal_v17` | Plantilla de prompt, entre las publicadas en `app/prompts/templates/`. Una que no existe impide que el servicio arranque. Sirve para comparar versiones; la traza de cada generación registra la que se usó. |
| `GEMINI_API_KEY` | — | Obligatoria con `AI_PROVIDER=gemini`. Tiene que ser de un proyecto de Google Cloud con facturación activa (tier pago). |
| `OPENAI_API_KEY` | — | Obligatoria con `AI_PROVIDER=openai`. |
| `RAG_DATABASE_URL` | — | Base del corpus con el rol de solo lectura. Con Docker la arma el compose desde `nutria-backend/.env`. Sin ella, la generación sigue sin bibliografía (`retrieval.status` `unavailable`). |
| `RAG_ENABLED` | `true` | `false` apaga la recuperación (`retrieval.status` `disabled`). Solo para medir la generación sin RAG. |
| `RAG_TIMEOUT_SECONDS` | `3` | Tiempo máximo de la recuperación. Pasado ese tiempo, la generación sigue sin bibliografía. Sumado a `AI_PROVIDER_TIMEOUT_SECONDS`, tiene que quedar debajo del tiempo máximo del backend. |
| `RAG_INGEST_DATABASE_URL` | — | Base del corpus con el rol dueño, para el esquema y la ingesta. Con Docker solo la reciben `ia-rag` e `ia-test`, nunca el servicio. |
| `EMBEDDINGS_MODELO_DIR` | `/modelos/multilingual-e5-small` | Carpeta con `model.onnx` y `tokenizer.json` del modelo de embeddings. La imagen ya los trae ahí; solo hace falta para correr la ingesta o sus pruebas fuera de Docker. |

Con `AI_PROVIDER=fake` ninguna de las variables nuevas hace falta, así que un `.env`
anterior sigue funcionando sin cambios. Con `gemini` u `openai`, si falta el modelo o
la clave, el servicio no arranca.

## Cómo ejecutar

```bash
python -m venv .venv
.venv/Scripts/activate      # Windows
source .venv/bin/activate   # Linux/macOS
pip install -r requirements.txt -r requirements-dev.txt
python run.py
```

El servicio queda disponible en `http://localhost:8000`; `GET /health` sirve para
verificar que está arriba e informa el proveedor y el modelo configurados (sin
llamarlo), y `/docs` abre la documentación automática de FastAPI.

`python run.py` inicia Uvicorn sin recarga automática, tanto en local como en la
imagen de runtime usada en staging. Para desarrollar con recarga, ejecutar
explícitamente:

```bash
python -m uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```

Para levantar el stack completo con Docker (frontend + backend + ia + postgres + proxy) con un solo comando, ver la sección "Cómo ejecutar todo el stack con Docker Compose" en el README de `nutria-backend`. En ese modo el servicio se accede como `http://ia.local.nutria.com` (virtual host servido por Traefik).

## Integración continua

`.github/workflows/ci.yml` corre en cada PR hacia `development`, `staging` o `master`, en cada
push a `development` y a mano desde la pestaña Actions (`workflow_dispatch`). El job
se llama `ci` y es el check obligatorio del ruleset de `development`, `staging` y `master`: un
PR no se puede mergear con ese check en rojo.

No usa secrets ni variables de GitHub: ningún test llama al proveedor externo de IA.
Un test que lo necesite usa un doble, nunca una API key.

Cada paso, y cómo reproducirlo en local desde la carpeta raíz `nutria/` (dentro del
contenedor de la etapa `test`; `C` abrevia `docker compose -f nutria-backend/docker-compose.yml`):

| Paso de la CI | En local |
|---|---|
| `pip install -r requirements.txt -r requirements-dev.txt` | Lo hace el build de la etapa `test` (`C build ia-test`). |
| `ruff check` | `C run --build --rm --no-deps ia-test ruff check` |
| `pytest` | `npm run test:ia` (sin las de `integracion`, como la CI) |
| `pip-audit -r requirements.txt` | `C run --build --rm --no-deps ia-test pip-audit -r requirements.txt` |
| `docker build` (sin push) | `docker build -t nutria-ia:local nutria-ia` |

Cuando cambie intencionalmente el contrato, revisar la compatibilidad y ejecutar
`npm run contract:ia:update` desde la carpeta raíz `nutria/`: genera el OpenAPI
actual en este repo y en `nutria-backend`, dentro de Docker. Después ejecutar
`npm run test:ia` y `npm run test:backend` desde esa raíz. Las suites comprueban las
copias sin regenerarlas; cada CI funciona con su propio checkout. Los cambios del
contrato requieren actualizar ambos repos de forma coordinada antes de desplegar.

## Base del corpus del RAG

El corpus vive en `nutria_rag`, una base aparte de la operativa en el mismo Postgres
del stack, a la que solo accede este servicio (DA-55, punto 8). Tiene dos roles, sin
superusuario: `nutria_rag`, dueño de la base, para el esquema y la ingesta, y
`nutria_rag_lectura`, solo `SELECT`, para el servicio en marcha. Ninguno de los dos
puede conectarse a la base operativa, y el servicio no recibe credenciales de ella.
Los roles, la base y la extensión `vector` los crea `nutria-backend` (README, sección
"Bases y roles de Postgres").

Las tablas no son de Prisma: el esquema vive acá, en `app/rag/sql/`, un archivo por
versión. `documento` guarda los metadatos del manifiesto (licencia, URL, SHA-256 y
versión del corpus) y `fragmento` el texto que se cita, sus oraciones numeradas, el
texto que se vectoriza, el vector de 384 dimensiones, el `tsvector` del idioma del
documento, la página y la versión del corpus y del modelo. Sin índice ANN: búsqueda
exacta. Un archivo aplicado no se edita; un cambio va en un archivo nuevo.

| Comando (desde `nutria/`) | Qué hace |
|---|---|
| `npm run rag:esquema` | Aplica los archivos de `app/rag/sql/` que falten, con el rol `nutria_rag` (servicio `ia-rag`). Antes corre `db:bases`. También lo corren `npm run up` y el despliegue a staging. |
| `npm run rag:ingesta` | Carga el corpus procesado en la base (ver "Ingesta del corpus"). Antes corre `rag:esquema`. |
| `npm run test:ia:integracion` | Pruebas contra el Postgres del compose (marcador `integracion`): `tests/test_base_rag.py` (los roles del corpus no se conectan a la base operativa, `nutria_rag_lectura` no escribe, el vector es de 384 dimensiones y el esquema es idempotente) y `tests/test_ingesta_rag.py` (la ingesta es idempotente y reemplaza la versión anterior), dentro de una transacción que se deshace, y `tests/test_recuperacion_base.py` (la recuperación con el rol de solo lectura, sin crear tablas; con el corpus ingerido, trae fragmentos de la guía de la patología). La CI no las corre: necesitan el script de bases de `nutria-backend`. |

`npm run db:reset` no toca `nutria_rag`: solo recrea el esquema de la base operativa.
Para regenerar el corpus desde cero, se borra `nutria_rag` con `npm run db:shell`
(`DROP DATABASE nutria_rag;`) y se corre `npm run rag:ingesta`, que antes aplica el esquema.

## Calibración de la recuperación

```bash
npm run rag:calibrar                                   # desde nutria/
```

Mide el recall de la recuperación contra las pautas de adecuación de T57 (DM2 y OBE),
con el corpus ingerido en `nutria_rag`, y barre k, umbral, MMR y búsqueda híbrida.
Antes corre `rag:esquema`. Escribe el resultado, con fecha, en
`docs/mediciones-de-recuperacion/` de la raíz. Los parámetros vigentes están en
`Parametros` (`app/services/recuperacion/recuperador.py`). `-- --label <nombre>`
cambia el nombre del archivo.

## Ingesta del corpus

Carga en `nutria_rag` el corpus procesado de `datos-rag/<versión>/procesado/` (ver
"Qué queda en `datos-rag/<versión>/`"). Corre en el servicio `ia-rag`, con
`datos-rag/` montado en solo lectura y el rol dueño. No corre al arrancar el servicio:
se corre una vez por versión del corpus, o después de cambiar el fragmentado, la
división en oraciones o el modelo de embeddings.

```bash
npm run rag:ingesta                              # versión vigente (VERSION_VIGENTE): corpus-v4
npm run rag:ingesta -- --version corpus-v3       # otra versión
```

- Antes de tocar la base verifica el SHA-256 de cada archivo contra
  `manifiesto.json`. Si alguno no coincide, o falta, no ingiere nada.
- Reemplaza el corpus anterior en una sola transacción: si algo falla, la base queda
  como estaba. Correrla dos veces con la misma versión deja la misma cantidad de
  fragmentos.
- Al final informa los documentos, los fragmentos y los repetidos descartados.
  Vectorizar el corpus entero lleva unos minutos.

Para revisar lo cargado, en `npm run db:shell` (conectado a `nutria_rag` con
`\c nutria_rag`):

```sql
SELECT version_corpus, modelo_embeddings, count(*) AS fragmentos,
       count(DISTINCT documento_id) AS documentos
FROM fragmento GROUP BY 1, 2;
```

El modelo, `intfloat/multilingual-e5-small` en ONNX con la revisión fijada, lo baja
el build de la imagen y verifica su SHA-256 (Dockerfile, etapa `base`). Cambiar la
revisión obliga a volver a correr la ingesta.

## Corpus del RAG: extracción y corrección del OCR

El corpus se extrae con Docling fuera de la imagen del servicio, en la etapa `corpus`
del Dockerfile (servicio `ia-corpus` del compose de `nutria-backend`), una vez por
versión del corpus. Qué documentos y páginas entran está en `docs/corpus-rag.md` del
repo raíz. `corpus/corpus-v4.yaml` es su copia para la herramienta: si cambia uno,
cambia el otro.

La versión vigente es la v4 (DA-71), con 21 documentos: los 17 de la v3 sin cambios, más
dos de deporte, uno de bajo peso en personas mayores y uno de intolerancia a la lactosa.
Los cuatro nuevos tienen capa de texto, sin páginas con OCR. `corpus/corpus-v3.yaml` y
`corpus/corpus-v2.yaml` son las versiones anteriores.

Se corre desde la carpeta raíz `nutria/`, en dos pasos:

| Comando | Qué hace | Tiempo |
|---|---|---|
| `npm run corpus:extraer` | Verifica el SHA-256 de cada PDF y extrae a Markdown, página por página, las páginas incluidas. Las de texto van sin OCR. Las de `paginas_ocr` van con OCR de página completa. Un documento sin cambios (mismo PDF, Docling, páginas y formato del crudo) se saltea. `-- --documento MAN` extrae uno solo y `-- --forzar` lo rehace. | Unas 4 horas la primera vez: casi todo es el Manual, con OCR. Los 12 documentos de texto de la v2, unos 30 min |
| `npm run corpus:procesar` | Limpia las páginas de texto, reemplaza cada página que tiene corrección por el texto corregido, valida y escribe el corpus procesado. Si algo no valida, no escribe nada. `-- --reporte` no escribe: lista las líneas repetidas y lo que falta. | Segundos |

Antes de extraer, `corpus:extraer` revisa la capa de texto de cada página de texto.
Si una página tiene menos de 80 caracteres y no está en `paginas_ocr`, corta la
extracción, porque puede ser una página imagen. Si en realidad es una portadilla o
una página en blanco (revisada a mano), va en `paginas_texto_breve`. Una página con
una imagen que cubre más del 30 % queda como aviso, para mirarla.

Una página de texto puede tener una figura con texto que no está en la capa de texto,
como una tabla pegada como imagen. Docling sin OCR no la lee. Esa página va en
`paginas_figura`: `corpus:extraer` deja su imagen en `revision/`, igual que con las de
OCR, y `corpus:procesar` no la acepta sin su archivo de corrección.

Docling convierte cada página por separado. En una conversión de varias páginas une
el párrafo que sigue en la página siguiente y lo atribuye a la primera, y la cita
tiene que dar la página donde está el texto.

`corpus:procesar` valida cuatro cosas:

- están todas las páginas del manifiesto;
- ninguna página con OCR o de `paginas_figura` queda sin su corrección (DA-55,
  punto 9);
- cada página citada por las pautas, las reglas, el catálogo y las decisiones
  (`verificaciones`) contiene su fragmento;
- ninguna página contiene algo de `no_contiene` (cantidades o suplementos que tenían que
  quedar afuera).

### Qué queda en `datos-rag/<versión>/`

`datos-rag/` está fuera de git, y se respalda aparte. Cada versión tiene su carpeta; la
vigente es `datos-rag/corpus-v4/`. Esa no tiene `revision/` de la v2: el crudo y las
correcciones de los documentos anteriores se copiaron, y las imágenes de esas páginas están en
`datos-rag/corpus-v2/revision/`.

| Carpeta | Contenido | ¿Va a la VM? |
|---|---|---|
| `crudo/` | La salida de Docling sin tocar: `<nombre>.jsonl`, una línea por página con `pagina_pdf`, `metodo` (`texto` u `ocr`) y `markdown`, y `<nombre>.meta.json`, con el hash del PDF, la versión de Docling y los avisos | No |
| `revision/<nombre>/` | Para cada página con OCR o de `paginas_figura`, la imagen de la página (`pNNN.png`, 200 dpi) y el borrador: el OCR (`pNNN.ocr.md`) o el texto que sí extrajo Docling (`pNNN.texto.md`) | No |
| `correcciones/<nombre>/` | Los archivos de corrección, `pNNN.md`. Es trabajo a mano: no se regenera, así que se respalda | No |
| `procesado/` | `documentos/<nombre>.jsonl`, una línea por página con `corpus_version`, `document_id`, `clave`, `pagina_pdf`, `metodo`, `corregido` y `texto` (Markdown), y `manifiesto.json`, con los metadatos de cada documento, los conteos y el SHA-256 de cada archivo. Es lo que lee la ingesta | **Sí**, es lo único que se copia |

`<nombre>` es el id y la clave del documento (`02-MAN`), o solo el id si no tiene
clave (`05`).

### Cómo se corrige una página

Toda página con OCR, o de `paginas_figura`, necesita un archivo de corrección.
También puede tenerlo cualquier página de texto que Docling extrajo mal. La corrección reemplaza la página entera:

```markdown
---
pagina_pdf: 43
revisado: 2026-12-07
base: imagen renderizada a 200 dpi
---
## Verduras y frutas de estación

| Estación | Frutas | Verduras |
|---|---|---|
| Otoño | … | … |
```

Se transcribe desde la imagen `revision/<nombre>/pNNN.png`, usando el borrador
`pNNN.ocr.md` (o `pNNN.texto.md`) como punto de partida. No se transcribe desde el borrador solo: el OCR
confunde "0" con "o", ";" con "," y "1/4" con "4/4", y pierde la disposición de las
tablas. Las tablas van como tablas Markdown, y cada fila después cuenta como una
oración (DA-55, punto 2). Para que la página corregida entre, se vuelve a correr
`corpus:procesar`, sin extraer de nuevo.

Una página que no dice nada (una foto sin texto) lleva `sin_texto: true` en el front
matter y el cuerpo vacío: queda en el corpus como página vacía. Una figura que sí
aporta (un gráfico con rótulos, una etiqueta anotada) se describe entre corchetes,
`[Imagen: …]`.

### Encabezados y pies

`corpus:procesar -- --reporte` lista, por documento, las líneas que se repiten en el
30 % o más de las páginas. Las que son encabezado o pie van como expresión regular en
`limpieza` del documento, en el manifiesto. Cada patrón se compara con una línea
entera, y nunca con las filas de una tabla.

Los bloques de varias líneas que no son contenido de la guía (los testimonios de
pacientes de OBE) van como expresión regular en `bloques_excluidos` del documento. Se
aplican en modo multilínea a cada página, también a las corregidas.

### Una versión nueva del corpus

Por ejemplo, de la v4 a la v5:

1. Copiar `corpus/corpus-v4.yaml` a `corpus/corpus-v5.yaml`, con su `version`, y
   cambiar `VERSION_VIGENTE` en `corpus/manifiesto.py`.
2. Copiar a `datos-rag/corpus-v5/` el `crudo/` y las `correcciones/` de la versión
   anterior que sigan valiendo, si el PDF no cambió. Así no se repite la extracción de
   esos documentos.
3. Correr `corpus:extraer`, que saltea los documentos sin cambios.
4. Corregir las páginas con OCR que falten, y correr `corpus:procesar` hasta que valide.
5. Correr `npm run rag:ingesta`, que reemplaza en la base la versión anterior.

## Despliegue en staging

Un push a `staging` dispara `.github/workflows/cd-staging.yml`: corre el CI y, si
pasa, despliega el servicio `ia` en la VM de staging. En staging el servicio no tiene
ruta pública: el smoke test lo verifica a través del backend (`/health/ia`) y falla
si el proveedor configurado es el simulado (`fake`). Cómo
funciona, la configuración del Environment `staging` y la operación de la VM: README
de `nutria-backend`, sección "Staging".

## Stack

- Python
- FastAPI
- Uvicorn
- SDK de los proveedores de IA: `google-genai` y `openai`
- `psycopg` y `pgvector` (base del corpus del RAG, PostgreSQL con pgvector)
- ONNX Runtime, `tokenizers` y `numpy` (embeddings con `intfloat/multilingual-e5-small`, sin PyTorch)
- `langchain-text-splitters` (fragmentado del corpus en la ingesta)
- `langchain-postgres` con SQLAlchemy asincrónico (recuperación del RAG)
- pytest y ruff (desarrollo y CI)
- Docling, con EasyOCR y PyTorch para CPU (solo la extracción del corpus, etapa `corpus`)

## Repositorios relacionados

- `nutria-backend` — API principal (Node.js + Express).
- `nutria-frontend` — interfaz web (React + Vite).
