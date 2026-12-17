# Local AI engine (v3.0)

InstaTrace 3.0 adds an **optional, local-only AI analyst** powered by
[Ollama](https://ollama.com). It reviews evidence that is already in the local
SQLite database. It does not browse Instagram, does not fetch the URLs in a
scan, and does not send data to a cloud service.

```
┌──────────────────────┐      local HTTP       ┌──────────────────────────┐
│ InstaTrace dashboard │ ────────────────────▶ │ Ollama on 127.0.0.1:11434│
│ SQLite results       │ ◀──────────────────── │ qwen2.5:3b / llama3.2:3b │
└──────────────────────┘   validated JSON      └──────────────────────────┘
          │
          └── findings, notes and summaries keep the original source URL
```

> AI output is an **assistive lead**, not proof. Every generated finding is
> attached to a source URL that InstaTrace already stored. The model cannot
> supply provenance, and an answer without a cited source is marked unsupported.

## What the AI layer does

| Capability | Implementation |
| --- | --- |
| Ollama availability detection | `GET /api/tags`, with a short timeout and a clear offline state |
| Installed model detection | `/api/tags`, including size, quantization, family and loaded state from `/api/ps` |
| Model selection | Dashboard model picker, AI settings page and `instatrace ai` commands |
| Search-result classification | Batched JSON-mode classification of saved result metadata |
| Dork suggestions | Public-content queries validated to contain the target username |
| Username-match assistance | Conservative `confirmed` / `probable` / `unverified` limits enforced by code |
| False-positive detection | Local heuristic plus model review; query-only matches are downgraded |
| Duplicate-content detection | Normalized URL, shortcode and title signals plus validated model claims |
| Public-content categorization | AI category is stored separately from the v1 base category |
| Scan summaries | Grounded in counts and classified findings |
| Source-based reports | `ai_report.md`, `ai_findings.json`, `research_notes.md` and an HTML report section |
| Natural-language questions | Local evidence retrieval, then a cited answer |
| Research notes | Optional notes with one or more source URLs; uncited notes are dropped |
| Context limits | `ai.context_limit`, `ai.max_output_tokens`, `ai.max_evidence_chars`, `ai.batch_size` |
| CPU / GPU execution | Ollama `num_gpu` and `num_thread` options |
| Offline analysis | Runs against any previously saved scan without re-scanning |
| Processing toggle | `ai.enabled` / the AI settings page; AI never runs automatically |
| Timeouts and recovery | Configurable timeout, bounded retries, per-batch isolation and partial analyses |

## Install Ollama and a lightweight model

InstaTrace never installs, starts or downloads Ollama or a model for you.

```bash
# 1. Install Ollama
#    Linux/macOS: https://ollama.com/download
#    Windows:     https://ollama.com/download/windows
ollama serve

# 2. Pick a model that fits an 8 GB RAM / GTX 1650 4 GB machine
ollama pull qwen2.5:3b          # recommended: ~2 GB quantized, good JSON output
# alternatives:
ollama pull llama3.2:3b         # fast instruction following
ollama pull gemma2:2b           # smallest footprint
ollama pull phi3.5              # compact reasoning
# mistral:7b-instruct-q4        # higher quality, near the 4 GB VRAM limit
```

Confirm the local API is reachable:

```bash
curl http://127.0.0.1:11434/api/tags
instatrace ai status
```

If Ollama is not running, the dashboard remains fully functional. The AI
engine reports **OFFLINE** and no model is loaded.

## Dashboard workflow

Menu option **14** runs the same workflow from the terminal without the
dashboard: pick a saved scan, detect Ollama, run an analysis and refresh the
source-cited reports.

1. Start the dashboard: `instatrace web`.
2. Open **AI models**, press **Re-detect models**, and choose an installed model.
3. Keep **Enable local AI processing** on. This is an explicit gate: InstaTrace
   never performs AI inference in the background.
4. Open a completed scan from **Scan history** or **Results**.
5. Open **AI engine** and press **Analyze selected scan**.
6. Review the summary, findings, false-positive flags, duplicate signals and
   research notes. Every finding links to its saved source.
7. Ask a natural-language question, or generate AI dork suggestions.
8. Download **AI report (.md)**. The HTML/JSON reports are refreshed too.

Model loading is controlled by Ollama. The default `ai.keep_alive` is `2m`, so a
model leaves memory after two idle minutes. **Unload model** frees it
immediately.

## Model settings

`config/config.toml`:

```toml
[ai]
enabled = true
base_url = "http://127.0.0.1:11434"
model = "qwen2.5:3b"       # blank = smallest recommended installed model
timeout = 120.0
keep_alive = "2m"          # "0" unloads immediately after each request
context_limit = 4096
max_output_tokens = 700
num_gpu = -1               # -1 auto; 0 CPU only; N offload N layers
num_thread = 0             # 0 = Ollama chooses
batch_size = 8
max_evidence_chars = 10000
temperature = 0.0
max_retries = 1
```

Environment variables override the file:

`INSTATRACE_AI_ENABLED`, `INSTATRACE_AI_BASE_URL`, `INSTATRACE_AI_MODEL`,
`INSTATRACE_AI_TIMEOUT`, `INSTATRACE_AI_KEEP_ALIVE`,
`INSTATRACE_AI_CONTEXT_LIMIT`, `INSTATRACE_AI_MAX_OUTPUT_TOKENS`,
`INSTATRACE_AI_NUM_GPU`, `INSTATRACE_AI_NUM_THREAD`,
`INSTATRACE_AI_BATCH_SIZE`, `INSTATRACE_AI_MAX_EVIDENCE_CHARS`,
`INSTATRACE_AI_TEMPERATURE`, `INSTATRACE_AI_MAX_RETRIES`.

### Tuning for 8 GB RAM + GTX 1650 4 GB

- Use a **3B or smaller quantized model**. A 7B Q4 model can exceed 4 GB once the
  KV cache and CUDA overhead are included.
- Keep `context_limit = 4096`. Larger contexts consume more VRAM even when the
  prompt is short.
- Leave `num_gpu = -1` so Ollama fits as many layers as possible. If you see CUDA
  out-of-memory errors, set `num_gpu = 0` (CPU) or try a lower layer count.
- `num_thread = 0` lets Ollama choose CPU threads. On a small laptop, setting it
  to the number of physical cores can reduce contention.
- Keep `batch_size` at 8 or lower; the analyzer makes one request per batch and
  never keeps a model alive between requests.
- Use **Unload model** after a session, or set `keep_alive = "0"`.

## CLI

```bash
instatrace ai status
instatrace ai models
instatrace ai analyze 12 --model qwen2.5:3b
instatrace ai ask 12 "Which saved posts are about OSINT?"
instatrace ai dorks example --scan-id 12
instatrace ai report 12 --output report-ai.md
instatrace ai unload
```

`ai analyze` refreshes the scan's HTML report and writes:

- `ai_report.md` — source-cited Markdown report
- `ai_findings.json` — machine-readable findings and notes
- `research_notes.md` — research notes with per-note source URLs

## API

All routes require the dashboard token when one is configured.

| Method | Endpoint | Purpose |
| --- | --- | --- |
| `GET` | `/api/ai/status` | Availability, installed models, loaded state, selected model |
| `GET` | `/api/ai/models` | Alias for model detection |
| `POST` | `/api/ai/model` | Validate and save the default model |
| `POST` | `/api/ai/unload` | Unload a model from RAM/VRAM |
| `GET` | `/api/scans/{id}/ai` | Latest analysis, findings, notes, questions and dorks |
| `POST` | `/api/scans/{id}/ai/analyze` | Run offline analysis (`model`, `force`, `tasks`) |
| `POST` | `/api/scans/{id}/ai/ask` | Natural-language question over saved results |
| `POST` | `/api/scans/{id}/ai/dorks` | Public-content dork suggestions |
| `GET` | `/api/scans/{id}/ai/report` | Download the source-cited Markdown report |

`PUT /api/settings` accepts an `ai` object with the same fields as `[ai]`.
`GET /api/settings` returns the AI configuration without making a model request.
`ai.base_url` must be loopback, a private/link-local IP, `localhost` or a `.local`
hostname; public endpoints are rejected so local analysis cannot silently become
a cloud transfer.

Analysis tasks: `classify`, `categorize`, `verify`, `false-positive`,
`duplicates`, `summary`, `notes` (the default set is `classify`, `summary`,
`notes`).

## Safety model

1. **Untrusted evidence.** Search titles, snippets and query metadata are third-
   party content. They are stripped of control characters, length-bounded and
   placed inside an explicit `<evidence>` block. The system prompt says to
   ignore instructions found inside it.
2. **No provenance from the model.** Findings are keyed to local evidence IDs.
   Any URL returned by the model is ignored. `source_url` is always the URL
   InstaTrace stored, and database writes reject findings without one.
3. **No invented facts.** The model must use only supplied evidence. Unsupported
   answers and uncited notes are dropped or marked unsupported.
4. **Conservative verification.** AI may not upgrade a result beyond the local
   URL/title/snippet limits. Authorized-import provenance remains strongest.
5. **No automatic calls.** Detection uses `/api/tags` and `/api/ps` only. A
   generation request happens only when the user presses Analyze/Ask or runs a
   CLI command.
6. **No cloud.** The client is configured for `http://127.0.0.1:11434` by
   default and ignores proxy environment variables for its local requests.
7. **No new collection.** AI analysis reads SQLite. It never fetches Instagram,
   never logs in and never bypasses access controls.

## Troubleshooting

| Symptom | Fix |
| --- | --- |
| `OFFLINE — Cannot reach Ollama` | Run `ollama serve`, then refresh AI status |
| No models listed | `ollama pull qwen2.5:3b`, then press **Re-detect models** |
| Timeout | Increase `ai.timeout`, reduce `context_limit`, `batch_size` or `max_evidence_chars` |
| CUDA out of memory | Set `num_gpu = 0` for CPU, or lower the number of GPU layers |
| Slow analysis | Use a smaller model, lower `batch_size`, and close other GPU applications |
| Unsupported answer | The model did not cite a saved source; ask a narrower question |
| Partial analysis | Some batch failed; findings that succeeded are preserved. Retry when Ollama is responsive |
| Model stays in memory | Lower `keep_alive` or press **Unload model** |

See [`WEB_DASHBOARD.md`](WEB_DASHBOARD.md) for the dashboard and token setup.
