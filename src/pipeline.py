"""One retrieval path for CLI, API and tests: dense top-10 -> rerank -> top-k."""
from pathlib import Path
import numpy as np
from sentence_transformers import SentenceTransformer

from src.fingerprint import fingerprint
from src.ingest import build_chunks
from src.models import MODELS
from src.retrieve import dense_search

EMBED_KEY = "bge-m3"
CACHE = Path("cache/bge-m3_structural.npy")
CACHE_FP = CACHE.with_suffix(".fingerprint")    # cache/bge-m3_structural.fingerprint
POOL = 10   # W3 §7: pool 10 = pool 20 on all 15 questions


class Pipeline:
    def __init__(self, reranker=None, device="cpu"):
        self.cfg = MODELS[EMBED_KEY]
        self.chunks = build_chunks(model_key="e5-small")  # W3 §0: same 113 chunks as bge-m3's tokenizer
        self.embed = SentenceTransformer(self.cfg["name"], device=device)
        self.E = self._load_vectors()
        if reranker is None:
            from src.rerank import CohereReranker
            reranker = CohereReranker("rerank-v5.0-pro")
        self.reranker = reranker

    def _passages(self):
        """The exact strings that get embedded, one per chunk, in chunk order."""
        return [self.cfg["passage_prefix"] + c["text"] for c in self.chunks]

    def _load_vectors(self):
        """Reuse the cache only if it was built from exactly these chunks with this model.
        Otherwise re-embed everything and save vectors + fingerprint together."""
        texts = self._passages()
        fp = fingerprint(self.cfg["name"], texts)
        if CACHE.exists() and CACHE_FP.exists() and CACHE_FP.read_text().strip() == fp:
            E = np.load(CACHE)
            if len(E) == len(texts):        # belt and braces: a fingerprint match implies this
                return E

        print(f"Vector cache missing or stale -> embedding {len(texts)} chunks (fingerprint {fp})")
        E = self.embed.encode(texts, batch_size=32, normalize_embeddings=True)
        CACHE.parent.mkdir(exist_ok=True)
        np.save(CACHE, E)
        CACHE_FP.write_text(fp)             # written after the vectors: a crash in between
        return E                            # leaves a mismatch, which forces a rebuild next time

    def retrieve(self, question, k=5):
        q = self.embed.encode(self.cfg["query_prefix"] + question, normalize_embeddings=True)
        candidates = [i for i, _ in dense_search(self.E, q, n=POOL)]
        ranked = self.reranker.rerank(question, self.chunks, candidates, n=k,
                                      with_heading=True, with_delaftale=True)
        return [{**self.chunks[i], "chunk_id": i, "score": s} for i, s in ranked]
