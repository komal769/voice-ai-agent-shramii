# Agent Flow Diagram

```mermaid
flowchart TD
    START([START]) --> CALL[Calling Agent<br/>Press 1 confirm / 2 cancel / 3 reschedule<br/>saves every response incl. wrong key, no answer]
    CALL -->|confirm or reschedule| DETAIL[Detail Agent<br/>Hindi/English free text to structured JSON<br/>problem, landmark, preferred slot]
    CALL -->|cancel / wrong key / no answer| DECISION
    DETAIL -->|question asked| RAG[RAG over faq.md<br/>answer only from FAQ, else human]
    RAG --> DECISION[Decision Agent<br/>builds schedule, fills freed slots<br/>from waiting list, one-line reason]
    DETAIL --> DECISION
    DECISION -->|urgent / unclear / unknown| HUMAN[Human Handoff<br/>queue with reason + urgency]
    DECISION -->|clear| ENDNODE([END])
    HUMAN --> ENDNODE
```

Implemented as a real LangGraph `StateGraph` in `backend/agents.py` with a
shared state object and conditional edges after the calling and decision
agents. The UI shows the actual node path taken for every simulated call.
