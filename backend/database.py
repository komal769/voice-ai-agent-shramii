"""Local demo storage.

Production design (see DATABASE.md / schema.sql):
- PostgreSQL for structured, relational data: customers, visits, technicians,
  waiting list, call responses, final schedule.
- MongoDB for flexible documents: call transcripts, extracted JSON,
  agent decision logs.

For an easy local demo this module mirrors exactly those schemas with:
- SQLite  -> same tables/columns as schema.sql, including
             UNIQUE(technician_id, slot_date, slot) so a technician slot
             can never be double-booked.
- A JSON document file -> same document shapes as the MongoDB collections.

Nothing here claims PostgreSQL/MongoDB are running; the mapping is 1:1 so the
same code paths can be pointed at the real databases in production.
"""
import json
import os
import sqlite3
import threading
from datetime import date, timedelta

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(BASE_DIR, "data")
DB_PATH = os.path.join(DATA_DIR, "demo.db")
DOC_PATH = os.path.join(DATA_DIR, "documents.json")
_lock = threading.Lock()

TOMORROW = (date.today() + timedelta(days=1)).isoformat()
SLOTS = ["09:00-11:00", "11:00-13:00", "14:00-16:00", "16:00-18:00"]

TECHNICIANS = [
    (1, "Ramesh Kumar", "AC, Fridge"),
    (2, "Sunil Verma", "Washing Machine, Geyser"),
    (3, "Arjun Singh", "TV, Microwave, Water Purifier"),
]

# 10 visits booked for tomorrow. Slot 09:00-11:00 is fully booked (all 3
# technicians), which is what test case 5 ("asks for a full slot") uses.
VISITS = [
    # id, customer, phone, appliance, problem, landmark, slot, technician_id
    (1, "Priya Sharma", "+91-9000000001", "AC", "Cooling is weak", "Near City Mall", "09:00-11:00", 1),
    (2, "Rahul Mehta", "+91-9000000002", "Washing Machine", "Water leaking", "Opposite Green Park School", "09:00-11:00", 2),
    (3, "Anita Gupta", "+91-9000000003", "TV", "No picture, only sound", "Near Metro Gate 2", "09:00-11:00", 3),
    (4, "Vikram Yadav", "+91-9000000004", "Fridge", "Not cooling at all", "Beside Shiv Mandir", "11:00-13:00", 1),
    (5, "Sneha Patel", "+91-9000000005", "Geyser", "Water not heating", "Near Bus Stand", "11:00-13:00", 2),
    (6, "Karan Malhotra", "+91-9000000006", "Microwave", "Plate not rotating", "Behind Lotus Hospital", "14:00-16:00", 3),
    (7, "Meena Joshi", "+91-9000000007", "AC", "Making loud noise", "Near Railway Colony Gate", "14:00-16:00", 1),
    (8, "Arvind Rao", "+91-9000000008", "Washing Machine", "Drum not spinning", "Opposite Post Office", "16:00-18:00", 2),
    (9, "Divya Nair", "+91-9000000009", "Water Purifier", "Water taste is bad", "Near Lake View Apartments", "16:00-18:00", 3),
    (10, "Mohit Chauhan", "+91-9000000010", "Fridge", "Ice forming too much", "Beside Hanuman Chowk", "11:00-13:00", 3),
]

WAITING_LIST = [
    # id, customer, phone, appliance, problem, landmark, preferred_slot, priority
    (1, "Farhan Khan", "+91-9000000011", "AC", "AC not starting", "Near Jama Masjid Road", "09:00-11:00", 1),
    (2, "Pooja Singh", "+91-9000000012", "Washing Machine", "Machine stops mid-cycle", "Opposite Girls College", "11:00-13:00", 2),
    (3, "Deepak Tiwari", "+91-9000000013", "Geyser", "Leakage from tank", "Near Water Tank", "14:00-16:00", 3),
    (4, "Kavita Rani", "+91-9000000014", "TV", "Screen flickering", "Beside Main Market", "16:00-18:00", 4),
]


def _connect():
    os.makedirs(DATA_DIR, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def reset_and_seed():
    """Drop and recreate all demo data (mock data only)."""
    with _lock:
        if os.path.exists(DB_PATH):
            os.remove(DB_PATH)
        conn = _connect()
        cur = conn.cursor()
        cur.executescript(
            """
            CREATE TABLE technicians (
                id INTEGER PRIMARY KEY, name TEXT, skills TEXT);
            CREATE TABLE customers (
                id INTEGER PRIMARY KEY, name TEXT, phone TEXT UNIQUE,
                do_not_call INTEGER DEFAULT 0);
            CREATE TABLE visits (
                id INTEGER PRIMARY KEY, customer_id INTEGER, appliance TEXT,
                problem TEXT, landmark TEXT, slot_date TEXT, slot TEXT,
                technician_id INTEGER, status TEXT DEFAULT 'booked');
            -- No UNIQUE on visits: cancelled visits stay as history.
            -- The schedule table below is the booking authority and its
            -- UNIQUE(technician_id, slot_date, slot) prevents double-booking.
            CREATE TABLE waiting_list (
                id INTEGER PRIMARY KEY, customer_id INTEGER, appliance TEXT,
                problem TEXT, landmark TEXT, preferred_slot TEXT,
                priority INTEGER, status TEXT DEFAULT 'waiting');
            CREATE TABLE call_responses (
                id INTEGER PRIMARY KEY AUTOINCREMENT, visit_id INTEGER,
                key_pressed TEXT, intent TEXT, raw_text TEXT,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP);
            CREATE TABLE schedule (
                id INTEGER PRIMARY KEY AUTOINCREMENT, visit_id INTEGER,
                technician_id INTEGER, slot_date TEXT, slot TEXT,
                reason TEXT,
                UNIQUE(technician_id, slot_date, slot));
            CREATE TABLE human_queue (
                id INTEGER PRIMARY KEY AUTOINCREMENT, visit_id INTEGER,
                customer_name TEXT, reason TEXT, urgency TEXT,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP);
            """
        )
        cur.executemany("INSERT INTO technicians VALUES (?,?,?)", TECHNICIANS)
        cid = 0
        for vid, name, phone, appliance, problem, landmark, slot, tech in VISITS:
            cid += 1
            cur.execute("INSERT INTO customers VALUES (?,?,?,0)", (cid, name, phone))
            cur.execute(
                "INSERT INTO visits VALUES (?,?,?,?,?,?,?,?, 'booked')",
                (vid, cid, appliance, problem, landmark, TOMORROW, slot, tech),
            )
            cur.execute(
                "INSERT INTO schedule (visit_id, technician_id, slot_date, slot, reason)"
                " VALUES (?,?,?,?,?)",
                (vid, tech, TOMORROW, slot, "Originally booked visit."),
            )
        for wid, name, phone, appliance, problem, landmark, pref, prio in WAITING_LIST:
            cid += 1
            cur.execute("INSERT INTO customers VALUES (?,?,?,0)", (cid, name, phone))
            cur.execute(
                "INSERT INTO waiting_list VALUES (?,?,?,?,?,?,?, 'waiting')",
                (wid, cid, appliance, problem, landmark, pref, prio),
            )
        conn.commit()
        conn.close()
        with open(DOC_PATH, "w", encoding="utf-8") as f:
            json.dump(
                {"transcripts": [], "extracted_json": [], "decision_logs": []},
                f, indent=2,
            )
    return {"seeded": True, "visits": len(VISITS), "technicians": len(TECHNICIANS),
            "waiting_list": len(WAITING_LIST), "slot_date": TOMORROW}


def ensure_seeded():
    if not os.path.exists(DB_PATH):
        reset_and_seed()


def rows(query, params=()):
    ensure_seeded()
    conn = _connect()
    out = [dict(r) for r in conn.execute(query, params).fetchall()]
    conn.close()
    return out


def execute(query, params=()):
    ensure_seeded()
    with _lock:
        conn = _connect()
        try:
            cur = conn.execute(query, params)
            conn.commit()
            return cur.lastrowid
        finally:
            conn.close()


def get_visit(visit_id):
    found = rows(
        """SELECT v.*, c.name AS customer_name, c.phone, c.do_not_call,
                  t.name AS technician_name
           FROM visits v JOIN customers c ON c.id = v.customer_id
           JOIN technicians t ON t.id = v.technician_id WHERE v.id = ?""",
        (visit_id,),
    )
    return found[0] if found else None


def list_visits():
    return rows(
        """SELECT v.*, c.name AS customer_name, c.phone, c.do_not_call,
                  t.name AS technician_name
           FROM visits v JOIN customers c ON c.id = v.customer_id
           JOIN technicians t ON t.id = v.technician_id ORDER BY v.slot, v.id"""
    )


def schedule_by_technician():
    """The demo SQL query: tomorrow's schedule grouped by technician."""
    return rows(
        """SELECT t.name AS technician, s.slot, c.name AS customer,
                  v.appliance, v.problem, v.landmark, v.status, s.reason
           FROM schedule s
           JOIN technicians t ON t.id = s.technician_id
           JOIN visits v ON v.id = s.visit_id
           JOIN customers c ON c.id = v.customer_id
           WHERE s.slot_date = ?
           ORDER BY t.name, s.slot""",
        (TOMORROW,),
    )


def slot_is_full(slot):
    """A slot is full when every technician already has a visit in it."""
    booked = rows(
        "SELECT COUNT(DISTINCT technician_id) AS n FROM schedule"
        " WHERE slot_date = ? AND slot = ?",
        (TOMORROW, slot),
    )[0]["n"]
    return booked >= len(TECHNICIANS)


def free_technician_for(slot):
    taken = {r["technician_id"] for r in rows(
        "SELECT technician_id FROM schedule WHERE slot_date = ? AND slot = ?",
        (TOMORROW, slot))}
    for tid, name, _skills in TECHNICIANS:
        if tid not in taken:
            return tid, name
    return None, None


def try_book_slot(visit_id, technician_id, slot, reason):
    """Insert into schedule; the UNIQUE constraint rejects double-booking."""
    try:
        execute(
            "INSERT INTO schedule (visit_id, technician_id, slot_date, slot, reason)"
            " VALUES (?,?,?,?,?)",
            (visit_id, technician_id, TOMORROW, slot, reason),
        )
        return True
    except sqlite3.IntegrityError:
        return False


def save_document(collection, document):
    """MongoDB-mirror: append a document to a named collection."""
    ensure_seeded()
    with _lock:
        with open(DOC_PATH, encoding="utf-8") as f:
            store = json.load(f)
        store.setdefault(collection, []).append(document)
        with open(DOC_PATH, "w", encoding="utf-8") as f:
            json.dump(store, f, indent=2, ensure_ascii=False)
    return document


def documents(collection):
    ensure_seeded()
    with open(DOC_PATH, encoding="utf-8") as f:
        return json.load(f).get(collection, [])
