from datetime import date, datetime, timedelta, timezone

from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Integer, String, create_engine
from sqlalchemy.orm import declarative_base, relationship, sessionmaker

from app.config import settings

engine = create_engine(settings.DATABASE_URL, connect_args={"check_same_thread": False})
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()


def _now() -> datetime:
    return datetime.now(timezone.utc)


class Doctor(Base):
    __tablename__ = "doctors"

    id = Column(Integer, primary_key=True)
    name = Column(String, nullable=False)
    name_ar = Column(String, nullable=False)
    specialization = Column(String, nullable=False)
    specialization_ar = Column(String, nullable=False)


class AppointmentSlot(Base):
    __tablename__ = "appointment_slots"

    id = Column(Integer, primary_key=True)
    doctor_id = Column(Integer, ForeignKey("doctors.id"), nullable=False)
    date = Column(String, nullable=False)
    start_time = Column(String, nullable=False)
    end_time = Column(String, nullable=False)
    is_booked = Column(Boolean, default=False)

    doctor = relationship("Doctor")


class Appointment(Base):
    __tablename__ = "appointments"

    id = Column(Integer, primary_key=True)
    slot_id = Column(Integer, ForeignKey("appointment_slots.id"), nullable=False)
    doctor_id = Column(Integer, ForeignKey("doctors.id"), nullable=False)
    patient_name = Column(String, nullable=False)
    patient_phone = Column(String, nullable=False)
    patient_platform = Column(String, nullable=False)
    patient_user_id = Column(String, nullable=False, index=True)
    status = Column(String, default="confirmed")
    created_at = Column(DateTime, default=_now)


class ConversationHistory(Base):
    __tablename__ = "conversation_history"

    id = Column(Integer, primary_key=True)
    user_id = Column(String, nullable=False, index=True)
    platform = Column(String, nullable=False)
    role = Column(String, nullable=False)
    content = Column(String, nullable=False)
    created_at = Column(DateTime, default=_now)


def init_db():
    Base.metadata.create_all(bind=engine)


# Invented doctors, matching app/data/clinic_knowledge.json
DOCTORS = [
    ("Dr. Rami Haddad", "د. رامي حداد", "Orthodontics", "تقويم الأسنان"),
    ("Dr. Lina Saleh", "د. لينا صالح", "General Dentistry", "طب الأسنان العام"),
    ("Dr. Tareq Mansour", "د. طارق منصور", "Oral Surgery", "جراحة الفم"),
    ("Dr. Dana Khoury", "د. دانا خوري", "Cosmetic Dentistry", "تجميل الأسنان"),
]

TIME_SLOTS = [
    ("09:00", "09:30"), ("09:30", "10:00"), ("10:00", "10:30"), ("10:30", "11:00"),
    ("11:00", "11:30"), ("14:00", "14:30"), ("14:30", "15:00"), ("15:00", "15:30"),
    ("15:30", "16:00"), ("16:00", "16:30"),
]


def seed_data(days_ahead: int = 14):
    """Add the demo doctors once, then make sure the coming days have slots."""
    db = SessionLocal()
    try:
        if db.query(Doctor).count() == 0:
            db.add_all(
                Doctor(name=n, name_ar=a, specialization=s, specialization_ar=sa)
                for n, a, s, sa in DOCTORS
            )
            db.flush()

        for offset in range(1, days_ahead + 1):
            day = date.today() + timedelta(days=offset)
            if day.weekday() == 4:  # closed on Friday
                continue
            if db.query(AppointmentSlot).filter(AppointmentSlot.date == day.isoformat()).first():
                continue
            for doctor in db.query(Doctor).all():
                db.add_all(
                    AppointmentSlot(doctor_id=doctor.id, date=day.isoformat(), start_time=start, end_time=end)
                    for start, end in TIME_SLOTS
                )
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
