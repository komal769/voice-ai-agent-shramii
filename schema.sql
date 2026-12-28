-- PostgreSQL schema (production design).
-- The local demo mirrors these tables in SQLite (backend/database.py).

CREATE TABLE technicians (
    id     SERIAL PRIMARY KEY,
    name   TEXT NOT NULL,
    skills TEXT
);

CREATE TABLE customers (
    id          SERIAL PRIMARY KEY,
    name        TEXT NOT NULL,
    phone       TEXT UNIQUE NOT NULL,
    do_not_call BOOLEAN DEFAULT FALSE
);

CREATE TABLE visits (
    id            SERIAL PRIMARY KEY,
    customer_id   INT REFERENCES customers(id),
    appliance     TEXT,
    problem       TEXT,
    landmark      TEXT,
    slot_date     DATE,
    slot          TEXT,              -- '09:00-11:00' etc.
    technician_id INT REFERENCES technicians(id),
    status        TEXT DEFAULT 'booked'
    -- No UNIQUE here: cancelled/rescheduled visits stay as history.
);

CREATE TABLE waiting_list (
    id             SERIAL PRIMARY KEY,
    customer_id    INT REFERENCES customers(id),
    appliance      TEXT,
    problem        TEXT,
    landmark       TEXT,
    preferred_slot TEXT,
    priority       INT,
    status         TEXT DEFAULT 'waiting'
);

CREATE TABLE call_responses (
    id          SERIAL PRIMARY KEY,
    visit_id    INT REFERENCES visits(id),
    key_pressed TEXT,                -- '1','2','3','7','NO_ANSWER'
    intent      TEXT,
    raw_text    TEXT,
    created_at  TIMESTAMPTZ DEFAULT now()
);

-- The schedule is the booking authority. This UNIQUE constraint is what
-- makes double-booking the same technician slot impossible, even if two
-- agents/calls race each other.
CREATE TABLE schedule (
    id            SERIAL PRIMARY KEY,
    visit_id      INT REFERENCES visits(id),
    technician_id INT REFERENCES technicians(id),
    slot_date     DATE,
    slot          TEXT,
    reason        TEXT,
    UNIQUE (technician_id, slot_date, slot)
);

CREATE TABLE human_queue (
    id            SERIAL PRIMARY KEY,
    visit_id      INT REFERENCES visits(id),
    customer_name TEXT,
    reason        TEXT,
    urgency       TEXT,
    created_at    TIMESTAMPTZ DEFAULT now()
);

-- Demo query: tomorrow's schedule by technician
SELECT t.name AS technician, s.slot, c.name AS customer,
       v.appliance, v.problem, v.landmark, v.status, s.reason
FROM schedule s
JOIN technicians t ON t.id = s.technician_id
JOIN visits v      ON v.id = s.visit_id
JOIN customers c   ON c.id = v.customer_id
WHERE s.slot_date = CURRENT_DATE + INTERVAL '1 day'
ORDER BY t.name, s.slot;
