"""RAG over faq.md: TF-IDF retrieval, answer only from the FAQ.

The FAQ is split into sections (one per ## heading). A question is matched
against sections with TF-IDF cosine similarity (pure Python, no heavy deps).
If the best score is below the threshold, the agent honestly says it does
not know and the case is routed to a human — it never invents a price.
Note: the FAQ deliberately has no generic "repair cost" entry, because a
repair price depends on the fault; that question must go to a human.
"""
import math
import os
import re
from collections import Counter

FAQ_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "faq.md")
STOPWORDS = {
    "the", "a", "an", "is", "are", "will", "how", "much", "what", "when",
    "can", "i", "you", "we", "our", "your", "for", "of", "to", "in", "on",
    "hai", "kya", "kitna", "kitne", "mera", "meri", "please", "do", "does",
}
THRESHOLD = 0.35


def _tokens(text):
    return [t for t in re.findall(r"[a-z0-9]+", text.lower())
            if t not in STOPWORDS and len(t) > 2]


def _sections():
    with open(FAQ_PATH, encoding="utf-8") as f:
        raw = f.read()
    sections = []
    for chunk in re.split(r"\n## ", raw):
        chunk = chunk.strip()
        if not chunk or chunk.startswith("# "):
            continue
        title, _, body = chunk.partition("\n")
        sections.append({"title": title.strip(), "body": body.strip()})
    return sections


def _tfidf_vectors(docs_tokens):
    n = len(docs_tokens)
    df = Counter()
    for tokens in docs_tokens:
        df.update(set(tokens))
    idf = {t: math.log((n + 1) / (c + 1)) + 1 for t, c in df.items()}

    def vector(tokens):
        tf = Counter(tokens)
        vec = {t: (1 + math.log(c)) * idf.get(t, 1.0) for t, c in tf.items()}
        norm = math.sqrt(sum(v * v for v in vec.values())) or 1.0
        return {t: v / norm for t, v in vec.items()}

    return vector


def answer_question(question: str) -> dict:
    sections = _sections()
    docs = [_tokens(s["title"] + " " + s["body"]) for s in sections]
    vector = _tfidf_vectors(docs)
    q_vec = vector(_tokens(question))
    best, best_score = None, 0.0
    for section, tokens in zip(sections, docs):
        d_vec = vector(tokens)
        score = sum(q_vec.get(t, 0) * w for t, w in d_vec.items())
        if score > best_score:
            best, best_score = section, score
    if best is None or best_score < THRESHOLD:
        return {
            "answered": False,
            "answer": ("I am sorry, I do not have that information. "
                       "I am connecting you to a human who can help."),
            "source_section": None,
            "score": round(best_score, 3),
            "route_to_human": True,
        }
    return {
        "answered": True,
        "answer": best["body"],
        "source_section": best["title"],
        "score": round(best_score, 3),
        "route_to_human": False,
    }
