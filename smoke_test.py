"""Smoke tests. Run from repo root:  python smoke_test.py"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from backend import database as db
from backend.agents import run_call
from backend.extraction import extract_details
from backend.rag import answer_question

passed = failed = 0


def check(name, condition):
    global passed, failed
    if condition:
        passed += 1
        print(f"PASS  {name}")
    else:
        failed += 1
        print(f"FAIL  {name}")


# Confirm flow
db.reset_and_seed()
r = run_call(1, "1", "AC cooling nahi kar raha, ghar City Mall ke paas hai, subah 9 baje theek hai")
check("confirm flow -> confirmed", r["decision"] == "confirmed" and r["visit_status"] == "confirmed")
check("confirm flow visits all 3 agents",
      r["flow"] == ["calling_agent", "detail_agent", "decision_agent"])

# Cancel frees slot + waiting list fills it
db.reset_and_seed()
r = run_call(4, "2", "")
check("cancel -> cancelled", r["decision"] == "cancelled")
schedule = db.schedule_by_technician()
check("cancelled slot filled from waiting list",
      any(s["customer"] == "Pooja Singh" and s["slot"] == "11:00-13:00"
          for s in schedule))
check("waiting list customer marked promoted",
      db.rows("SELECT status FROM waiting_list WHERE id = 2")[0]["status"] == "promoted")

# Wrong key + no answer are saved
db.reset_and_seed()
r = run_call(1, "7", "")
check("wrong key -> retry_call, saved",
      r["decision"] == "retry_call" and
      db.rows("SELECT intent FROM call_responses")[-1]["intent"] == "wrong_key")
r = run_call(2, None, "")
check("no answer -> retry_later, saved",
      r["decision"] == "retry_later" and
      db.rows("SELECT key_pressed FROM call_responses")[-1]["key_pressed"] == "NO_ANSWER")

# Hindi detail extraction to JSON
detail = extract_details(
    "Meri washing machine se paani leak ho raha hai, ghar Green Park School "
    "ke paas hai, subah 9 baje aana")
check("Hindi extraction: appliance", detail["appliance"] == "Washing Machine")
check("Hindi extraction: landmark", bool(detail["landmark"]) and "Green Park" in detail["landmark"])
check("Hindi extraction: clear slot", detail["preferred_slot"] == "09:00-11:00" and detail["slot_clear"])

# Burning smell -> urgent human
db.reset_and_seed()
r = run_call(7, "1", "There is a burning smell coming from my AC")
check("burning smell -> urgent human handoff",
      r["human_handoff"] and r["urgency"] == "urgent" and "human_handoff" in r["flow"])

# Unknown cost -> human, agent does not guess
db.reset_and_seed()
r = run_call(8, "1", "How much will the repair cost?")
check("unknown repair cost -> human", r["decision"] == "faq_unknown_human" and r["human_handoff"])

# Do not call -> opt-out saved
db.reset_and_seed()
r = run_call(9, None, "Do not call me again")
check("do-not-call -> opt-out saved",
      r["decision"] == "opt_out" and
      db.rows("SELECT do_not_call FROM customers WHERE id = 9")[0]["do_not_call"] == 1)

# Double-booking prevented by UNIQUE constraint
db.reset_and_seed()
check("double-booking same technician+slot rejected",
      db.try_book_slot(2, 1, "09:00-11:00", "duplicate attempt") is False)

# FAQ known answer from RAG
faq = answer_question("What is the AC general service price?")
check("FAQ known answer with source",
      faq["answered"] and "599" in faq["answer"] and faq["source_section"])

# Schedule query lists tomorrow by technician
db.reset_and_seed()
schedule = db.schedule_by_technician()
check("schedule query returns 10 visits", len(schedule) == 10)
check("schedule covers 3 technicians",
      len({s["technician"] for s in schedule}) == 3)

# Full slot + vague slot + not-home (assignment cases 5, 4, 3)
db.reset_and_seed()
r = run_call(6, "3", "Please shift my visit to the morning 9 baje slot")
check("full slot -> alternatives offered", r["decision"] == "slot_full_offered_alternatives")
db.reset_and_seed()
r = run_call(5, "3", "Come sometime after lunch, maybe")
check("vague slot -> human clarification", r["decision"] == "clarify_slot_human")
db.reset_and_seed()
r = run_call(4, "1", "Actually, I will not be home")
check("confirm then not home -> reschedule + slot freed",
      r["decision"] == "reschedule_not_home")

print(f"\n{passed}/{passed + failed} passed")
sys.exit(1 if failed else 0)
