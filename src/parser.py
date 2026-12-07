"""Docling conversion with the corpus settings, in one place.

Docling is imported only when a Parser is created, so the pipeline, CLI and tests
never load it unless something is actually parsed."""
import json
import os
from pathlib import Path

ALLOWED = {".pdf", ".docx"}


class Parser:
    def __init__(self):
        from docling.datamodel.base_models import InputFormat
        from docling.datamodel.pipeline_options import PdfPipelineOptions
        from docling.document_converter import DocumentConverter, PdfFormatOption

        opts = PdfPipelineOptions()
        opts.do_table_structure = True      # as the committed corpus (W2)
        opts.do_ocr = False                 # scanned PDFs yield no text and are rejected upstream
        self.converter = DocumentConverter(
            format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=opts)})

    def to_json(self, src, out):
        """Parse `src` and write Docling JSON to `out` (temporary name first, then rename)."""
        doc = self.converter.convert(Path(src)).document
        out = Path(out)
        out.parent.mkdir(parents=True, exist_ok=True)
        tmp = out.with_name(out.name + ".tmp")
        tmp.write_text(json.dumps(doc.export_to_dict(), ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, out)
