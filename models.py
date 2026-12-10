from datetime import datetime
from flask_sqlalchemy import SQLAlchemy

db = SQLAlchemy()


class Hostel(db.Model):
    __tablename__ = "hostels"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    logo_text = db.Column(db.String(10), default="RE")
    primary_color = db.Column(db.String(20), default="#4f46e5")
    secondary_color = db.Column(db.String(20), default="#312e81")
    address = db.Column(db.String(255), default="Johar Town, Lahore")
    phone = db.Column(db.String(40), default="+92-300-1234567")
    electricity_rate = db.Column(db.Float, default=55.0)
    water_rate = db.Column(db.Float, default=15.0)
    rent_due_day = db.Column(db.Integer, default=5)
    late_fee_per_day = db.Column(db.Float, default=100.0)
    dynamic_pricing_multiplier = db.Column(db.Float, default=1.0)
    receipt_footer = db.Column(db.String(255), default="Computer generated official hostel receipt.")
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class User(db.Model):
    __tablename__ = "users"
    id = db.Column(db.Integer, primary_key=True)
    hostel_id = db.Column(db.Integer, db.ForeignKey("hostels.id"), nullable=False)
    full_name = db.Column(db.String(120), nullable=False)
    email = db.Column(db.String(120), unique=True, nullable=False)
    phone = db.Column(db.String(40), default="")
    cnic_number = db.Column(db.String(40), default="")
    role = db.Column(db.String(20), nullable=False, default="tenant")  # malik, manager, tenant
    password_hash = db.Column(db.String(255), nullable=False)
    habits_tag = db.Column(db.String(80), default="balanced")  # quiet, social, budget, flat
    is_archived = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class Room(db.Model):
    __tablename__ = "rooms"
    id = db.Column(db.Integer, primary_key=True)
    hostel_id = db.Column(db.Integer, db.ForeignKey("hostels.id"), nullable=False)
    room_number = db.Column(db.String(40), nullable=False)
    room_type = db.Column(db.String(80), default="Shared Hostel Room")
    floor = db.Column(db.String(30), default="Ground")
    smart_lock_id = db.Column(db.String(60), default="")
    smart_lock_pin = db.Column(db.String(20), default="1234")
    sub_meter = db.relationship("SubMeter", backref="room", uselist=False, cascade="all, delete-orphan")


class SubMeter(db.Model):
    __tablename__ = "sub_meters"
    id = db.Column(db.Integer, primary_key=True)
    room_id = db.Column(db.Integer, db.ForeignKey("rooms.id"), nullable=False)
    meter_number = db.Column(db.String(60), nullable=False)
    last_reading = db.Column(db.Float, default=0.0)
    water_last_reading = db.Column(db.Float, default=0.0)
    is_smart_iot = db.Column(db.Boolean, default=True)


class MeterReading(db.Model):
    __tablename__ = "meter_readings"
    id = db.Column(db.Integer, primary_key=True)
    hostel_id = db.Column(db.Integer, db.ForeignKey("hostels.id"), nullable=False)
    room_id = db.Column(db.Integer, db.ForeignKey("rooms.id"), nullable=False)
    billing_month = db.Column(db.String(20), nullable=False)
    prev_reading = db.Column(db.Float, default=0.0)
    curr_reading = db.Column(db.Float, default=0.0)
    units_consumed = db.Column(db.Float, default=0.0)
    total_bill = db.Column(db.Float, default=0.0)
    source = db.Column(db.String(30), default="manual")  # manual, smart_iot
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class Bed(db.Model):
    __tablename__ = "beds"
    id = db.Column(db.Integer, primary_key=True)
    hostel_id = db.Column(db.Integer, db.ForeignKey("hostels.id"), nullable=False)
    room_id = db.Column(db.Integer, db.ForeignKey("rooms.id"), nullable=False)
    bed_code = db.Column(db.String(40), nullable=False)
    monthly_rent = db.Column(db.Float, default=18000.0)
    status = db.Column(db.String(30), default="vacant")  # vacant, occupied, notice_period
    expected_vacant_date = db.Column(db.String(20), default="")
    room = db.relationship("Room", backref="beds")


class Tenancy(db.Model):
    __tablename__ = "tenancies"
    id = db.Column(db.Integer, primary_key=True)
    hostel_id = db.Column(db.Integer, db.ForeignKey("hostels.id"), nullable=False)
    tenant_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    bed_id = db.Column(db.Integer, db.ForeignKey("beds.id"), nullable=True)
    join_date = db.Column(db.String(20), default="2026-09-01")
    leave_date = db.Column(db.String(20), default="")
    deposit_amount = db.Column(db.Float, default=18000.0)
    deposit_status = db.Column(db.String(30), default="held")  # held, refunded
    agreement_signed = db.Column(db.Boolean, default=True)
    agreement_signature = db.Column(db.String(120), default="")
    is_active = db.Column(db.Boolean, default=True)
    tenant = db.relationship("User", foreign_keys=[tenant_id])
    bed = db.relationship("Bed", foreign_keys=[bed_id])


class Invoice(db.Model):
    __tablename__ = "invoices"
    id = db.Column(db.Integer, primary_key=True)
    hostel_id = db.Column(db.Integer, db.ForeignKey("hostels.id"), nullable=False)
    tenancy_id = db.Column(db.Integer, db.ForeignKey("tenancies.id"), nullable=False)
    billing_month = db.Column(db.String(20), nullable=False)
    rent_amount = db.Column(db.Float, default=0.0)
    electricity_amount = db.Column(db.Float, default=0.0)
    late_fee = db.Column(db.Float, default=0.0)
    total_amount = db.Column(db.Float, default=0.0)
    status = db.Column(db.String(20), default="pending")  # pending, paid
    receipt_number = db.Column(db.String(40), default="")
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    tenancy = db.relationship("Tenancy", backref="invoices")


class Expense(db.Model):
    __tablename__ = "expenses"
    id = db.Column(db.Integer, primary_key=True)
    hostel_id = db.Column(db.Integer, db.ForeignKey("hostels.id"), nullable=False)
    title = db.Column(db.String(120), nullable=False)
    category = db.Column(db.String(60), default="Mess & Rashan")
    amount = db.Column(db.Float, default=0.0)
    expense_date = db.Column(db.String(20), default="2026-12-10")


class Asset(db.Model):
    __tablename__ = "assets"
    id = db.Column(db.Integer, primary_key=True)
    hostel_id = db.Column(db.Integer, db.ForeignKey("hostels.id"), nullable=False)
    room_id = db.Column(db.Integer, db.ForeignKey("rooms.id"), nullable=True)
    asset_name = db.Column(db.String(120), nullable=False)
    tag_code = db.Column(db.String(40), default="")
    condition_status = db.Column(db.String(30), default="good")
    room = db.relationship("Room")


class Complaint(db.Model):
    __tablename__ = "complaints"
    id = db.Column(db.Integer, primary_key=True)
    hostel_id = db.Column(db.Integer, db.ForeignKey("hostels.id"), nullable=False)
    tenant_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    category = db.Column(db.String(60), default="General Maintenance")
    priority = db.Column(db.String(20), default="medium")
    description = db.Column(db.Text, nullable=False)
    status = db.Column(db.String(20), default="open")


class RoomChangeRequest(db.Model):
    __tablename__ = "room_change_requests"
    id = db.Column(db.Integer, primary_key=True)
    hostel_id = db.Column(db.Integer, db.ForeignKey("hostels.id"), nullable=False)
    tenant_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    current_bed_id = db.Column(db.Integer, db.ForeignKey("beds.id"), nullable=True)
    requested_bed_id = db.Column(db.Integer, db.ForeignKey("beds.id"), nullable=True)
    reason = db.Column(db.String(255), default="")
    status = db.Column(db.String(20), default="pending")
    tenant = db.relationship("User", foreign_keys=[tenant_id])
    current_bed = db.relationship("Bed", foreign_keys=[current_bed_id])
    requested_bed = db.relationship("Bed", foreign_keys=[requested_bed_id])


class WaitingListEntry(db.Model):
    __tablename__ = "waiting_list"
    id = db.Column(db.Integer, primary_key=True)
    hostel_id = db.Column(db.Integer, db.ForeignKey("hostels.id"), nullable=False)
    applicant_name = db.Column(db.String(120), nullable=False)
    phone = db.Column(db.String(40), nullable=False)
    preferred_type = db.Column(db.String(80), default="Shared Hostel Room")
    status = db.Column(db.String(30), default="waiting")  # waiting, offered, allotted
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class StaffDuty(db.Model):
    __tablename__ = "staff_duties"
    id = db.Column(db.Integer, primary_key=True)
    hostel_id = db.Column(db.Integer, db.ForeignKey("hostels.id"), nullable=False)
    staff_name = db.Column(db.String(120), nullable=False)
    designation = db.Column(db.String(60), default="Warden")
    shift_time = db.Column(db.String(60), default="08:00 AM - 08:00 PM")
    monthly_salary = db.Column(db.Float, default=35000.0)
    attendance_today = db.Column(db.String(20), default="Present")


class Vendor(db.Model):
    __tablename__ = "vendors"
    id = db.Column(db.Integer, primary_key=True)
    hostel_id = db.Column(db.Integer, db.ForeignKey("hostels.id"), nullable=False)
    vendor_name = db.Column(db.String(120), nullable=False)
    service_type = db.Column(db.String(80), default="Mess & Rashan Supplier")
    contact_phone = db.Column(db.String(40), default="")
    monthly_contract_amount = db.Column(db.Float, default=0.0)


class IoTAlert(db.Model):
    __tablename__ = "iot_alerts"
    id = db.Column(db.Integer, primary_key=True)
    hostel_id = db.Column(db.Integer, db.ForeignKey("hostels.id"), nullable=False)
    sensor_type = db.Column(db.String(40), default="smoke_fire")  # smoke_fire, smart_lock, smart_meter
    location = db.Column(db.String(80), default="Floor 1 Corridor")
    severity = db.Column(db.String(20), default="critical")
    message = db.Column(db.String(255), nullable=False)
    is_resolved = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class MessMenu(db.Model):
    __tablename__ = "mess_menus"
    id = db.Column(db.Integer, primary_key=True)
    hostel_id = db.Column(db.Integer, db.ForeignKey("hostels.id"), nullable=False)
    day_of_week = db.Column(db.String(20), nullable=False)
    breakfast = db.Column(db.String(120), default="Paratha, Omelette & Chai")
    lunch = db.Column(db.String(120), default="Chicken Biryani & Raita")
    dinner = db.Column(db.String(120), default="Dal Makhani & Roti")


class MenuVote(db.Model):
    __tablename__ = "menu_votes"
    id = db.Column(db.Integer, primary_key=True)
    hostel_id = db.Column(db.Integer, db.ForeignKey("hostels.id"), nullable=False)
    tenant_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    day_of_week = db.Column(db.String(20), nullable=False)
    dish_choice = db.Column(db.String(120), nullable=False)


class MealOpt(db.Model):
    __tablename__ = "meal_opts"
    id = db.Column(db.Integer, primary_key=True)
    hostel_id = db.Column(db.Integer, db.ForeignKey("hostels.id"), nullable=False)
    tenant_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    meal_slot = db.Column(db.String(20), default="Dinner")
    meal_date = db.Column(db.String(20), default="2026-12-10")
    opted_in = db.Column(db.Boolean, default=True)


class LaundryRequest(db.Model):
    __tablename__ = "laundry_requests"
    id = db.Column(db.Integer, primary_key=True)
    hostel_id = db.Column(db.Integer, db.ForeignKey("hostels.id"), nullable=False)
    tenant_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    clothes_count = db.Column(db.Integer, default=5)
    notes = db.Column(db.String(200), default="")
    status = db.Column(db.String(20), default="received")
    tenant = db.relationship("User")


class LostFoundItem(db.Model):
    __tablename__ = "lost_found"
    id = db.Column(db.Integer, primary_key=True)
    hostel_id = db.Column(db.Integer, db.ForeignKey("hostels.id"), nullable=False)
    item_type = db.Column(db.String(20), default="lost")
    title = db.Column(db.String(120), nullable=False)
    location_detail = db.Column(db.String(120), default="Common Lounge")
    status = db.Column(db.String(20), default="open")


class Feedback(db.Model):
    __tablename__ = "feedbacks"
    id = db.Column(db.Integer, primary_key=True)
    hostel_id = db.Column(db.Integer, db.ForeignKey("hostels.id"), nullable=False)
    area = db.Column(db.String(60), default="Mess & Dining")
    rating = db.Column(db.Integer, default=5)
    comment = db.Column(db.String(255), default="")
    sentiment = db.Column(db.String(30), default="Positive")


class VisitorLog(db.Model):
    __tablename__ = "visitor_logs"
    id = db.Column(db.Integer, primary_key=True)
    hostel_id = db.Column(db.Integer, db.ForeignKey("hostels.id"), nullable=False)
    visitor_name = db.Column(db.String(120), nullable=False)
    purpose = db.Column(db.String(120), default="Family Visit")
    visit_date = db.Column(db.String(20), default="2026-12-10")


class Announcement(db.Model):
    __tablename__ = "announcements"
    id = db.Column(db.Integer, primary_key=True)
    hostel_id = db.Column(db.Integer, db.ForeignKey("hostels.id"), nullable=False)
    title = db.Column(db.String(120), nullable=False)
    body = db.Column(db.Text, nullable=False)


class AuditLog(db.Model):
    __tablename__ = "audit_logs"
    id = db.Column(db.Integer, primary_key=True)
    hostel_id = db.Column(db.Integer, db.ForeignKey("hostels.id"), nullable=False)
    actor_email = db.Column(db.String(120), nullable=False)
    action = db.Column(db.String(255), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)