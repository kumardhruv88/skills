# Open embedding model shortlist (checked 2026-12-19)

Licence, dimension and max input come from each model's Hugging Face model card and `config.json`; the
input-format column quotes the card's usage example. Re-check the card before you adopt a model: cards,
recommended prompts and library requirements change. Quality numbers are deliberately left out: measure on
your data with `scripts/embed_eval.py`.

| Model | Licence | Dim | Max input (tokens) | Languages | Query / document input |
|---|---|---|---|---|---|
| `BAAI/bge-m3` | MIT | 1024 | 8192 | 100+ | No instruction needed. Also produces sparse (lexical) and multi-vector (ColBERT-style) outputs through FlagEmbedding |
| `intfloat/multilingual-e5-large` | MIT | 1024 | 512 | ~100 (XLM-R base; card warns low-resource languages may degrade) | `query: ` on queries, `passage: ` on documents; required, even for non-English text |
| `intfloat/multilingual-e5-large-instruct` | MIT | 1024 | 512 | as above | Queries: `Instruct: {task description}\nQuery: {query}`; documents: no instruction |
| `Alibaba-NLP/gte-multilingual-base` | Apache-2.0 | 768 (elastic 128-768) | 8192 | 70+ | See card; older `transformers` versions needed `trust_remote_code=True` |
| `Snowflake/snowflake-arctic-embed-m-v2.0` | Apache-2.0 | 768 (MRL to 256) | 8192 | Multilingual | `query: ` on queries (`prompt_name="query"`), none on documents |
| `Snowflake/snowflake-arctic-embed-l-v2.0` | Apache-2.0 | 1024 (MRL to 256) | 8192 | Multilingual | `query: ` on queries (`prompt_name="query"`), none on documents |
| `Qwen/Qwen3-Embedding-0.6B` | Apache-2.0 | up to 1024 (MRL, 32-1024) | 32K | 100+ (incl. programming languages) | Queries: `Instruct: {task}\nQuery:{query}` (`prompt_name="query"`); documents: none. Card reports instructions usually add 1-5%. 4B (2560-d) and 8B (4096-d) siblings exist |
| `nomic-ai/nomic-embed-text-v1.5` | Apache-2.0 | 768 (MRL: 512, 256, 128, 64) | 8192 | English | `search_query: ` / `search_document: ` prefixes; older library versions needed `trust_remote_code=True` |
| `BAAI/bge-small-en-v1.5` | MIT | 384 | 512 | English | Optional query instruction `Represent this sentence for searching relevant passages: ` |
| `sentence-transformers/all-MiniLM-L6-v2` | Apache-2.0 | 384 | Truncates input beyond 256 word pieces | English | None. A fast baseline; not a multilingual or long-document model |

Notes
- "Max input" is what the model was built for; chunks longer than it are truncated without an error. Check
  `model.max_seq_length` in sentence-transformers, which may be set lower than the architecture allows.
- MRL = Matryoshka Representation Learning: the leading dimensions carry most information, so vectors can be
  truncated (then re-normalised). Truncating a model **not** trained with MRL loses much more quality.
- Snowflake's card states the MRL target is 256 dimensions; its 128-byte figure combines that with 4-bit
  quantisation.
- Local runtimes: sentence-transformers (Apache-2.0) runs all of the above; Ollama (MIT) serves embedding
  models such as `bge-m3`, `nomic-embed-text`, `qwen3-embedding`, `snowflake-arctic-embed2` and `all-minilm`
  through `POST /api/embed`; llama.cpp (MIT) serves GGUF embedding models with `llama-server --embedding`
  (`/embedding`, OpenAI-compatible `/v1/embeddings`). Check that the runtime applies the same pooling and the
  same prefixes as the reference implementation: compare a few vectors against sentence-transformers.

Sources: the model cards at `https://huggingface.co/<model id>`; Ollama library pages at
`https://ollama.com/library/<name>` and API docs in the ollama/ollama repository (`docs/api.md`); llama.cpp
server README (`tools/server/README.md`).
