# Database Design: PostgreSQL + MongoDB

## Why two databases?
- **PostgreSQL** stores structured, relational data where correctness matters:
  customers, visits, technicians, waiting list, call responses and the final
  schedule. These have fixed fields, relations between them, and rules like
  "one technician, one slot, one visit" — exactly what SQL tables, foreign
  keys and UNIQUE constraints enforce.
- **MongoDB** stores flexible documents whose shape varies per call: call
  transcripts (different lengths/languages), extracted JSON (fields may be
  missing), and agent decision logs (free-text reasons). Forcing these into
  rigid tables would mean many nullable columns; documents fit naturally and
  are easy to search for review/analytics.

## PostgreSQL
Full schema: [`schema.sql`](schema.sql). Tables: `technicians`, `customers`,
`visits`, `waiting_list`, `call_responses`, `schedule`, `human_queue`.

Double-booking prevention: `schedule` has
`UNIQUE (technician_id, slot_date, slot)`, so the database itself rejects a
second booking for the same technician slot even if two calls race.

Demo query — tomorrow's schedule by technician (also at the end of schema.sql):

```sql
SELECT t.name AS technician, s.slot, c.name AS customer,
       v.appliance, v.problem, v.landmark, v.status, s.reason
FROM schedule s
JOIN technicians t ON t.id = s.technician_id
JOIN visits v      ON v.id = s.visit_id
JOIN customers c   ON c.id = v.customer_id
WHERE s.slot_date = CURRENT_DATE + INTERVAL '1 day'
ORDER BY t.name, s.slot;
```

## MongoDB
Collections: `transcripts`, `extracted_json`, `decision_logs`.

One saved document (from a real demo run, `decision_logs`):

```json
{
  "visit_id": 7,
  "customer": "Meena Joshi",
  "intent": "confirm",
  "decision": "urgent_human",
  "reason": "Burning smell/safety risk reported; sent to a human immediately and visit kept as priority.",
  "human_handoff": true,
  "urgency": "urgent"
}
```

Query finding cases sent to a human:

```javascript
db.decision_logs.find({ human_handoff: true }).sort({ urgency: -1 })
```

## Local demo mapping (honest note)
PostgreSQL and MongoDB are **not** running in this demo. To keep setup to one
`pip install`, `backend/database.py` mirrors the same schemas locally:
SQLite tables identical to `schema.sql` (including the UNIQUE constraint),
and a JSON document store (`data/documents.json`) with the same three
collections and document shapes. Pointing the same code at real
PostgreSQL/MongoDB in production is a connection/config change, not a redesign.
