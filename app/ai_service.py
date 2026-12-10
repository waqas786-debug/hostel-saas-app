import json
import os
from dotenv import load_dotenv
from google import genai
from google.genai import types

load_dotenv()

MODEL_NAME = "gemini-2.5-flash"


def _get_client():
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key or api_key == "your_gemini_api_key_here":
        return None
    return genai.Client(api_key=api_key)


def _clean_json(text: str) -> dict:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.split("\n", 1)[-1]
        if cleaned.endswith("```"):
            cleaned = cleaned.rsplit("```", 1)[0]
    return json.loads(cleaned.strip())


def scan_meter_image(image_bytes: bytes, mime_type: str, prev_reading: float) -> dict:
    """Meter ki photo se reading digits extract karta hai."""
    client = _get_client()
    if not client:
        suggested = round(prev_reading + 42.0, 1)
        return {
            "reading": suggested,
            "confidence": "demo-fallback",
            "note": "GEMINI_API_KEY set nahi hai; demo reading suggest ki gayi hai.",
        }

    prompt = (
        "You are an electricity sub-meter OCR reader. Look closely at the meter display/dial "
        "and return ONLY valid JSON with keys: "
        '{"reading": <number>, "confidence": "high"|"medium"|"low", "note": "<short observation>"}.'
    )
    response = client.models.generate_content(
        model=MODEL_NAME,
        contents=[
            types.Part.from_bytes(data=image_bytes, mime_type=mime_type or "image/jpeg"),
            prompt,
        ],
    )
    try:
        data = _clean_json(response.text or "{}")
        reading_val = float(data.get("reading", prev_reading))
        return {
            "reading": reading_val,
            "confidence": data.get("confidence", "medium"),
            "note": data.get("note", "AI meter scan complete."),
        }
    except Exception:
        return {
            "reading": prev_reading,
            "confidence": "low",
            "note": "Reading clearly parse nahi ho saki; manually check karein.",
        }


def scan_cnic_image(image_bytes: bytes, mime_type: str) -> dict:
    """ID card / CNIC photo se tenant ki basic details nikalta hai."""
    client = _get_client()
    if not client:
        return {
            "full_name": "",
            "cnic_number": "",
            "address": "",
            "note": "GEMINI_API_KEY set nahi hai; details manually enter karein.",
        }

    prompt = (
        "Extract identity fields from this ID/CNIC image and return ONLY valid JSON with keys: "
        '{"full_name": "<string>", "cnic_number": "<string>", "address": "<string>"}. '
        "Use empty string if a field is unreadable."
    )
    response = client.models.generate_content(
        model=MODEL_NAME,
        contents=[
            types.Part.from_bytes(data=image_bytes, mime_type=mime_type or "image/jpeg"),
            prompt,
        ],
    )
    try:
        data = _clean_json(response.text or "{}")
        return {
            "full_name": str(data.get("full_name", "")).strip(),
            "cnic_number": str(data.get("cnic_number", "")).strip(),
            "address": str(data.get("address", "")).strip(),
            "note": "AI ID scan complete.",
        }
    except Exception:
        return {
            "full_name": "",
            "cnic_number": "",
            "address": "",
            "note": "ID details auto-fill nahi ho sakein.",
        }


def triage_complaint(description: str) -> dict:
    """Tenant ki complaint ko category aur priority mein classify karta hai."""
    client = _get_client()
    if not client:
        text = description.lower()
        if any(k in text for k in ["ac", "bijli", "light", "meter", "fan", "voltage"]):
            return {"category": "Bijli / AC", "priority": "high"}
        if any(k in text for k in ["paani", "water", "leak", "pipe", "geyser", "washroom"]):
            return {"category": "Plumbing / Paani", "priority": "high"}
        if any(k in text for k in ["wifi", "net", "internet"]):
            return {"category": "Wi-Fi", "priority": "medium"}
        if any(k in text for k in ["khana", "mess", "lunch", "dinner", "breakfast"]):
            return {"category": "Mess / Khana", "priority": "medium"}
        return {"category": "Safai / General", "priority": "low"}

    prompt = (
        "Classify this PG/hostel tenant complaint into category and priority. "
        "Return ONLY valid JSON: "
        '{"category": "Bijli / AC" | "Plumbing / Paani" | "Wi-Fi" | "Mess / Khana" | "Safai / General", '
        '"priority": "high" | "medium" | "low"}.\n'
        f"Complaint: {description}"
    )
    response = client.models.generate_content(model=MODEL_NAME, contents=prompt)
    try:
        data = _clean_json(response.text or "{}")
        return {
            "category": str(data.get("category", "Safai / General")),
            "priority": str(data.get("priority", "medium")).lower(),
        }
    except Exception:
        return {"category": "Safai / General", "priority": "medium"}


def ask_malik_assistant(question: str, summary_context: dict) -> str:
    """Malik ke sawalon ka live PG summary data ki madad se jawab deta hai."""
    client = _get_client()
    if not client:
        return (
            f"Summary ({summary_context.get('hostel_name')}): "
            f"Collected Rent Rs. {summary_context.get('collected_rent', 0):,.0f}, "
            f"Pending Rent Rs. {summary_context.get('pending_rent', 0):,.0f}, "
            f"Deposits Held Rs. {summary_context.get('deposits_held', 0):,.0f}, "
            f"Vacant Beds: {summary_context.get('vacant_beds', 0)}, "
            f"Upcoming Vacant Beds: {summary_context.get('notice_beds', 0)}, "
            f"Net Profit: Rs. {summary_context.get('net_profit', 0):,.0f}."
        )

    prompt = (
        "You are a helpful financial & operations assistant for a PG/Hostel owner (Malik). "
        "Answer concisely in clear Roman Urdu / simple English matching the user's question, "
        "using ONLY the provided live metrics.\n\n"
        f"Live Metrics: {json.dumps(summary_context)}\n"
        f"Malik Question: {question}"
    )
    response = client.models.generate_content(model=MODEL_NAME, contents=prompt)
    return (response.text or "").strip()