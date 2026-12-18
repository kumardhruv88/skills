# Chunking strategies in detail

A chunk is the unit the retriever scores and the generator reads. It must be (a) small enough to match a
specific question and fit the embedding model's input, and (b) large and self-contained enough to answer it.
Every strategy below trades those two.

## Size and overlap

| Content | Starting target (tokens) | Overlap | Why |
|---|---|---|---|
| FAQ, short policies, API reference | 100-300 | 0-10% | One question per section; overlap adds duplicates |
| Manuals, wikis, contracts | 300-500 | 10-15% | Answers span a paragraph or two |
| Long-form prose, transcripts | 400-800 | 10-20% | Topics drift slowly; fewer, richer chunks |
| Code | One function/class per chunk | 0 | Split on syntax, not on token counts |

Rules:
- Stay under the embedding model's max input (often 512 tokens for older models, 8k+ for newer ones). Text
  beyond it is truncated without an error.
- Overlap at **sentence** boundaries, inside a section only. Overlap across headings mixes topics.
- More overlap raises index size and near-duplicate results; it is not free recall.
- Re-tune after changing the embedding model: a long-context model may favour bigger chunks.

## Strategies

**Fixed tokens with overlap.** Slide a window of N tokens with M overlap. Simple, predictable sizes, and the
right baseline for text with no structure. Snap window ends to sentence boundaries or it will cut words,
numbers and tables.

**Recursive by structure.** Split on the largest structural unit that fits: section → paragraph → sentence →
word. Keeps meaning together and is the default for documents with headings. `chunk_audit.py chunk`
implements it for Markdown; Docling's `HybridChunker` does the same on Docling documents, using a real
tokenizer.

**Heading/section-aware.** One chunk per section, splitting only when a section is too long. Best when the
document's own sections already answer one question each (FAQs, reference pages). Merge tiny sections with
their parent rather than indexing a heading with one line under it.

**Semantic.** Embed consecutive sentences and split where similarity drops below a threshold. Helps on long,
unstructured text with topic changes; on structured documents it usually rediscovers the headings at extra
cost. Adopt it only if the golden set shows a gain over recursive chunking.

**Parent-child (small-to-big).** Index small child chunks (sentences or ~100 tokens) for precise matching,
store a pointer to the parent (section or ~1,000 tokens), and give the parent to the LLM. Deduplicate parents
when several children hit the same one. Good for long technical documents where the match is a detail but
the answer needs the surrounding procedure.

**Propositions / LLM-rewritten chunks.** An LLM rewrites text into standalone statements. Expensive, can
introduce errors, and the indexed text is no longer verbatim source: keep the original for citations and
evaluate faithfulness.

## Tables
- Small table: one chunk, header included, plus a one-line caption or the section heading.
- Large table: split by rows; repeat the header row (and separator) in every piece. `chunk_audit.py audit`
  reports `broken_table` when a run of pipe rows has no header separator.
- Wide numeric tables: also index a row-wise text rendering ("Family membership: annual fee 260 pounds,
  4 guest passes") because embeddings match sentences better than grid cells.
- Spreadsheets: treat each sheet as a table with its sheet name in the section path.

## Code
- Never split inside a fenced block (`split_code_block` in the audit). Split source files by function or class
  with the file path and symbol name in the header.

## Metadata schema (per chunk)

| Field | Purpose |
|---|---|
| `id` | Chunk id, e.g. `doc_id#0007`; changes on re-chunk, so do not use as an eval label |
| `doc_id`, `source_version` | Stable document identity and version from the source system |
| `section_path` | Heading trail, for contextual headers and citations |
| `page` (PDFs), `start_line`/`end_line` (text) | Citations and debugging |
| `chunk_index` | Order within the document; neighbour expansion |
| `tenant_id`, `acl_principals` | Permission filtering at query time ([rag-access-control](../../rag-access-control/SKILL.md)) |
| `lang` | Per-language evaluation and routing for multilingual corpora |
| `context_header` | Text prepended at embedding time |

## Contextual headers
Prepend `Title > Section > Subsection` to the text you embed (not necessarily to the text you display). An
optional LLM-written sentence situating the chunk in its document helps further, at one LLM call per chunk;
cache it per document version. Measure both variants on the golden set.

## Extraction artefacts to fix before chunking
- Hyphenation across line breaks (`commit-\ntee`): join when the parts form a dictionary word.
- Page headers/footers (`Club Handbook - Page 3 of 12`): detect lines repeated on most pages and drop them.
- Ligatures (`ﬁ`, `ﬂ`): Unicode NFKC normalisation expands them. Mojibake (`â€™`): fix the decoding step
  (the text was UTF-8 read as Latin-1/cp1252); do not patch characters one by one.
- Control characters and soft hyphens from PDFs: strip them.
- Multi-column pages read across columns: switch to a layout-aware parser.
