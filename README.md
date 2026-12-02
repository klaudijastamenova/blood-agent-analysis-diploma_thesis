# Blood Agent — Local OCR, Anonymization and MCP for Lab Reports

> An extension of the team project [nikolasarafimov/blood-agent-analysis](https://github.com/nikolasarafimov/blood-agent-analysis), created for a bachelor's thesis.

Processing pipeline for laboratory reports (PDF/images):
**OCR → anonymization → JSON structuring → LOINC validation**, with results exposed via an **MCP server**.

OCR and anonymization run **locally** as standalone services (no external API needed up to the anonymized text).
Only the JSON structuring and LOINC validation steps call an external LLM.

## Architecture

| Service | Port | Description |
|---|---|---|
| `ui` | 3000 | React + MUI web interface (served by nginx) |
| `api` | 8000 | FastAPI orchestrator (Swagger at `/docs`) |
| `blood-agent-extract` | 8002 | OCR service (PaddleOCR, Cyrillic PP-OCRv5) |
| `blood-agent-anonymize` | 8003 | Anonymization (GLiNER + regex rules) |
| `blood-agent-mcp` | 8004 | MCP server (streamable HTTP, `/mcp`) |
| `minio` | 9000 / 9090 | Object storage (buckets `bronze`, `silver`) |

SQLite (`/data/bronze.sqlite3`) stores document metadata and edited table rows.

## Processing pipeline

1. Upload document (max 20 MB, up to 5 files in the UI)
2. Extract text (Extract service) → stored in `bronze` (status `extracted`)
3. Anonymize (Anonymize service) → stored in `silver` (status `anonymized`)
4. Structure into JSON (external LLM) → status `json_serialized`
5. Validate/enrich with LOINC codes (external LLM) → status `loinc_validated`

Without an LLM key, the pipeline stops at `anonymized`; review and editing remain available.

## MCP tools

Read-only access to the `silver` bucket and the database:

- `list_processed_documents` — documents with status and last update
- `get_anonymized_text` — anonymized text (manual edits take precedence)
- `get_lab_results` — structured JSON results, if generated

Endpoint: `http://localhost:8004/mcp` (e.g. test with MCP Inspector).

## Run locally

Requirements: Docker + Docker Compose.

1. (Optional) create a `.env` file for the LLM steps:
   ```
   OPENAI_API_KEY=...
   ```
   The model is configured via `MODEL_PROVIDER` / `MODEL_NAME` in `docker-compose.yml`
   (default: `openai` / `gpt-4o`; any OpenAI-compatible server also works).
2. Start everything:
   ```bash
   docker compose up --build
   ```
3. Open:
   - UI: http://localhost:3000
   - API docs: http://localhost:8000/docs

The first request is slower because the local models are downloaded and loaded on first use.

## Repository structure

- `blood-agent-ui/` — React UI
- `blood-agent-api/` — FastAPI orchestrator
- `blood-agent/` — LLM steps, LOINC validation, SQLite layer
- `blood-agent-extract/` — OCR service
- `blood-agent-anonymize/` — anonymization service
- `blood-agent-mcp/` — MCP server

## Team

Developed collaboratively by Klaudija Stamenova, Nikola Sarafimov, Magdalena Trajkova, Marija Cvetanovska and Simeon Minoski.

## Disclaimer

For academic and research purposes only; not a medical device. Anonymization replaces direct identifiers
with tags and does not guarantee legal anonymity. Outputs of language models may be inaccurate and
must be reviewed before any real-world use.
