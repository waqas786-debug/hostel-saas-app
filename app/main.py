import hashlib
import hmac
import base64
import json
import os
from datetime import datetime
from fastapi import FastAPI, Depends, HTTPException, UploadFile, File, Form, Header
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from fastapi.requests import Request
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.database import Base, engine, get_db
from app.models import (
    Hostel, User, Room, Bed, Tenancy, MeterReading, Invoice, Complaint, Expense, MessMenu
)
from app.billing import (
    calculate_meter_bill,
    calculate_late_fee,
    calculate_move_out_settlement,
)
from app.receipt import generate_receipt_number, build_receipt_payload
from app.ai_service import (
    scan_meter_image,
    scan_cnic_image,
    triage_complaint,
    ask_malik_assistant,
)

Base.metadata.create_all(bind=engine)

app = FastAPI(title="Enterprise White-Label AI Hostel & PG SaaS")
templates = Jinja2Templates(directory="templates")

SECRET_KEY = os.getenv("APP_SECRET_KEY", "pg-saas-enterprise-secret-2026")


# ---------------- Security & Token Helpers ----------------
def hash_password(password: str) -> str:
    salt = "pg_saas_salt_v1"
    return hashlib.sha256(f"{salt}:{password}".encode("utf-8")).hexdigest()


def verify_password(password: str, password_hash: str) -> bool:
    return hmac.compare_digest(hash_password(password), password_hash)


def create_token(user: User) -> str:
    payload = json.dumps({
        "user_id": user.id,
        "hostel_id": user.hostel_id,
        "role": user.role,
        "email": user.email,
    }).encode("utf-8")
    b64 = base64.urlsafe_b64encode(payload).decode("utf-8")
    sig = hmac.new(SECRET_KEY.encode("utf-8"), b64.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{b64}.{sig}"


def decode_token(token: str) -> dict:
    try:
        b64, sig = token.split(".", 1)
        expected_sig = hmac.new(SECRET_KEY.encode("utf-8"), b64.encode("utf-8"), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig, expected_sig):
            raise ValueError("Invalid signature")
        return json.loads(base64.urlsafe_b64decode(b64.encode("utf-8")).decode("utf-8"))
    except Exception:
        raise HTTPException(status_code=401, detail="Invalid or expired session token. Please log in again.")


def get_current_user(authorization: str = Header(None), db: Session = Depends(get_db)) -> User:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Authentication required. Please log in.")
    token = authorization.split(" ", 1)[1].strip()
    data = decode_token(token)
    user = db.query(User).filter(User.id == data["user_id"], User.is_active == True).first()
    if not user:
        raise HTTPException(status_code=401, detail="User account not found or inactive.")
    return user


def require_roles(*allowed_roles: str):
    def _checker(current_user: User = Depends(get_current_user)) -> User:
        if current_user.role not in allowed_roles:
            raise HTTPException(
                status_code=403,
                detail=f"Access denied. Role '{current_user.role}' is not authorized for this action."
            )
        return current_user
    return _checker


# ---------------- Pydantic Schemas ----------------
class RegisterIn(BaseModel):
    role: str  # malik | manager | tenant
    full_name: str
    email: str
    password: str
    phone: str
    cnic_number: str = ""
    address: str = ""
    # For Malik registering a new hostel:
    hostel_name: str = ""
    hostel_address: str = ""
    electricity_rate: float = 55.0
    # For Manager or Tenant joining an existing hostel:
    hostel_id: int | None = None
    bed_id: int | None = None
    deposit_amount: float = 15000.0


class LoginIn(BaseModel):
    email: str
    password: str


class WhiteLabelUpdate(BaseModel):
    name: str
    logo_text: str = "PG"
    primary_color: str = "#4f46e5"
    secondary_color: str = "#3730a3"
    address: str
    phone: str
    electricity_rate: float = 55.0
    rent_due_day: int = 5
    late_fee_per_day: float = 100.0
    mess_included: bool = True
    receipt_footer: str = "Computer-generated official receipt. Thank you for staying with us."


class RoomCreateIn(BaseModel):
    room_number: str
    floor: str = "1st Floor"
    meter_number: str
    last_meter_reading: float = 0.0
    capacity: int = 2


class BedCreateOrUpdateIn(BaseModel):
    room_id: int | None = None
    bed_code: str
    monthly_rent: float
    status: str = "vacant"
    expected_vacant_date: str | None = None


class TenantUpdateIn(BaseModel):
    full_name: str
    phone: str
    cnic_number: str = ""
    address: str = ""
    deposit_amount: float = 0.0


class InvoiceUpdateIn(BaseModel):
    rent_amount: float
    electricity_amount: float
    late_fee: float
    status: str
    payment_method: str | None = "cash"


class StaffCreateIn(BaseModel):
    full_name: str
    email: str
    password: str
    phone: str
    role: str = "manager"


class MeterEntryIn(BaseModel):
    room_id: int
    billing_month: str = "2026-12"
    curr_reading: float
    photo_name: str | None = None
    ai_scanned: bool = False


class PayInvoiceIn(BaseModel):
    payment_method: str = "online"
    paid_amount: float | None = None


class ComplaintIn(BaseModel):
    description: str


class ComplaintStatusIn(BaseModel):
    status: str


class LeaveNoticeIn(BaseModel):
    expected_vacant_date: str


class MessMenuIn(BaseModel):
    day_of_week: str
    breakfast: str
    lunch: str
    dinner: str


class OnboardingIn(BaseModel):
    bed_id: int
    full_name: str
    email: str
    password: str = "tenant123"
    phone: str
    cnic_number: str = ""
    address: str = ""
    deposit_amount: float = 15000.0
    join_date: str = "2026-12-01"
    billing_month: str = "2026-12"


class SettlementIn(BaseModel):
    tenancy_id: int
    unpaid_rent: float = 0.0
    final_electricity_bill: float = 0.0
    damage_charges: float = 0.0


class ExpenseIn(BaseModel):
    title: str
    category: str = "General"
    amount: float
    expense_date: str = "2026-12-09"


class AssistantIn(BaseModel):
    question: str


# ---------------- Seed Demo Data ----------------
def seed_if_empty(db: Session):
    if db.query(Hostel).count() > 0:
        return

    h1 = Hostel(
        name="Royal Executive Boys Hostel",
        slug="royal-executive",
        logo_text="RE",
        primary_color="#4f46e5",
        secondary_color="#3730a3",
        address="Block G, Johar Town, Lahore",
        phone="+92-300-1234567",
        electricity_rate=55.0,
        rent_due_day=5,
        late_fee_per_day=100.0,
        mess_included=True,
        receipt_footer="Official Computer-Generated Receipt • Royal Executive Boys Hostel",
    )
    h2 = Hostel(
        name="GreenView Girls Residency",
        slug="greenview-girls",
        logo_text="GV",
        primary_color="#059669",
        secondary_color="#047857",
        address="F-10 Markaz, Islamabad",
        phone="+92-321-9876543",
        electricity_rate=60.0,
        rent_due_day=5,
        late_fee_per_day=150.0,
        mess_included=True,
        receipt_footer="Official Computer-Generated Receipt • GreenView Girls Residency",
    )
    db.add_all([h1, h2])
    db.flush()

    # Demo accounts for Hostel 1
    malik1 = User(
        hostel_id=h1.id, role="malik", full_name="Tariq Mahmood (Owner)",
        email="owner@royal.com", password_hash=hash_password("owner123"), phone="+92-300-0000001"
    )
    mgr1 = User(
        hostel_id=h1.id, role="manager", full_name="Kamran Siddiqui (Manager)",
        email="manager@royal.com", password_hash=hash_password("manager123"), phone="+92-300-0000002"
    )
    t1 = User(
        hostel_id=h1.id, role="tenant", full_name="Ali Raza",
        email="ali@royal.com", password_hash=hash_password("tenant123"), phone="+92-301-5551111",
        cnic_number="35202-1234567-1", address="Model Town, Lahore"
    )
    t2 = User(
        hostel_id=h1.id, role="tenant", full_name="Usman Tariq",
        email="usman@royal.com", password_hash=hash_password("tenant123"), phone="+92-302-5552222",
        cnic_number="35202-7654321-9", address="Sargodha"
    )
    db.add_all([malik1, mgr1, t1, t2])
    db.flush()

    for idx, h in enumerate([h1, h2]):
        r1 = Room(hostel_id=h.id, room_number="101", floor="1st Floor", meter_number=f"MTR-{h.id}-101", last_meter_reading=1200.0, capacity=2)
        r2 = Room(hostel_id=h.id, room_number="102", floor="1st Floor", meter_number=f"MTR-{h.id}-102", last_meter_reading=850.0, capacity=2)
        db.add_all([r1, r2])
        db.flush()

        b101a = Bed(hostel_id=h.id, room_id=r1.id, bed_code="101-A", monthly_rent=18000.0, status="occupied" if idx == 0 else "vacant")
        b101b = Bed(hostel_id=h.id, room_id=r1.id, bed_code="101-B", monthly_rent=18000.0, status="notice_period" if idx == 0 else "vacant", expected_vacant_date="2026-12-25" if idx == 0 else None)
        b102a = Bed(hostel_id=h.id, room_id=r2.id, bed_code="102-A", monthly_rent=15000.0, status="vacant")
        b102b = Bed(hostel_id=h.id, room_id=r2.id, bed_code="102-B", monthly_rent=15000.0, status="vacant")
        db.add_all([b101a, b101b, b102a, b102b])
        db.flush()

        if idx == 0:
            ten1 = Tenancy(hostel_id=h.id, tenant_id=t1.id, bed_id=b101a.id, join_date="2026-06-01", deposit_amount=18000.0, is_active=True)
            ten2 = Tenancy(hostel_id=h.id, tenant_id=t2.id, bed_id=b101b.id, join_date="2026-08-10", leave_date="2026-12-25", deposit_amount=18000.0, is_active=True)
            db.add_all([ten1, ten2])
            db.flush()

            inv1 = Invoice(
                hostel_id=h.id, tenancy_id=ten1.id, billing_month="2026-12",
                rent_amount=18000.0, electricity_amount=2200.0, late_fee=0.0,
                total_amount=20200.0, paid_amount=20200.0, status="paid",
                payment_method="bank_transfer", receipt_number=f"REC-{h.id}-202612-001",
                paid_at=datetime.utcnow()
            )
            inv2 = Invoice(
                hostel_id=h.id, tenancy_id=ten2.id, billing_month="2026-12",
                rent_amount=18000.0, electricity_amount=1650.0, late_fee=0.0,
                total_amount=19650.0, paid_amount=0.0, status="pending"
            )
            db.add_all([inv1, inv2])

            db.add(Complaint(
                hostel_id=h.id, tenant_id=t2.id, room_id=r1.id,
                category="Electricity / HVAC", priority="high",
                description="Room 101 air conditioner cooling efficiency has dropped; sub-meter inspection requested.",
                status="open"
            ))

        db.add_all([
            Expense(hostel_id=h.id, title="Monthly Mess Provisions & Groceries", category="Dining / Mess", amount=24000.0, expense_date="2026-12-03"),
            Expense(hostel_id=h.id, title="Facility Staff Payroll", category="Payroll", amount=22000.0, expense_date="2026-12-05"),
        ])

        days = [
            ("Monday", "Paratha, Omelette, Tea", "Chicken Pulao, Raita", "Lentil Curry, Steamed Rice, Salad"),
            ("Tuesday", "Halwa Puri, Chickpea Curry", "Seasonal Vegetables, Chapati", "Chicken Karahi, Chapati"),
            ("Wednesday", "Eggs, Toast, Tea", "White Chicken Karahi, Naan", "Chicken Biryani, Raita"),
            ("Thursday", "Paratha, Chickpeas", "Kadhi Pakora, Rice", "Minced Meat & Peas, Chapati"),
            ("Friday", "French Toast, Tea", "Special Chicken Biryani", "Daal Makhni, Chapati"),
            ("Saturday", "Stuffed Aloo Paratha, Lassi", "Red Kidney Beans, Chapati", "Chicken Manchurian, Fried Rice"),
            ("Sunday", "Chana Puri, Halwa", "Special Mutton Pulao", "Light Chicken Soup & Bread"),
        ]
        for day, b, l, d in days:
            db.add(MessMenu(hostel_id=h.id, day_of_week=day, breakfast=b, lunch=l, dinner=d))

    db.commit()


# ---------------- Public Auth & Directory Endpoints ----------------
@app.get("/", response_class=HTMLResponse)
def home(request: Request, db: Session = Depends(get_db)):
    seed_if_empty(db)
    return templates.TemplateResponse(request=request, name="index.html", context={})


@app.get("/api/public/hostels")
def public_hostels(db: Session = Depends(get_db)):
    seed_if_empty(db)
    hostels = db.query(Hostel).all()
    result = []
    for h in hostels:
        vacant = db.query(Bed).filter(Bed.hostel_id == h.id, Bed.status == "vacant").all()
        rooms = {r.id: r.room_number for r in db.query(Room).filter(Room.hostel_id == h.id).all()}
        result.append({
            "id": h.id,
            "name": h.name,
            "logo_text": h.logo_text,
            "primary_color": h.primary_color,
            "address": h.address,
            "vacant_beds": [
                {"id": b.id, "bed_code": b.bed_code, "room_number": rooms.get(b.room_id, ""), "monthly_rent": b.monthly_rent}
                for b in vacant
            ]
        })
    return result


@app.post("/api/auth/register")
def register_user(payload: RegisterIn, db: Session = Depends(get_db)):
    seed_if_empty(db)
    role = payload.role.lower().strip()
    if role not in {"malik", "manager", "tenant"}:
        raise HTTPException(status_code=400, detail="Invalid role selected.")

    existing = db.query(User).filter(User.email == payload.email.lower().strip()).first()
    if existing:
        raise HTTPException(status_code=400, detail="An account with this email already exists.")

    if role == "malik":
        if not payload.hostel_name.strip():
            raise HTTPException(status_code=400, detail="Hostel / Property Name is required for Owner registration.")
        slug_base = "".join(c.lower() if c.isalnum() else "-" for c in payload.hostel_name).strip("-")
        slug = f"{slug_base}-{int(datetime.utcnow().timestamp())}"
        initials = "".join([w[0].upper() for w in payload.hostel_name.split()[:2]]) or "PG"
        hostel = Hostel(
            name=payload.hostel_name.strip(),
            slug=slug,
            logo_text=initials,
            address=payload.hostel_address.strip() or "Main Boulevard",
            phone=payload.phone.strip(),
            electricity_rate=payload.electricity_rate,
        )
        db.add(hostel)
        db.flush()

        # Default starter rooms & beds for the new owner
        r1 = Room(hostel_id=hostel.id, room_number="101", floor="1st Floor", meter_number="MTR-101", last_meter_reading=1000.0, capacity=2)
        db.add(r1)
        db.flush()
        db.add_all([
            Bed(hostel_id=hostel.id, room_id=r1.id, bed_code="101-A", monthly_rent=16000.0, status="vacant"),
            Bed(hostel_id=hostel.id, room_id=r1.id, bed_code="101-B", monthly_rent=16000.0, status="vacant"),
        ])
        for day in ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]:
            db.add(MessMenu(hostel_id=hostel.id, day_of_week=day, breakfast="Paratha & Tea", lunch="Seasonal Curry & Rice", dinner="Chicken & Chapati"))

        user = User(
            hostel_id=hostel.id,
            role="malik",
            full_name=payload.full_name.strip(),
            email=payload.email.lower().strip(),
            password_hash=hash_password(payload.password),
            phone=payload.phone.strip(),
            cnic_number=payload.cnic_number.strip(),
            address=payload.address.strip(),
        )
        db.add(user)
        db.commit()
        db.refresh(user)
        return {"token": create_token(user), "user": {"id": user.id, "full_name": user.full_name, "email": user.email, "role": user.role, "hostel_id": user.hostel_id}}

    # Manager or Tenant joining an existing hostel
    if not payload.hostel_id:
        raise HTTPException(status_code=400, detail="Please select a Hostel / Property.")
    hostel = db.query(Hostel).filter(Hostel.id == payload.hostel_id).first()
    if not hostel:
        raise HTTPException(status_code=404, detail="Selected hostel not found.")

    user = User(
        hostel_id=hostel.id,
        role=role,
        full_name=payload.full_name.strip(),
        email=payload.email.lower().strip(),
        password_hash=hash_password(payload.password),
        phone=payload.phone.strip(),
        cnic_number=payload.cnic_number.strip(),
        address=payload.address.strip(),
    )
    db.add(user)
    db.flush()

    if role == "tenant" and payload.bed_id:
        bed = db.query(Bed).filter(Bed.id == payload.bed_id, Bed.hostel_id == hostel.id, Bed.status == "vacant").first()
        if not bed:
            raise HTTPException(status_code=400, detail="Selected bed is no longer vacant.")
        bed.status = "occupied"
        tenancy = Tenancy(
            hostel_id=hostel.id,
            tenant_id=user.id,
            bed_id=bed.id,
            join_date=datetime.utcnow().strftime("%Y-%m-%d"),
            deposit_amount=payload.deposit_amount,
            deposit_status="held",
            is_active=True,
        )
        db.add(tenancy)
        db.flush()
        db.add(Invoice(
            hostel_id=hostel.id,
            tenancy_id=tenancy.id,
            billing_month=datetime.utcnow().strftime("%Y-%m"),
            rent_amount=bed.monthly_rent,
            electricity_amount=0.0,
            late_fee=0.0,
            total_amount=bed.monthly_rent,
            paid_amount=0.0,
            status="pending",
        ))

    db.commit()
    db.refresh(user)
    return {"token": create_token(user), "user": {"id": user.id, "full_name": user.full_name, "email": user.email, "role": user.role, "hostel_id": user.hostel_id}}


@app.post("/api/auth/login")
def login_user(payload: LoginIn, db: Session = Depends(get_db)):
    seed_if_empty(db)
    user = db.query(User).filter(User.email == payload.email.lower().strip(), User.is_active == True).first()
    if not user or not verify_password(payload.password, user.password_hash):
        raise HTTPException(status_code=401, detail="Invalid email or password.")
    return {
        "token": create_token(user),
        "user": {
            "id": user.id,
            "full_name": user.full_name,
            "email": user.email,
            "role": user.role,
            "hostel_id": user.hostel_id,
        }
    }


# ---------------- Role-Scoped Workspace Snapshot ----------------
@app.get("/api/workspace")
def get_workspace(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    hostel = db.query(Hostel).filter(Hostel.id == current_user.hostel_id).first()
    if not hostel:
        raise HTTPException(status_code=404, detail="Hostel not found.")

    hostel_info = {
        "id": hostel.id,
        "name": hostel.name,
        "slug": hostel.slug,
        "logo_text": hostel.logo_text,
        "primary_color": hostel.primary_color,
        "secondary_color": hostel.secondary_color,
        "address": hostel.address,
        "phone": hostel.phone,
        "electricity_rate": hostel.electricity_rate,
        "rent_due_day": hostel.rent_due_day,
        "late_fee_per_day": hostel.late_fee_per_day,
        "mess_included": hostel.mess_included,
        "receipt_footer": hostel.receipt_footer,
    }

    rooms = db.query(Room).filter(Room.hostel_id == hostel.id).all()
    beds = db.query(Bed).filter(Bed.hostel_id == hostel.id).all()
    menus = db.query(MessMenu).filter(MessMenu.hostel_id == hostel.id).all()

    room_map = {r.id: r for r in rooms}
    bed_map = {b.id: b for b in beds}

    # -------- 1. TENANT STRICT SCOPED VIEW --------
    if current_user.role == "tenant":
        tenancy = db.query(Tenancy).filter(
            Tenancy.hostel_id == hostel.id,
            Tenancy.tenant_id == current_user.id,
            Tenancy.is_active == True
        ).first()

        my_invoices = []
        my_readings = []
        my_bed_info = None

        if tenancy:
            bed = bed_map.get(tenancy.bed_id)
            room = room_map.get(bed.room_id) if bed else None
            my_bed_info = {
                "tenancy_id": tenancy.id,
                "bed_code": bed.bed_code if bed else "-",
                "room_number": room.room_number if room else "-",
                "monthly_rent": bed.monthly_rent if bed else 0.0,
                "join_date": tenancy.join_date,
                "leave_date": tenancy.leave_date,
                "deposit_amount": tenancy.deposit_amount,
                "deposit_status": tenancy.deposit_status,
            }

            invs = db.query(Invoice).filter(Invoice.tenancy_id == tenancy.id).order_by(Invoice.id.desc()).all()
            for inv in invs:
                is_paid = inv.status == "paid"
                fee_calc = calculate_late_fee(
                    base_rent=inv.rent_amount,
                    electricity_bill=inv.electricity_amount,
                    rent_due_day=hostel.rent_due_day,
                    late_fee_per_day=hostel.late_fee_per_day,
                    is_paid=is_paid,
                )
                my_invoices.append({
                    "id": inv.id,
                    "billing_month": inv.billing_month,
                    "rent_amount": inv.rent_amount,
                    "electricity_amount": inv.electricity_amount,
                    "late_fee": inv.late_fee if is_paid else fee_calc["late_fee"],
                    "total_amount": inv.total_amount if is_paid else fee_calc["total_amount"],
                    "paid_amount": inv.paid_amount,
                    "status": inv.status,
                    "payment_method": inv.payment_method,
                    "receipt_number": inv.receipt_number,
                })

            if room:
                rds = db.query(MeterReading).filter(MeterReading.room_id == room.id).order_by(MeterReading.id.desc()).all()
                my_readings = [
                    {
                        "id": rd.id,
                        "room_number": room.room_number,
                        "billing_month": rd.billing_month,
                        "prev_reading": rd.prev_reading,
                        "curr_reading": rd.curr_reading,
                        "units_consumed": rd.units_consumed,
                        "rate_per_unit": rd.rate_per_unit,
                        "total_bill": rd.total_bill,
                    }
                    for rd in rds
                ]

        my_complaints = db.query(Complaint).filter(
            Complaint.hostel_id == hostel.id,
            Complaint.tenant_id == current_user.id
        ).order_by(Complaint.id.desc()).all()

        return {
            "user": {"id": current_user.id, "full_name": current_user.full_name, "email": current_user.email, "role": "tenant", "phone": current_user.phone},
            "hostel": hostel_info,
            "tenancy": my_bed_info,
            "invoices": my_invoices,
            "readings": my_readings,
            "complaints": [
                {
                    "id": c.id,
                    "category": c.category,
                    "priority": c.priority,
                    "description": c.description,
                    "status": c.status,
                }
                for c in my_complaints
            ],
            "menus": [
                {"id": m.id, "day_of_week": m.day_of_week, "breakfast": m.breakfast, "lunch": m.lunch, "dinner": m.dinner}
                for m in menus
            ],
        }

    # Shared operational records for Manager & Malik
    users = db.query(User).filter(User.hostel_id == hostel.id).all()
    user_map = {u.id: u for u in users}
    tenancies = db.query(Tenancy).filter(Tenancy.hostel_id == hostel.id, Tenancy.is_active == True).all()
    readings = db.query(MeterReading).filter(MeterReading.hostel_id == hostel.id).order_by(MeterReading.id.desc()).all()
    complaints = db.query(Complaint).filter(Complaint.hostel_id == hostel.id).order_by(Complaint.id.desc()).all()

    rooms_data = [
        {
            "id": r.id,
            "room_number": r.room_number,
            "floor": r.floor,
            "meter_number": r.meter_number,
            "last_meter_reading": r.last_meter_reading,
            "capacity": r.capacity,
        }
        for r in rooms
    ]
    beds_data = [
        {
            "id": b.id,
            "room_id": b.room_id,
            "room_number": room_map[b.room_id].room_number if b.room_id in room_map else "",
            "bed_code": b.bed_code,
            "monthly_rent": b.monthly_rent,
            "status": b.status,
            "expected_vacant_date": b.expected_vacant_date,
        }
        for b in beds
    ]
    tenants_data = [
        {
            "tenancy_id": t.id,
            "tenant_id": t.tenant_id,
            "name": user_map[t.tenant_id].full_name if t.tenant_id in user_map else "",
            "email": user_map[t.tenant_id].email if t.tenant_id in user_map else "",
            "phone": user_map[t.tenant_id].phone if t.tenant_id in user_map else "",
            "cnic_number": user_map[t.tenant_id].cnic_number if t.tenant_id in user_map else "",
            "address": user_map[t.tenant_id].address if t.tenant_id in user_map else "",
            "bed_id": t.bed_id,
            "bed_code": bed_map[t.bed_id].bed_code if t.bed_id in bed_map else "",
            "room_number": room_map[bed_map[t.bed_id].room_id].room_number if t.bed_id in bed_map and bed_map[t.bed_id].room_id in room_map else "",
            "join_date": t.join_date,
            "leave_date": t.leave_date,
            "deposit_amount": t.deposit_amount,
            "deposit_status": t.deposit_status,
        }
        for t in tenancies
    ]
    readings_data = [
        {
            "id": rd.id,
            "room_id": rd.room_id,
            "room_number": room_map[rd.room_id].room_number if rd.room_id in room_map else "",
            "meter_number": room_map[rd.room_id].meter_number if rd.room_id in room_map else "",
            "billing_month": rd.billing_month,
            "prev_reading": rd.prev_reading,
            "curr_reading": rd.curr_reading,
            "units_consumed": rd.units_consumed,
            "rate_per_unit": rd.rate_per_unit,
            "total_bill": rd.total_bill,
            "ai_scanned": rd.ai_scanned,
        }
        for rd in readings
    ]
    complaints_data = [
        {
            "id": c.id,
            "tenant_name": user_map[c.tenant_id].full_name if c.tenant_id in user_map else "Tenant",
            "room_number": room_map[c.room_id].room_number if c.room_id in room_map else "General",
            "category": c.category,
            "priority": c.priority,
            "description": c.description,
            "status": c.status,
        }
        for c in complaints
    ]
    menus_data = [
        {"id": m.id, "day_of_week": m.day_of_week, "breakfast": m.breakfast, "lunch": m.lunch, "dinner": m.dinner}
        for m in menus
    ]

    # -------- 2. MANAGER LIMITED OPERATIONAL VIEW (NO FINANCIAL P&L / NO OWNER SETTINGS) --------
    if current_user.role == "manager":
        return {
            "user": {"id": current_user.id, "full_name": current_user.full_name, "email": current_user.email, "role": "manager", "phone": current_user.phone},
            "hostel": hostel_info,
            "operational_stats": {
                "total_beds": len(beds),
                "vacant_beds": sum(1 for b in beds if b.status == "vacant"),
                "notice_beds": sum(1 for b in beds if b.status == "notice_period"),
                "open_complaints": sum(1 for c in complaints if c.status != "resolved"),
            },
            "rooms": rooms_data,
            "beds": beds_data,
            "tenants": tenants_data,
            "readings": readings_data,
            "complaints": complaints_data,
            "menus": menus_data,
        }

    # -------- 3. MALIK (OWNER) FULL ACCESS & GLOBAL DATA VIEW --------
    invoices = db.query(Invoice).filter(Invoice.hostel_id == hostel.id).order_by(Invoice.id.desc()).all()
    expenses = db.query(Expense).filter(Expense.hostel_id == hostel.id).order_by(Expense.id.desc()).all()
    tenancy_map = {t.id: t for t in tenancies}

    invoice_rows = []
    for inv in invoices:
        is_paid = inv.status == "paid"
        fee_calc = calculate_late_fee(
            base_rent=inv.rent_amount,
            electricity_bill=inv.electricity_amount,
            rent_due_day=hostel.rent_due_day,
            late_fee_per_day=hostel.late_fee_per_day,
            is_paid=is_paid,
        )
        ten = tenancy_map.get(inv.tenancy_id) or db.query(Tenancy).filter(Tenancy.id == inv.tenancy_id).first()
        t_user = user_map.get(ten.tenant_id) if ten else None
        t_bed = bed_map.get(ten.bed_id) if ten else None
        t_room = room_map.get(t_bed.room_id) if t_bed else None

        invoice_rows.append({
            "id": inv.id,
            "tenancy_id": inv.tenancy_id,
            "tenant_name": t_user.full_name if t_user else "Former Tenant",
            "bed_code": t_bed.bed_code if t_bed else "-",
            "room_number": t_room.room_number if t_room else "-",
            "billing_month": inv.billing_month,
            "rent_amount": inv.rent_amount,
            "electricity_amount": inv.electricity_amount,
            "late_fee": inv.late_fee if is_paid else fee_calc["late_fee"],
            "total_amount": inv.total_amount if is_paid else fee_calc["total_amount"],
            "paid_amount": inv.paid_amount,
            "status": inv.status,
            "payment_method": inv.payment_method,
            "receipt_number": inv.receipt_number,
        })

    collected_rent = sum(i["paid_amount"] for i in invoice_rows)
    pending_rent = sum(max(0.0, i["total_amount"] - i["paid_amount"]) for i in invoice_rows)
    deposits_held = sum(t.deposit_amount for t in tenancies if t.deposit_status == "held")
    total_expenses = sum(e.amount for e in expenses)
    net_profit = round(collected_rent - total_expenses, 2)

    staff_list = [
        {"id": u.id, "full_name": u.full_name, "email": u.email, "phone": u.phone, "role": u.role, "is_active": u.is_active}
        for u in users if u.role in {"malik", "manager"}
    ]

    return {
        "user": {"id": current_user.id, "full_name": current_user.full_name, "email": current_user.email, "role": "malik", "phone": current_user.phone},
        "hostel": hostel_info,
        "summary": {
            "total_beds": len(beds),
            "occupied_beds": sum(1 for b in beds if b.status == "occupied"),
            "vacant_beds": sum(1 for b in beds if b.status == "vacant"),
            "notice_beds": sum(1 for b in beds if b.status == "notice_period"),
            "collected_rent": collected_rent,
            "pending_rent": pending_rent,
            "deposits_held": deposits_held,
            "total_expenses": total_expenses,
            "net_profit": net_profit,
        },
        "rooms": rooms_data,
        "beds": beds_data,
        "tenants": tenants_data,
        "staff": staff_list,
        "invoices": invoice_rows,
        "readings": readings_data,
        "complaints": complaints_data,
        "expenses": [
            {"id": e.id, "title": e.title, "category": e.category, "amount": e.amount, "expense_date": e.expense_date}
            for e in expenses
        ],
        "menus": menus_data,
    }


# ---------------- MALIK-ONLY FULL MANAGEMENT & EDIT APIS ----------------
@app.put("/api/malik/whitelabel")
def update_whitelabel(payload: WhiteLabelUpdate, current_user: User = Depends(require_roles("malik")), db: Session = Depends(get_db)):
    hostel = db.query(Hostel).filter(Hostel.id == current_user.hostel_id).first()
    for k, v in payload.model_dump().items():
        setattr(hostel, k, v)
    db.commit()
    return {"message": "White-label branding and property rules updated."}


@app.post("/api/malik/rooms")
def create_room(payload: RoomCreateIn, current_user: User = Depends(require_roles("malik")), db: Session = Depends(get_db)):
    room = Room(hostel_id=current_user.hostel_id, **payload.model_dump())
    db.add(room)
    db.commit()
    return {"message": "Room created successfully.", "id": room.id}


@app.post("/api/malik/beds")
def create_bed(payload: BedCreateOrUpdateIn, current_user: User = Depends(require_roles("malik")), db: Session = Depends(get_db)):
    if not payload.room_id:
        raise HTTPException(status_code=400, detail="Room ID is required.")
    room = db.query(Room).filter(Room.id == payload.room_id, Room.hostel_id == current_user.hostel_id).first()
    if not room:
        raise HTTPException(status_code=404, detail="Room not found.")
    bed = Bed(
        hostel_id=current_user.hostel_id,
        room_id=room.id,
        bed_code=payload.bed_code,
        monthly_rent=payload.monthly_rent,
        status=payload.status,
        expected_vacant_date=payload.expected_vacant_date or None,
    )
    db.add(bed)
    db.commit()
    return {"message": "Bed added successfully.", "id": bed.id}


@app.put("/api/malik/beds/{bed_id}")
def edit_bed(bed_id: int, payload: BedCreateOrUpdateIn, current_user: User = Depends(require_roles("malik")), db: Session = Depends(get_db)):
    bed = db.query(Bed).filter(Bed.id == bed_id, Bed.hostel_id == current_user.hostel_id).first()
    if not bed:
        raise HTTPException(status_code=404, detail="Bed not found.")
    bed.bed_code = payload.bed_code
    bed.monthly_rent = payload.monthly_rent
    bed.status = payload.status
    bed.expected_vacant_date = payload.expected_vacant_date or None
    db.commit()
    return {"message": "Bed details updated."}


@app.delete("/api/malik/beds/{bed_id}")
def delete_bed(bed_id: int, current_user: User = Depends(require_roles("malik")), db: Session = Depends(get_db)):
    bed = db.query(Bed).filter(Bed.id == bed_id, Bed.hostel_id == current_user.hostel_id).first()
    if not bed:
        raise HTTPException(status_code=404, detail="Bed not found.")
    if bed.status == "occupied":
        raise HTTPException(status_code=400, detail="Cannot delete an occupied bed. Settle or vacate the tenant first.")
    db.delete(bed)
    db.commit()
    return {"message": "Bed removed."}


@app.put("/api/malik/tenants/{tenancy_id}")
def edit_tenant(tenancy_id: int, payload: TenantUpdateIn, current_user: User = Depends(require_roles("malik")), db: Session = Depends(get_db)):
    tenancy = db.query(Tenancy).filter(Tenancy.id == tenancy_id, Tenancy.hostel_id == current_user.hostel_id).first()
    if not tenancy:
        raise HTTPException(status_code=404, detail="Tenancy record not found.")
    tenant = db.query(User).filter(User.id == tenancy.tenant_id).first()
    if tenant:
        tenant.full_name = payload.full_name
        tenant.phone = payload.phone
        tenant.cnic_number = payload.cnic_number
        tenant.address = payload.address
    tenancy.deposit_amount = payload.deposit_amount
    db.commit()
    return {"message": "Tenant record and deposit updated."}


@app.put("/api/malik/invoices/{invoice_id}")
def edit_invoice(invoice_id: int, payload: InvoiceUpdateIn, current_user: User = Depends(require_roles("malik")), db: Session = Depends(get_db)):
    inv = db.query(Invoice).filter(Invoice.id == invoice_id, Invoice.hostel_id == current_user.hostel_id).first()
    if not inv:
        raise HTTPException(status_code=404, detail="Invoice not found.")
    inv.rent_amount = payload.rent_amount
    inv.electricity_amount = payload.electricity_amount
    inv.late_fee = payload.late_fee
    inv.total_amount = round(payload.rent_amount + payload.electricity_amount + payload.late_fee, 2)
    inv.status = payload.status
    if payload.status == "paid":
        inv.paid_amount = inv.total_amount
        inv.payment_method = payload.payment_method or inv.payment_method or "cash"
        inv.paid_at = inv.paid_at or datetime.utcnow()
        if not inv.receipt_number:
            inv.receipt_number = generate_receipt_number(inv.hostel_id, inv.id)
    else:
        inv.paid_amount = 0.0
    db.commit()
    return {"message": "Invoice updated."}


@app.delete("/api/malik/invoices/{invoice_id}")
def delete_invoice(invoice_id: int, current_user: User = Depends(require_roles("malik")), db: Session = Depends(get_db)):
    inv = db.query(Invoice).filter(Invoice.id == invoice_id, Invoice.hostel_id == current_user.hostel_id).first()
    if not inv:
        raise HTTPException(status_code=404, detail="Invoice not found.")
    db.delete(inv)
    db.commit()
    return {"message": "Invoice deleted."}


@app.post("/api/malik/staff")
def create_staff(payload: StaffCreateIn, current_user: User = Depends(require_roles("malik")), db: Session = Depends(get_db)):
    existing = db.query(User).filter(User.email == payload.email.lower().strip()).first()
    if existing:
        raise HTTPException(status_code=400, detail="Email is already registered.")
    staff = User(
        hostel_id=current_user.hostel_id,
        role="manager" if payload.role != "malik" else "malik",
        full_name=payload.full_name.strip(),
        email=payload.email.lower().strip(),
        password_hash=hash_password(payload.password),
        phone=payload.phone.strip(),
    )
    db.add(staff)
    db.commit()
    return {"message": "Staff account created."}


@app.delete("/api/malik/staff/{user_id}")
def delete_staff(user_id: int, current_user: User = Depends(require_roles("malik")), db: Session = Depends(get_db)):
    if user_id == current_user.id:
        raise HTTPException(status_code=400, detail="You cannot delete your own active Owner account.")
    staff = db.query(User).filter(User.id == user_id, User.hostel_id == current_user.hostel_id).first()
    if not staff:
        raise HTTPException(status_code=404, detail="Staff member not found.")
    db.delete(staff)
    db.commit()
    return {"message": "Staff account removed."}


@app.post("/api/malik/expenses")
def add_expense(payload: ExpenseIn, current_user: User = Depends(require_roles("malik")), db: Session = Depends(get_db)):
    exp = Expense(hostel_id=current_user.hostel_id, **payload.model_dump())
    db.add(exp)
    db.commit()
    return {"id": exp.id}


@app.delete("/api/malik/expenses/{expense_id}")
def delete_expense(expense_id: int, current_user: User = Depends(require_roles("malik")), db: Session = Depends(get_db)):
    exp = db.query(Expense).filter(Expense.id == expense_id, Expense.hostel_id == current_user.hostel_id).first()
    if not exp:
        raise HTTPException(status_code=404, detail="Expense not found.")
    db.delete(exp)
    db.commit()
    return {"message": "Expense removed."}


@app.post("/api/malik/ai/assistant")
def ai_assistant(payload: AssistantIn, current_user: User = Depends(require_roles("malik")), db: Session = Depends(get_db)):
    snap = get_workspace(current_user=current_user, db=db)
    ctx = {"hostel_name": snap["hostel"]["name"], **snap["summary"]}
    reply = ask_malik_assistant(payload.question, ctx)
    return {"reply": reply}


# ---------------- SHARED OPERATIONAL APIS (MALIK + MANAGER) ----------------
@app.post("/api/meter-reading")
def create_meter_reading(payload: MeterEntryIn, current_user: User = Depends(require_roles("malik", "manager")), db: Session = Depends(get_db)):
    hostel = db.query(Hostel).filter(Hostel.id == current_user.hostel_id).first()
    room = db.query(Room).filter(Room.id == payload.room_id, Room.hostel_id == current_user.hostel_id).first()
    if not hostel or not room:
        raise HTTPException(status_code=404, detail="Room not found.")

    try:
        calc = calculate_meter_bill(room.last_meter_reading, payload.curr_reading, hostel.electricity_rate)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    reading = MeterReading(
        hostel_id=hostel.id,
        room_id=room.id,
        billing_month=payload.billing_month,
        prev_reading=calc["prev_reading"],
        curr_reading=calc["curr_reading"],
        units_consumed=calc["units_consumed"],
        rate_per_unit=calc["rate_per_unit"],
        total_bill=calc["total_bill"],
        photo_name=payload.photo_name,
        ai_scanned=payload.ai_scanned,
    )
    room.last_meter_reading = payload.curr_reading
    db.add(reading)

    room_beds = db.query(Bed).filter(Bed.room_id == room.id).all()
    active_tenancies = []
    for b in room_beds:
        t = db.query(Tenancy).filter(Tenancy.bed_id == b.id, Tenancy.is_active == True).first()
        if t:
            active_tenancies.append(t)

    if active_tenancies:
        share = round(calc["total_bill"] / len(active_tenancies), 2)
        for t in active_tenancies:
            inv = db.query(Invoice).filter(Invoice.tenancy_id == t.id, Invoice.billing_month == payload.billing_month).first()
            if inv:
                inv.electricity_amount = round(inv.electricity_amount + share, 2)
                inv.total_amount = round(inv.rent_amount + inv.electricity_amount + inv.late_fee, 2)
                inv.status = "paid" if inv.paid_amount >= inv.total_amount else "pending"
            else:
                bed_obj = db.query(Bed).filter(Bed.id == t.bed_id).first()
                rent_amt = bed_obj.monthly_rent if bed_obj else 0.0
                db.add(Invoice(
                    hostel_id=hostel.id,
                    tenancy_id=t.id,
                    billing_month=payload.billing_month,
                    rent_amount=rent_amt,
                    electricity_amount=share,
                    total_amount=round(rent_amt + share, 2),
                    status="pending",
                ))

    db.commit()
    return {"calculation": calc}


@app.patch("/api/complaints/{complaint_id}")
def update_complaint_status(complaint_id: int, payload: ComplaintStatusIn, current_user: User = Depends(require_roles("malik", "manager")), db: Session = Depends(get_db)):
    comp = db.query(Complaint).filter(Complaint.id == complaint_id, Complaint.hostel_id == current_user.hostel_id).first()
    if not comp:
        raise HTTPException(status_code=404, detail="Complaint not found.")
    comp.status = payload.status
    db.commit()
    return {"message": "Complaint status updated."}


@app.post("/api/mess-menu")
def upsert_mess_menu(payload: MessMenuIn, current_user: User = Depends(require_roles("malik", "manager")), db: Session = Depends(get_db)):
    menu = db.query(MessMenu).filter(MessMenu.hostel_id == current_user.hostel_id, MessMenu.day_of_week == payload.day_of_week).first()
    if menu:
        menu.breakfast = payload.breakfast
        menu.lunch = payload.lunch
        menu.dinner = payload.dinner
    else:
        db.add(MessMenu(hostel_id=current_user.hostel_id, **payload.model_dump()))
    db.commit()
    return {"message": "Weekly dining schedule updated."}


@app.post("/api/onboarding")
def onboard_tenant(payload: OnboardingIn, current_user: User = Depends(require_roles("malik", "manager")), db: Session = Depends(get_db)):
    bed = db.query(Bed).filter(Bed.id == payload.bed_id, Bed.hostel_id == current_user.hostel_id).first()
    if not bed:
        raise HTTPException(status_code=404, detail="Selected bed not found.")
    if db.query(User).filter(User.email == payload.email.lower().strip()).first():
        raise HTTPException(status_code=400, detail="A user with this email already exists.")

    user = User(
        hostel_id=current_user.hostel_id,
        role="tenant",
        full_name=payload.full_name.strip(),
        email=payload.email.lower().strip(),
        password_hash=hash_password(payload.password),
        phone=payload.phone.strip(),
        cnic_number=payload.cnic_number.strip(),
        address=payload.address.strip(),
    )
    db.add(user)
    db.flush()

    bed.status = "occupied"
    bed.expected_vacant_date = None

    tenancy = Tenancy(
        hostel_id=current_user.hostel_id,
        tenant_id=user.id,
        bed_id=bed.id,
        join_date=payload.join_date,
        deposit_amount=payload.deposit_amount,
        deposit_status="held",
        is_active=True,
    )
    db.add(tenancy)
    db.flush()

    db.add(Invoice(
        hostel_id=current_user.hostel_id,
        tenancy_id=tenancy.id,
        billing_month=payload.billing_month,
        rent_amount=bed.monthly_rent,
        electricity_amount=0.0,
        late_fee=0.0,
        total_amount=bed.monthly_rent,
        paid_amount=0.0,
        status="pending",
    ))
    db.commit()
    return {"message": "Tenant onboarded, login account provisioned, and first invoice generated."}


@app.post("/api/settle-moveout")
def settle_moveout(payload: SettlementIn, current_user: User = Depends(require_roles("malik", "manager")), db: Session = Depends(get_db)):
    ten = db.query(Tenancy).filter(Tenancy.id == payload.tenancy_id, Tenancy.hostel_id == current_user.hostel_id, Tenancy.is_active == True).first()
    if not ten:
        raise HTTPException(status_code=404, detail="Active tenancy not found.")

    settlement = calculate_move_out_settlement(
        security_deposit=ten.deposit_amount,
        unpaid_rent=payload.unpaid_rent,
        final_electricity_bill=payload.final_electricity_bill,
        damage_charges=payload.damage_charges,
    )
    ten.is_active = False
    ten.deposit_status = "settled"

    bed = db.query(Bed).filter(Bed.id == ten.bed_id).first()
    if bed:
        bed.status = "vacant"
        bed.expected_vacant_date = None

    db.commit()
    return {"settlement": settlement}


@app.post("/api/ai/scan-meter")
async def ai_scan_meter(room_id: int = Form(...), file: UploadFile = File(...), current_user: User = Depends(require_roles("malik", "manager")), db: Session = Depends(get_db)):
    room = db.query(Room).filter(Room.id == room_id, Room.hostel_id == current_user.hostel_id).first()
    prev = room.last_meter_reading if room else 0.0
    content = await file.read()
    return scan_meter_image(content, file.content_type or "image/jpeg", prev)


@app.post("/api/ai/scan-cnic")
async def ai_scan_cnic(file: UploadFile = File(...), current_user: User = Depends(require_roles("malik", "manager"))):
    content = await file.read()
    return scan_cnic_image(content, file.content_type or "image/jpeg")


# ---------------- TENANT & INVOICE ENDPOINTS (STRICT OWNERSHIP CHECK) ----------------
@app.post("/api/invoices/{invoice_id}/pay")
def pay_invoice(invoice_id: int, payload: PayInvoiceIn, current_user: User = Depends(require_roles("malik", "tenant")), db: Session = Depends(get_db)):
    inv = db.query(Invoice).filter(Invoice.id == invoice_id, Invoice.hostel_id == current_user.hostel_id).first()
    if not inv:
        raise HTTPException(status_code=404, detail="Invoice not found.")

    tenancy = db.query(Tenancy).filter(Tenancy.id == inv.tenancy_id).first()
    if current_user.role == "tenant" and (not tenancy or tenancy.tenant_id != current_user.id):
        raise HTTPException(status_code=403, detail="You can only pay your own invoices.")

    hostel = db.query(Hostel).filter(Hostel.id == inv.hostel_id).first()
    tenant = db.query(User).filter(User.id == tenancy.tenant_id).first() if tenancy else None
    bed = db.query(Bed).filter(Bed.id == tenancy.bed_id).first() if tenancy else None
    room = db.query(Room).filter(Room.id == bed.room_id).first() if bed else None

    fee_calc = calculate_late_fee(
        base_rent=inv.rent_amount,
        electricity_bill=inv.electricity_amount,
        rent_due_day=hostel.rent_due_day,
        late_fee_per_day=hostel.late_fee_per_day,
        is_paid=False,
    )
    inv.late_fee = fee_calc["late_fee"]
    inv.total_amount = fee_calc["total_amount"]

    paid_amt = payload.paid_amount if payload.paid_amount is not None else inv.total_amount
    inv.paid_amount = paid_amt
    inv.payment_method = payload.payment_method
    inv.status = "paid" if paid_amt >= inv.total_amount else "pending"
    inv.paid_at = datetime.utcnow()
    if not inv.receipt_number:
        inv.receipt_number = generate_receipt_number(inv.hostel_id, inv.id)

    db.commit()

    receipt = build_receipt_payload(
        receipt_number=inv.receipt_number,
        hostel={
            "name": hostel.name,
            "logo_text": hostel.logo_text,
            "primary_color": hostel.primary_color,
            "secondary_color": hostel.secondary_color,
            "address": hostel.address,
            "phone": hostel.phone,
            "receipt_footer": hostel.receipt_footer,
        },
        tenant_name=tenant.full_name if tenant else "Tenant",
        room_number=room.room_number if room else "-",
        bed_code=bed.bed_code if bed else "-",
        billing_month=inv.billing_month,
        rent_amount=inv.rent_amount,
        electricity_amount=inv.electricity_amount,
        late_fee=inv.late_fee,
        paid_amount=inv.paid_amount,
        payment_method=inv.payment_method or "cash",
        deposit_held=tenancy.deposit_amount if tenancy else 0.0,
    )
    return {"invoice_id": inv.id, "receipt": receipt}


@app.get("/api/invoices/{invoice_id}/receipt")
def get_receipt(invoice_id: int, current_user: User = Depends(require_roles("malik", "tenant")), db: Session = Depends(get_db)):
    inv = db.query(Invoice).filter(Invoice.id == invoice_id, Invoice.hostel_id == current_user.hostel_id).first()
    if not inv:
        raise HTTPException(status_code=404, detail="Invoice not found.")
    tenancy = db.query(Tenancy).filter(Tenancy.id == inv.tenancy_id).first()
    if current_user.role == "tenant" and (not tenancy or tenancy.tenant_id != current_user.id):
        raise HTTPException(status_code=403, detail="Access denied to another tenant's receipt.")

    hostel = db.query(Hostel).filter(Hostel.id == inv.hostel_id).first()
    tenant = db.query(User).filter(User.id == tenancy.tenant_id).first() if tenancy else None
    bed = db.query(Bed).filter(Bed.id == tenancy.bed_id).first() if tenancy else None
    room = db.query(Room).filter(Room.id == bed.room_id).first() if bed else None

    rec_num = inv.receipt_number or generate_receipt_number(inv.hostel_id, inv.id)
    return build_receipt_payload(
        receipt_number=rec_num,
        hostel={
            "name": hostel.name,
            "logo_text": hostel.logo_text,
            "primary_color": hostel.primary_color,
            "secondary_color": hostel.secondary_color,
            "address": hostel.address,
            "phone": hostel.phone,
            "receipt_footer": hostel.receipt_footer,
        },
        tenant_name=tenant.full_name if tenant else "Tenant",
        room_number=room.room_number if room else "-",
        bed_code=bed.bed_code if bed else "-",
        billing_month=inv.billing_month,
        rent_amount=inv.rent_amount,
        electricity_amount=inv.electricity_amount,
        late_fee=inv.late_fee,
        paid_amount=inv.paid_amount,
        payment_method=inv.payment_method or "cash",
        deposit_held=tenancy.deposit_amount if tenancy else 0.0,
    )


@app.post("/api/tenant/complaints")
def add_tenant_complaint(payload: ComplaintIn, current_user: User = Depends(require_roles("tenant")), db: Session = Depends(get_db)):
    tenancy = db.query(Tenancy).filter(Tenancy.tenant_id == current_user.id, Tenancy.is_active == True).first()
    bed = db.query(Bed).filter(Bed.id == tenancy.bed_id).first() if tenancy else None
    ai_meta = triage_complaint(payload.description)
    comp = Complaint(
        hostel_id=current_user.hostel_id,
        tenant_id=current_user.id,
        room_id=bed.room_id if bed else None,
        category=ai_meta["category"],
        priority=ai_meta["priority"],
        description=payload.description,
        status="open",
    )
    db.add(comp)
    db.commit()
    return {"id": comp.id, "ai_triage": ai_meta}


@app.post("/api/tenant/leave-notice")
def submit_leave_notice(payload: LeaveNoticeIn, current_user: User = Depends(require_roles("tenant")), db: Session = Depends(get_db)):
    ten = db.query(Tenancy).filter(Tenancy.tenant_id == current_user.id, Tenancy.is_active == True).first()
    if not ten:
        raise HTTPException(status_code=404, detail="No active room allocation found.")
    ten.leave_date = payload.expected_vacant_date
    bed = db.query(Bed).filter(Bed.id == ten.bed_id).first()
    if bed:
        bed.status = "notice_period"
        bed.expected_vacant_date = payload.expected_vacant_date
    db.commit()
    return {"message": "Vacate notice submitted successfully."}