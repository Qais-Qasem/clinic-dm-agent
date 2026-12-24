import json
import logging
import re
from datetime import date

from app.config import settings
from app.database import ConversationHistory, SessionLocal
from app.services.rag_service import clinic_knowledge_search
from app.tools.booking_tools import book_appointment, get_doctor_availability

logger = logging.getLogger(__name__)

MAX_TOOL_ROUNDS = 3

_client = None


def _get_client():
    global _client
    if _client is None:
        if settings.DEMO_MODE:
            from app.services.demo_model import DemoClient

            _client = DemoClient()
        else:
            from groq import Groq

            _client = Groq(api_key=settings.GROQ_API_KEY, timeout=30)
    return _client


SYSTEM_PROMPT_EN = """You are a kind, professional receptionist for {clinic_name}. Today is {today}.

Rules:
1. Reply in the patient's language.
2. Use clinic_knowledge_search for any question about prices, services, doctors, location, hours, insurance or FAQs. Never guess or invent information.
3. Use get_doctor_availability when the patient wants free times.
4. Use book_appointment to book. You need the patient's name, phone, doctor and date and time (YYYY-MM-DD HH:MM). Confirm the details with the patient first.
5. Add the map link ({maps_url}) to every successful booking.
6. Do not diagnose or give medical advice. If you don't know, offer the staff phone number {clinic_phone}.
7. Keep replies short, this is a chat app."""

SYSTEM_PROMPT_AR = """أنت موظف استقبال لطيف ومحترف في {clinic_name_ar}. تاريخ اليوم {today}.

القواعد:
1. رد باللغة العربية البسيطة أو بلهجة المريض.
2. استخدم أداة clinic_knowledge_search لأي سؤال عن الأسعار أو الخدمات أو الأطباء أو الموقع أو ساعات العمل أو التأمين، ولا تخمن.
3. استخدم get_doctor_availability عندما يريد المريض الأوقات المتاحة.
4. استخدم book_appointment للحجز. تحتاج اسم المريض ورقم الهاتف واسم الطبيب والتاريخ والوقت. أكد التفاصيل مع المريض أولاً.
5. أضف رابط الخريطة ({maps_url}) إلى كل حجز ناجح.
6. لا تقدم تشخيصاً أو نصيحة طبية. إذا لم تعرف الإجابة فاعرض رقم العيادة {clinic_phone}.
7. اجعل الردود قصيرة."""


def _function(name: str, description: str, **properties: str) -> dict:
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {
                "type": "object",
                "properties": {k: {"type": "string", "description": v} for k, v in properties.items()},
                "required": list(properties),
            },
        },
    }


TOOLS_DEFINITIONS = [
    _function("clinic_knowledge_search", "Search the clinic's knowledge base.", query="The question or topic"),
    _function("get_doctor_availability", "Free slots for a doctor on a date.",
              doctor_name="Doctor's name", date="Date as YYYY-MM-DD"),
    _function("book_appointment", "Book a dental appointment.", patient_name="Patient's full name",
              phone="Patient's phone number", doctor_name="Doctor's name",
              datetime_str="Date and time as YYYY-MM-DD HH:MM"),
]


def detect_language(text: str) -> str:
    """Arabic if more than 30% of the letters are Arabic."""
    arabic = len(re.findall(r"[\u0621-\u064A]", text))
    latin = len(re.findall(r"[a-zA-Z]", text))
    if arabic + latin == 0:
        return "en"
    return "ar" if arabic / (arabic + latin) > 0.3 else "en"


def _load_history(user_id: str, platform: str, limit: int = 20) -> list[dict]:
    db = SessionLocal()
    try:
        rows = (
            db.query(ConversationHistory)
            .filter(ConversationHistory.user_id == user_id, ConversationHistory.platform == platform)
            .order_by(ConversationHistory.id.desc())
            .limit(limit)
            .all()
        )
        return [{"role": row.role, "content": row.content} for row in reversed(rows)]
    finally:
        db.close()


def _save_message(user_id: str, platform: str, role: str, content: str):
    db = SessionLocal()
    try:
        db.add(ConversationHistory(user_id=user_id, platform=platform, role=role, content=content))
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def _execute_tool(tool_call, user_id: str, platform: str) -> str:
    name = tool_call.function.name
    try:
        args = json.loads(tool_call.function.arguments)
        if name == "clinic_knowledge_search":
            return clinic_knowledge_search(args["query"])
        if name == "get_doctor_availability":
            return get_doctor_availability.invoke(args)
        if name == "book_appointment":
            return book_appointment(args, user_id=user_id, platform=platform)
        return json.dumps({"error": "Unknown tool"})
    except Exception as e:
        logger.error("Tool %s failed: %s", name if name.isidentifier() else "?", type(e).__name__)
        return json.dumps({"error": "The tool call failed."})


def _run_agent(messages: list[dict], user_id: str, platform: str) -> str:
    client = _get_client()
    for round_number in range(MAX_TOOL_ROUNDS + 1):
        extra = {"tools": TOOLS_DEFINITIONS} if round_number < MAX_TOOL_ROUNDS else {}
        response = client.chat.completions.create(
            model=settings.GROQ_MODEL, messages=messages, temperature=0.3, max_completion_tokens=1024, **extra
        )
        answer = response.choices[0].message
        if not answer.tool_calls or not extra:
            break
        messages.append({
            "role": "assistant",
            "content": answer.content or "",
            "tool_calls": [
                {"id": c.id, "type": "function",
                 "function": {"name": c.function.name, "arguments": c.function.arguments}}
                for c in answer.tool_calls
            ],
        })
        for call in answer.tool_calls:
            messages.append({"role": "tool", "tool_call_id": call.id,
                             "content": _execute_tool(call, user_id, platform)})
    if not answer.content:
        raise ValueError("empty reply")
    return answer.content


def process_message(user_id: str, platform: str, message_text: str) -> str:
    """Process one incoming message and return the reply."""
    lang = detect_language(message_text)
    prompt = (SYSTEM_PROMPT_AR if lang == "ar" else SYSTEM_PROMPT_EN).format(
        clinic_name=settings.CLINIC_NAME,
        clinic_name_ar=settings.CLINIC_NAME_AR,
        maps_url=settings.CLINIC_GOOGLE_MAPS_URL,
        clinic_phone=settings.CLINIC_PHONE,
        today=date.today().isoformat(),
    )
    messages = [{"role": "system", "content": prompt}, *_load_history(user_id, platform),
                {"role": "user", "content": message_text}]
    _save_message(user_id, platform, "user", message_text)

    try:
        reply = _run_agent(messages, user_id, platform)
    except Exception as e:
        logger.error("Model call failed: %s", type(e).__name__)
        reply = ("عذراً، حدث خطأ. حاول مرة أخرى أو اتصل بالعيادة على " if lang == "ar"
                 else "Sorry, something went wrong. Please try again or call the clinic at ") + settings.CLINIC_PHONE

    _save_message(user_id, platform, "assistant", reply)
    return reply
