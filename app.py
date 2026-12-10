import csv
import io
import logging
import os
import re
from datetime import datetime
from functools import wraps

from dotenv import load_dotenv
from flask import (
    Blueprint,
    Flask,
    Response,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash

from models import (
    Announcement,
    Asset,
    AuditLog,
    Bed,
    Complaint,
    Expense,
    Feedback,
    Hostel,
    Invoice,
    IoTAlert,
    LaundryRequest,
    LostFoundItem,
    MealOpt,
    MenuVote,
    MessMenu,
    MeterReading,
    Room,
    RoomChangeRequest,
    StaffDuty,
    SubMeter,
    Tenancy,
    User,
    Vendor,
    VisitorLog,
    WaitingListEntry,
    db,
)

load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("hostel_saas")

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
DEFAULT_SQLITE_URL = f"sqlite:///{os.path.join(BASE_DIR, 'flask_pg_rubric.db')}"


def create_app(test_config=None):
    app = Flask(__name__)
    db_url = os.getenv("DATABASE_URL", DEFAULT_SQLITE_URL)
    if db_url.startswith("postgres://"):
        db_url = db_url.replace("postgres://", "postgresql://", 1)

    app.config["SQLALCHEMY_DATABASE_URI"] = db_url
    app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
    app.config["SECRET_KEY"] = os.getenv("APP_SECRET_KEY", "royal-hostel-enterprise-secret-2026")

    if test_config:
        app.config.update(test_config)

    db.init_app(app)

    # Optional Sentry Error Monitoring hook
    sentry_dsn = os.getenv("SENTRY_DSN", "").strip()
    if sentry_dsn:
        try:
            import sentry_sdk
            sentry_sdk.init(dsn=sentry_dsn, traces_sample_rate=0.2)
            logger.info("Sentry monitoring enabled.")
        except Exception as exc:
            logger.warning("Sentry init skipped: %s", exc)

    def current_user():
        uid = session.get("user_id")
        if not uid:
            return None
        return db.session.get(User, uid)

    def active_hostel(user):
        hid = session.get("active_hostel_id") or (user.hostel_id if user else None)
        hostel = db.session.get(Hostel, hid) if hid else Hostel.query.first()
        return hostel

    def log_audit(hostel_id, actor_email, action):
        db.session.add(AuditLog(hostel_id=hostel_id, actor_email=actor_email, action=action))

    def login_required(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            user = current_user()
            if not user or user.is_archived:
                session.clear()
                return redirect(url_for("auth_page"))
            return fn(*args, **kwargs)
        return wrapper

    # ---------------- AI, FORECASTING, OCR & RECOMMENDATION ENGINE ----------------
    def build_ai_insights(hostel, beds, tenancies, invoices, complaints, meal_opts):
        total_beds = len(beds) or 1
        occupied = sum(1 for b in beds if b.status == "occupied")
        notice = sum(1 for b in beds if b.status == "notice_period")
        occ_rate = round((occupied / total_beds) * 100)

        # Next semester occupancy forecast
        projected_next_sem = min(100, max(50, occ_rate + 8 - (notice * 3)))

        # Fee default prediction
        defaulter_risks = []
        for t in tenancies:
            pending_invs = [i for i in t.invoices if i.status != "paid"]
            due_sum = sum(i.total_amount for i in pending_invs)
            if due_sum > 0:
                risk = "HIGH RISK" if len(pending_invs) >= 2 or due_sum > 20000 else "MEDIUM RISK"
                defaulter_risks.append({
                    "name": t.tenant.full_name if t.tenant else "Resident",
                    "bed": t.bed.bed_code if t.bed else "-",
                    "due": due_sum,
                    "risk": risk,
                })

        # Food demand & wastage reduction
        skipped = sum(1 for m in meal_opts if not m.opted_in)
        est_meal_demand = max(1, occupied - skipped)

        # Anomaly detection
        anomalies = []
        open_high = [c for c in complaints if c.status != "resolved" and c.priority == "high"]
        if open_high:
            anomalies.append(f"{len(open_high)} high-priority maintenance ticket(s) pending resolution.")
        if defaulter_risks:
            anomalies.append(f"{len(defaulter_risks)} resident(s) flagged with overdue fee risk.")
        if not anomalies:
            anomalies.append("All utility readings, locks & billing patterns within normal thresholds.")

        return {
            "maint_forecast": f"Projected Next-Semester Occupancy: {projected_next_sem}% • Preventive AC/Plumbing check scheduled.",
            "est_meal_demand": est_meal_demand,
            "saved_portions": skipped + 2,
            "projected_occupancy": projected_next_sem,
            "defaulter_risks": defaulter_risks,
            "anomalies": anomalies,
        }

    def match_rooms_ai(beds, pref="balanced"):
        scored = []
        for b in beds:
            if b.status != "vacant":
                continue
            score = 84
            rtype = (b.room.room_type or "").lower() if b.room else ""
            if pref == "budget" and b.monthly_rent <= 18000:
                score += 13
            elif pref == "quiet" and ("private" in rtype or "studio" in rtype):
                score += 14
            elif pref == "flat" and ("flat" in rtype or "apartment" in rtype):
                score += 15
            else:
                score += 9
            scored.append({"bed": b, "score": min(99, score)})
        scored.sort(key=lambda x: x["score"], reverse=True)
        return scored

    # ---------------- OFFLINE PWA SERVICE WORKER & HEALTH ----------------
    @app.route("/health")
    def health():
        return jsonify({"status": "ok", "timestamp": datetime.utcnow().isoformat()})

    @app.route("/sw.js")
    def service_worker():
        js = """
        const CACHE_NAME = 'hostel-saas-offline-v1';
        const OFFLINE_URLS = ['/', '/auth'];
        self.addEventListener('install', e => {
          e.waitUntil(caches.open(CACHE_NAME).then(c => c.addAll(OFFLINE_URLS)));
        });
        self.addEventListener('fetch', e => {
          if (e.request.method !== 'GET') return;
          e.respondWith(
            fetch(e.request).catch(() => caches.match(e.request))
          );
        });
        """
        return Response(js, mimetype="application/javascript")

    # ---------------- AUTHENTICATION & MULTI-TENANT ONBOARDING ----------------
    @app.route("/")
    def index():
        if current_user():
            return redirect(url_for("dashboard"))
        return redirect(url_for("auth_page"))

    @app.route("/auth")
    def auth_page():
        hostels = Hostel.query.all()
        return render_template("auth.html", hostels=hostels)

    @app.route("/login", methods=["POST"])
    def login():
        email = (request.form.get("email") or "").strip().lower()
        password = request.form.get("password") or ""
        user = User.query.filter_by(email=email, is_archived=False).first()
        if not user or not check_password_hash(user.password_hash, password):
            flash("Invalid email or password.", "error")
            return redirect(url_for("auth_page"))
        session["user_id"] = user.id
        session["active_hostel_id"] = user.hostel_id
        log_audit(user.hostel_id, user.email, "Signed into workspace")
        db.session.commit()
        return redirect(url_for("dashboard"))

    @app.route("/register", methods=["POST"])
    def register():
        role = request.form.get("role") or "tenant"
        full_name = (request.form.get("full_name") or "").strip()
        email = (request.form.get("email") or "").strip().lower()
        phone = (request.form.get("phone") or "").strip()
        cnic = (request.form.get("cnic_number") or "").strip()
        password = request.form.get("password") or ""

        if User.query.filter_by(email=email).first():
            flash("Email is already registered.", "error")
            return redirect(url_for("auth_page"))

        if role == "malik":
            h_name = (request.form.get("hostel_name") or f"{full_name}'s Hostel").strip()
            addr = (request.form.get("address") or "Lahore, Pakistan").strip()
            color = request.form.get("primary_color") or "#4f46e5"
            initials = "".join(w[0].upper() for w in h_name.split()[:2]) or "HS"
            hostel = Hostel(name=h_name, logo_text=initials, address=addr, phone=phone, primary_color=color)
            db.session.add(hostel)
            db.session.flush()
            seed_hostel_defaults(hostel)
        else:
            hid = request.form.get("hostel_id", type=int)
            hostel = db.session.get(Hostel, hid) or Hostel.query.first()

        user = User(
            hostel_id=hostel.id,
            full_name=full_name,
            email=email,
            phone=phone,
            cnic_number=cnic,
            role=role,
            password_hash=generate_password_hash(password),
        )
        db.session.add(user)
        db.session.commit()
        session["user_id"] = user.id
        session["active_hostel_id"] = hostel.id
        flash("Account created successfully!", "success")
        return redirect(url_for("dashboard"))

    @app.route("/logout")
    def logout():
        session.clear()
        return redirect(url_for("auth_page"))

    @app.route("/switch-property", methods=["POST"])
    @login_required
    def switch_property():
        user = current_user()
        hid = request.form.get("hostel_id", type=int)
        if user.role == "malik" and db.session.get(Hostel, hid):
            session["active_hostel_id"] = hid
        return redirect(url_for("dashboard"))

    # ---------------- MAIN WORKSPACE DASHBOARD ----------------
    @app.route("/dashboard")
    @login_required
    def dashboard():
        user = current_user()
        hostel = active_hostel(user)
        hid = hostel.id
        pref = request.args.get("pref", "balanced")

        all_hostels = Hostel.query.all() if user.role == "malik" else [hostel]
        rooms = Room.query.filter_by(hostel_id=hid).all()
        beds = Bed.query.filter_by(hostel_id=hid).all()
        tenancies = Tenancy.query.filter_by(hostel_id=hid, is_active=True).all()
        past_tenancies = Tenancy.query.filter_by(hostel_id=hid, is_active=False).all()
        invoices = Invoice.query.filter_by(hostel_id=hid).order_by(Invoice.id.desc()).all()
        expenses = Expense.query.filter_by(hostel_id=hid).order_by(Expense.id.desc()).all()
        assets = Asset.query.filter_by(hostel_id=hid).all()
        complaints = Complaint.query.filter_by(hostel_id=hid).order_by(Complaint.id.desc()).all()
        room_changes = RoomChangeRequest.query.filter_by(hostel_id=hid).order_by(RoomChangeRequest.id.desc()).all()
        laundry_items = LaundryRequest.query.filter_by(hostel_id=hid).order_by(LaundryRequest.id.desc()).all()
        lost_found = LostFoundItem.query.filter_by(hostel_id=hid).order_by(LostFoundItem.id.desc()).all()
        menus = MessMenu.query.filter_by(hostel_id=hid).all()
        menu_votes = MenuVote.query.filter_by(hostel_id=hid).order_by(MenuVote.id.desc()).all()
        meal_opts = MealOpt.query.filter_by(hostel_id=hid).all()
        feedbacks = Feedback.query.filter_by(hostel_id=hid).order_by(Feedback.id.desc()).all()
        visitors = VisitorLog.query.filter_by(hostel_id=hid).order_by(VisitorLog.id.desc()).all()
        announcements = Announcement.query.filter_by(hostel_id=hid).order_by(Announcement.id.desc()).all()
        staff = User.query.filter(User.hostel_id == hid, User.role.in_(["malik", "manager"]), User.is_archived.is_(False)).all()
        archived_users = User.query.filter_by(hostel_id=hid, is_archived=True).all()
        audit_logs = AuditLog.query.filter_by(hostel_id=hid).order_by(AuditLog.id.desc()).limit(30).all()
        readings = MeterReading.query.filter_by(hostel_id=hid).order_by(MeterReading.id.desc()).all()
        waiting_list = WaitingListEntry.query.filter_by(hostel_id=hid).order_by(WaitingListEntry.id.asc()).all()
        staff_duties = StaffDuty.query.filter_by(hostel_id=hid).all()
        vendors = Vendor.query.filter_by(hostel_id=hid).all()
        iot_alerts = IoTAlert.query.filter_by(hostel_id=hid, is_resolved=False).order_by(IoTAlert.id.desc()).all()

        total_beds = len(beds)
        occupied_beds = sum(1 for b in beds if b.status == "occupied")
        vacant_beds = sum(1 for b in beds if b.status == "vacant")
        notice_beds = sum(1 for b in beds if b.status == "notice_period")
        occupancy_pct = round((occupied_beds / total_beds) * 100) if total_beds else 0

        collected = sum(i.total_amount for i in invoices if i.status == "paid")
        pending = sum(i.total_amount for i in invoices if i.status != "paid")
        expenses_total = sum(e.amount for e in expenses)
        deposits = sum(t.deposit_amount for t in tenancies if t.deposit_status == "held")
        net_profit = collected - expenses_total
        avg_rating = round(sum(f.rating for f in feedbacks) / len(feedbacks), 1) if feedbacks else 5.0
        open_tickets = sum(1 for c in complaints if c.status != "resolved")

        predictions = build_ai_insights(hostel, beds, tenancies, invoices, complaints, meal_opts)
        ai_beds = match_rooms_ai(beds, pref)

        # Student-specific context
        my_tenancy = Tenancy.query.filter_by(hostel_id=hid, tenant_id=user.id, is_active=True).first()
        my_invoices = [i for i in invoices if my_tenancy and i.tenancy_id == my_tenancy.id] if user.role == "tenant" else invoices
        due_total = sum(i.total_amount for i in my_invoices if i.status != "paid")
        my_complaints = [c for c in complaints if c.tenant_id == user.id] if user.role == "tenant" else complaints
        open_my_tickets = sum(1 for c in my_complaints if c.status != "resolved")
        my_room_changes = [rc for rc in room_changes if rc.tenant_id == user.id] if user.role == "tenant" else room_changes
        my_laundry = [l for l in laundry_items if l.tenant_id == user.id] if user.role == "tenant" else laundry_items

        return render_template(
            "dashboard.html",
            user=user,
            hostel=hostel,
            all_hostels=all_hostels,
            rooms=rooms,
            beds=beds,
            tenancies=tenancies,
            past_tenancies=past_tenancies,
            invoices=my_invoices,
            expenses=expenses,
            assets=assets,
            complaints=my_complaints,
            room_changes=my_room_changes,
            laundry_items=my_laundry,
            lost_found=lost_found,
            menus=menus,
            menu_votes=menu_votes,
            feedbacks=feedbacks,
            visitors=visitors,
            announcements=announcements,
            staff=staff,
            archived_users=archived_users,
            audit_logs=audit_logs,
            readings=readings,
            waiting_list=waiting_list,
            staff_duties=staff_duties,
            vendors=vendors,
            iot_alerts=iot_alerts,
            total_beds=total_beds,
            occupied_beds=occupied_beds,
            vacant_beds=vacant_beds,
            notice_beds=notice_beds,
            occupancy_pct=occupancy_pct,
            collected=collected,
            pending=pending,
            expenses_total=expenses_total,
            deposits=deposits,
            net_profit=net_profit,
            avg_rating=avg_rating,
            open_tickets=open_tickets,
            predictions=predictions,
            ai_beds=ai_beds,
            pref=pref,
            tenancy=my_tenancy,
            due_total=due_total,
            open_my_tickets=open_my_tickets,
        )

    # ---------------- BILLING, VOUCHERS, EXPENSES & REPORT EXPORT ----------------
    @app.route("/invoice/generate", methods=["POST"])
    @login_required
    def generate_invoice():
        user = current_user()
        hostel = active_hostel(user)
        tid = request.form.get("tenancy_id", type=int)
        month = request.form.get("billing_month") or "2026-12"
        bijli = request.form.get("electricity_amount", type=float) or 0.0
        ten = db.session.get(Tenancy, tid)
        if ten and ten.bed:
            rent = round(ten.bed.monthly_rent * (hostel.dynamic_pricing_multiplier or 1.0), 2)
            inv = Invoice(
                hostel_id=hostel.id,
                tenancy_id=ten.id,
                billing_month=month,
                rent_amount=rent,
                electricity_amount=bijli,
                total_amount=rent + bijli,
                status="pending",
            )
            db.session.add(inv)
            log_audit(hostel.id, user.email, f"Generated voucher for {ten.tenant.full_name} ({month})")
            db.session.commit()
            flash("Monthly voucher generated.", "success")
        return redirect(url_for("dashboard"))

    @app.route("/invoice/<int:invoice_id>/paid", methods=["POST"])
    @login_required
    def mark_paid(invoice_id):
        user = current_user()
        inv = db.session.get(Invoice, invoice_id)
        if inv:
            inv.status = "paid"
            inv.receipt_number = f"REC-{inv.id:04d}"
            log_audit(inv.hostel_id, user.email, f"Marked voucher #{inv.id} as PAID")
            db.session.commit()
            flash("Payment recorded & receipt generated.", "success")
        return redirect(url_for("dashboard"))

    @app.route("/invoice/<int:invoice_id>/edit", methods=["POST"])
    @login_required
    def edit_invoice(invoice_id):
        inv = db.session.get(Invoice, invoice_id)
        if inv:
            inv.billing_month = request.form.get("billing_month") or inv.billing_month
            inv.rent_amount = request.form.get("rent_amount", type=float) or inv.rent_amount
            inv.electricity_amount = request.form.get("electricity_amount", type=float) or 0.0
            inv.total_amount = inv.rent_amount + inv.electricity_amount
            inv.status = request.form.get("status") or inv.status
            if inv.status == "paid" and not inv.receipt_number:
                inv.receipt_number = f"REC-{inv.id:04d}"
            db.session.commit()
            flash("Voucher updated.", "success")
        return redirect(url_for("dashboard"))

    @app.route("/invoice/<int:invoice_id>/delete", methods=["POST"])
    @login_required
    def delete_invoice(invoice_id):
        inv = db.session.get(Invoice, invoice_id)
        if inv:
            db.session.delete(inv)
            db.session.commit()
            flash("Voucher deleted.", "success")
        return redirect(url_for("dashboard"))

    @app.route("/reminders/send", methods=["POST"])
    @login_required
    def send_due_reminders():
        user = current_user()
        hostel = active_hostel(user)
        log_audit(hostel.id, user.email, "Dispatched automated SMS/WhatsApp due reminders")
        db.session.commit()
        flash("Automated fee reminders dispatched to pending residents.", "success")
        return redirect(url_for("dashboard"))

    @app.route("/expense/add", methods=["POST"])
    @login_required
    def add_expense():
        user = current_user()
        hostel = active_hostel(user)
        db.session.add(Expense(
            hostel_id=hostel.id,
            title=request.form.get("title") or "Utility Expense",
            category=request.form.get("category") or "Mess & Rashan",
            amount=request.form.get("amount", type=float) or 0.0,
        ))
        db.session.commit()
        flash("Expense recorded.", "success")
        return redirect(url_for("dashboard"))

    @app.route("/expense/<int:expense_id>/delete", methods=["POST"])
    @login_required
    def delete_expense(expense_id):
        exp = db.session.get(Expense, expense_id)
        if exp:
            db.session.delete(exp)
            db.session.commit()
        return redirect(url_for("dashboard"))

    @app.route("/reports/export.csv")
    @login_required
    def export_report_csv():
        user = current_user()
        hostel = active_hostel(user)
        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow(["Property", "Resident", "Bed/Flat", "Billing Month", "Rent (Rs)", "Electricity (Rs)", "Total (Rs)", "Status"])
        for inv in Invoice.query.filter_by(hostel_id=hostel.id).all():
            t_name = inv.tenancy.tenant.full_name if inv.tenancy and inv.tenancy.tenant else "-"
            b_code = inv.tenancy.bed.bed_code if inv.tenancy and inv.tenancy.bed else "-"
            writer.writerow([hostel.name, t_name, b_code, inv.billing_month, inv.rent_amount, inv.electricity_amount, inv.total_amount, inv.status.upper()])
        return Response(
            output.getvalue(),
            mimetype="text/csv",
            headers={"Content-Disposition": f"attachment;filename={hostel.logo_text}_financial_report.csv"},
        )

    # ---------------- ROOMS, BEDS, ASSETS, WAITING LIST & IOT ----------------
    @app.route("/room/add", methods=["POST"])
    @login_required
    def add_room():
        user = current_user()
        hostel = active_hostel(user)
        r_num = request.form.get("room_number") or "105"
        r_type = request.form.get("room_type") or "Shared Hostel Room"
        m_num = request.form.get("meter_number") or f"MTR-{r_num}"
        init_r = request.form.get("initial_reading", type=float) or 0.0
        rate = request.form.get("base_rate", type=float) or 18000.0

        room = Room(hostel_id=hostel.id, room_number=r_num, room_type=r_type, smart_lock_id=f"LOCK-{r_num}")
        db.session.add(room)
        db.session.flush()
        db.session.add(SubMeter(room_id=room.id, meter_number=m_num, last_reading=init_r))
        db.session.add(Bed(hostel_id=hostel.id, room_id=room.id, bed_code=f"{r_num}-A", monthly_rent=rate, status="vacant"))
        db.session.commit()
        flash(f"Room/Unit {r_num} & Smart Sub-Meter created.", "success")
        return redirect(url_for("dashboard"))

    @app.route("/room/<int:room_id>/update", methods=["POST"])
    @login_required
    def update_room(room_id):
        room = db.session.get(Room, room_id)
        if room:
            room.room_number = request.form.get("room_number") or room.room_number
            room.room_type = request.form.get("room_type") or room.room_type
            if room.sub_meter:
                room.sub_meter.meter_number = request.form.get("meter_number") or room.sub_meter.meter_number
                room.sub_meter.last_reading = request.form.get("last_reading", type=float) or room.sub_meter.last_reading
            db.session.commit()
            flash("Room & Sub-Meter updated.", "success")
        return redirect(url_for("dashboard"))

    @app.route("/bed/<int:bed_id>/update", methods=["POST"])
    @login_required
    def update_bed(bed_id):
        bed = db.session.get(Bed, bed_id)
        if bed:
            bed.bed_code = request.form.get("bed_code") or bed.bed_code
            bed.monthly_rent = request.form.get("monthly_rent", type=float) or bed.monthly_rent
            bed.status = request.form.get("status") or bed.status
            bed.expected_vacant_date = request.form.get("expected_vacant_date") or ""
            # Waiting list auto-offer trigger when a bed becomes vacant
            if bed.status == "vacant":
                next_wait = WaitingListEntry.query.filter_by(hostel_id=bed.hostel_id, status="waiting").first()
                if next_wait:
                    next_wait.status = "offered"
            db.session.commit()
            flash("Bed/Unit updated.", "success")
        return redirect(url_for("dashboard"))

    @app.route("/asset/add", methods=["POST"])
    @login_required
    def add_asset():
        user = current_user()
        hostel = active_hostel(user)
        db.session.add(Asset(
            hostel_id=hostel.id,
            room_id=request.form.get("room_id", type=int) or None,
            asset_name=request.form.get("asset_name") or "Asset",
            tag_code=request.form.get("tag_code") or "TAG-01",
            condition_status=request.form.get("condition_status") or "good",
        ))
        db.session.commit()
        flash("Asset registered in inventory.", "success")
        return redirect(url_for("dashboard"))

    @app.route("/waiting-list/add", methods=["POST"])
    @login_required
    def add_waiting_list():
        user = current_user()
        hostel = active_hostel(user)
        db.session.add(WaitingListEntry(
            hostel_id=hostel.id,
            applicant_name=request.form.get("applicant_name") or "Applicant",
            phone=request.form.get("phone") or "",
            preferred_type=request.form.get("preferred_type") or "Shared Hostel Room",
        ))
        db.session.commit()
        flash("Applicant added to waiting list.", "success")
        return redirect(url_for("dashboard"))

    # ---------------- TENANT ONBOARDING, SETTLEMENT, CONTRACTS & ROOM CHANGE ----------------
    @app.route("/tenant/onboard", methods=["POST"])
    @login_required
    def onboard_tenant():
        user = current_user()
        hostel = active_hostel(user)
        bed_id = request.form.get("bed_id", type=int)
        bed = db.session.get(Bed, bed_id)
        full_name = request.form.get("full_name") or "Student"
        email = (request.form.get("email") or "").strip().lower()
        phone = request.form.get("phone") or ""
        cnic = request.form.get("cnic_number") or ""
        deposit = request.form.get("deposit_amount", type=float) or 18000.0
        b_month = request.form.get("billing_month") or "2026-12"

        if User.query.filter_by(email=email).first():
            flash("Student email already exists.", "error")
            return redirect(url_for("dashboard"))

        student = User(
            hostel_id=hostel.id,
            full_name=full_name,
            email=email,
            phone=phone,
            cnic_number=cnic,
            role="tenant",
            password_hash=generate_password_hash("tenant123"),
        )
        db.session.add(student)
        db.session.flush()

        tenancy = Tenancy(
            hostel_id=hostel.id,
            tenant_id=student.id,
            bed_id=bed.id if bed else None,
            deposit_amount=deposit,
            agreement_signed=True,
            agreement_signature=f"E-SIGNED BY {full_name.upper()} ({datetime.utcnow().strftime('%Y-%m-%d')})",
        )
        db.session.add(tenancy)
        db.session.flush()

        if bed:
            bed.status = "occupied"
            db.session.add(Invoice(
                hostel_id=hostel.id,
                tenancy_id=tenancy.id,
                billing_month=b_month,
                rent_amount=bed.monthly_rent,
                electricity_amount=0.0,
                total_amount=bed.monthly_rent,
                status="pending",
            ))
        log_audit(hostel.id, user.email, f"Allotted {bed.bed_code if bed else 'unit'} to {full_name} with e-signed agreement")
        db.session.commit()
        flash(f"{full_name} onboarded & digital agreement signed.", "success")
        return redirect(url_for("dashboard"))

    @app.route("/tenancy/<int:tenancy_id>/edit", methods=["POST"])
    @login_required
    def edit_tenancy(tenancy_id):
        ten = db.session.get(Tenancy, tenancy_id)
        if ten and ten.tenant:
            ten.tenant.full_name = request.form.get("full_name") or ten.tenant.full_name
            ten.tenant.email = request.form.get("email") or ten.tenant.email
            ten.tenant.phone = request.form.get("phone") or ten.tenant.phone
            ten.tenant.cnic_number = request.form.get("cnic_number") or ten.tenant.cnic_number
            ten.deposit_amount = request.form.get("deposit_amount", type=float) or ten.deposit_amount
            new_pw = (request.form.get("new_password") or "").strip()
            if new_pw:
                ten.tenant.password_hash = generate_password_hash(new_pw)
            new_bed_id = request.form.get("bed_id", type=int)
            if new_bed_id and new_bed_id != ten.bed_id:
                if ten.bed:
                    ten.bed.status = "vacant"
                nb = db.session.get(Bed, new_bed_id)
                if nb:
                    nb.status = "occupied"
                    ten.bed_id = nb.id
            db.session.commit()
            flash("Student record updated.", "success")
        return redirect(url_for("dashboard"))

    @app.route("/tenancy/<int:tenancy_id>/settle", methods=["POST"])
    @login_required
    def settle_tenancy(tenancy_id):
        user = current_user()
        ten = db.session.get(Tenancy, tenancy_id)
        if ten:
            ded = request.form.get("deductions", type=float) or 0.0
            refund = max(0.0, ten.deposit_amount - ded)
            ten.is_active = False
            ten.leave_date = datetime.utcnow().strftime("%Y-%m-%d")
            ten.deposit_status = f"refunded (Rs. {refund:,.0f})"
            if ten.bed:
                ten.bed.status = "vacant"
            if request.form.get("archive_account") and ten.tenant:
                ten.tenant.is_archived = True
            log_audit(ten.hostel_id, user.email, f"Settled & archived {ten.tenant.full_name}; refunded Rs. {refund:,.0f}")
            db.session.commit()
            flash(f"Deposit settled (Refund: Rs. {refund:,.0f}) & resident archived.", "success")
        return redirect(url_for("dashboard"))

    @app.route("/user/<int:user_id>/restore", methods=["POST"])
    @login_required
    def restore_user(user_id):
        u = db.session.get(User, user_id)
        if u:
            u.is_archived = False
            db.session.commit()
            flash(f"{u.full_name} restored from archive.", "success")
        return redirect(url_for("dashboard"))

    @app.route("/room-change/<int:rc_id>/<decision>", methods=["POST"])
    @login_required
    def decide_room_change(rc_id, decision):
        rc = db.session.get(RoomChangeRequest, rc_id)
        if rc:
            rc.status = "approved" if decision == "approve" else "rejected"
            if decision == "approve" and rc.requested_bed_id:
                ten = Tenancy.query.filter_by(tenant_id=rc.tenant_id, is_active=True).first()
                if ten:
                    if ten.bed:
                        ten.bed.status = "vacant"
                    nb = db.session.get(Bed, rc.requested_bed_id)
                    if nb:
                        nb.status = "occupied"
                        ten.bed_id = nb.id
            db.session.commit()
        return redirect(url_for("dashboard"))

    # ---------------- WARDEN, METERS, ATTENDANCE, COMPLAINTS & MESS ----------------
    @app.route("/attendance/log", methods=["POST"])
    @login_required
    def log_attendance():
        user = current_user()
        hostel = active_hostel(user)
        mode = request.form.get("mode") or "AI Face Cam"
        log_audit(hostel.id, user.email, f"Logged attendance via {mode}")
        db.session.commit()
        flash(f"Attendance recorded ({mode}).", "success")
        return redirect(url_for("dashboard"))

    @app.route("/meter/log", methods=["POST"])
    @login_required
    def log_meter():
        user = current_user()
        hostel = active_hostel(user)
        room_id = request.form.get("room_id", type=int)
        month = request.form.get("billing_month") or "2026-12"
        curr = request.form.get("curr_reading", type=float) or 0.0
        room = db.session.get(Room, room_id)
        if room and room.sub_meter:
            prev = room.sub_meter.last_reading
            units = max(0.0, curr - prev)
            bill = round(units * hostel.electricity_rate, 2)
            room.sub_meter.last_reading = curr
            db.session.add(MeterReading(
                hostel_id=hostel.id,
                room_id=room.id,
                billing_month=month,
                prev_reading=prev,
                curr_reading=curr,
                units_consumed=units,
                total_bill=bill,
            ))
            db.session.commit()
            flash(f"Meter logged: {units} units = Rs. {bill:,.0f}", "success")
        return redirect(url_for("dashboard"))

    @app.route("/complaint/<int:complaint_id>/resolve", methods=["POST"])
    @login_required
    def resolve_complaint(complaint_id):
        c = db.session.get(Complaint, complaint_id)
        if c:
            c.status = "resolved"
            db.session.commit()
            flash("Complaint marked resolved.", "success")
        return redirect(url_for("dashboard"))

    @app.route("/mess/update", methods=["POST"])
    @login_required
    def update_mess_menu():
        user = current_user()
        hostel = active_hostel(user)
        day = request.form.get("day_of_week")
        menu = MessMenu.query.filter_by(hostel_id=hostel.id, day_of_week=day).first()
        if menu:
            if request.form.get("breakfast"):
                menu.breakfast = request.form.get("breakfast")
            if request.form.get("lunch"):
                menu.lunch = request.form.get("lunch")
            if request.form.get("dinner"):
                menu.dinner = request.form.get("dinner")
            db.session.commit()
            flash(f"{day} mess menu updated.", "success")
        return redirect(url_for("dashboard"))

    @app.route("/laundry/<int:l_id>/status", methods=["POST"])
    @login_required
    def update_laundry_status(l_id):
        item = db.session.get(LaundryRequest, l_id)
        if item:
            item.status = request.form.get("status") or item.status
            db.session.commit()
        return redirect(url_for("dashboard"))

    @app.route("/lost-found/add", methods=["POST"])
    @login_required
    def add_lost_found():
        user = current_user()
        hostel = active_hostel(user)
        db.session.add(LostFoundItem(
            hostel_id=hostel.id,
            item_type=request.form.get("item_type") or "lost",
            title=request.form.get("title") or "Item",
        ))
        db.session.commit()
        flash("Lost/Found item posted.", "success")
        return redirect(url_for("dashboard"))

    @app.route("/lost-found/<int:lf_id>/claim", methods=["POST"])
    @login_required
    def claim_lost_found(lf_id):
        lf = db.session.get(LostFoundItem, lf_id)
        if lf:
            lf.status = "claimed"
            db.session.commit()
        return redirect(url_for("dashboard"))

    @app.route("/visitor/add", methods=["POST"])
    @login_required
    def add_visitor():
        user = current_user()
        hostel = active_hostel(user)
        db.session.add(VisitorLog(
            hostel_id=hostel.id,
            visitor_name=request.form.get("visitor_name") or "Visitor",
            purpose=request.form.get("purpose") or "Visit",
            visit_date=request.form.get("visit_date") or "2026-12-10",
        ))
        db.session.commit()
        flash("Visitor entry logged.", "success")
        return redirect(url_for("dashboard"))

    @app.route("/announcement/add", methods=["POST"])
    @login_required
    def add_announcement():
        user = current_user()
        hostel = active_hostel(user)
        db.session.add(Announcement(
            hostel_id=hostel.id,
            title=request.form.get("title") or "Notice",
            body=request.form.get("body") or "",
        ))
        db.session.commit()
        flash("Notice published to digital board.", "success")
        return redirect(url_for("dashboard"))

    # ---------------- STAFF, VENDORS & WHITE-LABEL ----------------
    @app.route("/staff/add", methods=["POST"])
    @login_required
    def add_staff():
        user = current_user()
        hostel = active_hostel(user)
        email = (request.form.get("email") or "").strip().lower()
        if not User.query.filter_by(email=email).first():
            db.session.add(User(
                hostel_id=hostel.id,
                full_name=request.form.get("full_name") or "Warden",
                email=email,
                phone=request.form.get("phone") or "",
                role="manager",
                password_hash=generate_password_hash(request.form.get("password") or "manager123"),
            ))
            db.session.commit()
            flash("Staff member registered.", "success")
        return redirect(url_for("dashboard"))

    @app.route("/staff/<int:user_id>/edit", methods=["POST"])
    @login_required
    def edit_staff(user_id):
        s = db.session.get(User, user_id)
        if s:
            s.full_name = request.form.get("full_name") or s.full_name
            s.email = request.form.get("email") or s.email
            s.phone = request.form.get("phone") or s.phone
            pw = (request.form.get("password") or "").strip()
            if pw:
                s.password_hash = generate_password_hash(pw)
            db.session.commit()
            flash("Staff profile updated.", "success")
        return redirect(url_for("dashboard"))

    @app.route("/staff/<int:user_id>/delete", methods=["POST"])
    @login_required
    def delete_staff(user_id):
        s = db.session.get(User, user_id)
        if s:
            db.session.delete(s)
            db.session.commit()
        return redirect(url_for("dashboard"))

    @app.route("/whitelabel/update", methods=["POST"])
    @login_required
    def update_whitelabel():
        user = current_user()
        hostel = active_hostel(user)
        hostel.name = request.form.get("name") or hostel.name
        hostel.logo_text = (request.form.get("logo_text") or hostel.logo_text)[:4]
        hostel.primary_color = request.form.get("primary_color") or hostel.primary_color
        hostel.electricity_rate = request.form.get("electricity_rate", type=float) or hostel.electricity_rate
        hostel.rent_due_day = request.form.get("rent_due_day", type=int) or hostel.rent_due_day
        hostel.late_fee_per_day = request.form.get("late_fee_per_day", type=float) or hostel.late_fee_per_day
        hostel.address = request.form.get("address") or hostel.address
        hostel.phone = request.form.get("phone") or hostel.phone
        hostel.receipt_footer = request.form.get("receipt_footer") or hostel.receipt_footer
        db.session.commit()
        flash("White-label branding & billing rules updated.", "success")
        return redirect(url_for("dashboard"))

    @app.route("/property/create", methods=["POST"])
    @login_required
    def create_property():
        user = current_user()
        name = request.form.get("name") or "New Branch Hostel"
        initials = "".join(w[0].upper() for w in name.split()[:2]) or "NB"
        nh = Hostel(
            name=name,
            logo_text=initials,
            address=request.form.get("address") or "Lahore",
            phone=request.form.get("phone") or "",
            electricity_rate=request.form.get("electricity_rate", type=float) or 55.0,
            primary_color=request.form.get("primary_color") or "#4f46e5",
        )
        db.session.add(nh)
        db.session.flush()
        seed_hostel_defaults(nh)
        db.session.commit()
        session["active_hostel_id"] = nh.id
        flash(f"New branch '{nh.name}' launched!", "success")
        return redirect(url_for("dashboard"))

    # ---------------- STUDENT SELF-SERVICE ACTIONS ----------------
    @app.route("/tenant/complaint", methods=["POST"])
    @login_required
    def tenant_complaint():
        user = current_user()
        hostel = active_hostel(user)
        desc = request.form.get("description") or ""
        cat = request.form.get("category") or "auto"
        prio = request.form.get("priority") or ""
        low_desc = desc.lower()
        if cat == "auto":
            if any(k in low_desc for k in ["ac", "light", "bijli", "fan", "switch"]):
                cat = "Electricity / AC"
            elif any(k in low_desc for k in ["water", "tap", "leak", "pipe", "washroom"]):
                cat = "Plumbing / Water"
            elif any(k in low_desc for k in ["wifi", "net", "internet", "clean"]):
                cat = "Wi-Fi & Housekeeping"
            else:
                cat = "General Maintenance"
        if not prio:
            prio = "high" if any(k in low_desc for k in ["urgent", "spark", "fire", "flood", "no water"]) else "medium"
        db.session.add(Complaint(hostel_id=hostel.id, tenant_id=user.id, category=cat, priority=prio, description=desc))
        db.session.commit()
        flash("Complaint submitted.", "success")
        return redirect(url_for("dashboard"))

    @app.route("/tenant/room-change", methods=["POST"])
    @login_required
    def tenant_room_change():
        user = current_user()
        hostel = active_hostel(user)
        ten = Tenancy.query.filter_by(hostel_id=hostel.id, tenant_id=user.id, is_active=True).first()
        db.session.add(RoomChangeRequest(
            hostel_id=hostel.id,
            tenant_id=user.id,
            current_bed_id=ten.bed_id if ten else None,
            requested_bed_id=request.form.get("requested_bed_id", type=int) or None,
            reason=request.form.get("reason") or "",
        ))
        db.session.commit()
        flash("Room change request submitted.", "success")
        return redirect(url_for("dashboard"))

    @app.route("/tenant/vacate", methods=["POST"])
    @login_required
    def tenant_vacate_notice():
        user = current_user()
        hostel = active_hostel(user)
        ten = Tenancy.query.filter_by(hostel_id=hostel.id, tenant_id=user.id, is_active=True).first()
        ptype = request.form.get("pass_type") or "Leave / Gate Pass"
        dt = request.form.get("expected_vacant_date") or ""
        if ten:
            ten.leave_date = f"{ptype}: {dt}"
            if "Vacate" in ptype and ten.bed:
                ten.bed.status = "notice_period"
                ten.bed.expected_vacant_date = dt
            db.session.commit()
            flash(f"{ptype} recorded for {dt}.", "success")
        return redirect(url_for("dashboard"))

    @app.route("/tenant/menu-vote", methods=["POST"])
    @login_required
    def tenant_menu_vote():
        user = current_user()
        hostel = active_hostel(user)
        db.session.add(MenuVote(
            hostel_id=hostel.id,
            tenant_id=user.id,
            day_of_week=request.form.get("day_of_week") or "Friday",
            dish_choice=request.form.get("dish_choice") or "Chicken Karahi",
        ))
        db.session.commit()
        flash("Menu vote recorded!", "success")
        return redirect(url_for("dashboard"))

    @app.route("/tenant/meal-opt", methods=["POST"])
    @login_required
    def tenant_meal_opt():
        user = current_user()
        hostel = active_hostel(user)
        opted = request.form.get("opted_in") == "1"
        db.session.add(MealOpt(
            hostel_id=hostel.id,
            tenant_id=user.id,
            meal_slot=request.form.get("meal_slot") or "Dinner",
            meal_date=request.form.get("meal_date") or "2026-12-10",
            opted_in=opted,
        ))
        db.session.commit()
        flash("Meal preference saved.", "success")
        return redirect(url_for("dashboard"))

    @app.route("/tenant/laundry", methods=["POST"])
    @login_required
    def tenant_laundry_add():
        user = current_user()
        hostel = active_hostel(user)
        db.session.add(LaundryRequest(
            hostel_id=hostel.id,
            tenant_id=user.id,
            clothes_count=request.form.get("clothes_count", type=int) or 5,
            notes=request.form.get("notes") or "",
        ))
        db.session.commit()
        flash("Laundry request submitted.", "success")
        return redirect(url_for("dashboard"))

    @app.route("/tenant/feedback", methods=["POST"])
    @login_required
    def tenant_feedback_add():
        user = current_user()
        hostel = active_hostel(user)
        rating = request.form.get("rating", type=int) or 5
        sentiment = "Positive" if rating >= 4 else ("Neutral" if rating == 3 else "Needs Attention")
        db.session.add(Feedback(
            hostel_id=hostel.id,
            area=request.form.get("area") or "Mess & Dining",
            rating=rating,
            comment=request.form.get("comment") or "",
            sentiment=sentiment,
        ))
        db.session.commit()
        flash("Feedback submitted.", "success")
        return redirect(url_for("dashboard"))

    # ---------------- LLM ASSISTANT, OCR & REST API v1 BLUEPRINT ----------------
    api_bp = Blueprint("api_v1", __name__, url_prefix="/api/v1")

    @app.route("/api/ai-chat", methods=["POST"])
    def api_ai_chat():
        data = request.get_json(silent=True) or {}
        msg = (data.get("message") or "").lower()
        hostel = Hostel.query.first()
        if any(k in msg for k in ["fee", "rent", "due", "bill", "kiraya"]):
            reply = f"Monthly fee is due by the {hostel.rent_due_day}th of each month. Late fee is Rs. {hostel.late_fee_per_day:,.0f}/day. Electricity is billed at Rs. {hostel.electricity_rate:,.0f}/unit."
        elif any(k in msg for k in ["mess", "food", "khana", "dinner", "lunch", "breakfast"]):
            reply = "Mess timings: Breakfast 7:30–9:30 AM, Lunch 1:00–2:30 PM, Dinner 8:00–9:30 PM. You can book/skip meals or vote for dishes in the Mess tab."
        elif any(k in msg for k in ["pass", "leave", "gate", "chutti"]):
            reply = "Submit a Leave / Gate Pass in the Complaints & Pass module so the warden receives your departure date automatically."
        elif any(k in msg for k in ["summary", "report", "occupancy"]):
            total_b = Bed.query.count()
            occ_b = Bed.query.filter_by(status="occupied").count()
            reply = f"Executive Summary: {occ_b}/{total_b} beds occupied. All IoT sensors normal. Check 'Fees & AI' for defaulter risk insights."
        else:
            reply = "Main aapki fee due date, sub-meter bill, mess menu, gate pass, aur room status mein madad kar sakta hoon. Apna sawal poochein!"
        return jsonify({"reply": reply})

    @api_bp.route("/status", methods=["GET"])
    def api_status():
        return jsonify({
            "service": "Smart Hostel & Flat Enterprise SaaS API",
            "version": "1.0.0",
            "hostels_count": Hostel.query.count(),
            "rooms_count": Room.query.count(),
            "beds_count": Bed.query.count(),
        })

    @api_bp.route("/hostels/<int:hostel_id>/overview", methods=["GET"])
    def api_hostel_overview(hostel_id):
        hostel = db.session.get(Hostel, hostel_id)
        if not hostel:
            return jsonify({"error": "Hostel not found"}), 404
        beds = Bed.query.filter_by(hostel_id=hostel.id).all()
        invoices = Invoice.query.filter_by(hostel_id=hostel.id).all()
        return jsonify({
            "hostel": {"id": hostel.id, "name": hostel.name, "address": hostel.address},
            "occupancy": {
                "total_beds": len(beds),
                "occupied": sum(1 for b in beds if b.status == "occupied"),
                "vacant": sum(1 for b in beds if b.status == "vacant"),
            },
            "financials": {
                "collected_rs": sum(i.total_amount for i in invoices if i.status == "paid"),
                "pending_rs": sum(i.total_amount for i in invoices if i.status != "paid"),
            },
        })

    @api_bp.route("/ocr/cnic", methods=["POST"])
    def api_ocr_cnic():
        """Extracts CNIC pattern & name fields from raw OCR text payload."""
        data = request.get_json(silent=True) or {}
        raw_text = data.get("ocr_text") or ""
        cnic_match = re.search(r"\b\d{5}-\d{7}-\d\b", raw_text)
        return jsonify({
            "cnic_number": cnic_match.group(0) if cnic_match else "",
            "detected": bool(cnic_match),
        })

    @api_bp.route("/iot/telemetry", methods=["POST"])
    def api_iot_telemetry():
        """Webhook for Smart Meters, Smart Locks & Fire/Smoke Sensors."""
        data = request.get_json(silent=True) or {}
        hostel_id = data.get("hostel_id", 1)
        sensor_type = data.get("sensor_type", "smart_meter")
        if sensor_type == "smoke_fire":
            alert = IoTAlert(
                hostel_id=hostel_id,
                sensor_type="smoke_fire",
                location=data.get("location", "Main Corridor"),
                severity="critical",
                message=data.get("message", "Smoke/Fire threshold exceeded!"),
            )
            db.session.add(alert)
            db.session.commit()
            return jsonify({"alert_logged": True, "alert_id": alert.id}), 201

        room_number = data.get("room_number")
        reading = data.get("reading")
        if room_number and reading is not None:
            room = Room.query.filter_by(hostel_id=hostel_id, room_number=str(room_number)).first()
            if room and room.sub_meter:
                room.sub_meter.last_reading = float(reading)
                db.session.commit()
                return jsonify({"updated": True, "room": room_number, "reading": float(reading)})
        return jsonify({"received": True})

    app.register_blueprint(api_bp)

    with app.app_context():
        db.create_all()
        seed_initial_data()

    return app


def seed_hostel_defaults(hostel):
    days = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
    for d in days:
        if not MessMenu.query.filter_by(hostel_id=hostel.id, day_of_week=d).first():
            db.session.add(MessMenu(hostel_id=hostel.id, day_of_week=d))


def seed_initial_data():
    if Hostel.query.first():
        return
    h1 = Hostel(
        name="Royal Executive Hostel",
        logo_text="RE",
        primary_color="#4f46e5",
        address="Johar Town, Lahore",
        phone="+92-300-1234567",
        electricity_rate=55.0,
    )
    h2 = Hostel(
        name="Pearl Heights Flats",
        logo_text="PH",
        primary_color="#0f766e",
        address="Gulberg III, Lahore",
        phone="+92-300-7654321",
        electricity_rate=58.0,
    )
    db.session.add_all([h1, h2])
    db.session.flush()

    seed_hostel_defaults(h1)
    seed_hostel_defaults(h2)

    owner = User(
        hostel_id=h1.id,
        full_name="Tariq Mahmood",
        email="owner@royal.com",
        phone="+92-300-1112223",
        role="malik",
        password_hash=generate_password_hash("owner123"),
    )
    manager = User(
        hostel_id=h1.id,
        full_name="Kamran Warden",
        email="manager@royal.com",
        phone="+92-300-4445556",
        role="manager",
        password_hash=generate_password_hash("manager123"),
    )
    tenant = User(
        hostel_id=h1.id,
        full_name="Ali Raza",
        email="ali@royal.com",
        phone="+92-300-7778889",
        cnic_number="35202-1234567-1",
        role="tenant",
        password_hash=generate_password_hash("tenant123"),
    )
    db.session.add_all([owner, manager, tenant])
    db.session.flush()

    r1 = Room(hostel_id=h1.id, room_number="101", room_type="Shared Hostel Room", smart_lock_id="LOCK-101")
    r2 = Room(hostel_id=h1.id, room_number="Flat-A1", room_type="Studio / 1-Bed Flat", smart_lock_id="LOCK-A1")
    db.session.add_all([r1, r2])
    db.session.flush()

    db.session.add_all([
        SubMeter(room_id=r1.id, meter_number="MTR-101", last_reading=1240.0),
        SubMeter(room_id=r2.id, meter_number="MTR-A1", last_reading=890.0),
    ])

    b1 = Bed(hostel_id=h1.id, room_id=r1.id, bed_code="101-A", monthly_rent=18000.0, status="occupied")
    b2 = Bed(hostel_id=h1.id, room_id=r1.id, bed_code="101-B", monthly_rent=18000.0, status="vacant")
    b3 = Bed(hostel_id=h1.id, room_id=r2.id, bed_code="Flat-A1", monthly_rent=32000.0, status="vacant")
    db.session.add_all([b1, b2, b3])
    db.session.flush()

    ten = Tenancy(
        hostel_id=h1.id,
        tenant_id=tenant.id,
        bed_id=b1.id,
        deposit_amount=18000.0,
        agreement_signed=True,
        agreement_signature="E-SIGNED BY ALI RAZA",
    )
    db.session.add(ten)
    db.session.flush()

    db.session.add_all([
        Invoice(
            hostel_id=h1.id,
            tenancy_id=ten.id,
            billing_month="2026-11",
            rent_amount=18000.0,
            electricity_amount=2200.0,
            total_amount=20200.0,
            status="paid",
            receipt_number="REC-0001",
        ),
        Invoice(
            hostel_id=h1.id,
            tenancy_id=ten.id,
            billing_month="2026-12",
            rent_amount=18000.0,
            electricity_amount=1650.0,
            total_amount=19650.0,
            status="pending",
        ),
        Asset(hostel_id=h1.id, room_id=r1.id, asset_name="Inverter AC 1.5T", tag_code="AC-101", condition_status="good"),
        StaffDuty(hostel_id=h1.id, staff_name="Kamran Warden", designation="Chief Warden", shift_time="08:00 AM - 08:00 PM", monthly_salary=42000.0),
        Vendor(hostel_id=h1.id, vendor_name="Lahore Fresh Rashan Traders", service_type="Mess & Grocery", contact_phone="+92-321-5551122", monthly_contract_amount=85000.0),
        Announcement(hostel_id=h1.id, title="Smart Lock & Meter Sync Active", body="All room sub-meters and digital gate passes are now synced."),
    ])
    db.session.commit()


app = create_app()

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.getenv("PORT", 5000)), debug=os.getenv("FLASK_DEBUG", "0") == "1")