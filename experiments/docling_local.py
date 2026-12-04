"""Week 4 step 5: does Docling fit on the 16 GB machine, and does a local parse
reproduce the committed Colab output?
Run from the repo root:  python -m experiments.docling_local"""
import json
import time
from pathlib import Path

import psutil
from docling.datamodel.base_models import InputFormat
from docling.datamodel.pipeline_options import PdfPipelineOptions
from docling.document_converter import DocumentConverter, PdfFormatOption

from src.parse_docling import load_elements

GB = 1e9
OUT = Path("scratch/parsed-local")
REF = Path("data-parsed")
proc = psutil.Process()


def peak_gb():
    """Highest memory this process has used so far (Windows: peak working set)."""
    m = proc.memory_info()
    return getattr(m, "peak_wset", m.rss) / GB


OUT.mkdir(parents=True, exist_ok=True)

# Only the files that make up the committed corpus; data/ also holds files never parsed
# (Bilag 8 .DOCX, Referenceliste .CSV), which would make the comparison meaningless.
corpus = {p.stem for p in REF.glob("*.json")}
files = sorted(p for p in Path("data").iterdir() if p.stem in corpus)
skipped = sorted(p.name for p in Path("data").iterdir()
                 if p.stem not in corpus and p.name != ".gitkeep")
print(f"{len(files)} files in the committed corpus. Not parsed: {', '.join(skipped) or 'none'}")
print(f"Free RAM at start: {psutil.virtual_memory().available / GB:.1f} GB\n")

opts = PdfPipelineOptions()
opts.do_table_structure = True      # as in the committed Colab parse (W2)
opts.do_ocr = False                 # every document has a text layer (W1 §2)
converter = DocumentConverter(
    format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=opts)})

print(f"{'document':<52}{'sec':>7}{'peak GB':>9}{'elements local/Colab':>22}{'same':>7}")
for f in files:
    t = time.perf_counter()
    doc = converter.convert(f).document
    secs = time.perf_counter() - t

    out = OUT / f"{f.stem}.json"
    out.write_text(json.dumps(doc.export_to_dict(), ensure_ascii=False), encoding="utf-8")

    local = [e["text"] for e in load_elements(out)]
    ref = [e["text"] for e in load_elements(REF / f"{f.stem}.json")]
    print(f"{f.stem[:50]:<52}{secs:>7.1f}{peak_gb():>9.2f}"
          f"{f'{len(local)}/{len(ref)}':>22}{str(local == ref):>7}", flush=True)

from src.ingest import build_chunks
n = len(build_chunks(parsed_dir=str(OUT), model_key="e5-small"))
print(f"\nChunks from local parse: {n}   (committed parse: 113)")
