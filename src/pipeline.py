"""One retrieval path for CLI, API and tests: dense top-10 -> rerank -> top-k."""
import os
import threading
from pathlib import Path

import numpy as np
from sentence_transformers import SentenceTransformer
from transformers import AutoTokenizer

from src.chunking import chunk_structural
from src.fingerprint import fingerprint
from src.models import MODELS
from src.parse_docling import _is_front_matter, load_corpus, load_elements
from src.rerank import Reranker, rerank_with_fallback
from src.retrieve import dense_search

EMBED_KEY = "bge-m3"
CHUNK_TOKENIZER = "e5-small"            # W3 §0: same 113 chunks as bge-m3's tokenizer
CORPUS_DIR = Path("data-parsed")        # frozen, committed corpus
UPLOAD_DIR = Path("data-uploaded")      # added through /ingest: 001/<name>.json, 002/...
CACHE_DIR = Path("cache")
KEEP_CACHES = 3                         # corpus-only (tests) + corpus+uploads (service) + spare
POOL = 10                               # W3 §7: pool 10 = pool 20 on all 15 questions


def upload_files():
    """Uploaded documents in upload order (zero-padded folder numbers sort correctly)."""
    return sorted(UPLOAD_DIR.glob("*/*.json"))


def next_upload_dir():
    nums = [int(p.name) for p in UPLOAD_DIR.glob("[0-9][0-9][0-9]") if p.is_dir()]
    return UPLOAD_DIR / f"{max(nums, default=0) + 1:03d}"


class Pipeline:
    def __init__(self, reranker=None, device="cpu", include_uploads=True):
        self.cfg = MODELS[EMBED_KEY]
        self.tok = AutoTokenizer.from_pretrained(MODELS[CHUNK_TOKENIZER]["name"])
        self.embed = SentenceTransformer(self.cfg["name"], device=device)

        chunks = chunk_structural(load_corpus(CORPUS_DIR), self.tok)
        if include_uploads:
            for f in upload_files():
                chunks += self._chunk_file(f)
        self.chunks = chunks
        self.E = self._load_or_embed(chunks)

        if reranker is None:
            from src.rerank import CohereReranker
            reranker = CohereReranker("rerank-v5.0-pro")
        self.reranker = reranker
        self._local = None                      # local fallback reranker, loaded on first need
        self._local_lock = threading.Lock()

    # ---------- chunks ----------

    def _chunk_file(self, path):
        """Chunk one parsed document exactly as load_corpus + chunk_structural would."""
        els = [e for e in load_elements(path) if not _is_front_matter(e)]
        return chunk_structural(els, self.tok)

    def _passages(self, chunks):
        """The exact strings that get embedded, one per chunk, in chunk order."""
        return [self.cfg["passage_prefix"] + c["text"] for c in chunks]

    def known_sources(self):
        """Every document name already present, including excluded ones (situationsplaner)."""
        return ({p.stem for p in CORPUS_DIR.glob("*.json")}
                | {p.stem for p in upload_files()})

    # ---------- vector cache: one file per fingerprint ----------

    def _cache_path(self, fp):
        return CACHE_DIR / f"{EMBED_KEY}_{fp}.npy"

    def _load_or_embed(self, chunks):
        texts = self._passages(chunks)
        fp = fingerprint(self.cfg["name"], texts)
        path = self._cache_path(fp)
        if path.exists():
            E = np.load(path)
            if len(E) == len(texts):            # belt and braces: the filename implies this
                path.touch()                    # mark as recently used, for clean-up
                return E

        print(f"No cache for these chunks -> embedding {len(texts)} chunks (fingerprint {fp})")
        E = self.embed.encode(texts, batch_size=32, normalize_embeddings=True)
        self._save_cache(E, fp)
        return E

    def _save_cache(self, E, fp):
        CACHE_DIR.mkdir(exist_ok=True)
        path = self._cache_path(fp)
        tmp = path.with_name(path.name + ".tmp")
        with open(tmp, "wb") as f:              # file handle: np.save would otherwise add ".npy"
            np.save(f, E)
        os.replace(tmp, path)                   # rename is all-or-nothing
        self._clean_caches(keep=path)

    def _clean_caches(self, keep):
        """Keep the KEEP_CACHES most recently used cache files; delete the rest.
        Safe: a deleted cache is only rebuilt (re-embedded) the next time it's needed."""
        files = sorted(CACHE_DIR.glob(f"{EMBED_KEY}_*.npy"),
                       key=lambda p: p.stat().st_mtime, reverse=True)
        for old in files[KEEP_CACHES:]:
            if old != keep:
                old.unlink(missing_ok=True)

    # ---------- adding a document ----------

    def add_document(self, json_path):
        """Append one parsed document: chunk it, embed only its chunks, save the extended cache.
        Returns the number of chunks added. Callers must not run two of these at once."""
        new = self._chunk_file(json_path)
        if not new:
            return 0
        V = self.embed.encode(self._passages(new), batch_size=32, normalize_embeddings=True)
        chunks = self.chunks + new
        E = np.vstack([self.E, V])
        self._save_cache(E, fingerprint(self.cfg["name"], self._passages(chunks)))
        self.chunks = chunks        # chunks first, vectors second: a query running in between
        self.E = E                  # searches the old vectors, whose indices all still exist
        return len(new)

    # ---------- query ----------

    def _local_reranker(self):
        """bge-reranker-v2-m3 on CPU: ~2 GB, loaded only on the first hosted failure."""
        with self._local_lock:              # two failing requests at once must not load it twice
            if self._local is None:
                self._local = Reranker()
            return self._local

    def retrieve(self, question, k=5):
        q = self.embed.encode(self.cfg["query_prefix"] + question, normalize_embeddings=True)
        candidates = [i for i, _ in dense_search(self.E, q, n=POOL)]
        ranked, used = rerank_with_fallback(self.reranker, self._local_reranker,
                                            question, self.chunks, candidates, n=k,
                                            with_heading=True, with_delaftale=True)
        return [{**self.chunks[i], "chunk_id": i, "score": s, "reranker": used}
                for i, s in ranked]
