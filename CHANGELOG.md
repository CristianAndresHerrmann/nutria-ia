# Changelog — nutria-ia

Formato basado en [Keep a Changelog](https://keepachangelog.com/es-ES/1.0.0/) y [Semantic Versioning](https://semver.org/lang/es/). Nunca se documentan credenciales (claves de API, tokens, secrets) aquí.

## [Unreleased]

### Added

- **Plantilla de PR** (T103), en `.github/pull_request_template.md`.

### Fixed

- **Las notas del modelo ya no llegan a los textos del plan** (T96; DA-59, riesgo 18). `app/services/citation_marks.py` suma a las marcas de cita:
  - las notas breves, como lista cerrada ("[sic]", "[Oops]", "[no]", "[REMOVE]", "[Not allowed?]"), y las que hablan de la salida ("[No incluir esta marca en el texto final]");
  - los corchetes `〔〕`, vacíos y dobles, y las notas sobre citas entre paréntesis;
  - los códigos de fragmento en rango, con oraciones o sueltos ("(F4.4-5; F1.3-5)", "(F1; oraciones 4 y 5)", "F1.2 y F1.3"), y la oración que solo dice qué códigos la respaldan.
  - **No cambia:** `generation.raw_response`, el contrato ni el texto legítimo entre corchetes. "[fuente de hierro]", que antes se borraba, ahora queda. Un código dentro de una oración con contenido no se toca.
  - "Tratà" pasa a "Tratá", también en las indicaciones de cada comida y las descripciones de las opciones: estaba en 57 de 525 planes de la v17 (11 %). Es el único error de tilde que repite el modelo; otra palabra con acento grave no se toca.
  - Un texto que solo tenía notas sigue siendo `502 INVALID_PROVIDER_OUTPUT`; el mensaje pasa a "Texto vacío después de quitar las marcas y notas del modelo".
  - Sobre las 2.615 propuestas de las mediciones, de 29 con notas o códigos a 2. Pruebas en `tests/test_citation_marks.py` y `tests/test_plan_proposals.py`.

## [0.0.4] - 2026-12-24

Incremento 4 (ver `docs/cierre-incremento-4.md` en el repo raíz).

### Added

- **El CD a staging falla si el RAG no está disponible** (T78; DA-55). Step "RAG disponible" de `cd-staging.yml`: lee `ia.rag` de `/health/ia` y falla si no viene informado, si está deshabilitado, si no responden la base del corpus o el modelo de embeddings, o si no hay fragmentos. El estado se lee a través del backend, porque la IA no tiene ruta pública.
- **Corpus v4: guías de deporte, bajo peso en personas mayores y lactosa** (T86; DA-71).
  - **Corpus v4** (`corpus/corpus-v4.yaml`, vigente): el v3 más la mini guía para deportistas y la ficha para futbolistas del GCBA, las recomendaciones de bajo peso del MSP de Uruguay y la página de intolerancia a la lactosa del NIDDK. 21 documentos y 1.773 fragmentos. Solo pautas alimentarias, sin cantidades ni suplementos. **Requiere** `npm run corpus:extraer`, `corpus:procesar` y `rag:ingesta`.
  - **`consulta_v5`:** aumentar masa muscular y rendimiento deportivo buscan en `deporte`; subir de peso, en `bajo_peso_mayores` si el paciente es una persona mayor; y una **intolerancia** a la leche, los lácteos o la lactosa, en `lactosa`. Una alergia a cualquiera de ellos anula ese alcance: un producto sin lactosa tiene las proteínas de la leche. `DatosDeConsulta.restricciones` lleva el tipo además del nombre. El contrato no cambia.
  - **Sin consultas para lo que no tiene guía:** la niñez, la adolescencia, mantener el peso y subir de peso sin ser una persona mayor ya no suman consultas; los cubren las de base. Antes les quitaban lugares a las guías propias: un adolescente que hace deporte recibía un solo fragmento de la guía de deporte, y ahora recibe 4.
  - **Recuperador:** el umbral de similitud pasa de 0,88 a 0,87. Con 0,88 no llegaba nada de masa muscular ni de bajo peso en mayores. El recall sigue en 13 de 13 y las pautas GEN, en 31 de 33.
  - **`no_contiene`** en el manifiesto: lo que ninguna página procesada del documento puede tener. Si algo aparece, `corpus:procesar` falla y no escribe.
  - **Calibración:** cuenta los fragmentos de las guías nuevas y guarda en memoria las consultas y las búsquedas repetidas. El barrido pasa de casi 8 minutos a unos 30 segundos, con los mismos resultados.
  - Pruebas en `test_recuperacion.py` (alcances, cruce de objetivo y población, objetivos y poblaciones sin guía, intolerancia frente a alergia y rechazo) y `test_corpus.py` (v4 = v3 más cuatro fuentes, `no_contiene`).
- **Generación de recetas** (T69; DA-70; RF-39, RNF-07). `POST /recipe-proposals` propone una receta para una comida, con ingredientes que son códigos de los alimentos enviados. Versión del servicio 0.3.0.
  - Entrada: comida, condiciones (tipo y nombre), cocina, comidas fuera de casa, categorías del objetivo, métodos de cocción permitidos, nombres de las recetas del borrador y alimentos. Un campo fuera del contrato da `422`.
  - Salida: nombre, preparación, método, tiempo, tipos de comida e ingredientes con cantidades en medidas caseras. Un código que no se envió, un ingrediente o un tipo de comida repetido, o un método no permitido dan `502 INVALID_PROVIDER_OUTPUT`. Los demás errores son los de `POST /plan-proposals`.
  - Plantilla `recipe_proposal_v1`. No usa el RAG: la respuesta no trae `retrieval`.
  - Los proveedores reciben el formato de salida (`OutputFormat`); el simulado arma una receta determinística. El contrato de `POST /plan-proposals` no cambia.
  - Contrato versionado y copia del backend actualizados con `npm run contract:ia:update`. Pruebas en `tests/test_recipe_proposals.py`.
- **El RAG para todo paciente: consultas de base, restricciones, objetivos y población** (T79; DA-63, DA-64, DA-65).
  - **`consulta_v2`:** todo paciente suma 4 consultas de base (una alimentación saludable, solo en los documentos generales), y cada alergia, intolerancia o rechazo una consulta de reemplazo con su nombre de catálogo, también solo en los generales (a lo sumo 3). Las preferencias y las observaciones no entran. La lista nunca está vacía.
  - **`consulta_v3`:** el contrato suma `goal_categories` (reemplaza a `goal_category`, con siete categorías) y `population` (`child`, `adolescent`, `older_adult`, `pregnancy`, `lactation`), sin repetidos. Cada población y cada objetivo con persona suman tres consultas: `older_adult` → `personas_mayores`, `pregnancy` → `embarazo`, `lactation` → `lactancia`, `lose_weight` → `lose_weight`, y el resto solo en los generales. Mejorar hábitos y otro no suman consultas. Orden: patologías, poblaciones, objetivos, restricciones y base.
  - **Recuperador:** las consultas de base se unen aparte, con un cupo propio (`Parametros.cupo_base = 5`); `k_general` pasa de 1 a 0.
  - **Corpus v3** (`corpus/corpus-v3.yaml`, vigente): el v2 más Nutrición y embarazo (MSAL 2012), las Pautas de embarazo y lactancia del MSP de Uruguay (2024), como dos documentos (18 y 18L), y el Manual de alimentación para personas mayores (MSAL). 17 documentos y 1.756 fragmentos. **Requiere** `npm run corpus:extraer`, `corpus:procesar` y `rag:ingesta`.
  - **Calibración:** grupo `GEN` (paciente sin datos), barrido del cupo de base y, para persona mayor, embarazo y lactancia, cuántos fragmentos traídos son de su guía. Con el corpus v3: recall 13 de 13 y pautas GEN 11 de 11 en cada grupo.
  - Contrato versionado y copia del backend actualizados con `npm run contract:ia:update`.
  - Pruebas en `test_recuperacion.py` (base, restricciones, objetivos, poblaciones, orden, cupo y que la consulta no lleve datos personales) y `test_plan_proposals.py` (valores desconocidos o repetidos, el campo viejo `goal_category`).

- **`retrieval.fragments[].section` en la respuesta de `POST /plan-proposals`** (T51): la sección de la guía de la que sale el fragmento (`fragmento.seccion`), o `null`. Las dos búsquedas del almacén, densa e híbrida, la traen. Es un campo nuevo y opcional: el backend que no lo conoce lo ignora. Contrato versionado y copia del backend actualizados con `npm run contract:ia:update`.
- **Las marcas de cita se quitan de los textos de la propuesta** (T51, DA-59). Después de validar la salida, `app/services/citation_marks.py` saca de los seis textos los números entre corchetes (`[1]`, `[1, 2]`), los códigos de fragmento (`[F2]`, `(F2.1)`), los corchetes de ancho completo (`【citation】`), el token interno del proveedor y las notas entre corchetes que hablan de citas o fuentes (`[citation removed]`). Lo demás entre corchetes queda. Un texto que solo tenía marcas es `502 INVALID_PROVIDER_OUTPUT`, como uno vacío. `generation.raw_response` conserva la respuesta sin limpiar. Sobre las propuestas guardadas de T51: con la v10, de 8 de 74 propuestas con marcas a 0; con la v11, de 5 de 80 a 1, una oración entera entre corchetes. El contrato no cambia. Pruebas en `tests/test_citation_marks.py` y `tests/test_plan_proposals.py`.
- **Recuperación del RAG integrada en la generación del plan** (T49; DA-55, puntos 3 a 6; DA-58). `POST /plan-proposals` recupera fragmentos del corpus, los envía en el prompt y acepta solo citas verificables. Versión del servicio 0.2.0.
  - **Consulta solo con datos estructurados** (`app/services/recuperacion/consultas.py`, `consulta_v1`): las condiciones de tipo `pathology`, `goal_category` y `meal_types`. Nunca `goal`, observaciones ni textos de cocina, trabajo o hábitos (RNF-07). Tres frases fijas por patología y por objetivo: qué priorizar, qué limitar y cómo repartir las comidas pedidas. Sin nada que consultar, `retrieval.status` es `empty`.
  - **Tabla fija de alcances**, con los nombres normalizados (sin mayúsculas ni tildes):
    - diabetes, diabetes tipo 2 y prediabetes → `diabetes`; diabetes tipo 1 → solo `general` (T80);
    - hipertensión, celiaquía, dislipemia y enfermedad cardiovascular, y enfermedad renal crónica → su alcance;
    - hígado graso → solo `general` (DA-56);
    - `lose_weight` → `lose_weight`; `other` no consulta;
    - una patología que la tabla no conoce busca en todo el corpus.
  - **Almacén** (`almacen.py`): `PGVectorStore` de `langchain-postgres` sobre la tabla `fragmento`, con el rol de solo lectura (`RAG_DATABASE_URL`) y sin crear tablas. Distancia coseno y MMR. La búsqueda híbrida (RRF con el `tsvector` del idioma de cada fila) queda implementada pero apagada: no subió el recall.
  - **Recuperador** (`recuperador.py`), con los parámetros de la calibración: 4 fragmentos por consulta (3 de la guía propia y 1 de las generales), 10 en total, umbral de similitud 0,88, MMR con `lambda_mult` 0,7 y sin repetidos. Los fragmentos se presentan como `F1…Fn`, con sus oraciones numeradas.
  - **Calibración** (`app/rag/calibracion.py`, `npm run rag:calibrar`): recall contra la matriz de T57. Con el corpus-v2 ingerido, 13 de 13 pautas DM2 y OBE, 13 fragmentos útiles y 10 pautas generales (5 de 11 en cada grupo). Resultados y veredicto de cada variante (búsqueda híbrida, HybridChunker de Docling, contexto por fragmento, tamaño del fragmento) en `docs/mediciones-de-recuperacion/` de la raíz.
  - **Corpus sin los testimonios de OBE:** la guía de obesidad intercala 43 testimonios de pacientes, que ocupaban fragmentos de la recuperación sin aportar pautas. `corpus:procesar` saca los bloques de `bloques_excluidos` del manifiesto (`corpus/corpus-v2.yaml`), también de las páginas corregidas. El corpus-v2 ingerido pasa de 1.597 a 1.583 fragmentos. **Requiere** volver a correr `npm run corpus:procesar` y `npm run rag:ingesta`.
  - **Plantilla `plan_proposal_v10`**: la v9 más la sección de bibliografía. Solo `situational_diagnosis` y `contextual_recommendations` pueden tener afirmaciones clínicas, y cada una con un fragmento citado; sin fragmentos, ninguna. Cada cita incluye solo las oraciones que respaldan el texto, y los textos no llevan notas ni comentarios sobre las citas (en las pruebas con el proveedor real apareció una nota del modelo dentro del diagnóstico). Los fragmentos orientan las opciones sin cita por opción; si contradicen el contexto, manda el contexto, y un alimento que nombran se usa solo si está en el catálogo. La v9 no cambia.
  - **Contrato:**
    - `proposal.citations[]` (`field`, `fragment_code`, `sentences`), de 0 a 20;
    - `generation.retrieval` (`status`, `reason`, `corpus_version`, `embedding_model`, `query_version`, `queries`, `duration_ms`, `fragments[]` con título, organismo, año, página, URL, score y oraciones), siempre presente, también en `details.generation` de los errores.

    Una cita con un código no enviado, una oración inexistente o sin fragmentos recuperados es `502 INVALID_PROVIDER_OUTPUT`, con su `loc`. No hay códigos de error nuevos.
  - **Sin bibliografía, la generación sigue como en la v9:** si falla la base, el modelo de embeddings o se pasa `RAG_TIMEOUT_SECONDS` (3 s), `retrieval.status` es `unavailable` con su `reason` (`database`, `model`, `timeout`), y el prompt dice que no hay fragmentos. La base se reintenta una vez. `RAG_ENABLED=false` (`disabled`) existe solo para medir.
  - **Arranque y `/health`:** al arrancar se precarga el modelo y se comprueba la base; una falla se registra como error sin impedir que el servicio levante. `/health` suma `rag` (`enabled`, `database`, `model`, `corpus_version`, `fragments`).
  - **Proveedor simulado:** con fragmentos, cita `F1` oración 1 en el diagnóstico; el escenario nuevo `invalid_citation` cita un fragmento no enviado (riesgo 11).
  - La traza de cada generación suma el estado de la recuperación, su motivo, la cantidad de fragmentos y la duración, sin las consultas.
  - Latencia de la recuperación contra el corpus local: entre 80 y 250 ms.
  - Dependencias nuevas: `langchain-postgres` 0.0.19, `SQLAlchemy` 2.1.10, `asyncpg` 0.32.0, `greenlet` 3.5.6 y `psycopg-pool` 3.3.4. `pgvector` baja de 0.5.1 a 0.3.6, la versión que fija `langchain-postgres`. `pip-audit` sin vulnerabilidades.
  - Pruebas:
    - `tests/test_recuperacion.py`, con un almacén y embeddings falsos: alcances (incluida una patología desconocida), consultas sin datos personales ni texto libre, reparto, cortes, umbral, reintento, y cada estado y motivo;
    - `tests/test_plan_proposals.py`: cada violación de citas, el fallback con `unavailable`, `disabled` y `retrieval` en las respuestas y los errores;
    - `test_prompts.py` (hash de la v10, la v9 igual), `test_fake_provider.py`, `test_health.py` y `test_provider_schema.py`;
    - con `integracion`, `tests/test_recuperacion_base.py`: el rol de lectura no crea tablas, y con el corpus ingerido una consulta de diabetes trae fragmentos de la guía DM2 y de las generales.
  - Queda para el despliegue del Incremento 4: que el smoke test de staging falle si el RAG no está disponible (DA-55, punto 5), porque necesita el corpus ingerido en la VM.

- **Ingesta del corpus del RAG en `nutria_rag`** (T48; DA-55, puntos 6 a 8). `python -m app.rag.ingesta` (`npm run rag:ingesta` desde `nutria/`, servicio `ia-rag`, con `datos-rag/` montado en solo lectura) carga el corpus procesado de T82 con el rol dueño. Se corre una vez por versión del corpus, no al arrancar el servicio.
  - Verifica el SHA-256 de cada `.jsonl` contra `manifiesto.json`. Si no coincide, o falta un archivo, no escribe nada. El hash del PDF ya lo verifica la extracción.
  - Fragmentado con `langchain-text-splitters` (`app/rag/fragmentado.py`):
    - primero por sección con `MarkdownHeaderTextSplitter`, página por página, así ningún fragmento cruza páginas;
    - después por tamaño con `RecursiveCharacterTextSplitter`, a 1.200 caracteres con 150 de solapamiento;
    - la sección vigente pasa a la página siguiente, aunque su encabezado cierre la página sin texto debajo;
    - una tabla más larga que el tamaño queda entera en su fragmento, con el párrafo corto que la precede (su título);
    - las páginas vacías y los fragmentos sin letras ni dígitos no entran.

    Los tamaños se calibran en T49.
  - Cada fragmento guarda el texto que se vectoriza (documento › sección › texto) y el que se cita, dividido en oraciones (`app/rag/oraciones.py`):
    - cada fila de tabla (sin la separadora) y cada ítem de lista es una oración;
    - la prosa se corta en el punto final, salvo después de una abreviatura o una inicial;
    - un párrafo que daría pedazos de menos de tres palabras queda entero.
  - Embeddings con `intfloat/multilingual-e5-small`, revisión `614241f`, en ONNX Runtime + `tokenizers` + `numpy`, sin PyTorch (`app/rag/embeddings.py`, un `Embeddings` de LangChain):
    - mean pooling con la máscara de atención y normalización L2;
    - prefijo `passage: ` al indexar y `query: ` al consultar;
    - 384 dimensiones;
    - el modelo y su revisión quedan en cada fragmento.
  - El `tsvector` lo arma Postgres con la configuración del idioma del documento (`spanish` o `english`).
  - Reemplaza la versión anterior en una sola transacción, con un lock, y descarta los fragmentos con el mismo texto. Correrla dos veces deja la misma cantidad de fragmentos.
  - El corpus-v2 ingerido en local:
    - 13 documentos y 464 páginas con texto, que dan 1.597 fragmentos (1.423 en español y 174 en inglés) más 19 repetidos descartados;
    - unos 4 minutos y medio en CPU, casi todo vectorizar;
    - 33 fragmentos pasan de 2.000 caracteres, casi todos tablas largas enteras: el modelo vectoriza solo sus primeros 512 tokens. Queda para la calibración de T49.
  - La imagen trae el modelo (Dockerfile, etapa `base`): `onnx/model.onnx` fp32 (470 MB) y `tokenizer.json`, de la revisión fijada, con `ADD --checksum` (el build falla si el SHA-256 no coincide). Sin volumen. `corpus/` entra en la imagen para que la ingesta lea el manifiesto; Docling no.
  - Tamaño de la imagen `runtime`: 935 MB en amd64, contra 221 MB antes. Unos 487 MB son el modelo y el tokenizador, y el resto las dependencias nuevas. Sin etapa aparte para las dependencias de la ingesta: `langchain-core` lo necesita también la recuperación (T49). Build para `linux/arm64` (la VM de staging) verificado con `docker buildx`, sin desplegar: 942 MB. Bajo emulación QEMU en local, `numpy` y `tokenizers` cargan, pero importar `onnxruntime` termina en un segmentation fault del emulador: que el modelo corra en ARM se verifica en la VM, en el próximo despliegue (T78).
  - Dependencias nuevas: `onnxruntime` 1.32.0, `tokenizers` 0.23.3, `numpy` 2.5.5, `langchain-text-splitters` 1.2.0 (con `langchain-core` 1.9.2) y `pgvector` 0.5.1.
  - Pruebas:
    - `tests/test_embeddings.py`: 384 dimensiones, el mismo vector para el mismo texto, normalización y prefijos. Usa el modelo de la imagen, y en la CI, sin el modelo, se saltea.
    - `tests/test_fragmentado.py` y `tests/test_oraciones.py`.
    - `tests/test_ingesta_rag.py`: hashes y repetidos. Con `integracion`, también la idempotencia, el reemplazo de versión, el idioma y el `tsvector`.
- **Esquema de la base del corpus del RAG, `nutria_rag`** (T47; DA-55, punto 8). Es SQL versionado en `app/rag/sql/`, no de Prisma. `python -m app.rag.esquema` (`npm run rag:esquema` desde `nutria/`) lo aplica con el rol dueño (`RAG_INGEST_DATABASE_URL`), una vez por archivo, registrado en `esquema_version`.
  - `documento`: metadatos del manifiesto, licencia, URL, SHA-256 y versión del corpus.
  - `fragmento`: el texto que se cita y sus oraciones numeradas (`jsonb`), el texto que se vectoriza, documento, alcance, sección, `pagina_pdf`, método, `vector(384)`, un `tsvector` generado con la configuración del idioma del documento, y versión del corpus y del modelo. Sin índice ANN.
  - Pruebas de integración (`npm run test:ia:integracion`, marcador `integracion`, fuera de `pytest` y de la CI): los roles del corpus no se conectan a la base operativa y `nutria_rag_lectura` no puede escribir.
  - Dependencia nueva: `psycopg` 3.3.10 (binario).
  - `RAG_DATABASE_URL` (rol de solo lectura) y `RAG_INGEST_DATABASE_URL` (rol dueño) en `.env.example`. Con Docker las arma el compose de `nutria-backend`, y el servicio solo recibe la de lectura. Todavía no la usa: la recuperación es de T49.

- **Extracción del corpus v2 del RAG con Docling** (T82; DA-55, punto 9; DA-56). Va en una etapa `corpus` del Dockerfile (Docling 2.156, EasyOCR y PyTorch para CPU), con los modelos bajados en el build. Se corre con `npm run corpus:extraer` y `npm run corpus:procesar` desde `nutria/`. La imagen del servicio no cambia: no lleva Docling ni PyTorch.
  - `corpus/corpus-v2.yaml` es el manifiesto: los 13 documentos y las 469 páginas de `docs/corpus-rag.md`, con el SHA-256 de cada PDF, las páginas con OCR, los patrones de limpieza y un fragmento de cada una de las 59 páginas citadas.
  - Las páginas de texto se extraen sin OCR. Las páginas imagen van con OCR, y entran solo con su archivo de corrección, que reemplaza al texto del OCR. Una página sin capa de texto que no esté declarada como OCR (ni como portadilla o página en blanco) corta la extracción.
  - Las páginas de texto con una figura cuyo texto no está en la capa de texto (tablas y diagramas pegados como imagen: OBE pp. 17, 18 y 36 a 41, ALG pp. 9, 17 y 27, HTA p. 15) van en `paginas_figura`, y también entran solo con su corrección.
  - Docling convierte cada página por separado, para que un párrafo que sigue en la página siguiente no quede atribuido a la anterior, y exporta también el texto que ubica dentro de una figura. Cada tanda de páginas corre en un proceso nuevo, porque Docling con OCR acumula memoria de una conversión a la siguiente.
  - Una página sin texto (una foto) se corrige con `sin_texto: true` y queda vacía.
  - Las correcciones y el corpus procesado viven en `datos-rag/corpus-v2/`, fuera de git. `procesado/` (un `.jsonl` por documento, una línea por página con `pagina_pdf`, `metodo` y `corregido`, más `manifiesto.json`) es lo que lee la ingesta (T48) y lo único que se copia a la VM.
  - `corpus:procesar` limpia las páginas de texto (marcas de imagen, entidades HTML, palabras partidas con guion blando y los encabezados y pies del manifiesto) y no escribe nada si falta una página o una corrección, o si una página citada no contiene su fragmento. El corpus anterior se reemplaza solo cuando el nuevo está completo.
- **`GET /health` informa `provider` y `model`** (T74): el proveedor y el modelo configurados, leídos del proveedor ya construido, sin llamarlo ni exponer claves. El smoke test de `cd-staging.yml` falla si el proveedor es `fake`. Contrato versionado y copia del backend actualizados con `npm run contract:ia:update`. Se despliega antes que el backend que los reenvía.
- **Campo opcional `goal` en `POST /plan-proposals`:** el objetivo del paciente, hasta 500 caracteres. Se despliega antes que el backend que lo envía.
- **Plantilla `plan_proposal_v3`:** la v1 con una regla que orienta las opciones y los objetivos al `goal`, sin afirmaciones clínicas.
- **Composición esperada, categorías de los grupos e ingredientes de las recetas en `POST /plan-proposals`** (T60, DA-47). Campos opcionales nuevos: `expected_composition` (categorías por tipo de comida), `catalog.food_groups[].categories` (lo que garantiza un ítem del grupo) y `candidate_recipes[].ingredients` (códigos de `catalog.foods`; uno que no está da `422`). Se despliega antes que el backend que los envía. Contrato versionado y copia del backend actualizados con `npm run contract:ia:update`.
- **Campo opcional `goal_category` en `POST /plan-proposals`** (T61, DA-49): `lose_weight` u `other`; otro valor da `422`. Lo va a usar la recuperación del RAG, que no puede usar el texto libre del objetivo. La plantilla no cambia. Se despliega antes que el backend que lo envía.
- **Equipamiento y minutos por día estructurados en `cooking`** (T62, DA-48): `has_oven`, `has_stovetop`, `has_microwave` y `minutes_per_day` (entre 1 y 1440), opcionales. Se despliega antes que el backend que los envía.
- **Plantilla `plan_proposal_v9`, ahora la vigente** (DA-50). La v8 con el tiempo de la receta como referencia de la receta, no como límite: la regla 17 ya no pide preferir recetas que no superen los minutos por día, sino no descartarlas por eso, porque puede cocinar otra persona, y la regla de las recetas deja de mencionar el tiempo del paciente. El contrato no cambia.
- **Plantilla `plan_proposal_v8`** (T62, DA-48). La v7 con una regla: preferir recetas que no superen los minutos por día, y usar una más larga solo si el paciente tiene más tiempo algún día, aclarándolo en la opción.
- **Plantilla `plan_proposal_v7`** (T60, DA-47). La v6 con dos reglas: cubrir la composición esperada sumando las categorías de los ítems (un grupo solo aporta las suyas, y uno sin la categoría no la cubre), y elegir las recetas por sus ingredientes.
- **Plantilla `plan_proposal_v6`** (DA-46). La v5 con la fruta fresca de postre como ítem en cada opción de almuerzo y cena, en vez de sugerirla en las recomendaciones generales. No se agrega si la opción ya tiene fruta ni si una condición del paciente alcanza a las frutas. El contrato no cambia.
- **Plantilla `plan_proposal_v5`** (T59, DA-45). Suma dos reglas a la v4:
  - Si el paciente compra comida hecha o come donde no elige el menú (rotisería, comedor), esa opción se arma con alimentos o grupos del catálogo, y la descripción aclara que se puede comprar hecha. Antes la IA lo escribía como texto libre, que bloquea el plan.
  - No repetir una receta en más de una opción de la propuesta.

  El contrato no cambia.
- **Plantilla `plan_proposal_v4`** (DA-43). Suma tres reglas a la v3:
  - Ante una intolerancia a un alimento, incluir la variante del catálogo sin el componente que la motiva (por ejemplo, leche deslactosada). Nunca ante una alergia ni un rechazo.
  - Sugerir fruta fresca de postre en las recomendaciones generales si el almuerzo o la cena no la tienen, salvo que una condición alcance a las frutas.
  - No explicar cómo elegir entre las opciones ni cómo armar el plato, porque el backend agrega ese texto.

  El contrato no cambia, así que no hay un orden obligatorio de despliegue con el backend.

### Changed

- **El ítem no reconocido del proveedor simulado ya no es "Agua"** (T88; DA-26, DA-30). Ahora es "[Ítem simulado fuera del catálogo]". "Agua" está en el catálogo, y el bloqueo parecía una falla del catálogo o del motor. Cada propuesta simulada conserva un solo ítem no reconocido, para probar el bloqueo, el reemplazo y la aprobación. El contrato no cambia.
- **Plantilla `plan_proposal_v17`, la vigente** (T84, DA-72). Es la v16 con al menos 3 opciones por comida, que pueden ser variantes de un mismo plato, y sin dos opciones con los mismos ítems (regla 14). El contrato no cambia. Es el mismo mínimo con el que avisa el backend (`MIN_OPTIONS_PER_MEAL`).
  - **Medición** (23/12/2026, 12 casos, N=10, frente a `t86-consulta-v5`): comidas con 3 opciones o más, de 48,5 % a 100 %; planes con recetas repetidas, de 6 a 2 de 120; 120 de 120 sin bloqueantes; P95 12,3 s. En C7, las opciones de desayuno con lácteos bajan de 94,7 % a 74,4 % (repetido con 30 planes por plantilla); todos los planes conservan al menos una.
- **Plantilla `plan_proposal_v16`** (T83, DA-66). Fue la vigente hasta la v17. Es la v15 con textos que no nombran el contexto, el catálogo, el registro ni la bibliografía (reglas 8 y 9): "Querés bajar de peso", no "Tu objetivo registrado es…"; "Reducí la sal", no "La guía recomienda…". La fuente va solo en `citations`.
  - **Medición** (17/12/2026, 12 casos, N=10, frente a la v15): planes con lenguaje de sistema de 57 a 0 de 120, y con "la guía" de 20 a 0. Planes sin citas, 2 de 120. Frente a la v13, ningún indicador empeora más allá del ruido.
- **Plantilla `plan_proposal_v15`** (T83, DA-66). Fue el paso previo a la v16. Es la v13 con la regla 6 ampliada: si hay un fragmento pertinente, `contextual_recommendations` incluye al menos una recomendación de alimentación con su cita, primero de la guía propia del paciente. Si ninguno es pertinente, no se cita. Planes sin citas: de 30 a 3 de 120. El contrato no cambia.
- **Plantilla `plan_proposal_v13`** (T51, DA-60). Fue la vigente hasta la v16. Es la v12 con la regla 11 ampliada: cada opción del desayuno suma una fruta fresca como ítem si no la tiene, con las excepciones de la fruta de postre (opción con fruta, o condición que alcanza a las frutas). Si la opción es una receta, sus `ingredients` dicen si ya tiene fruta. La merienda no cambia. Fuente: el día de ejemplo de MAN p. 20 (PA-GEN-11).
  - **Medición** (09/12/2026, frente a la corrida del cambio 4 del catálogo):
    - la fruta en el desayuno pasa de 65,2 % a 99 % (más allá del ruido);
    - en C8, el desayuno y la merienda completos (PA-OBE-06) pasan de 48,3 % a 71,2 %;
    - 6 de 204 desayunos suman una fruta a una receta que ya la tenía;
    - +40 tokens de entrada, con el mismo costo por intento.
- **Plantilla `plan_proposal_v14`, publicada y no vigente** (T51). Es la v13 con la regla 18 ampliada: si un fragmento dice qué grupos de alimentos lleva una comida, cada opción se arma con todos esos grupos, salvo lo optativo. Se midió el 09/12/2026 para la merienda de C8 (OBE p. 33), y no la cambió: 12 de 27 opciones con fruta, y PA-OBE-06 en 64,8 % (71,2 % con la v13). No se adopta. `AI_PLAN_TEMPLATE` puede elegirla para comparar.
- **Plantilla `plan_proposal_v12`** (T51). Fue la vigente hasta la v13. Es la v11 con la sección de la guía de cada fragmento.
  - **Qué cambia:**
    - Cada fragmento lleva en su encabezado la sección de la guía de la que sale (`Sección: …`).
    - Una regla nueva, la 20: si la sección o el fragmento limitan una indicación a un grupo de personas (por ejemplo, quienes usan un medicamento) y el contexto no muestra que el paciente pertenezca a ese grupo, la indicación no se cita ni se usa para elegir las opciones.
    - La v10 y la v11 arman el mismo prompt que antes.
  - **Por qué:** con la v11, la IA citaba en C2 la oración de DM2 p. 254 "En estas personas, la regularidad en el consumo de comidas…", que está bajo "Consideraciones especiales para personas con DM2 que reciben insulina o sulfonilureas". La aplicaba a cualquier paciente con diabetes, sin ver el sujeto, y la medicación no viaja a la IA.
  - **Medición** (09/12/2026, frente a la corrida del cambio 3 del catálogo):
    - la cita de p. 254 baja de 3 de 10 propuestas de C2 a 0;
    - las demás citas de C2 se mantienen, con 10 de 10 propuestas con cita;
    - ningún indicador del menú se mueve más allá del ruido;
    - +90 tokens de entrada por la regla en todos los casos, y hasta +140 por las secciones en los casos con fragmentos, con el mismo costo por intento.

  `AI_PLAN_TEMPLATE` sigue eligiendo otra versión publicada.
- **Plantilla `plan_proposal_v11`** (T51, DA-59). Fue la vigente hasta la v12. Cambia dos reglas de la v10:
  - Ningún texto queda vacío: sin fragmentos, `situational_diagnosis` describe la situación del paciente según el contexto y `contextual_recommendations` da recomendaciones prácticas sobre su rutina, sin indicaciones por patología u objetivo. Con la v10, 3 de 80 propuestas con RAG y 20 de 80 sin RAG salían con un texto vacío y se rechazaban.
  - Las citas van solo en `citations`: los textos no llevan marcas como `[citation]` o `[F2]`, ni notas entre corchetes sobre las citas.

  El contrato no cambia. La medición está en `docs/mediciones-de-generacion/` del repo raíz (08/12/2026, corridas A' y B').
- **`catalog.foods[].group_code` pasa a ser opcional en `POST /plan-proposals`** (T54; DA-40). El backend deja de ofrecer los grupos que contienen algo excluido para el paciente, y sus alimentos aptos viajan sin grupo. Un `group_code` informado que no está en `food_groups` sigue dando `422`. La plantilla no cambia. Se despliega antes que el backend que lo usa. Contrato versionado y copia del backend actualizados con `npm run contract:ia:update`.
- Construcción directa de `ContractViolation`, sin el helper delegador `_violation`. Se conservan los mensajes, ubicaciones y orden de las validaciones; prompts, parámetros y contrato sin cambios.
- **`orjson` sale de las dependencias** (T83). La 3.13.0, la última, tiene cuatro vulnerabilidades sin versión corregida (PYSEC-2026-4403 a 4406), y `pip-audit` cortaba la CI. La pedía solo `langsmith`, que llega por `langchain-core`: `langsmith` pasa de 0.16.10 a 0.16.12, que usa `meteorjson` 3.13.0, el fork con las correcciones. Trail of Bits lo mantiene hasta el 31/05/2027. El código del servicio no cambia.
- **La CI ya no controla el tamaño de la imagen.** El límite de 0,5 GB venía del plan de despliegue en Cloud Run y no aplica al staging en OCI (DA-14; ver `docs/estrategia-de-despliegue.md` en el repo raíz). ONNX Runtime en vez de PyTorch se mantiene.

## [0.0.3] - 2026-11-01

Incremento 3 (ver `docs/cierre-incremento-3.md` en el repo raíz).

### Added

- Tokens de razonamiento y plantilla seleccionable (T41, para atribuir y reducir el tiempo de la generación). Resultados en `docs/mediciones-de-generacion/` (repo raíz).
  - `generation.reasoning_tokens` en la respuesta y en los errores con traza: la parte de `output_tokens` que el modelo usó para razonar (OpenAI `output_tokens_details.reasoning_tokens`; Gemini `thoughts_token_count`). `null` si el proveedor no la informa. El contrato versionado (`contracts/openapi.json`) y su copia en el backend se actualizaron con `npm run contract:ia:update`.
  - `AI_PLAN_TEMPLATE` elige la plantilla entre las publicadas (`plan_proposal_v1` por defecto). Una que no existe impide arrancar. La traza registra la versión usada.
  - Plantilla `plan_proposal_v2`: la v1 con 2 o 3 opciones por comida y textos de hasta dos oraciones. Publicada para medir; la vigente sigue siendo la v1.

- Adaptadores de Gemini y OpenAI (T36; insumo de DA-12), detrás de la interfaz común de proveedor. Fundamento y política de datos de cada API en `docs/decisiones/adaptadores-de-proveedores-de-ia.md` (repo raíz).
  - **Configuración:** `AI_PROVIDER=gemini|openai`, con `AI_MODEL` y la clave del proveedor (`GEMINI_API_KEY`, `OPENAI_API_KEY`) solo en `.env` (RNF-06). Si falta el modelo o la clave, o el nivel de razonamiento no es válido, el servicio no arranca. Reemplazan a las reservadas `AI_PROVIDER_API_KEY` y `AI_PROVIDER_BASE_URL`.
  - **Salida estructurada** con un JSON Schema derivado del contrato (`PlanProposal`) y reducido al modo estricto de ambos proveedores. El de Gemini va sin `maxItems`, porque con los límites anidados del contrato la API responde `400`. La validación estricta del servicio no cambia.
  - **Razonamiento** configurable con `AI_REASONING_LEVEL`, `low` por defecto, por la meta de latencia.
  - Al proveedor solo viaja el prompt renderizado (RNF-07). Los dos se llaman con `store=false`: OpenAI no guarda la respuesta y Gemini no registra la solicitud en el proyecto. Ningún SDK reintenta: el tiempo límite cubre la generación completa (RNF-02).
  - Los errores del SDK se traducen a los errores controlados existentes: timeout → `PROVIDER_TIMEOUT`; error HTTP, de conexión, rechazo o respuesta sin texto → `PROVIDER_ERROR`; texto fuera de contrato (incluida una respuesta truncada) → `INVALID_PROVIDER_OUTPUT`. Los tokens de salida incluyen los de razonamiento en los dos.
  - Tests con el cliente de cada proveedor simulado y respuestas del SDK reales, sin red ni claves.
- AUD-004: contrato OpenAPI versionado y test que exige actualizarlo si cambia lo publicado por FastAPI. `scripts/export_openapi.py`, ejecutado por `npm run contract:ia:update` desde `nutria/`, actualiza las copias de IA y backend dentro de Docker; la exportación no entra en la imagen de runtime.

- `POST /plan-proposals` (T33; DA-28): genera una propuesta de plan alimentario a partir del contexto anonimizado del paciente.
  - **Entrada:** contrato Pydantic estricto (`extra="forbid"`). Un campo no declarado, un tipo de comida desconocido o repetido, un código de catálogo repetido o un grupo inexistente dan `422` sin llamar al proveedor (RNF-07). El catálogo y las recetas candidatas viajan con códigos cortos, nunca con UUID.
  - **Salida:** seis textos (sin recomendaciones clínicas) y comidas → opciones → ítems. Cada ítem referencia un código de catálogo, un código de receta o es texto libre marcado, sin cantidades (RF-35). La respuesta informa la versión de la plantilla, el proveedor, el modelo, la duración y los tokens.
  - **Errores controlados**, con código estable y recuperables: `PROVIDER_TIMEOUT` (`504`), `PROVIDER_ERROR` e `INVALID_PROVIDER_OUTPUT` (`502`). Una salida que no respeta el esquema o usa un código que no se envió es `INVALID_PROVIDER_OUTPUT`.
  - **Plantillas de prompt versionadas** en archivos (`app/prompts/templates/plan_proposal_v1.txt`).
  - **Interfaz común de proveedor** y proveedor simulado determinístico (`AI_PROVIDER=fake`), con escenarios para provocar cada error (`FAKE_PROVIDER_SCENARIO`: `ok`, `timeout`, `provider_error`, `invalid_output`). El tiempo límite se configura con `AI_PROVIDER_TIMEOUT_SECONDS` (25 s por defecto).
  - Tests de contrato, de validación de entrada y salida, de errores y de versionado de prompts.

### Changed

- `FoodCategoryType` suma `complementary` (T28; DA-32), igual que el enum de `schema.prisma` del backend. Sin este valor, un catálogo con un alimento complementario (azúcar, sal, condimentos, grasas sólidas, agua) daba `422` en cada generación. Las categorías de un alimento admiten hasta 7 valores.

### Fixed

- AUD-003: `python run.py` inicia Uvicorn sin recarga automática, incluida la imagen de runtime usada en staging. La recarga para desarrollo se activa con un comando explícito. Se elimina `PORT` de `.env.example` porque el servicio usa el puerto interno fijo 8000.

## [0.0.2] - 2026-10-25

Incremento 2 (ver `docs/cierre-incremento-2.md` en el repo raíz).

### Added

- CI (`.github/workflows/ci.yml`): lint con `ruff`, tests con `pytest`, auditoría de dependencias con `pip-audit`, build de la imagen y control de su tamaño (menos de 0,5 GB). Corre en PR hacia `development`, `staging` y `master`, en push a `development` y a mano.
- CD a staging (`.github/workflows/cd-staging.yml`): despliegue por SSH en la VM de OCI con cada push a `staging`. Reutiliza la CI: si falla, no se despliega.

## [0.0.1] - 2026-09-30

Incremento 1 (ver `docs/cierre-incremento-1.md` en el repo raíz).

### Added

- Estructura del servicio: FastAPI con Docker (`python:3.12-slim`).
- `GET /health`: devuelve `{ status, service, timestamp }`. Lo usa el backend para probar la comunicación con el servicio de IA (`GET /health/ia`, T7).
