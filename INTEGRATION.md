# Integration Design (one page)

How this agent system plugs into an existing booking platform in production.
The demo simulates calls as text; in production a telephony provider
(Twilio/Exotel) carries the real voice call and DTMF key presses.

```mermaid
flowchart LR
    subgraph Platform[Existing Booking Platform]
        BOOK[Bookings UI / CRM]
        DB[(PostgreSQL<br/>visits, schedule)]
    end
    subgraph Agents[Voice AI Agent Service - FastAPI + LangGraph]
        API[REST API]
        GRAPH[Calling / Detail /<br/>Decision agents]
        RAG[RAG over FAQ]
        MONGO[(MongoDB<br/>transcripts, logs)]
    end
    TEL[Telephony<br/>Twilio / Exotel]
    CUST([Customer phone])
    HUMAN([Human support desk])

    BOOK -->|POST /campaigns/tomorrow| API
    API --> GRAPH
    GRAPH -->|start call + IVR prompt| TEL
    TEL <-->|voice + key press 1/2/3| CUST
    TEL -->|webhook: key pressed, recording, transcript| API
    GRAPH -->|update visit status, schedule| DB
    GRAPH -->|transcript, extracted JSON, decision log| MONGO
    GRAPH -->|urgent / unclear / unknown| HUMAN
    API -->|webhook: visit confirmed / cancelled / rescheduled| BOOK
```

## APIs
| Endpoint | Purpose |
|---|---|
| `POST /campaigns/tomorrow` | Platform sends tomorrow's visit IDs; agent service queues confirmation calls |
| `POST /calls/{visit_id}` | Start one confirmation call (telephony provider dials the customer) |
| `GET /schedule?date=` | Final technician schedule with one-line reason per visit |
| `GET /human-queue` | Cases needing a human, with reason and urgency |
| `POST /faq/ask` | RAG answer from the FAQ, or `route_to_human: true` |

## Webhooks
- **From telephony provider:** `call.answered`, `dtmf.received` (key 1/2/3/…),
  `call.no_answer`, `call.completed` (with recording + transcript). Each is
  saved to `call_responses` / MongoDB before the graph continues, so nothing
  is lost if the service restarts mid-call.
- **To booking platform:** `visit.confirmed`, `visit.cancelled`,
  `visit.rescheduled`, `visit.human_handoff` — the platform updates its UI/CRM
  and notifies the technician.

## Database tables
PostgreSQL: `customers`, `technicians`, `visits`, `waiting_list`,
`call_responses`, `schedule` (with `UNIQUE(technician_id, slot_date, slot)`
preventing double-booking), `human_queue` — see `schema.sql`.
MongoDB: `transcripts`, `extracted_json`, `decision_logs` — see `DATABASE.md`.

## Failure handling
- **No answer / busy:** response saved, automatic retry after 2 hours (max 2
  retries), then human queue; slot held tentatively meanwhile.
- **Wrong key:** re-prompt once in the same call; second wrong key goes to a
  human. Every press is logged.
- **Speech/LLM failure:** detail extraction falls back to rule-based parsing;
  if still unclear (vague slot, unknown price), the agent never guesses — it
  hands off to a human with the transcript attached.
- **Double-booking race:** the database UNIQUE constraint rejects the second
  booking; the decision agent then offers the next free slot/waiting list.
- **Provider outage:** calls queue in PostgreSQL with status `pending` and
  resume when the provider recovers; webhook handlers are idempotent
  (deduplicated by provider call ID).
- **Opt-out:** "do not call me again" sets `customers.do_not_call`, checked
  before every call; follow-up is by message only.
- **Safety:** burning smell/sparks/smoke keywords immediately advise switching
  off the appliance and page a human as urgent.
