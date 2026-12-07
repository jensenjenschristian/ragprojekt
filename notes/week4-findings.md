# Week 4 — findings

From scripts to a running service: one retrieval function, a FastAPI backend with streaming, a
Streamlit front end, document upload, and a reranker fallback.
Read alongside `notes/week3-findings.md` and `claude/week4-plan.md`.

*Completed 7 December 2026.*

## Summary

The deliverable works: at `localhost:8501` a question gets a streamed, source-cited answer, and a
new document can be uploaded and is searchable immediately, without a restart.

Retrieval is unchanged from Week 3 and is now **guarded by a regression test** that reproduces the
W3 §9 ranks on every run. The CLI, the API and the tests all call the same `Pipeline.retrieve()`.

Latency: retrieval is a stable **~0.6 s**; the user sees the first word after **~1.5 s typically,
up to ~5 s occasionally** — the spread is OpenAI's, not ours. Total time is set by answer length.

**Docling now fits locally** (peak 2.0 GB for the whole corpus) and runs inside the service
(option B). A local re-parse with the newer Docling is *better* than the committed Colab parse,
but is deliberately not adopted yet — it would move the baseline.

Two latent defects surfaced and were fixed: a vector cache could be silently paired with
different chunks (count-only check), and `load_elements()` dropped all text of DOCX files.

---

## 0. Pipeline assembled; the eval becomes a regression test

`src/pipeline.py`: a `Pipeline` class — models, chunks and vectors loaded once in `__init__`,
`retrieve(question, k)` per question: BGE-M3 dense top-10 → Cohere rerank reading
`Delaftale X` + section heading + text → top-k.

**Store decision: neither `NumpyStore` nor Chroma.** Exact search with `dense_search()` over the
cached vectors. The reranker needs chunk *indices*; `NumpyStore.query()` returns chunk dicts
without indices or scores. Chroma is approximate and needs `pages` serialised (W2 §13). At 113
chunks exact search takes microseconds. The store classes stay in the repo, unused by the service.

`tests/test_regression.py`: one test per question (pytest `parametrize`), marked
`@pytest.mark.slow`, models loaded once per run (module-scoped fixture). Questions where text
decides must hit their exact W3 §9 rank; Q6, Q12, Q13 (declared noise / multi-answer specs) need
only be found. **Reproduces W3 §9 exactly** (hosted rerank-v5.0-pro).

Method note: pytest collects `test_*.py` **and** `*_test.py` anywhere in the repo. It ran
`experiments/filter_test.py`, which imported `query.py`, which created an OpenAI client at import
time. Fixed with `testpaths = tests` in `pytest.ini`.

---

## 1. `query.py` moved onto the pipeline

`query.py` had never used the Week 3 pipeline: it still queried Chroma with **e5-small** and no
reranker. The winning pipeline only existed as module-level code in
`experiments/score_cohere.py`, and `DEFAULT_MODEL = "e5-small"` was a leftover of the 4 GB machine.

Changes: retrieval through `Pipeline`; `reorder_for_context()` wired into prompt building
(implemented W3 §10, still unmeasured → W6); no work at import time; the pipeline and LLM client
are passed in as arguments (dependency injection), so the CLI and the API share `answer()`;
`generate()` split out so the API can stream it.

The number printed per source changed meaning: Chroma cosine *distance* (lower is better) →
reranker *relevance* (higher is better).

**Generator: GPT-5.6 Luna, unchanged.** The OpenAI key had not been copied to the 16 GB machine;
the Week 4 plan stated it as present without checking. Week 1 chose Luna as the cheaper of the
syllabus's two hosted options.

---

## 2. FastAPI service

`src/api.py`: `GET /health`, `POST /query`, request and response as pydantic models.

- **Lifespan**: models load once at startup; uvicorn accepts no requests until loading is done,
  so a `/health` answer means "ready".
- **Schemas**: invalid input (`k=50`, empty question) is rejected with 422 before any code runs.
  `k` is capped at the rerank pool (`le=POOL`): the reranker never sees more than 10 candidates.
- **Stateless**: shared state holds only read-only tools (models, chunks, vectors), never anything
  about a user or an earlier question.
- Endpoints are plain `def`: the model and API calls block, and FastAPI runs `def` endpoints in a
  thread pool, so one slow request doesn't stall others.

---

## 3. Streaming (SSE) — where the latency goes

`POST /query/stream` sends events: `sources` (once, right after retrieval) → `token` (many) →
`done` (timings). Plus `error`: once streaming has started, HTTP 200 has been sent and cannot be
changed, so a failure mid-answer can only be reported inside the stream.

| Run | Retrieval | First word | Total |
|---|---|---|---|
| curl 1 | 0.56 s | 1.59 s | 7.41 s |
| curl 2 | 0.59 s | 1.50 s | 2.12 s |
| curl 3 | 0.52 s | 1.34 s | 1.72 s |
| Streamlit, question A | 0.69 s | 5.92 s | 6.57 s |
| Streamlit, question A again | 0.59 s | 2.08 s | 2.65 s |

- **Retrieval is stable at 0.5–0.7 s** ≈ Cohere (~0.38 s, W3 §9) + query embedding.
- **Waiting for OpenAI's first word: 0.8–5.2 s**, varying on the *same* question. A
  "reasoning model thinks longer on harder questions" hypothesis was **rejected** by the rerun:
  same question, 5.2 s → 1.5 s. Recorded as provider-side variance.
- **Total is set by answer length** (writing took 0.4–5.8 s). Streaming hides writing time, not
  waiting time: on the 7.4 s run the user started reading at 1.6 s.
- With the local reranker, 10–13 s would be added *before* the first word — the W3 hosted-reranker
  decision, now in user-facing terms.
- Same lesson as W3 §8: report latency as ranges, never single runs.

Tooling note: Git Bash's curl sends `æøå` in the Windows code page, not UTF-8 → "error parsing
the body". Use `\u00e5`-style escapes or `--data-binary @file.json` (file saved as UTF-8).

---

## 4. Streamlit front end

`frontend/app.py`: question box, answer streamed word by word (`st.write_stream`), sources as
expandable boxes underneath, timings and reranker in the footer.

**It calls the API over HTTP and never imports `src/`.** The API address comes from `RAG_API`
(default `localhost:8000`), so moving the API elsewhere (W8) changes one setting, not the code.

---

## 5. Docling locally, and the ingest endpoint (option B)

### Does Docling fit on 16 GB? Yes

All 11 corpus files, table structure on, OCR off:

| | |
|---|---|
| Free RAM at start | 4.6 GB |
| Peak process memory | **2.0 GB** |
| Whole corpus | ~87 s (Aftale 38 s incl. ~15–20 s one-off model load; others 0.1–19 s) |

Compare W2 §3: 1.2 GB on one 6-page document with tables *off* did not fit in ~930 MB.

### Does the local parse match Colab? No — and it is better

Local: Docling 2.126 with docling-core 2.109, docling-parse 7.28, docling-ibm-models 4.0.5.
Colab (committed `data-parsed/`): core 2.95, parse 7.17, ibm-models 4.0.2.

Identical in 3 of 11 files (incl. the XLSX). Where element text is identical, metadata is
identical. The differences are almost all repairs:

| Kind | Colab | Local |
|---|---|---|
| Hyphenation | `nødog`, `firmwareeller` | `nød- og`, `firmware- eller` |
| Line-break splits | "gang- og" / "cykelstier…" as two elements | one element |
| Reading order (Bilag 7) | "forpligtet til at arbejdstid og andre arbejdsvilkår, … sikre" | correct sentence |
| Broken numbers | "August 202 4" | "August 2024" |
| Quotes | `'AAU'` | `"AAU"` |

Both parses give **113 chunks — a coincidence**, not proof the chunks match.

**Decision: `data-parsed/` not replaced now.** Better text → different chunks → different vectors
→ the regression baseline moves. Re-parse deliberately, with a re-baseline, in W7.

### Option B: the service parses uploads

The plan's case against B was that the service would carry PyTorch. **It already does** — BGE-M3
and the local reranker run on it. The marginal cost is the Docling packages, torchvision and a few
hundred MB of model files. Parsing takes 1–40 s inside one request: acceptable here; in
production a background job (return immediately, process later).

`POST /ingest` (PDF or DOCX):
- Parsed JSON stored in `data-uploaded/NNN/<name>.json` (numbered = upload order; not in Git);
  `data-parsed/` stays frozen.
- **Append-only is exact**: `chunk_structural` groups by document, so chunking the new file and
  appending equals re-chunking everything. Only the new chunks are embedded (seconds, not minutes).
- Docling loads on the first upload, not at startup (~15 s, up to 2 GB).
- One upload at a time (lock); queries continue. Chunks are swapped in before vectors, so a query
  running in between never gets an index without a chunk.
- 415 wrong type · 409 duplicate name (incl. excluded situationsplaner) · 422 no text (scanned
  PDF, OCR off). Only the filename's stem and extension are used — no client paths.

### The vector cache: count is not identity

The cache is a matrix whose row *i* belongs to chunk *i* by position only. The old check
(`len(E) == len(chunks)`) misses every same-count change — the local re-parse above is exactly
that case. Fix:

- **Fingerprint** = SHA-256 over the model name + every embedded string, in order.
- **The fingerprint is the cache filename** (`cache/bge-m3_<fp>.npy`): a different chunk list
  gets a different file, so a stale cache cannot be loaded, and the test (corpus only) and the
  service (corpus + uploads) don't overwrite each other.
- Written to a temporary name, then renamed (all-or-nothing).
- **LRU clean-up**: keep the 3 most recently used cache files. A deleted cache only costs a
  re-embed.
- The regression test uses `Pipeline(include_uploads=False)`: uploads cannot move the baseline.

### DOCX bug in `load_elements()`

The first upload (Bilag 8, DOCX) returned 422 "no text". Docling stores PDFs flat but **nests a
DOCX section's content inside its heading**; `load_elements()` recorded headings and never looked
inside them → 0 elements. Fix: walk the children of text nodes (3 lines). **Corpus unchanged**
(601 elements before and after); Bilag 8 → 17 elements.

Remaining: the W2 front-matter rule (drop tables before the first *numbered* heading) also drops
Bilag 8's form table, because the document has no numbered headings. Nothing answerable lost, but
the rule is tuned to this corpus's PDFs → revisit in W7.

### Environment notes

- Docling's first-run model download failed with `WinError 10013`: all HTTPS from terminal
  programs was refused. Cause: a page open in Chrome with security software. Not the router,
  NordVPN or Windows Firewall. The models are now cached; parsing needs no network.
- `requirements.txt`: Docling, torchvision, python-multipart and streamlit added; `doclang` pin
  was stale (0.7.3 → 0.10.1, upgraded when Docling was installed). `requirements-parsing.txt`
  kept as the record of the Colab environment that produced `data-parsed/`.
- A merged line in `.gitignore` (`query_wk1.pycache/`) meant `cache/` was tracked; fixed and
  untracked.

---

## 6. Reranker fallback

The plan said: fall back to local on a rate-limit error. But waiting for Cohere costs **≤ 6.5 s**
(the existing pacing) and the local fallback **10–13 s + ~2 GB + load time**. So pacing stays the
answer to the rate limit; the fallback is for **real failures** — Cohere down, no network, expired
key or quota, or a 429 when two processes share the key (pacing coordinates calls within one
process only).

- `rerank_with_fallback()`: any error → warning in the log → local reranker. Returns the result
  *and* which reranker produced it (a local variable per request, so concurrent requests can't
  overwrite each other's report).
- Local reranker loaded on first failure only.
- **Which reranker answered: both logs and response** (`reranker` field in `/query` and the
  stream's `done` event; shown in the Streamlit footer).
- The regression test asserts `CohereReranker` answered — a fallback during a test run would test
  a different system against the hosted baseline.
- Unit tests with fake rerankers (milliseconds, no models, no API). Verified end to end with a
  broken Cohere key.

Forced fallback, first request (one run): **retrieval 18.24 s · first word 21.06 s · total
24.16 s** — against ~0.6 / ~1.5 / ~2–7 s hosted. Retrieval includes the one-off load of the local
model on top of the 10–13 s CPU rerank (W3 §9); later fallback requests should drop to the
rerank time alone (not measured). The fallback keeps the service *correct*, not *usable*: ~20 s
before the first word.

---

## 7. Deployment topology

browser → Streamlit → (HTTP, SSE) → FastAPI [BGE-M3, chunks + vectors, Docling and local
reranker loaded lazily] → disk; FastAPI → Cohere, OpenAI.

For W8:
- **Two containers**: Streamlit (small) and the API (PyTorch, model files; use the CPU-only torch
  build — torch is still unpinned).
- **A mounted volume** for `data-uploaded/` and `cache/`, or every restart forgets uploads and
  re-embeds.
- **Keys as environment variables**, not in the image. `RAG_API` points Streamlit at the API.

**Where document text leaves the machine**: per question, the question + 10 candidate chunks to
Cohere, then the question + 5 chunks to OpenAI. Uploaded documents never leave whole, but their
chunks do once retrieved. Fine for a public tender; a client decision otherwise. The local
reranker is the start of a "nothing leaves" mode — generation would still need a local model.

---

## Open questions from the plan — answered

| Question | Answer |
|---|---|
| NumpyStore or Chroma? | Neither: exact `dense_search` on the cache (§0) |
| Does Docling fit in 16 GB? | Yes, 2.0 GB peak → option B (§5) |
| Where does time-to-first-token go? | ~0.6 s retrieval, the rest is OpenAI, 0.8–5 s and variable (§3) |
| How to report which reranker answered? | Both: response field and log warning (§6) |

## Carried forward

| Finding | Lands in |
|---|---|
| Regression test pins W3 §9; every change is checked against it | all weeks |
| Local Docling parse repairs hyphenation and reading order; not yet adopted | W7 re-parse + re-baseline |
| Front-matter table rule tuned to corpus PDFs (drops Bilag 8 form table) | W7 |
| `reorder_for_context()` wired in, still unmeasured | W6 |
| Time to first word varies 0.8–5 s on identical questions; `reasoning_effort` untried | W6 latency measurement |
| Parsing inside the request (1–40 s); background job is the production pattern | W8 / production |
| torch unpinned; CPU-only build for the container | W8 Docker |
| Uploads and cache need a persistent volume | W8 |
| Document text leaves to Cohere and OpenAI | W8 write-up; client PoC decision |
| Pacing is per process; two processes can exceed the shared key's limit | note |
| Count-only cache checks miss same-count changes — fingerprint content | method |
| pytest collects `*_test.py` and `test_*.py` everywhere — set `testpaths` | method |

## End-of-week checklist

- [x] `src/pipeline.py` with one `retrieve()`; regression test reproduces W3 §9 ranks
- [x] `query.py` uses the pipeline; `reorder_for_context()` wired in
- [x] FastAPI `/health`, `/query` with pydantic schemas; models loaded at startup
- [x] `/query/stream` via SSE; time to first token measured
- [x] Streamlit page calling the API over HTTP, showing sources
- [x] Ingest endpoint, with the parsing decision recorded (option B)
- [x] Fallback to the local reranker (for failures; rate limit handled by pacing)
- [x] Deployment topology sketch
- [x] `notes/week4-findings.md` written
- [ ] Repo pushed
