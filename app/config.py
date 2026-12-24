from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8",
                                      env_ignore_empty=True, extra="ignore")

    # Demo mode: a keyword stand-in replaces the model and nothing is sent to Meta.
    DEMO_MODE: bool = False

    GROQ_API_KEY: str = ""
    GROQ_MODEL: str = "llama-3.3-70b-versatile"
    EMBEDDING_MODEL: str = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"

    # No defaults on purpose: the webhook refuses requests until these are set.
    META_VERIFY_TOKEN: str = ""
    META_APP_SECRET: str = ""
    META_ACCESS_TOKEN: str = ""
    WHATSAPP_PHONE_NUMBER_ID: str = ""

    DATABASE_URL: str = "sqlite:///clinic.db"

    CLINIC_GOOGLE_MAPS_URL: str = "https://example.com/map"
    CLINIC_NAME: str = "Cedar Smile Dental Clinic"
    CLINIC_NAME_AR: str = "عيادة سيدر سمايل"
    CLINIC_PHONE: str = "+1-555-010-0100"

    MAX_BODY_BYTES: int = 100_000
    MAX_MESSAGE_CHARS: int = 1000
    MAX_MESSAGES_PER_MINUTE: int = 15
    MAX_UPCOMING_APPOINTMENTS: int = 2


settings = Settings()
