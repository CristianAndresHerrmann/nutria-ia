"""Modelo de embeddings del RAG (T48; DA-55, punto 7).

`intfloat/multilingual-e5-small`, revisión `614241f`, en ONNX Runtime + `tokenizers` +
`numpy`, sin PyTorch ni `sentence-transformers`: 384 dimensiones, mean pooling con la
máscara de atención y normalización L2. El modelo exige un prefijo: `passage: ` al
indexar y `query: ` al consultar.

El Dockerfile deja `model.onnx` y `tokenizer.json` en `DIRECTORIO_MODELO`, con el
SHA-256 verificado. Fuera de Docker (para iterar) se puede apuntar a otra copia con
`EMBEDDINGS_MODELO_DIR`.

Se expone como un `Embeddings` de LangChain: la ingesta lo usa para indexar y la
recuperación (T49) lo va a usar para consultar.
"""

from __future__ import annotations

import os
import threading
from pathlib import Path

import numpy as np
from langchain_core.embeddings import Embeddings

# Lo que queda en `fragmento.modelo_embeddings` y, en T49, en `retrieval.embedding_model`.
# Cambiar el modelo o su revisión obliga a volver a correr la ingesta.
MODELO_EMBEDDINGS = "intfloat/multilingual-e5-small@614241f"
DIMENSIONES = 384
DIRECTORIO_MODELO = Path(os.environ.get("EMBEDDINGS_MODELO_DIR", "/modelos/multilingual-e5-small"))
# Límite de posiciones del modelo: lo que pasa de 512 tokens no se vectoriza.
MAX_TOKENS = 512
LOTE = 32


class E5Embeddings(Embeddings):
    """e5-small en ONNX. El tokenizador y la sesión se cargan en el primer uso."""

    def __init__(self, directorio: Path | None = None, lote: int = LOTE) -> None:
        self.directorio = Path(directorio or DIRECTORIO_MODELO)
        self.lote = lote
        self._tokenizador = None
        self._sesion = None
        self._entradas: set[str] = set()
        self._cargando = threading.Lock()

    def _cargar(self) -> None:
        if self._sesion is not None:
            return
        with self._cargando:
            if self._sesion is not None:
                return
            # Importes diferidos: importar el módulo (para MODELO_EMBEDDINGS, p. ej.) no
            # carga ONNX Runtime.
            import onnxruntime
            from tokenizers import Tokenizer

            modelo = self.directorio / "model.onnx"
            tokenizador = self.directorio / "tokenizer.json"
            for archivo in (modelo, tokenizador):
                if not archivo.is_file():
                    raise FileNotFoundError(
                        f"Falta {archivo}: la imagen de nutria-ia lo trae (Dockerfile, etapa base); "
                        "fuera de Docker, definir EMBEDDINGS_MODELO_DIR"
                    )
            tok = Tokenizer.from_file(str(tokenizador))
            tok.enable_truncation(max_length=MAX_TOKENS)
            # Padding al más largo de cada lote; la máscara deja afuera el relleno.
            tok.enable_padding(pad_id=tok.token_to_id("<pad>"), pad_token="<pad>")
            sesion = onnxruntime.InferenceSession(str(modelo), providers=["CPUExecutionProvider"])
            self._entradas = {e.name for e in sesion.get_inputs()}
            self._tokenizador = tok
            self._sesion = sesion

    def _vectorizar(self, textos: list[str]) -> list[list[float]]:
        self._cargar()
        vectores: list[np.ndarray] = []
        for inicio in range(0, len(textos), self.lote):
            codificados = self._tokenizador.encode_batch(textos[inicio : inicio + self.lote])
            ids = np.array([c.ids for c in codificados], dtype=np.int64)
            mascara = np.array([c.attention_mask for c in codificados], dtype=np.int64)
            entradas = {"input_ids": ids, "attention_mask": mascara}
            if "token_type_ids" in self._entradas:
                entradas["token_type_ids"] = np.zeros_like(ids)
            ultimo_estado = self._sesion.run(None, entradas)[0]  # (lote, tokens, 384)
            peso = mascara[..., None].astype(np.float32)
            promedio = (ultimo_estado * peso).sum(axis=1) / np.clip(peso.sum(axis=1), 1e-9, None)
            norma = np.linalg.norm(promedio, axis=1, keepdims=True)
            vectores.append(promedio / np.clip(norma, 1e-12, None))
        if not vectores:
            return []
        return np.concatenate(vectores).astype(np.float32).tolist()

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return self._vectorizar([f"passage: {t}" for t in texts])

    def embed_query(self, text: str) -> list[float]:
        return self._vectorizar([f"query: {text}"])[0]
