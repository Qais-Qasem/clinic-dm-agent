import json
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import BackgroundTasks, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from app.config import settings
from app.database import init_db, seed_data
from app.security import RateLimiter, SeenMessages, mask_id, valid_signature, valid_verify_token
from app.services.agent_service import process_message
from app.services.meta_service import send_message
from app.services.rag_service import initialize_rag

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger(__name__)

STATIC_DIR = Path(__file__).resolve().parent / "static"

seen_messages = SeenMessages()
rate_limiter = RateLimiter()


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    seed_data()
    initialize_rag()
    if settings.DEMO_MODE:
        logger.warning("DEMO_MODE is on: no language model is called and nothing is sent to Meta.")
    elif not (settings.META_APP_SECRET and settings.META_VERIFY_TOKEN):
        logger.warning("META_APP_SECRET or META_VERIFY_TOKEN is empty: the webhook will reject requests.")
    yield


app = FastAPI(title="Clinic DM Agent", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


@app.get("/webhook")
@app.get("/webhook/{channel}")
async def verify_webhook(request: Request):
    params = request.query_params
    if params.get("hub.mode") == "subscribe" and valid_verify_token(
        settings.META_VERIFY_TOKEN, params.get("hub.verify_token")
    ):
        return Response(content=params.get("hub.challenge", ""), media_type="text/plain")
    logger.warning("Webhook verification failed.")
    return Response(content="Verification failed", status_code=403)


async def _read_body(request: Request) -> bytes:
    """Read the body but stop as soon as it passes the size limit."""
    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > settings.MAX_BODY_BYTES:
            raise HTTPException(status_code=413, detail="Payload too large")
    return bytes(body)


@app.post("/webhook")
@app.post("/webhook/{channel}")
async def handle_webhook(request: Request, background: BackgroundTasks):
    body = await _read_body(request)
    if not valid_signature(settings.META_APP_SECRET, body, request.headers.get("x-hub-signature-256")):
        logger.warning("Rejected a webhook request with a missing or wrong signature.")
        raise HTTPException(status_code=403, detail="Bad signature")

    try:
        messages = extract_messages(json.loads(body))
    except (ValueError, TypeError, AttributeError):
        raise HTTPException(status_code=400, detail="Bad payload")

    # Answer Meta right away; the model call happens after the response.
    for message in messages:
        if seen_messages.is_duplicate(message["message_id"]):
            continue
        if not rate_limiter.allow(message["sender_id"], settings.MAX_MESSAGES_PER_MINUTE):
            logger.warning("Rate limit hit for sender %s", mask_id(message["sender_id"]))
            continue
        background.add_task(reply_to, **message)

    return Response(content="OK", status_code=200)


def extract_messages(payload: dict) -> list[dict]:
    """Turn a WhatsApp, Messenger or Instagram payload into a flat list of messages."""
    platform = {"whatsapp_business_account": "whatsapp", "instagram": "instagram"}.get(
        payload.get("object"), "facebook"
    )
    found = []

    for entry in payload.get("entry") or []:
        # WhatsApp: entry[].changes[].value.messages[]
        for change in entry.get("changes") or []:
            if change.get("field") != "messages":
                continue
            for msg in (change.get("value") or {}).get("messages") or []:
                kind = msg.get("type", "")
                text = (msg.get("text") or {}).get("body", "") if kind == "text" else f"[{kind} received]"
                found.append((msg.get("from"), msg.get("id"), text))

        # Messenger and Instagram: entry[].messaging[]
        for event in entry.get("messaging") or []:
            message = event.get("message") or {}
            # Echoes are our own replies coming back.
            if not message or message.get("is_echo"):
                continue
            text = message.get("text") or ("[attachment received]" if message.get("attachments") else "")
            found.append(((event.get("sender") or {}).get("id"), message.get("mid"), text))

    return [
        {
            "platform": platform,
            "sender_id": str(sender)[:128],
            "message_id": str(message_id or "")[:256],
            "text": str(text)[: settings.MAX_MESSAGE_CHARS],
        }
        for sender, message_id, text in found
        if sender and text
    ]


def reply_to(platform: str, sender_id: str, message_id: str, text: str) -> None:
    logger.info("Message on %s from %s (%d chars)", platform, mask_id(sender_id), len(text))
    try:
        reply = process_message(user_id=sender_id, platform=platform, message_text=text)
        send_message(platform=platform, recipient_id=sender_id, message=reply)
    except Exception as e:
        # Only the type: exception text can contain the patient's message.
        logger.error("Could not handle a message: %s", type(e).__name__)


@app.get("/health")
async def health_check():
    return {"status": "healthy", "demo_mode": settings.DEMO_MODE}


class DemoMessage(BaseModel):
    session: str = Field(pattern=r"^[A-Za-z0-9\-]{1,40}$")
    text: str = Field(min_length=1, max_length=1000)


# The browser chat exists only in demo mode.
if settings.DEMO_MODE:

    @app.get("/demo")
    async def demo_page():
        return FileResponse(STATIC_DIR / "demo.html")

    @app.post("/demo/chat")
    def demo_chat(message: DemoMessage):
        return {"reply": process_message(user_id=message.session, platform="demo", message_text=message.text)}
