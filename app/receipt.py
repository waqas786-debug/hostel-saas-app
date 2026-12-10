from datetime import datetime


def generate_receipt_number(hostel_id: int, invoice_id: int) -> str:
    """Unique receipt number generate karta hai, e.g. REC-1-202612-004."""
    ym = datetime.utcnow().strftime("%Y%m")
    return f"REC-{hostel_id}-{ym}-{invoice_id:03d}"


def build_receipt_payload(
    receipt_number: str,
    hostel: dict,
    tenant_name: str,
    room_number: str,
    bed_code: str,
    billing_month: str,
    rent_amount: float,
    electricity_amount: float,
    late_fee: float,
    paid_amount: float,
    payment_method: str,
    deposit_held: float = 0.0,
) -> dict:
    """White-label branded receipt ka structured data aur WhatsApp text banata hai."""
    total_amount = round(rent_amount + electricity_amount + late_fee, 2)
    balance_due = round(max(0.0, total_amount - paid_amount), 2)
    issued_at = datetime.now().strftime("%d %b %Y, %I:%M %p")

    whatsapp_text = (
        f"*{hostel['name']} — Payment Receipt*\n"
        f"Receipt #: `{receipt_number}`\n"
        f"Date: {issued_at}\n"
        f"Tenant: {tenant_name} (Room {room_number} / Bed {bed_code})\n"
        f"Month: {billing_month}\n"
        f"------------------------\n"
        f"Kiraya: Rs. {rent_amount:,.0f}\n"
        f"Bijli Bill: Rs. {electricity_amount:,.0f}\n"
        f"Late Fee: Rs. {late_fee:,.0f}\n"
        f"*Paid Amount: Rs. {paid_amount:,.0f}* ({payment_method.upper()})\n"
        f"Balance Due: Rs. {balance_due:,.0f}\n"
        f"Security Deposit Held: Rs. {deposit_held:,.0f}\n"
        f"------------------------\n"
        f"{hostel.get('receipt_footer', 'Thank you!')}"
    )

    return {
        "receipt_number": receipt_number,
        "issued_at": issued_at,
        "status": "PAID" if balance_due == 0 else "PARTIAL",
        "brand": {
            "name": hostel["name"],
            "logo_text": hostel.get("logo_text", "PG"),
            "primary_color": hostel.get("primary_color", "#2563eb"),
            "secondary_color": hostel.get("secondary_color", "#1e40af"),
            "address": hostel["address"],
            "phone": hostel["phone"],
            "footer": hostel.get("receipt_footer", "Thank you for staying with us!"),
        },
        "tenant": {
            "name": tenant_name,
            "room_number": room_number,
            "bed_code": bed_code,
            "billing_month": billing_month,
        },
        "breakdown": {
            "rent_amount": rent_amount,
            "electricity_amount": electricity_amount,
            "late_fee": late_fee,
            "total_amount": total_amount,
            "paid_amount": paid_amount,
            "balance_due": balance_due,
            "deposit_held": deposit_held,
            "payment_method": payment_method.upper(),
        },
        "whatsapp_text": whatsapp_text,
    }