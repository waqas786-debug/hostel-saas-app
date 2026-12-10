import os
from datetime import datetime
from functools import wraps
from flask import Flask, render_template, request, redirect, url_for, session, flash, jsonify
from werkzeug.security import generate_password_hash, check_password_hash
from dotenv import load_dotenv
from models import (
    db, Hostel, User, UserProfile, Building, Floor, Room, RoomAmenity, Bed,
    BedAssignmentHistory, Tenancy, LeaseAgreement, LeaseClause, BillingCycle,
    LateFeeRule, Invoice, InvoiceLineItem, Payment, Receipt, MeterTariff,
    SubMeter, MeterReading, MeterPhoto, ElectricityShare, ComplaintCategory,
    Complaint, ComplaintComment, Vendor, MaintenanceTask, ExpenseCategory,
    Expense, MessMenu, MealPlan, MealAttendance, VacateNotice,
    DepositSettlement, StaffShift, Announcement, VisitorLog, NotificationLog,
    AuditLog, LaundryRequest, RoomChangeRequest, FeedbackRating,
    LostAndFoundItem, AssetItem, MenuVote
)

load_dotenv()

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
DEFAULT_SQLITE_URL = f"sqlite:///{os.path.join(BASE_DIR, 'flask_pg_rubric.db')}"
DB_URL = os.getenv("DATABASE_URL", DEFAULT_SQLITE_URL)
if DB_URL.startswith("postgres://"):
    DB_URL = DB_URL.replace("postgres://", "postgresql://", 1)

app = Flask(__name__)
app.config["SECRET_KEY"] = os.getenv("APP_SECRET_KEY", "flask-pg-rubric-secret-2026")
app.config["SQLALCHEMY_DATABASE_URI"] = DB_URL
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False

db.init_app(app)


# ---------------- AUTH & HELPERS ----------------
def hash_pw(pw: str) -> str:
    return generate_password_hash(pw)


def verify_pw(pw_hash: str, pw: str) -> bool:
    return check_password_hash(pw_hash, pw)


def log_audit(hostel_id: int, action: str):
    actor = "system"
    if "user_id" in session:
        u = User.query.get(session["user_id"])
        if u:
            actor = u.email
    db.session.add(AuditLog(hostel_id=hostel_id, actor_email=actor, action=action))


def login_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if "user_id" not in session:
            flash("Please sign in first.", "error")
            return redirect(url_for("auth_page"))
        u = User.query.get(session["user_id"])
        if not u or not u.is_active:
            session.clear()
            flash("Your account is inactive or archived.", "error")
            return redirect(url_for("auth_page"))
        return fn(*args, **kwargs)
    return wrapper


def roles_required(*roles):
    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            if "user_id" not in session:
                return redirect(url_for("auth_page"))
            u = User.query.get(session["user_id"])
            if not u or not u.is_active:
                session.clear()
                return redirect(url_for("auth_page"))
            if session.get("role") not in roles:
                flash("Access denied for your role.", "error")
                return redirect(url_for("dashboard"))
            return fn(*args, **kwargs)
        return wrapper
    return decorator


# ---------------- AI ENGINE ----------------
def ai_classify_complaint(description: str):
    text = (description or "").lower()
    if any(k in text for k in ["ac", "light", "power", "meter", "voltage", "breaker", "fan", "ups", "generator", "bijli"]):
        category = "Electricity / AC"
    elif any(k in text for k in ["water", "leak", "pipe", "flush", "geyser", "tap", "plumb", "pani"]):
        category = "Plumbing / Water"
    elif any(k in text for k in ["wifi", "wi-fi", "internet", "clean", "trash", "washroom", "laundry", "safai"]):
        category = "Wi-Fi & Housekeeping"
    else:
        category = "General Maintenance"

    if any(k in text for k in ["spark", "fire", "flood", "urgent", "no water", "no power", "broken lock", "emergency", "foran"]):
        priority = "high"
    elif any(k in text for k in ["ac", "leak", "wifi", "slow", "cooling", "mess"]):
        priority = "medium"
    else:
        priority = "low"
    return category, priority


def ai_analyze_sentiment(text: str, rating: int = 3):
    t = (text or "").lower()
    neg_words = ["bad", "worst", "terrible", "dirty", "cold", "late", "broken", "leak", "rude", "slow", "bura", "kharab", "ganda", "masla"]
    pos_words = ["good", "great", "awesome", "clean", "nice", "helpful", "tasty", "best", "acha", "behtreen", "shukriya"]
    neg_hits = sum(1 for w in neg_words if w in t)
    pos_hits = sum(1 for w in pos_words if w in t)

    if rating <= 2 or neg_hits > pos_hits:
        return "Negative / Needs Attention"
    if rating >= 4 and pos_hits >= neg_hits:
        return "Positive"
    return "Neutral"


def ai_recommend_beds(beds, preference: str = "balanced"):
    pref = (preference or "balanced").lower()
    vacant = [b for b in beds if b.status == "vacant"]
    scored = []
    for b in vacant:
        score = 70
        rtype = (b.room.room_type if b.room else "").lower()
        if pref == "budget":
            score += 25 if b.monthly_rent <= 18000 else -10
        elif pref == "flat":
            score += 30 if ("flat" in rtype or "apartment" in rtype or "studio" in rtype) else -5
        elif pref == "quiet":
            score += 25 if ("private" in rtype or "flat" in rtype or "studio" in rtype) else 5
        else:
            score += 15
        scored.append({"bed": b, "score": min(99, max(45, score))})
    scored.sort(key=lambda x: x["score"], reverse=True)
    return scored


def ai_predict_and_detect_anomalies(invoices, meal_logs, complaints, tenancies, readings, visitors):
    defaulter_risks = []
    for t in tenancies:
        t_invs = [i for i in invoices if i.tenancy_id == t.id]
        unpaid_sum = sum(max(0.0, i.total_amount - i.paid_amount) for i in t_invs)
        if unpaid_sum > 0:
            risk = "High Risk" if unpaid_sum >= 18000 else "Medium Risk"
            defaulter_risks.append({
                "name": t.tenant.full_name if t.tenant else "Student",
                "bed": t.bed.bed_code if t.bed else "-",
                "due": unpaid_sum,
                "risk": risk
            })

    active_count = len(tenancies)
    opted_count = sum(1 for m in meal_logs if m.opted_in)
    skipped_count = sum(1 for m in meal_logs if not m.opted_in)
    raw_demand = max(0, active_count - skipped_count) if (opted_count + skipped_count) > 0 else active_count
    est_meal_demand = int(round(raw_demand * 1.08)) if raw_demand > 0 else 0
    saved_portions = max(skipped_count, int(round(active_count * 0.12))) if active_count else 0

    open_high = sum(1 for c in complaints if c.status != "resolved" and c.priority == "high")
    open_total = sum(1 for c in complaints if c.status != "resolved")
    maint_forecast = (
        f"{open_high} urgent & {open_total} open tickets — dispatch plumber/electrician proactively."
        if open_total > 0
        else "All tickets clear — low near-term breakdown risk."
    )

    anomalies = []
    for rd in readings:
        if rd.units_consumed >= 40:
            anomalies.append(f"High Power Spike: Unit {rd.room.room_number if rd.room else rd.room_id} used {rd.units_consumed} units ({rd.billing_month}).")
    late_entries = [v for v in visitors if any(k in (v.purpose or "").lower() for k in ["late", "night", "after"])]
    if len(late_entries) >= 2:
        anomalies.append(f"Repeated Late Entries: {len(late_entries)} late/night gate entries logged.")
    if not anomalies:
        anomalies.append("Normal Pattern: No abnormal electricity spike or repeated late entry detected.")

    return {
        "defaulter_risks": defaulter_risks,
        "est_meal_demand": est_meal_demand,
        "saved_portions": saved_portions,
        "active_count": active_count,
        "maint_forecast": maint_forecast,
        "anomalies": anomalies,
    }


def ai_chatbot_reply(question: str, hostel: Hostel):
    raw_q = (question or "").strip()
    q = raw_q.lower()
    is_urdu = any(w in q for w in ["kab", "kya", "kitna", "batao", "waqt", "chutti", "khana"])

    if any(w in q for w in ["fee", "fees", "rent", "due", "late", "voucher", "pay", "bill", "kitna"]):
        if is_urdu:
            return (
                f"Mahana fee/rent har maheene ki {hostel.rent_due_day} tareekh tak jama karwana zaroori hai. "
                f"Late fee Rs. {hostel.late_fee_per_day:,.0f}/din aur sub-meter bijli rate Rs. {hostel.electricity_rate:,.0f}/unit hai."
            )
        return (
            f"Monthly fee/rent is due on the {hostel.rent_due_day}th of every month. "
            f"Late fee is Rs. {hostel.late_fee_per_day:,.0f}/day and electricity sub-meter rate is Rs. {hostel.electricity_rate:,.0f}/unit."
        )

    if any(w in q for w in ["mess", "food", "breakfast", "lunch", "dinner", "meal", "khana", "menu", "waqt"]):
        if is_urdu:
            return (
                "Mess timings: Nashta (07:30–09:00 AM), Lunch (01:00–02:30 PM), aur Dinner (08:00–09:30 PM). "
                "Aap meal skip kar sakte hain aur weekly menu vote bhi de sakte hain."
            )
        return (
            "Mess timings: Breakfast (07:30–09:00 AM), Lunch (01:00–02:30 PM), and Dinner (08:00–09:30 PM). "
            "You can skip meals or vote on weekly dishes in the dining section."
        )

    if any(w in q for w in ["leave", "gate", "pass", "vacate", "exit", "chutti", "room change", "badalna"]):
        if is_urdu:
            return "Leave/Gate pass, room change request, ya vacate notice aap support/leave section se bhej sakte hain."
        return "Submit leave/gate passes, room change requests, or vacate notices in the support & leave section."

    if is_urdu:
        return f"Main {hostel.name} ka AI Assistant (Urdu/English) hoon. Helpline: {hostel.phone}"
    return f"I am the {hostel.name} AI Assistant (English & Urdu). Helpline: {hostel.phone}"


def seed_database():
    if Hostel.query.count() > 0:
        return

    h1 = Hostel(
        name="Royal Executive Hostel",
        slug="royal-exec",
        logo_text="RE",
        primary_color="#4f46e5",
        secondary_color="#3730a3",
        address="Johar Town, Lahore",
        phone="+92-300-1234567",
        electricity_rate=55.0,
        rent_due_day=5,
        late_fee_per_day=100.0,
        receipt_footer="Official Computer-Generated Receipt • Royal Executive Hostel"
    )
    h2 = Hostel(
        name="Skyline Luxury Apartments & Flats",
        slug="skyline-flats",
        logo_text="SL",
        primary_color="#0f766e",
        secondary_color="#115e59",
        address="Bahria Town Phase 7, Rawalpindi",
        phone="+92-321-9876543",
        electricity_rate=60.0,
        rent_due_day=10,
        late_fee_per_day=200.0,
        receipt_footer="Official Rental Receipt • Skyline Luxury Apartments & Flats"
    )
    db.session.add_all([h1, h2])
    db.session.flush()

    bldg = Building(hostel_id=h1.id, name="Main Block", code="BLK-A")
    db.session.add(bldg)
    db.session.flush()

    flr = Floor(hostel_id=h1.id, building_id=bldg.id, name="First Floor", level_number=1)
    db.session.add(flr)
    db.session.flush()

    r1 = Room(hostel_id=h1.id, floor_id=flr.id, room_number="101", room_type="Executive Shared", capacity=2, base_rate=18000.0)
    r2 = Room(hostel_id=h1.id, floor_id=flr.id, room_number="102", room_type="Studio Flat", capacity=2, base_rate=25000.0)
    db.session.add_all([r1, r2])
    db.session.flush()

    db.session.add(RoomAmenity(room_id=r1.id, title="Split AC & Wi-Fi", status="working"))
    db.session.add(SubMeter(room_id=r1.id, meter_number="MTR-101", last_reading=1200.0))
    db.session.add(SubMeter(room_id=r2.id, meter_number="MTR-102", last_reading=850.0))
    db.session.add(MeterTariff(hostel_id=h1.id, tariff_name="Commercial Sub-Meter", rate_per_unit=55.0))
    db.session.add(BillingCycle(hostel_id=h1.id, month_label="2026-12", is_closed=False))
    db.session.add(LateFeeRule(hostel_id=h1.id, grace_days=5, daily_penalty=100.0))
    db.session.add(ComplaintCategory(hostel_id=h1.id, name="Electricity / AC", sla_hours=12))
    db.session.add(ExpenseCategory(hostel_id=h1.id, name="Mess & Utilities"))
    db.session.add(MealPlan(hostel_id=h1.id, plan_name="Standard 3 Meals", monthly_fee=6000.0))
    db.session.add(Announcement(hostel_id=h1.id, title="Digital Notice Board: Monthly Billing & Events", body="Fee vouchers generate on the 1st; skip meal before 11 AM to cut food waste."))
    db.session.add(VisitorLog(hostel_id=h1.id, visitor_name="Main Gate Security", purpose="Shift & Gate Log", visit_date="2026-12-10"))
    db.session.add(NotificationLog(hostel_id=h1.id, channel="sms/email", message="Automated due reminder & utility alerts active."))
    db.session.add(AuditLog(hostel_id=h1.id, actor_email="owner@royal.com", action="Initialized smart hostel & flat SaaS workspace."))

    malik = User(hostel_id=h1.id, role="malik", full_name="Tariq Mahmood", email="owner@royal.com", password_hash=hash_pw("owner123"), phone="0300-0000001")
    mgr = User(hostel_id=h1.id, role="manager", full_name="Kamran Siddiqui", email="manager@royal.com", password_hash=hash_pw("manager123"), phone="0300-0000002")
    tenant1 = User(hostel_id=h1.id, role="tenant", full_name="Ali Raza", email="ali@royal.com", password_hash=hash_pw("tenant123"), phone="0301-5551111", cnic_number="35202-1234567-1")
    tenant2 = User(hostel_id=h1.id, role="tenant", full_name="Usman Tariq", email="usman@royal.com", password_hash=hash_pw("tenant123"), phone="0302-5552222", cnic_number="35202-7654321-9")
    db.session.add_all([malik, mgr, tenant1, tenant2])
    db.session.flush()

    db.session.add(UserProfile(user_id=tenant1.id, guardian_name="Raza Hussain", guardian_phone="0300-9998887"))
    db.session.add(StaffShift(user_id=mgr.id, shift_label="Warden Shift", timings="08:00 AM - 06:00 PM"))

    b1 = Bed(hostel_id=h1.id, room_id=r1.id, bed_code="101-A", monthly_rent=18000.0, status="occupied")
    b2 = Bed(hostel_id=h1.id, room_id=r1.id, bed_code="101-B", monthly_rent=18000.0, status="notice_period", expected_vacant_date="2026-12-25")
    b3 = Bed(hostel_id=h1.id, room_id=r2.id, bed_code="Flat-102", monthly_rent=25000.0, status="vacant")
    db.session.add_all([b1, b2, b3])
    db.session.flush()

    db.session.add(BedAssignmentHistory(bed_id=b1.id, tenant_id=tenant1.id, assigned_on="2026-06-01"))
    ten1 = Tenancy(hostel_id=h1.id, tenant_id=tenant1.id, bed_id=b1.id, join_date="2026-06-01", deposit_amount=18000.0, is_active=True)
    ten2 = Tenancy(hostel_id=h1.id, tenant_id=tenant2.id, bed_id=b2.id, join_date="2026-08-15", leave_date="2026-12-25", deposit_amount=18000.0, is_active=True)
    db.session.add_all([ten1, ten2])
    db.session.flush()

    lease = LeaseAgreement(tenancy_id=ten1.id, agreement_code="LEASE-101A", start_date="2026-06-01", notice_days=30)
    db.session.add(lease)
    db.session.flush()
    db.session.add(LeaseClause(lease_id=lease.id, heading="Notice Period", details="30 days written notice required before vacating."))

    inv1 = Invoice(hostel_id=h1.id, tenancy_id=ten1.id, billing_month="2026-12", rent_amount=18000.0, electricity_amount=2200.0, total_amount=20200.0, paid_amount=20200.0, status="paid", receipt_number="REC-1-20261209", paid_at=datetime.utcnow())
    inv2 = Invoice(hostel_id=h1.id, tenancy_id=ten2.id, billing_month="2026-12", rent_amount=18000.0, electricity_amount=1650.0, total_amount=19650.0, paid_amount=0.0, status="pending")
    db.session.add_all([inv1, inv2])
    db.session.flush()
    db.session.add(InvoiceLineItem(invoice_id=inv1.id, label="Room 101-A Monthly Rent", amount=18000.0))

    comp = Complaint(hostel_id=h1.id, tenant_id=tenant2.id, room_id=r1.id, category="Electricity / AC", priority="high", description="Split AC cooling efficiency needs servicing.", status="open")
    db.session.add(comp)
    db.session.flush()
    db.session.add(ComplaintComment(complaint_id=comp.id, author_name="Usman Tariq", note="Reported in evening."))

    vendor = Vendor(hostel_id=h1.id, name="CoolTech HVAC Services", service_type="AC & Electrical", phone="0321-1112233")
    db.session.add(vendor)
    db.session.flush()
    db.session.add(MaintenanceTask(hostel_id=h1.id, vendor_id=vendor.id, title="Service Room 101 Split AC", status="pending"))

    db.session.add_all([
        Expense(hostel_id=h1.id, title="Mess Ration & Rashan", category="Mess & Rashan", amount=14000.0, expense_date="2026-12-03"),
        Expense(hostel_id=h1.id, title="Main Electricity & Gas Bill", category="Bijli & Gas", amount=9500.0, expense_date="2026-12-05"),
    ])
    db.session.add(MealAttendance(tenant_id=tenant1.id, meal_date="2026-12-10", meal_slot="Dinner", opted_in=True))

    db.session.add_all([
        LaundryRequest(hostel_id=h1.id, tenant_id=tenant1.id, clothes_count=7, notes="Daily wear + 1 bedsheet", status="washing"),
        RoomChangeRequest(hostel_id=h1.id, tenant_id=tenant1.id, current_bed_id=b1.id, requested_bed_id=b3.id, reason="Prefer quieter studio unit", status="pending"),
        FeedbackRating(hostel_id=h1.id, tenant_id=tenant1.id, area="Mess & Dining", rating=4, comment="Good quality food and clean dining area.", sentiment="Positive"),
        LostAndFoundItem(hostel_id=h1.id, reported_by_id=tenant1.id, item_type="found", title="Black Leather Wallet near Corridor", location_detail="First Floor Lobby", status="open"),
        AssetItem(hostel_id=h1.id, room_id=r1.id, asset_name="1.5 Ton Split AC", tag_code="AC-101", condition_status="good"),
        AssetItem(hostel_id=h1.id, room_id=r1.id, asset_name="Iron Bed & Mattress", tag_code="BED-101A", condition_status="good"),
        AssetItem(hostel_id=h1.id, room_id=r1.id, asset_name="Ceiling Fan", tag_code="FAN-101", condition_status="good"),
        MenuVote(hostel_id=h1.id, tenant_id=tenant1.id, day_of_week="Friday", dish_choice="Special Chicken Biryani"),
    ])

    days = [
        ("Monday", "Paratha, Omelette, Tea", "Chicken Pulao, Raita", "Daal Chana, Chapati"),
        ("Tuesday", "Halwa Puri, Chana", "Mixed Vegetables, Roti", "Chicken Karahi, Roti"),
        ("Wednesday", "Bread, Eggs, Tea", "White Chicken Handi", "Chicken Biryani, Raita"),
        ("Thursday", "Aloo Paratha, Lassi", "Kadhi Pakora, Rice", "Aloo Qeema, Chapati"),
        ("Friday", "French Toast, Tea", "Special Chicken Biryani", "Daal Makhni, Roti"),
        ("Saturday", "Chana Paratha, Tea", "Red Beans, Chapati", "Chicken Manchurian, Rice"),
        ("Sunday", "Puri Chana, Halwa", "Mutton Pulao, Raita", "Chicken Corn Soup"),
    ]
    for day, b, l, d in days:
        db.session.add(MessMenu(hostel_id=h1.id, day_of_week=day, breakfast=b, lunch=l, dinner=d))

    r_f1 = Room(hostel_id=h2.id, room_number="A-101", room_type="2-Bed Luxury Flat", capacity=2, base_rate=45000.0)
    db.session.add(r_f1)
    db.session.flush()
    db.session.add(SubMeter(room_id=r_f1.id, meter_number="FLT-A101", last_reading=420.0))
    db.session.add(Bed(hostel_id=h2.id, room_id=r_f1.id, bed_code="Flat A-101", monthly_rent=45000.0, status="vacant"))
    for day in ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]:
        db.session.add(MessMenu(hostel_id=h2.id, day_of_week=day, breakfast="Optional Café Plan", lunch="Optional Café Plan", dinner="Optional Café Plan"))

    db.session.commit()


@app.route("/auth")
def auth_page():
    return render_template("auth.html", hostels=Hostel.query.all())


@app.route("/login", methods=["POST"])
def login():
    email = (request.form.get("email") or "").strip().lower()
    password = request.form.get("password") or ""
    if not email or not password:
        flash("Email and password are required.", "error")
        return redirect(url_for("auth_page"))
    user = User.query.filter_by(email=email).first()
    if not user or not verify_pw(user.password_hash, password):
        flash("Invalid credentials.", "error")
        return redirect(url_for("auth_page"))
    if not user.is_active:
        flash("This account has been archived/deactivated by the Owner. Contact Admin to restore.", "error")
        return redirect(url_for("auth_page"))
    session["user_id"] = user.id
    session["role"] = user.role
    session["hostel_id"] = user.hostel_id
    flash(f"Welcome back, {user.full_name}.", "success")
    return redirect(url_for("dashboard"))


@app.route("/register", methods=["POST"])
def register():
    role = (request.form.get("role") or "tenant").strip().lower()
    full_name = (request.form.get("full_name") or "").strip()
    email = (request.form.get("email") or "").strip().lower()
    password = request.form.get("password") or ""
    phone = (request.form.get("phone") or "").strip()
    cnic = (request.form.get("cnic_number") or "").strip()
    if len(full_name) < 2 or "@" not in email or len(password) < 6 or len(phone) < 7:
        flash("Please provide valid name, email, phone, and a 6+ char password.", "error")
        return redirect(url_for("auth_page"))
    if User.query.filter_by(email=email).first():
        flash("Email is already registered.", "error")
        return redirect(url_for("auth_page"))

    if role == "malik":
        h_name = (request.form.get("hostel_name") or "").strip() or f"{full_name}'s Property"
        h_addr = (request.form.get("address") or "").strip() or "City Center"
        h_color = (request.form.get("primary_color") or "#4f46e5").strip()
        initials = "".join([w[0].upper() for w in h_name.split()[:2]]) or "PG"
        h = Hostel(
            name=h_name, slug=f"h-{int(datetime.utcnow().timestamp())}", logo_text=initials,
            primary_color=h_color, secondary_color=h_color, address=h_addr, phone=phone
        )
        db.session.add(h)
        db.session.flush()
        r = Room(hostel_id=h.id, room_number="101", room_type="Standard Room / Flat", capacity=2, base_rate=18000.0)
        db.session.add(r)
        db.session.flush()
        db.session.add(SubMeter(room_id=r.id, meter_number="MTR-101", last_reading=0.0))
        db.session.add(Bed(hostel_id=h.id, room_id=r.id, bed_code="101-A", monthly_rent=18000.0, status="vacant"))
        for day in ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]:
            db.session.add(MessMenu(hostel_id=h.id, day_of_week=day, breakfast="Paratha & Tea", lunch="Daal Chawal", dinner="Chicken & Roti"))
        hostel_id = h.id
    else:
        hostel_id = int(request.form.get("hostel_id") or 1)

    u = User(hostel_id=hostel_id, role=role, full_name=full_name, email=email, password_hash=hash_pw(password), phone=phone, cnic_number=cnic, is_active=True)
    db.session.add(u)
    db.session.flush()

    if role == "tenant":
        vacant_bed = Bed.query.filter_by(hostel_id=hostel_id, status="vacant").first()
        if vacant_bed:
            vacant_bed.status = "occupied"
            ten = Tenancy(
                hostel_id=hostel_id, tenant_id=u.id, bed_id=vacant_bed.id,
                join_date=datetime.utcnow().strftime("%Y-%m-%d"), deposit_amount=vacant_bed.monthly_rent, is_active=True
            )
            db.session.add(ten)
            db.session.flush()
            db.session.add(Invoice(
                hostel_id=hostel_id, tenancy_id=ten.id, billing_month=datetime.utcnow().strftime("%Y-%m"),
                rent_amount=vacant_bed.monthly_rent, electricity_amount=0.0, total_amount=vacant_bed.monthly_rent, status="pending"
            ))

    db.session.add(NotificationLog(hostel_id=hostel_id, channel="signup", message=f"New {role} registered: {full_name} ({email})."))
    db.session.commit()
    session["user_id"] = u.id
    session["role"] = u.role
    session["hostel_id"] = u.hostel_id
    flash("Account created & synced across workspace.", "success")
    return redirect(url_for("dashboard"))


@app.route("/logout")
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("auth_page"))


@app.route("/api/ai-chat", methods=["POST"])
@login_required
def api_ai_chat():
    hostel = Hostel.query.get_or_404(session["hostel_id"])
    payload = request.get_json(silent=True) or {}
    q = payload.get("message") or request.form.get("message") or ""
    return jsonify({"reply": ai_chatbot_reply(q, hostel)})


@app.route("/")
@login_required
def dashboard():
    hostel = Hostel.query.get_or_404(session["hostel_id"])
    user = User.query.get_or_404(session["user_id"])
    rooms = Room.query.filter_by(hostel_id=hostel.id).all()
    beds = Bed.query.filter_by(hostel_id=hostel.id).all()
    menus = MessMenu.query.filter_by(hostel_id=hostel.id).all()
    all_hostels = Hostel.query.all()
    visitors = VisitorLog.query.filter_by(hostel_id=hostel.id).order_by(VisitorLog.id.desc()).all()
    announcements = Announcement.query.filter_by(hostel_id=hostel.id).order_by(Announcement.id.desc()).all()
    notifications = NotificationLog.query.filter_by(hostel_id=hostel.id).order_by(NotificationLog.id.desc()).all()
    laundry_items = LaundryRequest.query.filter_by(hostel_id=hostel.id).order_by(LaundryRequest.id.desc()).all()
    room_changes = RoomChangeRequest.query.filter_by(hostel_id=hostel.id).order_by(RoomChangeRequest.id.desc()).all()
    feedbacks = FeedbackRating.query.filter_by(hostel_id=hostel.id).order_by(FeedbackRating.id.desc()).all()
    lost_found = LostAndFoundItem.query.filter_by(hostel_id=hostel.id).order_by(LostAndFoundItem.id.desc()).all()
    assets = AssetItem.query.filter_by(hostel_id=hostel.id).order_by(AssetItem.id.desc()).all()
    menu_votes = MenuVote.query.filter_by(hostel_id=hostel.id).order_by(MenuVote.id.desc()).all()

    pref = request.args.get("pref", "balanced")
    ai_beds = ai_recommend_beds(beds, pref)

    if user.role == "tenant":
        ten = Tenancy.query.filter_by(tenant_id=user.id, is_active=True).first()
        invoices = Invoice.query.filter_by(tenancy_id=ten.id).order_by(Invoice.id.desc()).all() if ten else []
        complaints = Complaint.query.filter_by(tenant_id=user.id).order_by(Complaint.id.desc()).all()
        readings = MeterReading.query.filter_by(room_id=ten.bed.room_id).order_by(MeterReading.id.desc()).all() if ten and ten.bed else []
        meal_logs = MealAttendance.query.filter_by(tenant_id=user.id).order_by(MealAttendance.id.desc()).all()
        my_laundry = [l for l in laundry_items if l.tenant_id == user.id]
        my_room_changes = [rc for rc in room_changes if rc.tenant_id == user.id]
        my_feedbacks = [f for f in feedbacks if f.tenant_id == user.id]
        due_total = sum(max(0.0, i.total_amount - i.paid_amount) for i in invoices)
        open_my_tickets = sum(1 for c in complaints if c.status != "resolved")
        return render_template(
            "dashboard.html", hostel=hostel, user=user, rooms=rooms, beds=beds,
            menus=menus, invoices=invoices, complaints=complaints, tenancy=ten,
            readings=readings, announcements=announcements, meal_logs=meal_logs,
            notifications=notifications, laundry_items=my_laundry,
            room_changes=my_room_changes, feedbacks=my_feedbacks,
            lost_found=lost_found, assets=assets, menu_votes=menu_votes,
            due_total=due_total, open_my_tickets=open_my_tickets
        )

    complaints = Complaint.query.filter_by(hostel_id=hostel.id).order_by(Complaint.id.desc()).all()
    invoices = Invoice.query.filter_by(hostel_id=hostel.id).order_by(Invoice.id.desc()).all()
    expenses = Expense.query.filter_by(hostel_id=hostel.id).order_by(Expense.id.desc()).all()
    tenancies = Tenancy.query.filter_by(hostel_id=hostel.id, is_active=True).all()
    past_tenancies = Tenancy.query.filter_by(hostel_id=hostel.id, is_active=False).order_by(Tenancy.id.desc()).all()
    archived_users = User.query.filter_by(hostel_id=hostel.id, is_active=False).order_by(User.id.desc()).all()
    audit_logs = AuditLog.query.filter_by(hostel_id=hostel.id).order_by(AuditLog.id.desc()).limit(30).all()
    staff = User.query.filter(User.hostel_id == hostel.id, User.is_active == True, User.role.in_(["malik", "manager"])).all()
    readings = MeterReading.query.filter_by(hostel_id=hostel.id).order_by(MeterReading.id.desc()).all()
    meal_logs = MealAttendance.query.order_by(MealAttendance.id.desc()).all()

    collected = sum(i.paid_amount for i in invoices)
    pending = sum(max(0.0, i.total_amount - i.paid_amount) for i in invoices)
    deposits = sum(t.deposit_amount for t in tenancies if t.deposit_status == "held")
    expenses_total = sum(e.amount for e in expenses)
    net_profit = collected - expenses_total

    total_beds = len(beds)
    occupied_beds = sum(1 for b in beds if b.status == "occupied")
    vacant_beds = sum(1 for b in beds if b.status == "vacant")
    notice_beds = sum(1 for b in beds if b.status == "notice_period")
    open_tickets = sum(1 for c in complaints if c.status != "resolved")
    occupancy_pct = int(round((occupied_beds / total_beds) * 100)) if total_beds else 0
    predictions = ai_predict_and_detect_anomalies(invoices, meal_logs, complaints, tenancies, readings, visitors)
    avg_rating = round(sum(f.rating for f in feedbacks) / len(feedbacks), 1) if feedbacks else 5.0

    return render_template(
        "dashboard.html",
        hostel=hostel,
        all_hostels=all_hostels,
        user=user,
        rooms=rooms,
        beds=beds,
        ai_beds=ai_beds,
        pref=pref,
        tenancies=tenancies,
        past_tenancies=past_tenancies,
        archived_users=archived_users,
        audit_logs=audit_logs,
        staff=staff,
        menus=menus,
        invoices=invoices,
        complaints=complaints,
        expenses=expenses,
        readings=readings,
        visitors=visitors,
        announcements=announcements,
        notifications=notifications,
        laundry_items=laundry_items,
        room_changes=room_changes,
        feedbacks=feedbacks,
        lost_found=lost_found,
        assets=assets,
        menu_votes=menu_votes,
        avg_rating=avg_rating,
        predictions=predictions,
        collected=collected,
        pending=pending,
        deposits=deposits,
        expenses_total=expenses_total,
        net_profit=net_profit,
        total_beds=total_beds,
        occupied_beds=occupied_beds,
        vacant_beds=vacant_beds,
        notice_beds=notice_beds,
        open_tickets=open_tickets,
        occupancy_pct=occupancy_pct,
    )


@app.route("/malik/switch-property", methods=["POST"])
@roles_required("malik")
def switch_property():
    target_id = int(request.form.get("hostel_id") or 0)
    h = Hostel.query.get_or_404(target_id)
    session["hostel_id"] = h.id
    flash(f"Switched active workspace to {h.name}.", "success")
    return redirect(url_for("dashboard"))


@app.route("/malik/create-property", methods=["POST"])
@roles_required("malik")
def create_property():
    name = (request.form.get("name") or "").strip()
    address = (request.form.get("address") or "").strip()
    phone = (request.form.get("phone") or "").strip()
    rate = float(request.form.get("electricity_rate") or 55.0)
    color = (request.form.get("primary_color") or "#4f46e5").strip()
    if not name or not address:
        flash("Property name and address are required.", "error")
        return redirect(url_for("dashboard"))
    initials = "".join([w[0].upper() for w in name.split()[:2]]) or "PG"
    h = Hostel(
        name=name, slug=f"prop-{int(datetime.utcnow().timestamp())}", logo_text=initials,
        primary_color=color, secondary_color=color, address=address, phone=phone or "+92-300-0000000",
        electricity_rate=rate
    )
    db.session.add(h)
    db.session.flush()
    for day in ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]:
        db.session.add(MessMenu(hostel_id=h.id, day_of_week=day, breakfast="Paratha & Tea", lunch="Daal Chawal", dinner="Chicken & Roti"))
    log_audit(h.id, f"Created new property branch '{name}'.")
    db.session.commit()
    session["hostel_id"] = h.id
    flash(f"New property '{name}' created and activated.", "success")
    return redirect(url_for("dashboard"))


@app.route("/malik/whitelabel", methods=["POST"])
@roles_required("malik")
def update_whitelabel():
    h = Hostel.query.get_or_404(session["hostel_id"])
    name = (request.form.get("name") or "").strip()
    logo_text = (request.form.get("logo_text") or "").strip().upper()
    primary_color = (request.form.get("primary_color") or "#4f46e5").strip()
    address = (request.form.get("address") or "").strip()
    phone = (request.form.get("phone") or "").strip()
    rate = float(request.form.get("electricity_rate") or 55.0)
    due_day = int(request.form.get("rent_due_day") or 5)
    late_fee = float(request.form.get("late_fee_per_day") or 100.0)
    footer = (request.form.get("receipt_footer") or "").strip()

    if not name or rate <= 0:
        flash("Valid property name and positive electricity rate are required.", "error")
        return redirect(url_for("dashboard"))

    h.name = name
    h.logo_text = logo_text or name[:2].upper()
    h.primary_color = primary_color
    h.secondary_color = primary_color
    h.address = address or h.address
    h.phone = phone or h.phone
    h.electricity_rate = rate
    h.rent_due_day = max(1, min(28, due_day))
    h.late_fee_per_day = max(0.0, late_fee)
    h.receipt_footer = footer or h.receipt_footer
    log_audit(h.id, f"Updated white-label branding & rules for '{name}'.")
    db.session.commit()
    flash("White-label branding synced across Admin, Warden & Student portals.", "success")
    return redirect(url_for("dashboard"))


@app.route("/malik/rooms/add", methods=["POST"])
@roles_required("malik")
def add_room():
    room_num = (request.form.get("room_number") or "").strip()
    room_type = (request.form.get("room_type") or "Shared Room").strip()
    meter_num = (request.form.get("meter_number") or "").strip()
    initial_reading = float(request.form.get("initial_reading") or 0.0)
    rate = float(request.form.get("base_rate") or 16000.0)
    if not room_num or not meter_num or rate <= 0:
        flash("Valid unit/room number, meter serial, and positive rent are required.", "error")
        return redirect(url_for("dashboard"))
    r = Room(hostel_id=session["hostel_id"], room_number=room_num, room_type=room_type, base_rate=rate)
    db.session.add(r)
    db.session.flush()
    db.session.add(SubMeter(room_id=r.id, meter_number=meter_num, last_reading=initial_reading))
    db.session.add(Bed(hostel_id=session["hostel_id"], room_id=r.id, bed_code=f"{room_num}-A", monthly_rent=rate, status="vacant"))
    log_audit(session["hostel_id"], f"Added Room/Unit {room_num} with meter {meter_num}.")
    db.session.commit()
    flash(f"Unit/Room {room_num} and sub-meter {meter_num} added.", "success")
    return redirect(url_for("dashboard"))


@app.route("/malik/rooms/<int:room_id>/update", methods=["POST"])
@roles_required("malik")
def update_room(room_id):
    r = Room.query.get_or_404(room_id)
    r.room_number = (request.form.get("room_number") or r.room_number).strip()
    r.room_type = (request.form.get("room_type") or r.room_type).strip()
    r.base_rate = float(request.form.get("base_rate") or r.base_rate)
    if r.sub_meter:
        r.sub_meter.meter_number = (request.form.get("meter_number") or r.sub_meter.meter_number).strip()
        r.sub_meter.last_reading = float(request.form.get("last_reading") or r.sub_meter.last_reading)
    log_audit(session["hostel_id"], f"Edited Room {r.room_number} details & meter settings.")
    db.session.commit()
    flash(f"Room {r.room_number} updated.", "success")
    return redirect(url_for("dashboard"))


@app.route("/malik/beds/add", methods=["POST"])
@roles_required("malik")
def add_bed():
    room_id = int(request.form.get("room_id") or 0)
    bed_code = (request.form.get("bed_code") or "").strip()
    rent = float(request.form.get("monthly_rent") or 0.0)
    if not room_id or not bed_code or rent <= 0:
        flash("Room, bed/flat code, and positive rent are required.", "error")
        return redirect(url_for("dashboard"))
    db.session.add(Bed(hostel_id=session["hostel_id"], room_id=room_id, bed_code=bed_code, monthly_rent=rent, status="vacant"))
    log_audit(session["hostel_id"], f"Added Bed/Unit {bed_code} (Rs. {rent:,.0f}/mo).")
    db.session.commit()
    flash(f"Bed/Unit {bed_code} added.", "success")
    return redirect(url_for("dashboard"))


@app.route("/malik/beds/<int:bed_id>/update", methods=["POST"])
@roles_required("malik")
def update_bed(bed_id):
    b = Bed.query.get_or_404(bed_id)
    b.bed_code = (request.form.get("bed_code") or b.bed_code).strip()
    b.monthly_rent = float(request.form.get("monthly_rent") or b.monthly_rent)
    b.status = request.form.get("status") or b.status
    b.expected_vacant_date = (request.form.get("expected_vacant_date") or "").strip()
    log_audit(session["hostel_id"], f"Edited Bed/Unit {b.bed_code} (status={b.status}, rent={b.monthly_rent}).")
    db.session.commit()
    flash(f"Updated {b.bed_code} across all panels.", "success")
    return redirect(url_for("dashboard"))


@app.route("/malik/beds/<int:bed_id>/delete", methods=["POST"])
@roles_required("malik")
def delete_bed(bed_id):
    b = Bed.query.get_or_404(bed_id)
    if b.status == "occupied":
        flash("Cannot delete an occupied unit/bed. Settle or archive student first.", "error")
        return redirect(url_for("dashboard"))
    code = b.bed_code
    db.session.delete(b)
    log_audit(session["hostel_id"], f"Removed unoccupied Bed/Unit {code}.")
    db.session.commit()
    flash("Bed/unit removed.", "success")
    return redirect(url_for("dashboard"))


@app.route("/ops/assets/add", methods=["POST"])
@roles_required("malik", "manager")
def add_asset():
    room_id = int(request.form.get("room_id") or 0) or None
    asset_name = (request.form.get("asset_name") or "").strip()
    tag_code = (request.form.get("tag_code") or f"AST-{int(datetime.utcnow().timestamp())%1000}").strip()
    condition = (request.form.get("condition_status") or "good").strip()
    if not asset_name:
        flash("Asset name is required.", "error")
        return redirect(url_for("dashboard"))
    db.session.add(AssetItem(hostel_id=session["hostel_id"], room_id=room_id, asset_name=asset_name, tag_code=tag_code, condition_status=condition))
    log_audit(session["hostel_id"], f"Added asset '{asset_name}' [{tag_code}] ({condition}).")
    db.session.commit()
    flash(f"Asset '{asset_name}' recorded in inventory.", "success")
    return redirect(url_for("dashboard"))


@app.route("/malik/tenants/onboard", methods=["POST"])
@roles_required("malik", "manager")
def onboard_tenant():
    bed_id = int(request.form.get("bed_id") or 0)
    full_name = (request.form.get("full_name") or "").strip()
    email = (request.form.get("email") or "").strip().lower()
    phone = (request.form.get("phone") or "").strip()
    cnic = (request.form.get("cnic_number") or "").strip()
    guardian_name = (request.form.get("guardian_name") or "").strip()
    guardian_phone = (request.form.get("guardian_phone") or "").strip()
    deposit = float(request.form.get("deposit_amount") or 0.0)
    month = (request.form.get("billing_month") or "2026-12").strip()

    bed = Bed.query.get_or_404(bed_id)
    if not full_name or "@" not in email or not phone:
        flash("Full name, valid email, and phone are required.", "error")
        return redirect(url_for("dashboard"))
    if User.query.filter_by(email=email).first():
        flash("Email already exists in active or archived records.", "error")
        return redirect(url_for("dashboard"))

    u = User(
        hostel_id=session["hostel_id"], role="tenant", full_name=full_name,
        email=email, password_hash=hash_pw("tenant123"), phone=phone, cnic_number=cnic, is_active=True
    )
    db.session.add(u)
    db.session.flush()

    if guardian_name or guardian_phone:
        db.session.add(UserProfile(user_id=u.id, guardian_name=guardian_name, guardian_phone=guardian_phone))

    bed.status = "occupied"
    bed.expected_vacant_date = ""

    ten = Tenancy(
        hostel_id=session["hostel_id"], tenant_id=u.id, bed_id=bed.id,
        join_date=datetime.utcnow().strftime("%Y-%m-%d"), deposit_amount=deposit, is_active=True
    )
    db.session.add(ten)
    db.session.flush()

    db.session.add(Invoice(
        hostel_id=session["hostel_id"], tenancy_id=ten.id, billing_month=month,
        rent_amount=bed.monthly_rent, electricity_amount=0.0, total_amount=bed.monthly_rent, status="pending"
    ))
    db.session.add(NotificationLog(
        hostel_id=session["hostel_id"], channel="welcome",
        message=f"Allotted {bed.bed_code} to {full_name} ({email})."
    ))
    log_audit(session["hostel_id"], f"Registered & allotted {bed.bed_code} to {full_name}.")
    db.session.commit()
    flash(f"Resident {full_name} registered & synced (Login password: tenant123).", "success")
    return redirect(url_for("dashboard"))


@app.route("/malik/tenants/<int:tenancy_id>/edit", methods=["POST"])
@roles_required("malik")
def edit_tenancy(tenancy_id):
    ten = Tenancy.query.get_or_404(tenancy_id)
    stu = ten.tenant
    stu.full_name = (request.form.get("full_name") or stu.full_name).strip()
    stu.email = (request.form.get("email") or stu.email).strip().lower()
    stu.phone = (request.form.get("phone") or stu.phone).strip()
    stu.cnic_number = (request.form.get("cnic_number") or stu.cnic_number).strip()
    new_pw = (request.form.get("new_password") or "").strip()
    if len(new_pw) >= 6:
        stu.password_hash = hash_pw(new_pw)

    ten.deposit_amount = float(request.form.get("deposit_amount") or ten.deposit_amount)
    ten.leave_date = (request.form.get("leave_date") or "").strip()

    new_bed_id = int(request.form.get("bed_id") or 0)
    if new_bed_id and new_bed_id != ten.bed_id:
        new_bed = Bed.query.get_or_404(new_bed_id)
        if ten.bed:
            ten.bed.status = "vacant"
        new_bed.status = "occupied"
        ten.bed_id = new_bed.id

    log_audit(session["hostel_id"], f"Edited student profile & allotment for {stu.full_name}.")
    db.session.commit()
    flash(f"Updated profile & room details for {stu.full_name}.", "success")
    return redirect(url_for("dashboard"))


@app.route("/malik/tenants/<int:tenancy_id>/settle", methods=["POST"])
@roles_required("malik")
def settle_tenancy(tenancy_id):
    ten = Tenancy.query.get_or_404(tenancy_id)
    deductions = float(request.form.get("deductions") or 0.0)
    archive_account = request.form.get("archive_account") == "1"
    refund = max(0.0, ten.deposit_amount - deductions)
    today_str = datetime.utcnow().strftime("%Y-%m-%d")

    ten.is_active = False
    ten.leave_date = ten.leave_date or today_str
    ten.deposit_status = "settled"
    if ten.bed:
        ten.bed.status = "vacant"
        ten.bed.expected_vacant_date = ""

    if archive_account and ten.tenant:
        ten.tenant.is_active = False

    db.session.add(DepositSettlement(tenancy_id=ten.id, security_deposit=ten.deposit_amount, deductions=deductions, net_refund=refund))
    log_audit(
        session["hostel_id"],
        f"Settled deposit (Refund Rs. {refund:,.0f}) for {ten.tenant.full_name if ten.tenant else 'Resident'}. Record preserved in archive."
    )
    db.session.commit()
    flash(f"Deposit settled (Refund: Rs. {refund:,.0f}) & saved in Archived Records Vault.", "success")
    return redirect(url_for("dashboard"))


@app.route("/malik/users/<int:user_id>/restore", methods=["POST"])
@roles_required("malik")
def restore_user(user_id):
    u = User.query.get_or_404(user_id)
    u.is_active = True
    log_audit(session["hostel_id"], f"Restored archived {u.role} account: {u.full_name} ({u.email}).")
    db.session.commit()
    flash(f"Restored {u.full_name} ({u.role}) to active status.", "success")
    return redirect(url_for("dashboard"))


@app.route("/tenant/room-change", methods=["POST"])
@roles_required("tenant")
def tenant_room_change():
    req_bed_id = int(request.form.get("requested_bed_id") or 0) or None
    reason = (request.form.get("reason") or "").strip()
    if len(reason) < 4:
        flash("Please enter a valid reason for room change.", "error")
        return redirect(url_for("dashboard"))
    ten = Tenancy.query.filter_by(tenant_id=session["user_id"], is_active=True).first()
    curr_bed_id = ten.bed_id if ten else None
    db.session.add(RoomChangeRequest(
        hostel_id=session["hostel_id"], tenant_id=session["user_id"],
        current_bed_id=curr_bed_id, requested_bed_id=req_bed_id, reason=reason
    ))
    db.session.commit()
    flash("Room change request submitted to Admin & Warden.", "success")
    return redirect(url_for("dashboard"))


@app.route("/ops/room-change/<int:rc_id>/<string:decision>", methods=["POST"])
@roles_required("malik", "manager")
def decide_room_change(rc_id, decision):
    rc = RoomChangeRequest.query.get_or_404(rc_id)
    if decision == "approve":
        rc.status = "approved"
        ten = Tenancy.query.filter_by(tenant_id=rc.tenant_id, is_active=True).first()
        if ten and rc.requested_bed_id:
            new_bed = Bed.query.get(rc.requested_bed_id)
            if new_bed:
                if ten.bed:
                    ten.bed.status = "vacant"
                new_bed.status = "occupied"
                ten.bed_id = new_bed.id
        flash("Room change approved & synced.", "success")
    else:
        rc.status = "rejected"
        flash("Room change request rejected.", "success")
    db.session.commit()
    return redirect(url_for("dashboard"))


@app.route("/malik/invoices/generate", methods=["POST"])
@roles_required("malik")
def generate_invoice():
    tenancy_id = int(request.form.get("tenancy_id") or 0)
    month = (request.form.get("billing_month") or "2026-12").strip()
    bijli = float(request.form.get("electricity_amount") or 0.0)
    ten = Tenancy.query.get_or_404(tenancy_id)
    rent = ten.bed.monthly_rent if ten.bed else 0.0
    total = round(rent + bijli, 2)
    db.session.add(Invoice(
        hostel_id=session["hostel_id"], tenancy_id=ten.id, billing_month=month,
        rent_amount=rent, electricity_amount=bijli, total_amount=total, status="pending"
    ))
    db.session.add(NotificationLog(
        hostel_id=session["hostel_id"], channel="email/sms",
        message=f"Fee voucher Rs. {total:,.0f} issued for {ten.tenant.full_name} ({month})."
    ))
    log_audit(session["hostel_id"], f"Generated voucher Rs. {total:,.0f} for {ten.tenant.full_name}.")
    db.session.commit()
    flash(f"Invoice generated for {ten.tenant.full_name} (Rs. {total:,.0f}) — visible in Student portal.", "success")
    return redirect(url_for("dashboard"))


@app.route("/malik/invoices/<int:invoice_id>/edit", methods=["POST"])
@roles_required("malik")
def edit_invoice(invoice_id):
    inv = Invoice.query.get_or_404(invoice_id)
    inv.billing_month = (request.form.get("billing_month") or inv.billing_month).strip()
    inv.rent_amount = float(request.form.get("rent_amount") or inv.rent_amount)
    inv.electricity_amount = float(request.form.get("electricity_amount") or 0.0)
    inv.total_amount = round(inv.rent_amount + inv.electricity_amount + inv.late_fee, 2)
    new_status = (request.form.get("status") or inv.status).strip().lower()
    if new_status == "paid":
        inv.status = "paid"
        inv.paid_amount = inv.total_amount
        if not inv.receipt_number:
            inv.receipt_number = f"REC-{inv.id}-{datetime.utcnow().strftime('%Y%m%d')}"
    else:
        inv.status = "pending"
        inv.paid_amount = 0.0
    log_audit(session["hostel_id"], f"Edited invoice #{inv.id} ({inv.billing_month}) to Rs. {inv.total_amount:,.0f} [{inv.status}].")
    db.session.commit()
    flash("Invoice updated across Admin & Student panels.", "success")
    return redirect(url_for("dashboard"))


@app.route("/malik/reminders/send", methods=["POST"])
@roles_required("malik", "manager")
def send_due_reminders():
    pending_invs = Invoice.query.filter(Invoice.hostel_id == session["hostel_id"], Invoice.status != "paid").all()
    count = len(pending_invs)
    db.session.add(NotificationLog(
        hostel_id=session["hostel_id"], channel="sms & email",
        message=f"Due fee reminders queued for {count} pending invoice(s)."
    ))
    db.session.commit()
    flash(f"Due reminders logged for {count} pending voucher(s).", "success")
    return redirect(url_for("dashboard"))


@app.route("/invoices/<int:invoice_id>/pay", methods=["POST"])
@roles_required("malik", "tenant")
def mark_paid(invoice_id):
    inv = Invoice.query.get_or_404(invoice_id)
    if session["role"] == "tenant":
        ten = Tenancy.query.filter_by(id=inv.tenancy_id, tenant_id=session["user_id"]).first()
        if not ten:
            flash("Unauthorized invoice action.", "error")
            return redirect(url_for("dashboard"))
    rec_no = f"REC-{inv.id}-{datetime.utcnow().strftime('%Y%m%d')}"
    inv.paid_amount = inv.total_amount
    inv.status = "paid"
    inv.receipt_number = rec_no
    inv.paid_at = datetime.utcnow()
    db.session.add(Payment(invoice_id=inv.id, amount=inv.total_amount, method="online", reference_code=rec_no))
    db.session.add(Receipt(invoice_id=inv.id, receipt_number=rec_no, issued_by=session["role"]))
    db.session.commit()
    flash(f"Payment settled & synced. Official Receipt: {rec_no}", "success")
    return redirect(url_for("dashboard"))


@app.route("/malik/invoices/<int:invoice_id>/delete", methods=["POST"])
@roles_required("malik")
def delete_invoice(invoice_id):
    inv = Invoice.query.get_or_404(invoice_id)
    log_audit(session["hostel_id"], f"Deleted invoice #{inv.id} ({inv.billing_month}, Rs. {inv.total_amount:,.0f}).")
    db.session.delete(inv)
    db.session.commit()
    flash("Invoice deleted.", "success")
    return redirect(url_for("dashboard"))


@app.route("/malik/expenses/add", methods=["POST"])
@roles_required("malik")
def add_expense():
    title = (request.form.get("title") or "").strip()
    category = (request.form.get("category") or "General").strip()
    amount = float(request.form.get("amount") or 0.0)
    if not title or amount <= 0:
        flash("Expense title and positive amount are required.", "error")
        return redirect(url_for("dashboard"))
    db.session.add(Expense(hostel_id=session["hostel_id"], title=title, category=category, amount=amount, expense_date=datetime.utcnow().strftime("%Y-%m-%d")))
    log_audit(session["hostel_id"], f"Recorded expense '{title}' [{category}] (Rs. {amount:,.0f}).")
    db.session.commit()
    flash("Expense recorded.", "success")
    return redirect(url_for("dashboard"))


@app.route("/malik/expenses/<int:expense_id>/delete", methods=["POST"])
@roles_required("malik")
def delete_expense(expense_id):
    exp = Expense.query.get_or_404(expense_id)
    db.session.delete(exp)
    db.session.commit()
    flash("Expense removed.", "success")
    return redirect(url_for("dashboard"))


@app.route("/malik/staff/add", methods=["POST"])
@roles_required("malik")
def add_staff():
    name = (request.form.get("full_name") or "").strip()
    email = (request.form.get("email") or "").strip().lower()
    phone = (request.form.get("phone") or "").strip()
    password = request.form.get("password") or "manager123"
    if not name or "@" not in email or not phone:
        flash("Valid manager/warden name, email, and phone are required.", "error")
        return redirect(url_for("dashboard"))
    if User.query.filter_by(email=email).first():
        flash("Email already exists in active or archived staff.", "error")
        return redirect(url_for("dashboard"))
    u = User(hostel_id=session["hostel_id"], role="manager", full_name=name, email=email, password_hash=hash_pw(password), phone=phone, is_active=True)
    db.session.add(u)
    log_audit(session["hostel_id"], f"Registered Warden/Staff: {name} ({email}).")
    db.session.commit()
    flash(f"Staff/Warden {name} registered.", "success")
    return redirect(url_for("dashboard"))


@app.route("/malik/staff/<int:user_id>/edit", methods=["POST"])
@roles_required("malik")
def edit_staff(user_id):
    u = User.query.get_or_404(user_id)
    u.full_name = (request.form.get("full_name") or u.full_name).strip()
    u.email = (request.form.get("email") or u.email).strip().lower()
    u.phone = (request.form.get("phone") or u.phone).strip()
    new_pw = (request.form.get("password") or "").strip()
    if len(new_pw) >= 6:
        u.password_hash = hash_pw(new_pw)
    log_audit(session["hostel_id"], f"Edited staff profile for {u.full_name} ({u.email}).")
    db.session.commit()
    flash(f"Updated staff details for {u.full_name}.", "success")
    return redirect(url_for("dashboard"))


@app.route("/malik/staff/<int:user_id>/delete", methods=["POST"])
@roles_required("malik")
def delete_staff(user_id):
    if user_id == session["user_id"]:
        flash("Cannot archive your own active Admin/Owner account.", "error")
        return redirect(url_for("dashboard"))
    u = User.query.get_or_404(user_id)
    u.is_active = False
    log_audit(session["hostel_id"], f"Removed/Archived staff {u.full_name} ({u.email}). All data preserved in archive.")
    db.session.commit()
    flash(f"Staff {u.full_name} removed & preserved in Archived Records Vault.", "success")
    return redirect(url_for("dashboard"))


@app.route("/tenant/laundry/add", methods=["POST"])
@roles_required("tenant")
def tenant_laundry_add():
    clothes = int(request.form.get("clothes_count") or 1)
    notes = (request.form.get("notes") or "").strip()
    db.session.add(LaundryRequest(hostel_id=session["hostel_id"], tenant_id=session["user_id"], clothes_count=max(1, clothes), notes=notes))
    db.session.commit()
    flash("Laundry request submitted.", "success")
    return redirect(url_for("dashboard"))


@app.route("/ops/laundry/<int:l_id>/status", methods=["POST"])
@roles_required("malik", "manager")
def update_laundry_status(l_id):
    l = LaundryRequest.query.get_or_404(l_id)
    l.status = request.form.get("status") or "ready"
    db.session.commit()
    flash(f"Laundry status updated to {l.status.upper()}.", "success")
    return redirect(url_for("dashboard"))


@app.route("/ops/lost-found/add", methods=["POST"])
@login_required
def add_lost_found():
    item_type = (request.form.get("item_type") or "lost").strip()
    title = (request.form.get("title") or "").strip()
    loc = (request.form.get("location_detail") or "").strip()
    if not title:
        flash("Item description is required.", "error")
        return redirect(url_for("dashboard"))
    db.session.add(LostAndFoundItem(hostel_id=session["hostel_id"], reported_by_id=session["user_id"], item_type=item_type, title=title, location_detail=loc))
    db.session.commit()
    flash(f"Added {item_type} item: {title}.", "success")
    return redirect(url_for("dashboard"))


@app.route("/ops/lost-found/<int:lf_id>/claim", methods=["POST"])
@roles_required("malik", "manager")
def claim_lost_found(lf_id):
    lf = LostAndFoundItem.query.get_or_404(lf_id)
    lf.status = "claimed"
    db.session.commit()
    flash("Item marked as claimed.", "success")
    return redirect(url_for("dashboard"))


@app.route("/tenant/feedback/add", methods=["POST"])
@roles_required("tenant")
def tenant_feedback_add():
    area = (request.form.get("area") or "Mess & Dining").strip()
    rating = int(request.form.get("rating") or 5)
    comment = (request.form.get("comment") or "").strip()
    sentiment = ai_analyze_sentiment(comment, rating)
    db.session.add(FeedbackRating(hostel_id=session["hostel_id"], tenant_id=session["user_id"], area=area, rating=max(1, min(5, rating)), comment=comment, sentiment=sentiment))
    db.session.commit()
    flash(f"Feedback submitted (AI Sentiment: {sentiment}).", "success")
    return redirect(url_for("dashboard"))


@app.route("/tenant/menu-vote", methods=["POST"])
@roles_required("tenant")
def tenant_menu_vote():
    day = (request.form.get("day_of_week") or "Friday").strip()
    dish = (request.form.get("dish_choice") or "").strip()
    if not dish:
        flash("Enter your preferred dish.", "error")
        return redirect(url_for("dashboard"))
    db.session.add(MenuVote(hostel_id=session["hostel_id"], tenant_id=session["user_id"], day_of_week=day, dish_choice=dish))
    db.session.commit()
    flash(f"Voted '{dish}' for {day}.", "success")
    return redirect(url_for("dashboard"))


@app.route("/ops/attendance/log", methods=["POST"])
@roles_required("malik", "manager")
def log_attendance():
    tenant_id = int(request.form.get("tenant_id") or 0)
    mode = (request.form.get("mode") or "manual").strip()
    slot = (request.form.get("meal_slot") or "Present").strip()
    att_date = (request.form.get("meal_date") or datetime.utcnow().strftime("%Y-%m-%d")).strip()
    if not tenant_id:
        flash("Select a student/resident.", "error")
        return redirect(url_for("dashboard"))
    db.session.add(MealAttendance(tenant_id=tenant_id, meal_date=att_date, meal_slot=f"{slot} ({mode})", opted_in=True))
    db.session.commit()
    flash(f"Attendance logged via {mode} for {att_date}.", "success")
    return redirect(url_for("dashboard"))


@app.route("/ops/mess-menu", methods=["POST"])
@roles_required("malik", "manager")
def update_mess_menu():
    day = request.form.get("day_of_week") or "Monday"
    b = (request.form.get("breakfast") or "").strip()
    l = (request.form.get("lunch") or "").strip()
    d = (request.form.get("dinner") or "").strip()
    m = MessMenu.query.filter_by(hostel_id=session["hostel_id"], day_of_week=day).first()
    if m:
        if b: m.breakfast = b
        if l: m.lunch = l
        if d: m.dinner = d
    db.session.commit()
    flash(f"Updated {day} menu across Admin, Warden & Student portals.", "success")
    return redirect(url_for("dashboard"))


@app.route("/ops/meter", methods=["POST"])
@roles_required("malik", "manager")
def log_meter():
    room_id = int(request.form.get("room_id") or 0)
    curr = float(request.form.get("curr_reading") or 0.0)
    month = (request.form.get("billing_month") or "2026-12").strip()
    room = Room.query.get_or_404(room_id)
    hostel = Hostel.query.get_or_404(session["hostel_id"])
    meter = SubMeter.query.filter_by(room_id=room.id).first()
    prev = meter.last_reading if meter else 0.0
    if curr < prev:
        flash("Current reading cannot be less than previous reading.", "error")
        return redirect(url_for("dashboard"))
    units = round(curr - prev, 2)
    bill = round(units * hostel.electricity_rate, 2)
    mr = MeterReading(hostel_id=hostel.id, room_id=room.id, billing_month=month, prev_reading=prev, curr_reading=curr, units_consumed=units, rate_per_unit=hostel.electricity_rate, total_bill=bill)
    db.session.add(mr)
    if meter:
        meter.last_reading = curr

    active_tens = [t for b in room.beds for t in b.tenancies if t.is_active]
    if active_tens:
        share = round(bill / len(active_tens), 2)
        for t in active_tens:
            inv = Invoice.query.filter_by(tenancy_id=t.id, billing_month=month).first()
            if inv:
                inv.electricity_amount = round(inv.electricity_amount + share, 2)
                inv.total_amount = round(inv.rent_amount + inv.electricity_amount + inv.late_fee, 2)
                if inv.paid_amount < inv.total_amount:
                    inv.status = "pending"

    db.session.commit()
    flash(f"Meter logged: {units} units = Rs. {bill:,.0f} — auto-synced to resident bills.", "success")
    return redirect(url_for("dashboard"))


@app.route("/ops/complaints/<int:complaint_id>/resolve", methods=["POST"])
@roles_required("malik", "manager")
def resolve_complaint(complaint_id):
    c = Complaint.query.get_or_404(complaint_id)
    c.status = "resolved"
    db.session.commit()
    flash("Complaint resolved & updated in Student portal.", "success")
    return redirect(url_for("dashboard"))


@app.route("/ops/visitors/add", methods=["POST"])
@roles_required("malik", "manager")
def add_visitor():
    visitor_name = (request.form.get("visitor_name") or "").strip()
    purpose = (request.form.get("purpose") or "Resident Visit").strip()
    visit_date = (request.form.get("visit_date") or datetime.utcnow().strftime("%Y-%m-%d")).strip()
    if not visitor_name:
        flash("Visitor name is required.", "error")
        return redirect(url_for("dashboard"))
    db.session.add(VisitorLog(hostel_id=session["hostel_id"], visitor_name=visitor_name, purpose=purpose, visit_date=visit_date))
    db.session.commit()
    flash(f"Visitor '{visitor_name}' logged across Admin & Warden panels.", "success")
    return redirect(url_for("dashboard"))


@app.route("/ops/announcements/add", methods=["POST"])
@roles_required("malik", "manager")
def add_announcement():
    title = (request.form.get("title") or "").strip()
    body = (request.form.get("body") or "").strip()
    if not title or not body:
        flash("Notice title and message are required.", "error")
        return redirect(url_for("dashboard"))
    db.session.add(Announcement(hostel_id=session["hostel_id"], title=title, body=body))
    db.session.commit()
    flash("Notice published across all panels.", "success")
    return redirect(url_for("dashboard"))


@app.route("/tenant/complaints/add", methods=["POST"])
@roles_required("tenant")
def tenant_complaint():
    desc = (request.form.get("description") or "").strip()
    cat = (request.form.get("category") or "").strip()
    priority = (request.form.get("priority") or "").strip().lower()
    if len(desc) < 5:
        flash("Please enter at least 5 characters.", "error")
        return redirect(url_for("dashboard"))
    auto_cat, auto_prio = ai_classify_complaint(desc)
    final_cat = cat if cat and cat != "auto" else auto_cat
    final_prio = priority if priority in ["low", "medium", "high"] else auto_prio
    ten = Tenancy.query.filter_by(tenant_id=session["user_id"], is_active=True).first()
    room_id = ten.bed.room_id if ten and ten.bed else None
    db.session.add(Complaint(
        hostel_id=session["hostel_id"], tenant_id=session["user_id"], room_id=room_id,
        category=final_cat, priority=final_prio, description=desc
    ))
    db.session.commit()
    flash(f"AI classified ticket as [{final_cat} • {final_prio.upper()}] & synced to Admin/Warden.", "success")
    return redirect(url_for("dashboard"))


@app.route("/tenant/meal-opt", methods=["POST"])
@roles_required("tenant")
def tenant_meal_opt():
    meal_slot = (request.form.get("meal_slot") or "Dinner").strip()
    meal_date = (request.form.get("meal_date") or datetime.utcnow().strftime("%Y-%m-%d")).strip()
    opted_in = request.form.get("opted_in") == "1"
    db.session.add(MealAttendance(
        tenant_id=session["user_id"], meal_date=meal_date, meal_slot=meal_slot, opted_in=opted_in
    ))
    db.session.commit()
    status_label = "Opted In" if opted_in else "Skipped"
    flash(f"{meal_slot} for {meal_date} marked as {status_label} (synced to AI Food Wastage Forecast).", "success")
    return redirect(url_for("dashboard"))


@app.route("/tenant/vacate-notice", methods=["POST"])
@roles_required("tenant")
def tenant_vacate_notice():
    v_date = (request.form.get("expected_vacant_date") or "").strip()
    pass_type = (request.form.get("pass_type") or "Leave / Gate Pass").strip()
    ten = Tenancy.query.filter_by(tenant_id=session["user_id"], is_active=True).first()
    if not ten or not v_date:
        flash("Valid date is required.", "error")
        return redirect(url_for("dashboard"))
    ten.leave_date = v_date
    if ten.bed:
        ten.bed.status = "notice_period"
        ten.bed.expected_vacant_date = v_date
    db.session.add(VacateNotice(tenancy_id=ten.id, expected_vacant_date=v_date, reason=pass_type))
    db.session.commit()
    flash(f"{pass_type} submitted for {v_date} — synced to Admin & Warden panels.", "success")
    return redirect(url_for("dashboard"))


with app.app_context():
    db.create_all()
    seed_database()


if __name__ == "__main__":
    port = int(os.getenv("PORT", 5000))
    debug_mode = os.getenv("FLASK_DEBUG", "1") == "1"
    app.run(host="0.0.0.0", port=port, debug=debug_mode, use_reloader=False)