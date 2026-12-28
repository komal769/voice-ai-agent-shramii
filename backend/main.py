"""FastAPI backend for the Shramii Voice AI Agent simulation.

Run from the repository root:
    uvicorn backend.main:app --reload
Then open http://127.0.0.1:8000  (API docs at /docs)
"""
import os

from fastapi import FastAPI
from fastapi.responses import FileResponse
from pydantic import BaseModel

from . import database as db
from .agents import run_call
from .extraction import extract_details
from .rag import answer_question

app = FastAPI(title="Shramii Voice AI Agent")
FRONTEND = os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "frontend", "index.html")


class CallRequest(BaseModel):
    visit_id: int
    key_pressed: str | None = None   # "1"/"2"/"3"/"7"; null = no answer
    free_text: str = ""


class TextRequest(BaseModel):
    text: str


@app.on_event("startup")
def startup():
    db.ensure_seeded()


@app.get("/")
def home():
    return FileResponse(FRONTEND)


@app.post("/api/reset")
def reset():
    return db.reset_and_seed()


@app.get("/api/state")
def state():
    return {
        "slot_date": db.TOMORROW,
        "visits": db.list_visits(),
        "waiting_list": db.rows(
            """SELECT w.*, c.name AS customer_name FROM waiting_list w
               JOIN customers c ON c.id = w.customer_id ORDER BY w.priority"""),
        "schedule": db.schedule_by_technician(),
        "human_queue": db.rows(
            "SELECT * FROM human_queue ORDER BY id DESC"),
        "call_responses": db.rows(
            "SELECT * FROM call_responses ORDER BY id DESC LIMIT 20"),
        "decision_logs": db.documents("decision_logs")[-20:],
    }


@app.post("/api/call")
def call(request: CallRequest):
    """Run one simulated call through the LangGraph agent graph."""
    return run_call(request.visit_id, request.key_pressed, request.free_text)


@app.post("/api/extract")
def extract(request: TextRequest):
    """Detail agent only: Hindi/English free text -> structured JSON."""
    return extract_details(request.text)


@app.post("/api/faq")
def faq(request: TextRequest):
    """RAG only: answer from faq.md or route to a human."""
    return answer_question(request.text)


@app.post("/api/test-cases")
def test_cases():
    """Run the 8 assignment test cases on fresh mock data."""
    from test_cases import run_all
    return {"results": run_all()}
