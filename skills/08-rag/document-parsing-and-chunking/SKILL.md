---
name: document-parsing-and-chunking
description: Choose a free document parser (Docling, Unstructured, pypdf, pdfplumber, PyMuPDF, Marker, MinerU, Tesseract OCR) and a chunking strategy (fixed tokens with overlap, recursive by structure, heading-aware, semantic, parent-child) for RAG ingestion, with metadata for citations and access control and contextual headers. Includes a stdlib script that audits chunk JSONL for mid-sentence cuts, orphan headings, split tables and code, duplicates, extraction artefacts, size outliers and missing metadata, and a reference structure-aware Markdown chunker. Use when building or debugging a RAG ingestion pipeline, picking a PDF/HTML/Office/OCR parser, choosing chunk size or overlap, when answers miss content that is in the documents, when retrieved chunks are cut mid-sentence or tables are broken, or when checking parser licences (AGPL, model-weight terms).
license: MIT
compatibility: Python 3.10+ (standard library only) for scripts/chunk_audit.py. Parsers are separate installs (pip install docling, pypdf, pdfplumber, unstructured; Tesseract via the OS package manager).
metadata:
  domain: 08-rag
  type: decision
  tier: bronze
  hardware: cpu
  tags: rag,chunking,document-parsing,pdf,ocr,ingestion,metadata,data
  requires: rag-golden-dataset
  verified: "2026-12-19"
  version: "0.1.0"
---

# Document Parsing and Chunking

Most "the model is wrong" RAG bugs start at ingestion: the parser dropped a table, OCR garbled a page, or the
chunker cut the answer in half and threw away the heading that gave it meaning. Retrieval cannot find what
ingestion broke. Pick the parser per document type, chunk along the document's structure, carry metadata,
then **audit the chunks and measure retrieval** before tuning anything downstream.

## When to use
- Building a RAG ingestion pipeline, or adding a new source type (scanned PDFs, slides, spreadsheets, HTML).
- Picking chunk size, overlap or strategy, or switching chunkers.
- Answers miss facts that are in the documents; retrieved chunks start or end mid-sentence; tables or code
  come back in fragments; the same boilerplate shows up in every result.
- Checking whether a parser's licence fits a commercial or closed-source product.

## When not to use
- Choosing the embedding model: [embedding-model-selection](../embedding-model-selection/SKILL.md).
- Building the evaluation set that tells you whether a chunking change helped:
  [rag-golden-dataset](../rag-golden-dataset/SKILL.md) (do this first; chunking without it is guessing).
- Permission filtering at query time: [rag-access-control](../rag-access-control/SKILL.md). This skill
  only makes sure ACL metadata is captured on every chunk.

## Inputs to gather first
1. A sample of 20-50 real documents per source type, including the ugliest ones (scans, multi-column, tables).
2. The embedding model's max input length in tokens (its model card) and the LLM context budget per answer.
3. Licence constraints: closed-source/commercial product? Network service? (AGPL and model-weight terms matter.)
4. The golden set from [rag-golden-dataset](../rag-golden-dataset/SKILL.md), with document-level ids.

## Procedure
1. **Pick the parser per document type** (licences checked 2026-12-19 against each project's repository):

   | Input | First choice (free) | Alternatives | Licence notes |
   |---|---|---|---|
   | Born-digital PDF, simple layout | pypdf (text) or pdfplumber (text + tables with coordinates) | PyMuPDF (fast, good layout) | pypdf BSD-3-Clause; pdfplumber MIT; **PyMuPDF AGPL-3.0**: shipping it in a closed-source product or network service brings AGPL obligations, so clear it with legal or use another parser |
   | Complex PDF (multi-column, tables, formulas), Office, HTML | Docling (layout model, tables, reading order; PDF, DOCX, PPTX, XLSX, HTML, images; exports Markdown/JSON) | Unstructured open-source library; Marker; MinerU | Docling MIT; Unstructured Apache-2.0; **Marker** code Apache-2.0 but model weights under a modified OpenRAIL-M licence (free for research, personal use and small startups, paid beyond); **MinerU** Apache-2.0 with added terms (separate licence above stated user/revenue thresholds, attribution for online services) |
   | Scanned PDFs and images | Docling with OCR enabled, or Tesseract (OCRmyPDF adds a text layer to PDFs) | MinerU, Marker | Tesseract Apache-2.0; OCRmyPDF MPL-2.0; install the language packs you need and check OCR quality per language |
   | HTML | Strip navigation, footers and cookie banners first; keep headings, lists, tables | Docling, Unstructured | Prefer the main-content region; boilerplate pollutes every chunk |

   Re-check licences (code **and** model weights) when you upgrade: projects change terms. Hosted parsing
   APIs are optional alternatives, never required.
2. **Convert to structured text, then look at it.** Export Markdown (or the parser's JSON) and read 5-10
   pages side by side with the source. Check reading order, tables, headings, page headers/footers, OCR
   errors, and ligatures (`ﬁ`). Fix extraction before chunking: no chunker repairs a broken parse.
3. **Choose the chunking strategy** (details and trade-offs: [references/chunking-strategies.md](references/chunking-strategies.md)):

   | Strategy | Use when | Watch out for |
   |---|---|---|
   | Recursive by structure (headings → paragraphs → sentences) | **Default** for docs with headings: manuals, policies, wikis | Tiny sections; very long sections need sentence splits |
   | Fixed tokens with overlap | Unstructured text (transcripts, OCR without layout), quick baseline | Cuts mid-sentence and mid-table unless snapped to sentence boundaries |
   | Heading/section-aware (one chunk per section, split if too long) | Short, well-titled sections (FAQs, API reference) | Very uneven sizes |
   | Semantic (split where adjacent-sentence embedding similarity drops) | Long unstructured prose with topic shifts | Costs an embedding pass; gains over structural chunking are often small: measure |
   | Parent-child / small-to-big | Precise matching but answers need surrounding context | Index small chunks, return the parent section; dedupe parents in the prompt |
   | Tables and code | Always | Keep a table whole, or split by rows **with the header repeated**; never split inside a fenced code block |

   Starting sizes: 200-500 tokens per chunk, overlap 10-15% at sentence boundaries, and always below the
   embedding model's max input length (text past it is silently truncated). Tune with the golden set, not by eye.
4. **Attach metadata to every chunk:** `doc_id` + `source_version` (stable, from the source system; the golden
   set labels documents, not chunks), `section_path` (heading trail), `page` (PDFs), `chunk_index`, and the ACL
   fields from [rag-access-control](../rag-access-control/SKILL.md) (`tenant_id`, `acl_principals`). A chunk
   without ACL metadata is not indexed.
5. **Add a contextual header** to the text you embed: document title and section path (e.g.
   `Club Handbook > Bookings and fees > Fee table`), optionally a one-sentence LLM-written summary of where the
   chunk sits in the document. Keep the raw chunk text for display and citations.
6. **Use the reference chunker as a free baseline** for Markdown/plain text (e.g. Docling's Markdown export):
   ```bash
   python scripts/chunk_audit.py chunk assets/handbook.example.md --doc-id club-handbook \
       --target-tokens 80 --overlap-tokens 20 \
       --meta-json '{"tenant_id": "club", "acl_principals": ["group:members"]}' --out chunks.jsonl
   ```
   It splits headings → paragraphs → sentences, keeps fenced code and tables intact (oversized tables are
   split by rows with the header repeated), overlaps whole sentences within a section only, and stores
   `section_path` and `context_header`. On the example it writes 13 chunks; the SQL block and the fee table
   stay whole. On Windows PowerShell 5.1, which strips the inner quotes, put the metadata in a JSON file and
   pass `--meta-file meta.json` instead.
7. **Audit the chunks** (yours or any framework's, exported as JSONL `{id, doc_id, text, metadata}`):
   ```bash
   python scripts/chunk_audit.py audit chunks.jsonl --target-tokens 80 \
       --require metadata.section_path,metadata.tenant_id,metadata.acl_principals
   python scripts/chunk_audit.py audit assets/chunks.bad.example.jsonl --target-tokens 80 \
       --require metadata.section_path,metadata.tenant_id,metadata.acl_principals   # exit 1
   ```
   The bad example (a naive fixed-size split of a PDF) shows every defect class: orphan and trailing headings,
   mid-sentence cuts, a table without its header row, a split code block, an exact and a near duplicate, a
   repeated page footer, hyphenation and ligature artefacts, control characters, a missing ACL and a duplicate
   id. Token counts are **approximate** (chars/4 and a word-piece heuristic); confirm limits with the model's
   tokenizer.
8. **Measure retrieval, then decide.** Index each candidate chunking, run the golden set, and compare
   recall@k / nDCG@10 per question type with
   [embedding-model-selection](../embedding-model-selection/SKILL.md)'s `embed_eval.py` (same model, different
   chunkings). Keep the change only if retrieval improves beyond the confidence interval.

## Verification
- `chunk_audit.py audit` exits 0 on the production chunks with the required metadata fields, and the issue
  rate is below the agreed limit (default 5%).
- No chunk exceeds the embedding model's max input length when counted with the model's real tokenizer.
- Spot check: 10 random chunks read as self-contained passages and their `section_path` matches the source.
- Golden-set retrieval (recall@k, nDCG@10) is reported for the chosen chunking against at least one baseline.

## Common mistakes
- Tuning chunk size by eye or by a blog post's number instead of golden-set retrieval.
- Chunks larger than the embedding model's input limit: the tail is silently truncated and never retrievable.
- Splitting tables row by row without the header, so "120 pounds" loses the column it belongs to.
- Dropping headings: "It is non-refundable" without "Session entry fees" is unanswerable.
- Page headers/footers and navigation repeated in every chunk, so all chunks look alike to the retriever.
- Using chunk ids as evaluation labels; they change at every re-chunk (label documents instead).
- Shipping PyMuPDF in a closed-source service, or Marker/MinerU weights commercially, without reading their terms.
- OCR run in the wrong language pack, then blaming the embedding model.

## Security notes
- Parsers process untrusted files: run ingestion in a sandbox or container with CPU, memory and time limits,
  keep parser libraries patched, and cap pages and file sizes (malformed PDFs and zip-bomb Office files exist).
- Documents can carry hidden instructions (white text, alt text, metadata, comments) that reach the model
  through retrieval: see [indirect-injection-defense](../../11-ai-security/indirect-injection-defense/SKILL.md).
- Capture ACLs at ingestion and refuse to index chunks without them
  ([rag-access-control](../rag-access-control/SKILL.md)); contextual summaries must not copy text from documents
  the reader cannot access.
- Redact secrets and personal data before indexing if the use case does not need them:
  [pii-and-secret-redaction](../../11-ai-security/pii-and-secret-redaction/SKILL.md).
- `chunk_audit.py` only reads the files you give it, never executes their content, and has no network access.

## References
- [references/chunking-strategies.md](references/chunking-strategies.md): strategies, sizes, overlap, parent-child, tables, metadata schema.
- Docling (MIT): https://github.com/docling-project/docling; chunking concepts (HierarchicalChunker, HybridChunker): https://docling-project.github.io/docling/concepts/chunking/
- Unstructured open-source library (Apache-2.0): https://github.com/Unstructured-IO/unstructured
- pypdf (BSD-3-Clause): https://github.com/py-pdf/pypdf; pdfplumber (MIT): https://github.com/jsvine/pdfplumber
- PyMuPDF (AGPL-3.0): https://github.com/pymupdf/PyMuPDF
- Marker (code Apache-2.0, weights modified OpenRAIL-M): https://github.com/datalab-to/marker
- MinerU (Apache-2.0 with additional terms): https://github.com/opendatalab/MinerU
- Tesseract (Apache-2.0): https://github.com/tesseract-ocr/tesseract; OCRmyPDF (MPL-2.0): https://github.com/ocrmypdf/OCRmyPDF
- Anthropic (2024), *Introducing Contextual Retrieval* (contextual chunk headers).
