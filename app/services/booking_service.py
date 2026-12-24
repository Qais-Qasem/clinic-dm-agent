import logging
import re
from datetime import date as Date, datetime

from sqlalchemy.orm import Session

from app.config import settings
from app.database import Appointment, AppointmentSlot, Doctor, SessionLocal

logger = logging.getLogger(__name__)


def _fail(message: str, message_ar: str, **extra) -> dict:
    return {"success": False, "message": message, "message_ar": message_ar, **extra}


def get_doctor_by_name(db: Session, doctor_name: str) -> Doctor | None:
    name = re.sub(r"^\s*(dr\.?\s+|د\.\s*|دكتورة?\s+|الدكتورة?\s+)", "", str(doctor_name), flags=re.I).strip()
    # A short or empty string would otherwise match the first doctor in the table.
    if len(name) < 3:
        return None
    return (
        db.query(Doctor)
        .filter(Doctor.name.icontains(name, autoescape=True) | Doctor.name_ar.contains(name, autoescape=True))
        .first()
    )


def _is_past(day: str) -> bool | None:
    try:
        return datetime.strptime(day, "%Y-%m-%d").date() <= Date.today()
    except ValueError:
        return None


def check_availability(doctor_name: str, date: str) -> dict:
    if _is_past(date) is not False:
        return _fail("Please give a future date as YYYY-MM-DD.", "الرجاء إدخال تاريخ قادم بصيغة YYYY-MM-DD.", slots=[])

    db = SessionLocal()
    try:
        doctor = get_doctor_by_name(db, doctor_name)
        if not doctor:
            return _fail("Doctor not found.", "لم يتم العثور على الطبيب.", slots=[])

        slots = (
            db.query(AppointmentSlot)
            .filter(
                AppointmentSlot.doctor_id == doctor.id,
                AppointmentSlot.date == date,
                AppointmentSlot.is_booked.is_(False),
            )
            .order_by(AppointmentSlot.start_time)
            .all()
        )
        times = [f"{s.start_time} - {s.end_time}" for s in slots]
        return {
            "success": True,
            "doctor_name": doctor.name,
            "doctor_name_ar": doctor.name_ar,
            "date": date,
            "message": f"{len(times)} free slot(s) for {doctor.name} on {date}.",
            "message_ar": f"يوجد {len(times)} موعد متاح لدى {doctor.name_ar} بتاريخ {date}.",
            "slots": times,
        }
    finally:
        db.close()


def create_booking(
    patient_name: str,
    phone: str,
    doctor_name: str,
    datetime_str: str,
    user_id: str,
    platform: str,
) -> dict:
    patient_name = str(patient_name).strip()
    phone = str(phone).strip()
    if not 2 <= len(patient_name) <= 80 or not re.fullmatch(r"\+?[\d\s\-]{7,20}", phone):
        return _fail("I need a real name and phone number.", "أحتاج إلى اسم ورقم هاتف صحيحين.")

    parts = str(datetime_str).strip().split()
    if len(parts) < 2 or _is_past(parts[0]) is not False:
        return _fail("Use a future date and time: YYYY-MM-DD HH:MM.", "استخدم تاريخاً قادماً بصيغة YYYY-MM-DD HH:MM.")
    day, start_time = parts[0], parts[1].split("-")[0]

    db = SessionLocal()
    try:
        doctor = get_doctor_by_name(db, doctor_name)
        if not doctor:
            return _fail("Doctor not found.", "لم يتم العثور على الطبيب.")

        # One chat account should not be able to fill the whole calendar.
        upcoming = (
            db.query(Appointment)
            .join(AppointmentSlot, Appointment.slot_id == AppointmentSlot.id)
            .filter(
                Appointment.patient_user_id == user_id,
                Appointment.patient_platform == platform,
                AppointmentSlot.date > Date.today().isoformat(),
            )
            .count()
        )
        if upcoming >= settings.MAX_UPCOMING_APPOINTMENTS:
            return _fail(
                "You already have the maximum number of upcoming appointments. Please call the clinic.",
                "لديك الحد الأقصى من المواعيد القادمة. يرجى الاتصال بالعيادة.",
            )

        slot = (
            db.query(AppointmentSlot)
            .filter(
                AppointmentSlot.doctor_id == doctor.id,
                AppointmentSlot.date == day,
                AppointmentSlot.start_time == start_time,
            )
            .first()
        )
        # Claim the slot in one UPDATE so two chats cannot both get it.
        claimed = slot and (
            db.query(AppointmentSlot)
            .filter(AppointmentSlot.id == slot.id, AppointmentSlot.is_booked.is_(False))
            .update({"is_booked": True}, synchronize_session=False)
        )
        if not claimed:
            db.rollback()
            return _fail("That time is not available.", "هذا الموعد غير متاح.")

        appointment = Appointment(
            slot_id=slot.id,
            doctor_id=doctor.id,
            patient_name=patient_name,
            patient_phone=phone,
            patient_platform=platform,
            patient_user_id=user_id,
        )
        db.add(appointment)
        db.commit()

        return {
            "success": True,
            "appointment_id": appointment.id,
            "doctor_name": doctor.name,
            "doctor_name_ar": doctor.name_ar,
            "date": day,
            "time": f"{slot.start_time} - {slot.end_time}",
            "maps_url": settings.CLINIC_GOOGLE_MAPS_URL,
            "message": f"Booking #{appointment.id} confirmed with {doctor.name} on {day} at {start_time}.",
            "message_ar": f"تم تأكيد الحجز رقم {appointment.id} مع {doctor.name_ar} بتاريخ {day} الساعة {start_time}.",
        }
    except Exception as e:
        db.rollback()
        logger.error("Booking failed: %s", type(e).__name__)
        return _fail("Booking failed, please try again.", "فشل الحجز، يرجى المحاولة مرة أخرى.")
    finally:
        db.close()
