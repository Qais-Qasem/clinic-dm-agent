import json

from langchain_core.tools import tool

from app.services.booking_service import check_availability, create_booking


@tool
def get_doctor_availability(doctor_name: str, date: str) -> str:
    """Check free appointment slots for a doctor on a date (YYYY-MM-DD)."""
    return json.dumps(check_availability(doctor_name, date), ensure_ascii=False)


def book_appointment(args: dict, user_id: str, platform: str) -> str:
    """Book a slot. user_id and platform come from the webhook, never from the model."""
    result = create_booking(
        patient_name=args.get("patient_name", ""),
        phone=args.get("phone", ""),
        doctor_name=args.get("doctor_name", ""),
        datetime_str=args.get("datetime_str", ""),
        user_id=user_id,
        platform=platform,
    )
    return json.dumps(result, ensure_ascii=False)
