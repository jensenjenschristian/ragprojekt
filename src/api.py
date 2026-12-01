"""HTTP service.  Run:  uvicorn src.api:app --reload    Docs: http://localhost:8000/docs"""
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI
from pydantic import BaseModel, Field

from src.pipeline import Pipeline, POOL
from src.query import answer, make_llm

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
                         seconds=round(time.perf_counter() - t, 2))
