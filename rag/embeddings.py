"""Local embeddings via fastembed (ONNX runtime, CPU). No API key and no PyTorch required."""
from __future__ import annotations

import os

from rag.config import EMBED_MODEL

_model = None


def _get_model():
    global _model
    if _model is None:
        from fastembed import TextEmbedding

        # One thread is plenty for single short queries and keeps memory low on small (512 MB) hosts.
        _model = TextEmbedding(model_name=EMBED_MODEL, threads=int(os.getenv("EMBED_THREADS", "1")))
    return _model


def embed_documents(texts: list[str]) -> list[list[float]]:
    return [[float(x) for x in v] for v in _get_model().embed(texts)]


def embed_query(query: str) -> list[float]:
    # query_embed applies the model's recommended query prefix for retrieval.
    vec = next(iter(_get_model().query_embed([query])))
    return [float(x) for x in vec]
