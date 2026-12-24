"""Clinic knowledge: LangChain documents in ChromaDB, or plain word overlap in demo mode."""
import hashlib
import json
import re
from pathlib import Path

from langchain_core.documents import Document

from app.config import settings

KNOWLEDGE_PATH = Path(__file__).resolve().parent.parent / "data" / "clinic_knowledge.json"
CHROMA_DIR = Path(__file__).resolve().parent.parent.parent / "chroma_db"

_search = None


def load_knowledge_docs() -> list[Document]:
    """One document per fact and per language."""
    data = json.loads(KNOWLEDGE_PATH.read_text(encoding="utf-8"))
    docs = []

    def add(section: str, key: str, lang: str, text: str):
        docs.append(Document(page_content=text, metadata={"section": section, "key": key, "lang": lang}))

    info = data["clinic_info"]
    for lang, s in [("en", ""), ("ar", "_ar")]:
        label = {"en": ("Location", "Working hours", "Phone", "Insurance"),
                 "ar": ("الموقع والعنوان", "ساعات العمل والدوام", "رقم الهاتف", "التأمين المقبول")}[lang]
        add("clinic", "location", lang, f"{label[0]}: {info['location' + s]}")
        add("clinic", "hours", lang, f"{label[1]}: {info['working_hours' + s]}")
        add("clinic", "phone", lang, f"{label[2]}: {info['phone']}")
        add("clinic", "insurance", lang, f"{label[3]}: {', '.join(info['insurance' + s])}")

        for d in data["doctors"]:
            add("doctors", d["name"], lang, f"{d['name' + s]}: {d['specialization' + s]}. {d['bio' + s]}")

        for item in data["services"]:
            price = f"{item['price']} {data['currency']}"
            text = (f"{item['name']}: price {price}, about {item['duration_minutes']} minutes. {item['description']}"
                    if lang == "en" else
                    f"{item['name_ar']}: السعر {price}، المدة حوالي {item['duration_minutes']} دقيقة. {item['description_ar']}")
            add("services", item["name"], lang, text)

        for i, faq in enumerate(data["faq"]):
            add("faq", f"faq{i}", lang, f"{faq['question' + s]} {faq['answer' + s]}")

    return docs


def _words(text: str) -> set[str]:
    words = set()
    for w in re.findall(r"[a-z]+|[\u0621-\u064A]+", text.lower()):
        if w.startswith("ال") and len(w) > 4:
            w = w[2:]
        if len(w) > 2 and w not in {"the", "and", "you", "how", "what", "are", "for", "does", "much", "can", "your"}:
            words.add(w.rstrip("s") if w.isascii() else w)
    return words


def _keyword_search(docs: list[Document]):
    index = [(_words(d.page_content), d) for d in docs]
    frequency: dict[str, int] = {}
    for words, _ in index:
        for w in words:
            frequency[w] = frequency.get(w, 0) + 1

    def search(query: str, k: int) -> list[Document]:
        wanted = _words(query)
        scored = [(sum(1 / frequency[w] for w in wanted & words), d) for words, d in index]
        return [d for score, d in sorted(scored, key=lambda x: -x[0])[:k] if score > 0]

    return search


def _vector_search(docs: list[Document]):
    from langchain_chroma import Chroma
    from langchain_huggingface import HuggingFaceEmbeddings

    embeddings = HuggingFaceEmbeddings(model_name=settings.EMBEDDING_MODEL, model_kwargs={"device": "cpu"})
    # The name changes when the knowledge file or the model does, so old vectors are never reused.
    digest = hashlib.sha256(KNOWLEDGE_PATH.read_bytes() + settings.EMBEDDING_MODEL.encode()).hexdigest()[:12]
    store = Chroma(collection_name=f"clinic-{digest}", embedding_function=embeddings,
                   persist_directory=str(CHROMA_DIR))
    if not store.get(limit=1)["ids"]:
        store.add_documents(docs)
    return lambda query, k: store.similarity_search(query, k=k)


def initialize_rag():
    global _search
    docs = load_knowledge_docs()
    _search = _keyword_search(docs) if settings.DEMO_MODE else _vector_search(docs)


def search_documents(query: str, k: int = 5) -> list[Document]:
    if _search is None:
        initialize_rag()
    return _search(query, k)


def clinic_knowledge_search(query: str) -> str:
    docs = search_documents(str(query)[:500])
    if not docs:
        return "No relevant information found in the clinic knowledge base."
    return "\n\n".join(d.page_content for d in docs)
