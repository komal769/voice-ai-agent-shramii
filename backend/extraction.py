"""Detail-agent extraction: Hindi/English free text -> structured JSON.

Two paths, same output schema:
1. LLM path (LangChain): if OPENAI_API_KEY or ANTHROPIC_API_KEY is set and the
   matching langchain provider package is installed, a chat model is called
   with a prompt + structured-output schema.
2. Rule-based fallback: keyword/regex parsing for Hindi (Roman + Devanagari
   keywords) and English. This is what runs with no API key, so the demo
   never breaks. The result always says which mode produced it.
"""
import os
import re

from pydantic import BaseModel, Field


class DetailJSON(BaseModel):
    appliance: str | None = Field(default=None, description="Appliance name")
    problem: str | None = Field(default=None, description="Problem described")
    landmark: str | None = Field(default=None, description="Address landmark")
    preferred_slot: str | None = Field(
        default=None, description="One of 09:00-11:00, 11:00-13:00, 14:00-16:00, 16:00-18:00")
    slot_clear: bool = Field(default=False, description="True only if a clear slot was given")
    slot_vague: bool = Field(default=False, description="True if time was hinted vaguely")
    urgent: bool = Field(default=False, description="Safety issue like burning smell/sparks")
    not_home: bool = Field(default=False, description="Customer will not be home")
    do_not_call: bool = Field(default=False, description="Customer asked not to be called again")
    language: str = Field(default="en", description="'hi' or 'en'")


APPLIANCES = {
    "ac": "AC", "air conditioner": "AC", "एसी": "AC",
    "fridge": "Fridge", "refrigerator": "Fridge", "फ्रिज": "Fridge",
    "washing machine": "Washing Machine", "वाशिंग मशीन": "Washing Machine",
    "geyser": "Geyser", "गीजर": "Geyser",
    "microwave": "Microwave", "माइक्रोवेव": "Microwave",
    "tv": "TV", "television": "TV", "टीवी": "TV",
    "water purifier": "Water Purifier", "ro ": "Water Purifier", "आरओ": "Water Purifier",
}

PROBLEM_KEYWORDS = [
    "not cooling", "cooling nahi", "thanda nahi", "leak", "paani aa raha",
    "noise", "awaaz", "sound", "not heating", "garam nahi", "not spinning",
    "ghum nahi", "not rotating", "flicker", "no picture", "band ho gaya",
    "not starting", "start nahi", "ice", "barf", "taste", "smell", "badbu",
]

URGENT_WORDS = ["burning smell", "jalne ki smell", "jalne ki badbu", "burning",
                "sparks", "chingari", "smoke", "dhuaan", "धुआं", "जलने"]
NOT_HOME_WORDS = ["will not be home", "not be home", "ghar par nahi",
                  "ghar pe nahi", "bahar ja raha", "bahar ja rahi", "घर पर नहीं"]
DO_NOT_CALL_WORDS = ["do not call", "don't call", "dont call", "call mat karo",
                     "phone mat karo", "फोन मत करो", "कॉल मत करो"]
HINDI_MARKERS = ["nahi", "hai", "karo", "paas", "subah", "shaam", "dopahar",
                 "ghar", "मुझे", "नहीं", "है", "पास"]

SLOT_WORDS = [
    (["9 baje", "9 am", "morning", "subah"], "09:00-11:00"),
    (["11 baje", "11 am", "before lunch"], "11:00-13:00"),
    (["2 baje", "2 pm", "afternoon"], "14:00-16:00"),
    (["4 baje", "4 pm", "evening", "shaam", "5 baje", "5 pm"], "16:00-18:00"),
]
# Vague time words: a slot is hinted but NOT clear -> human must clarify.
VAGUE_TIME_WORDS = ["after lunch", "lunch ke baad", "sometime", "maybe",
                    "kabhi bhi", "dekhte hain", "later", "baad me", "baad mein"]


def _contains(text, words):
    return any(w in text for w in words)


def extract_rule_based(text: str) -> dict:
    low = " " + text.lower().strip() + " "
    result = DetailJSON()
    result.language = "hi" if _contains(low, HINDI_MARKERS) else "en"
    for keyword, appliance in APPLIANCES.items():
        # Word boundaries so "ac" does not match inside "machine".
        found = (re.search(r"\b" + re.escape(keyword.strip()) + r"\b", low)
                 if keyword.isascii() else keyword in low)
        if found:
            result.appliance = appliance
            break
    for keyword in PROBLEM_KEYWORDS:
        if keyword in low:
            result.problem = text.strip()
            break
    hindi_match = re.search(
        r"([a-zA-Z][a-zA-Z ]{2,40}?)\s+ke\s+(paas|saamne)", text, re.IGNORECASE)
    match = hindi_match or re.search(
        r"(near|opposite|beside|behind|paas|ke paas|ke saamne|saamne)\s+"
        r"([a-zA-Z][a-zA-Z ]{2,40})", text, re.IGNORECASE)
    if match:
        landmark = ((match.group(1) + " ke " + match.group(2))
                    if match is hindi_match else
                    (match.group(1) + " " + match.group(2))).strip()
        landmark = re.split(r"\b(please|kal|tomorrow|slot|time)\b",
                            landmark, flags=re.IGNORECASE)[0].strip()
        result.landmark = landmark.title()
    vague = _contains(low, VAGUE_TIME_WORDS)
    result.slot_vague = vague
    for words, slot in SLOT_WORDS:
        if _contains(low, words):
            result.preferred_slot = slot
            result.slot_clear = not vague
            break
    if vague and not result.preferred_slot:
        # e.g. "Come sometime after lunch, maybe" -> hinted, not clear.
        result.preferred_slot = "14:00-16:00" if "lunch" in low else None
        result.slot_clear = False
    result.urgent = _contains(low, URGENT_WORDS)
    result.not_home = _contains(low, NOT_HOME_WORDS)
    result.do_not_call = _contains(low, DO_NOT_CALL_WORDS)
    if result.urgent and not result.problem:
        result.problem = text.strip()
    return result.model_dump()


def extract_with_llm(text: str) -> dict | None:
    """LangChain structured-output path. Returns None if unavailable."""
    try:
        from langchain_core.prompts import ChatPromptTemplate
        if os.getenv("OPENAI_API_KEY"):
            from langchain_openai import ChatOpenAI
            model = ChatOpenAI(model=os.getenv("OPENAI_MODEL", "gpt-4o-mini"),
                               temperature=0)
        elif os.getenv("ANTHROPIC_API_KEY"):
            from langchain_anthropic import ChatAnthropic
            model = ChatAnthropic(
                model=os.getenv("ANTHROPIC_MODEL", "claude-3-5-haiku-latest"),
                temperature=0)
        else:
            return None
        prompt = ChatPromptTemplate.from_messages([
            ("system",
             "Extract repair-visit details from a Hindi or English customer "
             "reply. Slots allowed: 09:00-11:00, 11:00-13:00, 14:00-16:00, "
             "16:00-18:00. Mark slot_clear false if the time is vague."),
            ("human", "{text}"),
        ])
        chain = prompt | model.with_structured_output(DetailJSON)
        return chain.invoke({"text": text}).model_dump()
    except Exception:
        return None  # never break the demo because of the LLM path


def extract_details(text: str) -> dict:
    """Try the LLM path first; fall back to rules. Mode is reported honestly."""
    llm_result = extract_with_llm(text)
    if llm_result is not None:
        llm_result["extraction_mode"] = "langchain-llm"
        return llm_result
    result = extract_rule_based(text)
    result["extraction_mode"] = "rule-based-fallback"
    return result
