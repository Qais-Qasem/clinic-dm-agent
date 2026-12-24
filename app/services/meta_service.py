import logging

import requests

from app.config import settings
from app.security import mask_id

logger = logging.getLogger(__name__)

META_BASE_URL = "https://graph.facebook.com/v18.0"


def send_message(platform: str, recipient_id: str, message: str) -> bool:
    """Send a reply through the Meta Graph API. Does nothing in demo mode."""
    if settings.DEMO_MODE:
        return True

    if platform == "whatsapp":
        url = f"{META_BASE_URL}/{settings.WHATSAPP_PHONE_NUMBER_ID}/messages"
        payload = {"messaging_product": "whatsapp", "to": recipient_id, "type": "text", "text": {"body": message}}
    elif platform in ("facebook", "instagram"):
        url = f"{META_BASE_URL}/me/messages"
        payload = {"recipient": {"id": recipient_id}, "message": {"text": message[:1000]}}
    else:
        logger.warning("Unknown platform: %s", platform)
        return False

    try:
        response = requests.post(
            url,
            json=payload,
            headers={"Authorization": f"Bearer {settings.META_ACCESS_TOKEN}"},
            timeout=10,
        )
        response.raise_for_status()
        return True
    except requests.RequestException as e:
        status = getattr(e.response, "status_code", None)
        logger.error("Send failed on %s to %s: %s %s", platform, mask_id(recipient_id), type(e).__name__, status)
        return False
