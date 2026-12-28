# Shramii Assignment — Voice AI Agent

A small AI agent system that calls customers to confirm tomorrow's home
appliance repair visits, collects details, and builds the technician
schedule. Mock data only: **10 visits, 3 technicians, waiting list of 4**.
Calls are simulated as text (keypad + free text), as allowed by the assignment.

## Setup and run

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate   |   Mac/Linux: source .venv/bin/activate
pip install -r requirements.txt
uvicorn backend.main:app --reload
```

Open http://127.0.0.1:8000 (API docs at http://127.0.0.1:8000/docs).

Run the checks:

```bash
python smoke_test.py    # 20 checks, all should pass
python test_cases.py    # the 8 assignment test cases, writes TEST_RESULTS.md
```

## How it works

Three agents connected as a **real LangGraph graph** (`backend/agents.py`,
diagram in [`FLOW.md`](FLOW.md)) with shared state and conditional routing:

1. **Calling agent** — greets the customer: "Press 1 to confirm tomorrow's
   visit, 2 to cancel, 3 to reschedule", replies suitably to each choice,
   and saves *every* response, including wrong key and no answer.
2. **Detail agent** — for confirm/reschedule, takes Hindi/English free text
   and converts it to structured JSON (appliance, problem, landmark,
   preferred slot, urgent/not-home/do-not-call flags).
3. **Decision agent** — builds tomorrow's technician schedule, fills freed
   slots from the waiting list, sends unclear/urgent cases to the human
   queue, and records a **one-line reason** for every choice.

Plus a **human handoff** node for urgent (burning smell), unclear (vague
slot), unknown (price not in FAQ) and opt-out cases.

### LangChain + LLM (optional) and the fallback
Detail extraction has two paths with the same JSON schema
(`backend/extraction.py`):
- If `OPENAI_API_KEY` or `ANTHROPIC_API_KEY` is set (and the matching
  `langchain-openai` / `langchain-anthropic` package installed), LangChain
  calls the model with a prompt and structured output.
- With no key, a Hindi+English keyword/regex parser runs instead, so the
  demo never breaks. **The demo and test results in this repo were produced
  in rule-based fallback mode** — the UI and API always report which mode ran.

### RAG
Customer questions are answered only from [`faq.md`](faq.md) (FAQ + price
list written for this assignment) using TF-IDF retrieval (`backend/rag.py`).
Below the similarity threshold the agent says it does not know and routes to
a human — it never invents a price. The FAQ deliberately has no generic
"repair cost" entry, so that question correctly goes to a human.

### LangSmith tracing
Tracing hooks are wired through environment variables (see `.env.example`).
To capture traces: create a free LangSmith account, then set
`LANGCHAIN_TRACING_V2=true`, `LANGCHAIN_API_KEY=<your key>` and
`LANGCHAIN_PROJECT=shramii-voice-ai-agent` in `.env`, restart the app, and
run calls — each LangGraph run appears in LangSmith. A "failed" trace can be
produced by running a case that errors/hands off (e.g. wrong key or unknown
price). No traces are faked in this repo; they must come from a real account.

### Databases
Production design: **PostgreSQL** for structured data (customers, visits,
technicians, waiting list, call responses, schedule) and **MongoDB** for
flexible documents (transcripts, extracted JSON, decision logs). Full
rationale, schema, demo SQL query, example Mongo document and query:
[`DATABASE.md`](DATABASE.md) and [`schema.sql`](schema.sql).
The local demo mirrors both schemas with SQLite + a JSON document store so
setup stays one `pip install`; the `UNIQUE(technician_id, slot_date, slot)`
constraint preventing double-booking is enforced for real in the demo.

### Integration design
[`INTEGRATION.md`](INTEGRATION.md) — one page with diagram, APIs, webhooks,
database tables and failure handling for plugging into an existing booking
platform with a telephony provider (Twilio/Exotel).

## Project structure

```
backend/
  main.py        FastAPI app and endpoints
  agents.py      LangGraph graph: calling, detail, decision, human handoff
  extraction.py  Hindi/English text -> JSON (LangChain LLM or rule fallback)
  rag.py         TF-IDF retrieval over faq.md
  database.py    SQLite + JSON document store mirroring Postgres/Mongo
frontend/
  index.html     Keypad call simulation, agent flow, schedule board,
                 human queue, FAQ ask, 8 test-case runner
faq.md                     FAQ + price list for RAG
schema.sql                 PostgreSQL schema + demo query
DATABASE.md                Why Postgres vs Mongo, example document/query
INTEGRATION.md             One-page integration design
FLOW.md                    Agent flow diagram (Mermaid)
TEST_RESULTS.md            Actual outputs of the 8 test cases
finetuning_samples.jsonl   10 Hindi/English -> JSON training examples
test_cases.py              Runnable 8 assignment test cases
smoke_test.py              20 automated checks
```

## The 8 test cases
Presses 7 · no answer · confirm then "I will not be home" · "sometime after
lunch, maybe" · asks for a full slot · burning smell · unknown repair cost ·
"do not call me again". Run them from the UI or `python test_cases.py`;
actual outputs are in [`TEST_RESULTS.md`](TEST_RESULTS.md).

## Limitations (honest)
- Text simulation, not real voice/telephony; speech-to-text would sit in
  front of the same detail agent in production.
- Rule-based extraction covers common Hindi (Roman) + English phrasing, not
  every dialect/sentence; the LLM path improves this when a key is provided.
- RAG retrieval is TF-IDF over a short FAQ, not embeddings; fine at this
  size, would switch to a vector store for a large knowledge base.
- PostgreSQL/MongoDB are designed and mirrored locally, not running in the
  demo (see DATABASE.md).
- One-day schedule only; no technician skill-based routing beyond slot
  availability, no travel-time optimisation.
