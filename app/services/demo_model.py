"""A stand-in for the Groq client used when DEMO_MODE=true.

It is not a language model. It picks a tool from keywords, so the rest of the
pipeline (tool calls, database, replies) can run without an API key.
"""
import json
import re
from datetime import date, timedelta
from types import SimpleNamespace

from app.database import DOCTORS


def _message(content: str | None = None, tool: tuple[str, dict] | None = None):
    calls = None
    if tool:
        calls = [SimpleNamespace(id="demo-call",
                                 function=SimpleNamespace(name=tool[0], arguments=json.dumps(tool[1])))]
    return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content, tool_calls=calls))])


def _find_doctor(text: str) -> str | None:
    for name, name_ar, *_ in DOCTORS:
        if any(part in text.lower() for part in name.lower().split()[1:]) or \
                any(part in text for part in name_ar.split()[1:]):
            return name
    return None


def _find_date(text: str) -> str | None:
    match = re.search(r"\d{4}-\d{2}-\d{2}", text)
    if match:
        return match.group(0)
    if re.search(r"tomorrow|بكرا|بكرة|غدا|غداً", text, re.I):
        return (date.today() + timedelta(days=1)).isoformat()
    return None


def _choose_tool(text: str) -> tuple[str, dict]:
    doctor, day = _find_doctor(text), _find_date(text)
    time = re.search(r"\b\d{1,2}:\d{2}\b", text)
    name = re.search(r"(?:\bfor|باسم)\s+([A-Za-z\u0621-\u064A]+)", text)
    phone = re.search(r"(?:phone|هاتف|رقم)\D{0,8}(\+?\d[\d\-]{6,})", text, re.I)
    if doctor and day and time and name and phone:
        return "book_appointment", {"patient_name": name.group(1), "phone": phone.group(1),
                                    "doctor_name": doctor, "datetime_str": f"{day} {time.group(0).zfill(5)}"}
    if doctor and day:
        return "get_doctor_availability", {"doctor_name": doctor, "date": day}
    return "clinic_knowledge_search", {"query": text}


def _phrase(tool_result: str, question: str) -> str:
    arabic = bool(re.search(r"[\u0621-\u064A]", question))
    try:
        data = json.loads(tool_result)
    except ValueError:
        if tool_result.startswith("No relevant"):
            return "لا أملك هذه المعلومة، يرجى الاتصال بالعيادة." if arabic else \
                "I don't have that information. Please call the clinic."
        return tool_result.split("\n\n")[0]
    text = data.get("message_ar" if arabic else "message", "Something went wrong.")
    if data.get("slots"):
        text += "\n" + ", ".join(t.split(" - ")[0] for t in data["slots"])
    if data.get("maps_url"):
        text += "\n" + data["maps_url"]
    return text


class DemoClient:
    def __init__(self):
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, messages: list[dict], **_):
        question = next(m["content"] for m in reversed(messages) if m["role"] == "user")
        if messages[-1]["role"] == "tool":
            return _message(content=_phrase(messages[-1]["content"], question))
        name, args = _choose_tool(question)
        return _message(tool=(name, args))
