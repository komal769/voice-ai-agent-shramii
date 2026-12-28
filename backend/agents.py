"""The three agents as a real LangGraph graph.

    START -> calling_agent --(confirm / reschedule)--> detail_agent --+
                  |                                                    |
                  +--(cancel / wrong key / no answer)------------------+--> decision_agent
                                                                             |
                                              (urgent / unclear / unknown) --+--> human_handoff -> END
                                              (clear) -----------------------+--> END

State flows through every node. Conditional routing is decided by the
calling agent's intent and the decision agent's human-handoff flag.
LangSmith tracing: set LANGCHAIN_TRACING_V2=true and LANGCHAIN_API_KEY in
.env and LangGraph/LangChain runs are traced automatically (see README).
"""
import os
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from . import database as db
from .extraction import extract_details
from .rag import answer_question


class AgentState(TypedDict, total=False):
    visit_id: int
    key_pressed: str | None      # "1", "2", "3", "7", ... or None = no answer
    free_text: str               # what the customer said/typed (Hindi/English)
    intent: str                  # confirm/cancel/reschedule/wrong_key/no_answer
    visit: dict
    detail: dict                 # structured JSON from the detail agent
    faq: dict                    # RAG result if the customer asked a question
    decision: str
    reason: str                  # one-line reason for the decision
    human_handoff: bool
    urgency: str
    messages: list               # agent replies shown to the customer
    flow: list                   # nodes visited, for the live UI


def _say(state, message):
    state.setdefault("messages", []).append(message)


# ---------------------------------------------------------------- calling
def calling_agent(state: AgentState) -> AgentState:
    state.setdefault("flow", []).append("calling_agent")
    visit = db.get_visit(state["visit_id"])
    state["visit"] = visit
    key = state.get("key_pressed")
    greeting = (f"Hello {visit['customer_name']}, this is Shramii Repair Service. "
                f"Your {visit['appliance']} visit is tomorrow, {visit['slot']}. "
                "Press 1 to confirm tomorrow's visit, 2 to cancel, 3 to reschedule.")
    _say(state, greeting)

    if visit["do_not_call"]:
        state["intent"] = "do_not_call"
        _say(state, "This customer has opted out of calls. No call was made.")
    elif key is None or key == "":
        state["intent"] = "no_answer"
        _say(state, "No answer. We will try again later.")
    elif key == "1":
        state["intent"] = "confirm"
        _say(state, "Thank you, your visit is confirmed for tomorrow.")
    elif key == "2":
        state["intent"] = "cancel"
        _say(state, "Your visit has been cancelled. Thank you for informing us.")
    elif key == "3":
        state["intent"] = "reschedule"
        _say(state, "No problem, let us pick a new time slot for you.")
    else:
        state["intent"] = "wrong_key"
        _say(state, f"Sorry, {key} is not a valid option. "
                    "Please press 1 to confirm, 2 to cancel, or 3 to reschedule.")

    # Every response is saved, including no-answer and wrong key.
    db.execute(
        "INSERT INTO call_responses (visit_id, key_pressed, intent, raw_text)"
        " VALUES (?,?,?,?)",
        (state["visit_id"], key if key else "NO_ANSWER", state["intent"],
         state.get("free_text", "")),
    )
    db.save_document("transcripts", {
        "visit_id": state["visit_id"], "customer": visit["customer_name"],
        "key_pressed": key, "intent": state["intent"],
        "customer_text": state.get("free_text", ""),
        "agent_messages": list(state["messages"]),
    })
    return state


def route_after_calling(state: AgentState) -> str:
    if state["intent"] in ("confirm", "reschedule"):
        return "detail_agent"
    # Free text can still carry urgent / opt-out / question signals.
    if state.get("free_text"):
        return "detail_agent"
    return "decision_agent"


# ----------------------------------------------------------------- detail
def detail_agent(state: AgentState) -> AgentState:
    state.setdefault("flow", []).append("detail_agent")
    text = (state.get("free_text") or "").strip()
    if not text:
        _say(state, "Please tell me: what is the appliance problem, a nearby "
                    "landmark, and your preferred time slot?")
        state["detail"] = {}
        return state
    detail = extract_details(text)
    state["detail"] = detail
    db.save_document("extracted_json", {
        "visit_id": state["visit_id"], "raw_text": text, "extracted": detail,
    })
    # A question goes to RAG; unknown answers are routed to a human later.
    low = text.lower()
    if any(w in low for w in ("cost", "price", "charge", "kitna", "kitne",
                              "warranty", "payment", "timing")):
        state["faq"] = answer_question(text)
        _say(state, state["faq"]["answer"])
    if detail.get("urgent"):
        _say(state, "This sounds urgent. Please switch off the appliance and "
                    "keep away from it. A human expert is being informed right now.")
    return state


# --------------------------------------------------------------- decision
def _fill_freed_slot(slot):
    """Promote a waiting-list customer into a freed slot. Returns note or ''."""
    waiting = db.rows(
        """SELECT w.*, c.name AS customer_name FROM waiting_list w
           JOIN customers c ON c.id = w.customer_id
           WHERE w.status = 'waiting' ORDER BY w.priority""")
    if not waiting:
        return ""
    chosen = next((w for w in waiting if w["preferred_slot"] == slot),
                  waiting[0])
    tech_id, tech_name = db.free_technician_for(slot)
    if tech_id is None:
        return ""
    new_visit_id = db.execute(
        "INSERT INTO visits (customer_id, appliance, problem, landmark,"
        " slot_date, slot, technician_id, status) VALUES (?,?,?,?,?,?,?, 'confirmed')",
        (chosen["customer_id"], chosen["appliance"], chosen["problem"],
         chosen["landmark"], db.TOMORROW, slot, tech_id),
    )
    booked = db.try_book_slot(
        new_visit_id, tech_id, slot,
        f"Promoted from waiting list (priority {chosen['priority']}).")
    if not booked:  # UNIQUE constraint stopped a double-booking
        db.execute("DELETE FROM visits WHERE id = ?", (new_visit_id,))
        return ""
    db.execute("UPDATE waiting_list SET status = 'promoted' WHERE id = ?",
               (chosen["id"],))
    return (f" Freed {slot} slot given to waiting-list customer "
            f"{chosen['customer_name']} with technician {tech_name}.")


def _free_visit_slot(visit):
    db.execute("DELETE FROM schedule WHERE visit_id = ?", (visit["id"],))


def decision_agent(state: AgentState) -> AgentState:
    state.setdefault("flow", []).append("decision_agent")
    visit = db.get_visit(state["visit_id"])  # fresh copy
    detail = state.get("detail") or {}
    intent = state["intent"]
    state["human_handoff"] = False
    state["urgency"] = "normal"

    def decide(decision, reason, human=False, urgency="normal", status=None):
        state["decision"] = decision
        state["reason"] = reason
        state["human_handoff"] = human
        state["urgency"] = urgency
        if status:
            db.execute("UPDATE visits SET status = ? WHERE id = ?",
                       (status, visit["id"]))

    if detail.get("do_not_call") or intent == "do_not_call":
        db.execute("UPDATE customers SET do_not_call = 1 WHERE id = ?",
                   (visit["customer_id"],))
        _say(state, "Understood, we will not call you again. Sorry for the trouble.")
        decide("opt_out", "Customer asked not to be called again; opt-out saved, "
               "no further calls, human to follow up by message only.",
               human=True, status="opted_out")

    elif detail.get("urgent"):
        decide("urgent_human", "Burning smell/safety risk reported; sent to a "
               "human immediately and visit kept as priority.",
               human=True, urgency="urgent", status="urgent_human")

    elif state.get("faq") and state["faq"]["route_to_human"]:
        decide("faq_unknown_human", "Customer question is not in the FAQ/price "
               "list, so the agent did not guess and passed it to a human.",
               human=True, status="human_followup")

    elif intent == "wrong_key":
        decide("retry_call", "Wrong key pressed; response saved and customer "
               "asked to press 1, 2 or 3 again. Slot held meanwhile.",
               status="retry_call")

    elif intent == "no_answer":
        decide("retry_later", "No answer; response saved, retry call later and "
               "human to check if still unreachable. Slot held tentatively.",
               human=True, status="unconfirmed")

    elif detail.get("not_home"):
        _free_visit_slot(visit)
        note = _fill_freed_slot(visit["slot"])
        _say(state, "Thank you for telling us. We will reschedule your visit "
                    "to a time when you are home.")
        decide("reschedule_not_home", "Customer confirmed but then said they "
               "will not be home, so the slot was freed." + note,
               status="reschedule_needed")

    elif intent == "cancel":
        _free_visit_slot(visit)
        note = _fill_freed_slot(visit["slot"])
        decide("cancelled", "Customer cancelled the visit; slot freed." + note,
               status="cancelled")

    elif detail.get("slot_vague") and not detail.get("slot_clear"):
        decide("clarify_slot_human", "Preferred time was vague "
               "('sometime after lunch, maybe'), so a human will confirm the "
               "exact slot instead of guessing.", human=True,
               status="clarification_needed")

    elif (detail.get("preferred_slot")
          and detail["preferred_slot"] != visit["slot"]
          and db.slot_is_full(detail["preferred_slot"])):
        free_slots = [s for s in db.SLOTS if not db.slot_is_full(s)]
        _say(state, f"Sorry, the {detail['preferred_slot']} slot is already "
                    f"full. Available slots: {', '.join(free_slots)}. "
                    "Your current slot is kept for now.")
        decide("slot_full_offered_alternatives",
               f"Customer asked for full slot {detail['preferred_slot']}; "
               "alternatives offered and original slot kept.",
               human=True, status="slot_full_offered")

    elif (detail.get("preferred_slot")
          and detail["preferred_slot"] != visit["slot"]):
        new_slot = detail["preferred_slot"]
        tech_id, tech_name = db.free_technician_for(new_slot)
        old_slot = visit["slot"]
        _free_visit_slot(visit)
        if tech_id and db.try_book_slot(
                visit["id"], tech_id, new_slot,
                f"Moved from {old_slot} at customer request."):
            db.execute("UPDATE visits SET slot = ?, technician_id = ?,"
                       " status = 'confirmed' WHERE id = ?",
                       (new_slot, tech_id, visit["id"]))
            note = _fill_freed_slot(old_slot)
            _say(state, f"Done, your visit is now tomorrow {new_slot} "
                        f"with technician {tech_name}.")
            decide("rescheduled", f"Customer chose clear slot {new_slot}; "
                   "visit moved." + note, status="confirmed")
        else:
            db.try_book_slot(visit["id"], visit["technician_id"], old_slot,
                             "Original booking restored.")
            decide("slot_full_offered_alternatives",
                   "Requested slot could not be booked (double-booking "
                   "prevented); original slot kept.", human=True,
                   status="slot_full_offered")

    elif intent in ("confirm", "reschedule"):
        # Save any extracted details onto the visit.
        if detail.get("problem"):
            db.execute("UPDATE visits SET problem = ? WHERE id = ?",
                       (detail["problem"], visit["id"]))
        if detail.get("landmark"):
            db.execute("UPDATE visits SET landmark = ? WHERE id = ?",
                       (detail["landmark"], visit["id"]))
        decide("confirmed", "Customer confirmed with clear details; visit "
               f"kept tomorrow {visit['slot']} with {visit['technician_name']}.",
               status="confirmed")

    else:
        decide("human_review", "Case was unclear, so it was sent to a human.",
               human=True, status="human_followup")

    db.save_document("decision_logs", {
        "visit_id": visit["id"], "customer": visit["customer_name"],
        "intent": intent, "decision": state["decision"],
        "reason": state["reason"], "human_handoff": state["human_handoff"],
        "urgency": state["urgency"],
    })
    return state


def human_handoff(state: AgentState) -> AgentState:
    state.setdefault("flow", []).append("human_handoff")
    visit = state["visit"]
    db.execute(
        "INSERT INTO human_queue (visit_id, customer_name, reason, urgency)"
        " VALUES (?,?,?,?)",
        (visit["id"], visit["customer_name"], state["reason"], state["urgency"]),
    )
    return state


def route_after_decision(state: AgentState) -> str:
    return "human_handoff" if state.get("human_handoff") else END


def build_graph():
    graph = StateGraph(AgentState)
    graph.add_node("calling_agent", calling_agent)
    graph.add_node("detail_agent", detail_agent)
    graph.add_node("decision_agent", decision_agent)
    graph.add_node("human_handoff", human_handoff)
    graph.add_edge(START, "calling_agent")
    graph.add_conditional_edges("calling_agent", route_after_calling,
                                ["detail_agent", "decision_agent"])
    graph.add_edge("detail_agent", "decision_agent")
    graph.add_conditional_edges("decision_agent", route_after_decision,
                                ["human_handoff", END])
    graph.add_edge("human_handoff", END)
    return graph.compile()


APP_GRAPH = build_graph()


def run_call(visit_id: int, key_pressed=None, free_text: str = "") -> dict:
    """Run one simulated call through the LangGraph graph."""
    result = APP_GRAPH.invoke({
        "visit_id": visit_id, "key_pressed": key_pressed,
        "free_text": free_text or "", "messages": [], "flow": [],
    })
    visit = db.get_visit(visit_id)
    return {
        "visit_id": visit_id,
        "customer": visit["customer_name"],
        "intent": result.get("intent"),
        "messages": result.get("messages", []),
        "detail_json": result.get("detail") or None,
        "faq": result.get("faq"),
        "decision": result.get("decision"),
        "reason": result.get("reason"),
        "human_handoff": result.get("human_handoff", False),
        "urgency": result.get("urgency"),
        "visit_status": visit["status"],
        "flow": result.get("flow", []),
        "llm_mode": ("langchain-llm" if (os.getenv("OPENAI_API_KEY")
                                         or os.getenv("ANTHROPIC_API_KEY"))
                     else "rule-based-fallback"),
    }
