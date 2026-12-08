-- Esquema inicial de la base del corpus del RAG, `nutria_rag` (T47; DA-55, punto 8).
-- Lo aplica `python -m app.rag.esquema` con el rol dueño, `nutria_rag`; el rol del
-- servicio, `nutria_rag_lectura`, recibe SELECT por los privilegios por defecto que
-- deja nutria-backend/postgres/bases-y-roles.sql. La extensión `vector` ya existe:
-- la crea ese script, porque necesita superusuario.
--
-- Una sola versión del corpus a la vez: la ingesta de una versión nueva reemplaza la
-- anterior en una transacción. La versión queda igual en cada fila, para la traza.

-- Un documento del corpus. Los campos salen del manifiesto (corpus/corpus-v2.yaml).
CREATE TABLE documento (
    id              text PRIMARY KEY,
    clave           text UNIQUE,
    version_corpus  text NOT NULL,
    titulo          text NOT NULL,
    organismo       text NOT NULL,
    anio            integer NOT NULL,
    idioma          text NOT NULL CHECK (idioma IN ('es', 'en')),
    -- Una patología, un objetivo o `general`: el filtro de la recuperación (punto 4).
    alcance         text NOT NULL,
    licencia        text NOT NULL,
    url             text NOT NULL,
    url_pdf         text NOT NULL,
    sha256          char(64) NOT NULL CHECK (sha256 ~ '^[0-9a-f]{64}$'),
    ingerido_en     timestamptz NOT NULL DEFAULT now()
);

-- Un fragmento recuperable. Guarda dos textos: el que se cita y el que se vectoriza.
CREATE TABLE fragmento (
    -- uuid: el tipo de id que espera PGVectorStore (langchain-postgres).
    id                 uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    documento_id       text NOT NULL REFERENCES documento (id) ON DELETE CASCADE,
    version_corpus     text NOT NULL,
    -- Copia del alcance del documento: PGVectorStore filtra por columnas de la
    -- tabla del vector, sin joins.
    alcance            text NOT NULL,
    seccion            text,
    -- La página física del PDF (desde 1), la que se cita.
    pagina_pdf         integer NOT NULL CHECK (pagina_pdf >= 1),
    -- Cómo se extrajo la página, y si el texto es el de su archivo de corrección.
    metodo             text NOT NULL CHECK (metodo IN ('texto', 'ocr')),
    corregido          boolean NOT NULL DEFAULT false,
    -- Lo que ve el profesional y cita la IA, y sus oraciones numeradas (en orden; la
    -- oración N es el elemento N-1). Una fila de tabla o un ítem de lista cuenta como
    -- una oración (punto 2).
    texto              text NOT NULL,
    oraciones          jsonb NOT NULL
        CHECK (jsonb_typeof(oraciones) = 'array' AND jsonb_array_length(oraciones) >= 1),
    -- Lo que se vectoriza: documento › sección › texto (punto 6).
    texto_vectorizado  text NOT NULL,
    embedding          vector(384) NOT NULL,
    -- Configuración de texto completo del idioma del documento, para la búsqueda
    -- híbrida si T49 la adopta. Generada: no puede quedar desfasada del texto.
    config_ts          regconfig NOT NULL CHECK (config_ts IN ('spanish'::regconfig, 'english'::regconfig)),
    tsv                tsvector GENERATED ALWAYS AS (to_tsvector(config_ts, texto)) STORED,
    -- Modelo y revisión con los que se calculó el vector.
    modelo_embeddings  text NOT NULL
);

-- La ingesta descarta los fragmentos con el mismo texto dentro de una versión. Con
-- md5: un texto largo supera el tope de una entrada de índice btree.
CREATE UNIQUE INDEX fragmento_texto_unico ON fragmento (version_corpus, md5(texto));
CREATE INDEX fragmento_version_alcance ON fragmento (version_corpus, alcance);
CREATE INDEX fragmento_documento ON fragmento (documento_id);

-- Sin índice ANN: con unos pocos miles de vectores la búsqueda exacta tarda
-- milisegundos. Un HNSW se agrega solo si el corpus crece (punto 4).
