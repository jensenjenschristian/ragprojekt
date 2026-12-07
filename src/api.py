"""HTTP service.  Run:  uvicorn src.api:app --reload    Docs: http://localhost:8000/docs"""
import json
import shutil
import tempfile
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from src.parser import ALLOWED, Parser
from src.pipeline import POOL, Pipeline, next_upload_dir
from src.query import answer, make_llm, stream_generate

state = {}      # filled once at startup, shared by all requests


@asynccontextmanager
async def lifespan(app):
    state["pipeline"] = Pipeline()      # BGE-M3 + chunks + vectors + reranker: seconds, once
    state["llm"] = make_llm()
    yield                               # server handles requests while paused here
    state.clear()                       # runs at shutdown


app = FastAPI(title="Udbud RAG", lifespan=lifespan)


class QueryRequest(BaseModel):
    question: str = Field(min_length=3, max_length=500)
    k: int = Field(5, ge=1, le=POOL)    # can't return more than the reranker sees


class Source(BaseModel):
    source: str
    page: int | None = None
    pages: list[int] | None = None
    section: str | None = None
    delaftale: str | None = None
    score: float
    text: str


class QueryResponse(BaseModel):
    answer: str
    sources: list[Source]
    reranker: str                       # "CohereReranker", or "Reranker (fallback)"
    seconds: float


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/query", response_model=QueryResponse)
def query(req: QueryRequest):
    t = time.perf_counter()
    text, results = answer(req.question, state["pipeline"], state["llm"], k=req.k)
    return QueryResponse(answer=text,
                         sources=[Source(**r) for r in results],
                         reranker=results[0]["reranker"] if results else "",
                         seconds=round(time.perf_counter() - t, 2))


def sse(event, data):
    """Format one Server-Sent Event. Data is JSON so newlines in the text can't break the format."""
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


@app.post("/query/stream")
def query_stream(req: QueryRequest):
    def events():
        t0 = time.perf_counter()
        try:
            results = state["pipeline"].retrieve(req.question, k=req.k)
            t_retrieval = time.perf_counter() - t0
            yield sse("sources", [Source(**r).model_dump() for r in results])

            t_first = None
            for piece in stream_generate(req.question, results, state["llm"]):
                if t_first is None:
                    t_first = time.perf_counter() - t0
                yield sse("token", piece)

            yield sse("done", {"reranker": results[0]["reranker"] if results else "",
                               "retrieval_s": round(t_retrieval, 2),
                               "first_token_s": round(t_first, 2) if t_first else None,
                               "total_s": round(time.perf_counter() - t0, 2)})
        except Exception as e:
            yield sse("error", {"message": str(e)})

    return StreamingResponse(events(), media_type="text/event-stream")


class IngestResponse(BaseModel):
    source: str
    chunks_added: int
    total_chunks: int
    parse_s: float
    embed_s: float


ingest_lock = threading.Lock()      # one upload at a time; queries are not blocked


@app.post("/ingest", response_model=IngestResponse)
def ingest(file: UploadFile):
    name = Path(file.filename or "")    # only .stem and .suffix are used: no path from the client
    if name.suffix.lower() not in ALLOWED:
        raise HTTPException(415, f"Only {', '.join(sorted(ALLOWED))} files are accepted")

    pipeline = state["pipeline"]
    with ingest_lock:
        if name.stem in pipeline.known_sources():
            raise HTTPException(409, f"'{name.stem}' is already in the corpus")
        if "parser" not in state:
            state["parser"] = Parser()  # Docling loads on the first upload, not at startup

        target = next_upload_dir() / f"{name.stem}.json"
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / f"upload{name.suffix.lower()}"
            with open(src, "wb") as f:
                shutil.copyfileobj(file.file, f)
            t = time.perf_counter()
            state["parser"].to_json(src, target)
            parse_s = time.perf_counter() - t

        t = time.perf_counter()
        n = pipeline.add_document(target)
        embed_s = time.perf_counter() - t
        if n == 0:
            shutil.rmtree(target.parent)
            raise HTTPException(422, "No text found in the document. A scanned PDF needs OCR, "
                                     "which is switched off.")

    return IngestResponse(source=name.stem, chunks_added=n,
                          total_chunks=len(pipeline.chunks),
                          parse_s=round(parse_s, 2), embed_s=round(embed_s, 2))
