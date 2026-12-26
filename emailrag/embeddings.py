"""Turn text into embedding vectors with a local Hugging Face model.

The model is downloaded once (about 440 MB) on first use and cached by
Hugging Face in ~/.cache/huggingface, so later runs work offline.
"""

from functools import lru_cache

from . import config


@lru_cache(maxsize=1)
def get_model():
    """Load the embedding model once and reuse it."""
    # Imported here because these libraries take a few seconds to load
    import torch
    from sentence_transformers import SentenceTransformer

    device = config.EMBEDDING_DEVICE if torch.cuda.is_available() else "cpu"
    return SentenceTransformer(config.EMBEDDING_MODEL, device=device)


def embed_passages(texts, batch_size=32):
    """Embed stored text (email and attachment chunks). Returns one vector per text."""
    return get_model().encode(
        texts, batch_size=batch_size, normalize_embeddings=True, show_progress_bar=False
    )


def embed_query(text):
    """Embed a search question, with the instruction prefix bge models expect."""
    return get_model().encode(config.QUERY_INSTRUCTION + text, normalize_embeddings=True)


@lru_cache(maxsize=1)
def get_reranker():
    """Load the cross-encoder reranker once and reuse it."""
    import torch
    from sentence_transformers import CrossEncoder

    device = config.RERANK_DEVICE if torch.cuda.is_available() else "cpu"
    return CrossEncoder(config.RERANK_MODEL, device=device)


def rerank(question, texts):
    """Score how well each text answers the question (higher is better)."""
    if not texts:
        return []
    return get_reranker().predict([(question, text) for text in texts], show_progress_bar=False)
