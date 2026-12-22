# Curriculum Intelligence System

CIS analyses an uploaded university curriculum using eight LLM-powered roles, parallel evidence gathering, deterministic scoring, and an automatic review/revision loop. Recommendations remain drafts until faculty approves them.

## Workflow

```mermaid
flowchart LR
    Plan[Coordinator: plan] --> Mapping[Curriculum mapping]
    Mapping --> Industry[Industry skills]
    Mapping --> Academic[Academic benchmarking]
    Mapping --> Prerequisites[Prerequisites and sequencing]
    Industry --> Gaps[Merge and score gaps]
    Academic --> Gaps
    Prerequisites --> Gaps
    Gaps --> Recommendations[Tailored recommendations]
    Recommendations --> Quality[Independent quality review]
    Quality -->|Revise within budget| Recommendations
    Quality -->|Pass| Drafts[Persist drafts for faculty]
    Quality -->|Budget exhausted| Failed[Record failure and feedback]
```

`backend/app/orchestration/autonomous.py` constructs and invokes a real LangGraph `StateGraph`. Three specialist branches execute concurrently and the gap node waits for all three. The coordinator chooses investigation focus and search terms. Specialists can autonomously select permitted read-only tools and use their observations before producing validated outputs.

Agents communicate through typed graph state and JSON contracts (`agents/contracts.py`). They share an evidence registry containing IDs, source types, dates, content and available URLs. Outputs referencing unknown evidence or courses are rejected. This checks reference integrity, not factual truth; model review and human review remain necessary.

The final reviewer can request revisions automatically. Agent steps, provider retries, concurrency, total analysis time and review iterations are bounded. Invalid responses and failed requests produce visible failures rather than fabricated results. Old fixed recommendation templates and the Agentic AI Studio have been removed.

## Data and tools

- Curriculum ingestion: PDF, DOCX, XLSX and CSV parsing into courses, topics and outcomes. Extraction remains a document-parser stage; faculty can correct the structure before analysis.
- `get_curriculum`: the selected version only.
- `get_industry_snapshot`: stored skill evidence, explicitly labelled as stored and not independently verified.
- `search_industry_jobs`: live Adzuna results when configured; otherwise an explicit unavailable result.
- `search_academic_standards`: stored academic reference records. Seeded citations are not presented as independently verified references.
- `search_web`: optional Tavily search excerpts with source URLs.
- Gap score: `importance * (1 - coverage)`, with both inputs in `[0, 1]`. Critical >= .70, high >= .45, medium >= .25, low < .25. LLMs estimate importance/coverage; Python calculates the final score.
- Recommendations: generated from actual run gaps, with validated links and evidence references. Existing faculty decisions are preserved; use a new curriculum version for reanalysis after review.

Industry and academic pages show saved agent findings. The control room polls authenticated execution endpoints and renders actual agent status, durations, failures and tool events. The backend also broadcasts events to authenticated WebSocket clients at `/ws/executions/{id}?token=ACCESS_TOKEN`.

## Local setup

Python 3.11+ and Node 18+ are required.

```powershell
pip install -r backend/requirements.txt
npm.cmd --prefix frontend install
Copy-Item .env.example .env  # Only when you do not already have .env
```

Configure the project-root `.env`, which is loaded regardless of the backend working directory:

```dotenv
LLM_PROVIDER=gemini
LLM_API_KEY=your-provider-key
LLM_MODEL=your-available-model-id
LLM_MAX_CONCURRENCY=3
LLM_TIMEOUT_SECONDS=90
LLM_MAX_RETRIES=2
AGENT_MAX_STEPS=6
AGENT_MAX_REVISIONS=2
ANALYSIS_TIMEOUT_SECONDS=1200
```

Supported transports: Gemini `generateContent`, OpenAI Chat Completions, Claude Messages, and a local OpenAI-compatible service. Set `LLM_PROVIDER=local` and `LLM_BASE_URL=http://localhost:PORT/v1` for local models. Models must support JSON output; provider/model availability must be checked against your account. No credentials or response-body error details are written to execution logs.

Optional: configure `ADZUNA_APP_ID` and `ADZUNA_APP_KEY` for live jobs, and `WEB_SEARCH_PROVIDER=tavily` plus `WEB_SEARCH_API_KEY` for external research. Without those integrations, agents report evidence limitations and can use stored references.

```powershell
$env:PYTHONPATH="backend;."
python scripts/seed_db.py
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
# In another terminal:
npm.cmd --prefix frontend run dev
```

Open `http://localhost:5173`, sign in, select/upload a curriculum, inspect extracted structure, then run analysis in the control room. Only the frontend and backend are required for this workflow. The old optional `mcp_server/` and `openclaw/` demonstration services are not used by the autonomous pipeline and should not be mistaken for production agent infrastructure.

## Persistence and restart behavior

Agent runs, tool invocations, execution events, and application-level checkpoints are stored in SQLAlchemy tables. Final gaps, benchmark results, recommendations and the completion checkpoint are committed together. Failed runs retain previous persisted results.

Run **one API worker** with this implementation. On restart, pending analyses are recovered once from a saved analysis/review checkpoint, or replayed from the beginning if no reusable checkpoint exists. Recovery can repeat model calls and incur additional usage. Repeated interruption is marked failed to prevent an endless restart loop. Multi-process/distributed workers require a durable queue and cross-process lease management; they are not implemented here. Checkpoints are application-managed, not a LangGraph database checkpointer.

## Validation

```powershell
python -m pytest tests -q
npm.cmd --prefix frontend run build
```

Tests use temporary databases and report folders. Workflow tests replace only the model boundary and exercise real LangGraph concurrency, evidence tools, automatic revisions, failures, persistence and preservation of faculty decisions. Provider tests use mocked HTTP transports. Passing these tests does not establish that a particular live model/key is available; a configured live run is still required.

Provider/graph references: [LangGraph join edges](https://reference.langchain.com/python/langgraph/graph/state/StateGraph/add_edge), [Gemini structured output](https://ai.google.dev/gemini-api/docs/structured-output), [OpenAI Chat API](https://platform.openai.com/docs/api-reference/chat/create), [Claude Messages API](https://platform.claude.com/docs/en/api/messages).
