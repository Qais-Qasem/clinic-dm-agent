# Clinic DM Agent

A backend that answers a dental clinic's WhatsApp, Messenger and Instagram messages in Arabic or English, looks up clinic facts, and books appointments.

The clinic, doctors, prices and phone number in this repo are all invented.

![The demo chat](docs/demo.png)

## بالعربي

مساعد يرد على رسائل عيادة أسنان في واتساب وماسنجر وإنستغرام بالعربية أو الإنجليزية، ويجيب عن الأسعار والدوام ويحجز المواعيد.
هذه نسخة عامة بعيادة وأطباء وأسعار مخترعة، ولا تحتوي على أي بيانات مرضى.
يمكن تشغيلها في وضع تجريبي بدون أي مفاتيح.

## The problem

Clinics get the same questions by direct message all day, and a booking usually takes several replies.

## How it works

1. Meta posts a message to `/webhook`. The app checks the signature, answers 200 and handles the message in the background.
2. A model on Groq gets the chat history and three tools: search the clinic knowledge, check a doctor's free slots, book a slot.
3. The knowledge is a JSON file turned into LangChain documents and stored in ChromaDB with a sentence embedding model.
4. Appointments and history are kept in SQLite through SQLAlchemy. The reply goes back through the Meta Graph API.

## Results

Retrieval test on the invented knowledge file: 8 English and 8 Arabic questions I wrote, checking whether the right document comes first or in the top five.

| embedding model | English top 1 | English top 5 | Arabic top 1 | Arabic top 5 |
|---|---|---|---|---|
| all-MiniLM-L6-v2 (what I used first) | 7/8 | 8/8 | 4/8 | 5/8 |
| paraphrase-multilingual-MiniLM-L12-v2 (now) | 8/8 | 8/8 | 6/8 | 8/8 |

The tests run without keys or downloads. They cover the signature check, size and rate limits, duplicate deliveries, booking and the demo page.

I have not measured the answers of the live model, and this repo's copy has not been run against the real Groq or Meta APIs.

## Run it

```bash
pip install -r requirements.txt
python -m pytest

# demo chat at http://127.0.0.1:8000/demo
DEMO_MODE=true uvicorn app.main:app          # PowerShell: $env:DEMO_MODE="true"; uvicorn app.main:app
```

Demo mode replaces the model with a small keyword matcher, searches the knowledge by shared words and sends nothing to Meta. It only understands simple phrasings such as `Book Dr. Saleh on 2027-01-10 at 10:00 for Sam, phone 0000000000`.

For real use, copy `.env.example` to `.env`, fill in the keys, leave `DEMO_MODE=false`, and point the Meta webhook at `https://your-host/webhook`.

## Security

- POST requests need a valid `X-Hub-Signature-256`. With no app secret set, everything is refused.
- The verify token has no default.
- Body size, message length and messages per minute are limited.
- Logs hold a short hash of the sender and the message length, not the number or the text.
- The sender's id comes from the webhook, not the model, and each chat can hold two upcoming appointments.

Patient names, phone numbers and messages are stored unencrypted in the database, and messages are sent to Groq. A real clinic needs consent, a privacy policy, a retention period and disk encryption before using this.

## What I fixed for this version

The webhook accepted unsigned requests, had a public default verify token and logged whole payloads. Language detection counted Arabic words against Latin and Arabic letters, so many Arabic messages were treated as English. Instagram messages were labelled as Messenger. Appointment slots were seeded for fixed dates. The model got only one round of tool calls, and two chats could book the same slot.

## What I would improve

A queue instead of in-process background tasks, so messages survive a restart and limits work across several workers. Cancel and reschedule tools. A human handover. An evaluation of the model's replies on real phrasings, especially Arabic dialects.
