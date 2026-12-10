from datetime import datetime
from flask_sqlalchemy import SQLAlchemy

db = SQLAlchemy()


class Hostel(db.Model):
    __tablename__ = "hostels"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(150), nullable=False)
    slug = db.Column(db.String(100), unique=True, nullable=False)
    logo_text = db.Column(db.String(10), default="PG")
    primary_color = db.Column(db.String(20), default="#4f46e5")
    secondary_color = db.Column(db.String(20), default="#3730a3")
    address = db.Column(db.String(255), nullable=False)
    phone = db.Column(db.String(50), nullable=False)
    electricity_rate = db.Column(db.Float, default=55.0)
    rent_due_day = db.Column(db.Integer, default=5)
    late_fee_per_day = db.Column(db.Float, default=100.0)
    receipt_footer = db.Column(db.String(255), default="Official Receipt - Thank you.")
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class User(db.Model):
    __tablename__ = "users"
    id = db.Column(db.Integer, primary_key=True)
    hostel_id = db.Column(db.Integer, db.ForeignKey("hostels.id"), nullable=False)
    role = db.Column(db.String(20), nullable=False, default="tenant")  # malik | manager | tenant
    full_name = db.Column(db.String(120), nullable=False)
    email = db.Column(db.String(150), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    phone = db.Column(db.String(30), nullable=False)
    cnic_number = db.Column(db.String(30), default="")
    address = db.Column(db.String(255), default="")
    is_active = db.Column(db.Boolean, default=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    hostel = db.relationship("Hostel", backref="users")


class UserProfile(db.Model):
    __tablename__ = "user_profiles"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), unique=True, nullable=False)
    guardian_name = db.Column(db.String(120), default="")
    guardian_phone = db.Column(db.String(30), default="")
    occupation = db.Column(db.String(100), default="Student / Professional")
    blood_group = db.Column(db.String(10), default="")
    user = db.relationship("User", backref="profile")


class Building(db.Model):
    __tablename__ = "buildings"
    id = db.Column(db.Integer, primary_key=True)
    hostel_id = db.Column(db.Integer, db.ForeignKey("hostels.id"), nullable=False)
    name = db.Column(db.String(100), nullable=False)
    code = db.Column(db.String(20), nullable=False)
    hostel = db.relationship("Hostel", backref="buildings")


class Floor(db.Model):
    __tablename__ = "floors"
    id = db.Column(db.Integer, primary_key=True)
    hostel_id = db.Column(db.Integer, db.ForeignKey("hostels.id"), nullable=False)
    building_id = db.Column(db.Integer, db.ForeignKey("buildings.id"))
    name = db.Column(db.String(50), nullable=False)
    level_number = db.Column(db.Integer, default=1)
    hostel = db.relationship("Hostel", backref="floors")
    building = db.relationship("Building", backref="floors")


class Room(db.Model):
    __tablename__ = "rooms"
    id = db.Column(db.Integer, primary_key=True)
    hostel_id = db.Column(db.Integer, db.ForeignKey("hostels.id"), nullable=False)
    floor_id = db.Column(db.Integer, db.ForeignKey("floors.id"))
    room_number = db.Column(db.String(30), nullable=False)
    room_type = db.Column(db.String(40), default="Shared")
    capacity = db.Column(db.Integer, default=2)
    base_rate = db.Column(db.Float, default=15000.0)
    hostel = db.relationship("Hostel", backref="rooms")
    floor = db.relationship("Floor", backref="rooms")


class RoomAmenity(db.Model):
    __tablename__ = "room_amenities"
    id = db.Column(db.Integer, primary_key=True)
    room_id = db.Column(db.Integer, db.ForeignKey("rooms.id"), nullable=False)
    title = db.Column(db.String(80), nullable=False)
    status = db.Column(db.String(20), default="working")
    room = db.relationship("Room", backref="amenities")


class Bed(db.Model):
    __tablename__ = "beds"
    id = db.Column(db.Integer, primary_key=True)
    hostel_id = db.Column(db.Integer, db.ForeignKey("hostels.id"), nullable=False)
    room_id = db.Column(db.Integer, db.ForeignKey("rooms.id"), nullable=False)
    bed_code = db.Column(db.String(30), nullable=False)
    monthly_rent = db.Column(db.Float, nullable=False)
    status = db.Column(db.String(20), default="vacant")  # vacant | occupied | notice_period
    expected_vacant_date = db.Column(db.String(30), default="")
    hostel = db.relationship("Hostel", backref="beds")
    room = db.relationship("Room", backref="beds")


class BedAssignmentHistory(db.Model):
    __tablename__ = "bed_assignment_history"
    id = db.Column(db.Integer, primary_key=True)
    bed_id = db.Column(db.Integer, db.ForeignKey("beds.id"), nullable=False)
    tenant_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    assigned_on = db.Column(db.String(30), nullable=False)
    released_on = db.Column(db.String(30), default="")
    bed = db.relationship("Bed", backref="assignments")
    tenant = db.relationship("User", backref="bed_assignments")


class Tenancy(db.Model):
    __tablename__ = "tenancies"
    id = db.Column(db.Integer, primary_key=True)
    hostel_id = db.Column(db.Integer, db.ForeignKey("hostels.id"), nullable=False)
    tenant_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    bed_id = db.Column(db.Integer, db.ForeignKey("beds.id"), nullable=False)
    join_date = db.Column(db.String(30), nullable=False)
    leave_date = db.Column(db.String(30), default="")
    deposit_amount = db.Column(db.Float, default=0.0)
    deposit_status = db.Column(db.String(20), default="held")  # held | settled
    is_active = db.Column(db.Boolean, default=True)
    hostel = db.relationship("Hostel", backref="tenancies")
    tenant = db.relationship("User", backref="tenancies")
    bed = db.relationship("Bed", backref="tenancies")


class LeaseAgreement(db.Model):
    __tablename__ = "lease_agreements"
    id = db.Column(db.Integer, primary_key=True)
    tenancy_id = db.Column(db.Integer, db.ForeignKey("tenancies.id"), nullable=False)
    agreement_code = db.Column(db.String(50), unique=True, nullable=False)
    start_date = db.Column(db.String(30), nullable=False)
    notice_days = db.Column(db.Integer, default=30)
    signed = db.Column(db.Boolean, default=True)
    tenancy = db.relationship("Tenancy", backref="agreements")


class LeaseClause(db.Model):
    __tablename__ = "lease_clauses"
    id = db.Column(db.Integer, primary_key=True)
    lease_id = db.Column(db.Integer, db.ForeignKey("lease_agreements.id"), nullable=False)
    heading = db.Column(db.String(100), nullable=False)
    details = db.Column(db.Text, nullable=False)
    lease = db.relationship("LeaseAgreement", backref="clauses")


class BillingCycle(db.Model):
    __tablename__ = "billing_cycles"
    id = db.Column(db.Integer, primary_key=True)
    hostel_id = db.Column(db.Integer, db.ForeignKey("hostels.id"), nullable=False)
    month_label = db.Column(db.String(20), nullable=False)
    is_closed = db.Column(db.Boolean, default=False)
    hostel = db.relationship("Hostel", backref="billing_cycles")


class LateFeeRule(db.Model):
    __tablename__ = "late_fee_rules"
    id = db.Column(db.Integer, primary_key=True)
    hostel_id = db.Column(db.Integer, db.ForeignKey("hostels.id"), nullable=False)
    grace_days = db.Column(db.Integer, default=5)
    daily_penalty = db.Column(db.Float, default=100.0)
    hostel = db.relationship("Hostel", backref="late_fee_rules")


class Invoice(db.Model):
    __tablename__ = "invoices"
    id = db.Column(db.Integer, primary_key=True)
    hostel_id = db.Column(db.Integer, db.ForeignKey("hostels.id"), nullable=False)
    tenancy_id = db.Column(db.Integer, db.ForeignKey("tenancies.id"), nullable=False)
    billing_month = db.Column(db.String(20), nullable=False)
    rent_amount = db.Column(db.Float, default=0.0)
    electricity_amount = db.Column(db.Float, default=0.0)
    late_fee = db.Column(db.Float, default=0.0)
    total_amount = db.Column(db.Float, nullable=False)
    paid_amount = db.Column(db.Float, default=0.0)
    status = db.Column(db.String(20), default="pending")  # pending | paid
    payment_method = db.Column(db.String(30), default="cash")
    receipt_number = db.Column(db.String(50), default="")
    paid_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    hostel = db.relationship("Hostel", backref="invoices")
    tenancy = db.relationship("Tenancy", backref="invoices")


class InvoiceLineItem(db.Model):
    __tablename__ = "invoice_line_items"
    id = db.Column(db.Integer, primary_key=True)
    invoice_id = db.Column(db.Integer, db.ForeignKey("invoices.id"), nullable=False)
    label = db.Column(db.String(120), nullable=False)
    amount = db.Column(db.Float, nullable=False)
    invoice = db.relationship("Invoice", backref="line_items")


class Payment(db.Model):
    __tablename__ = "payments"
    id = db.Column(db.Integer, primary_key=True)
    invoice_id = db.Column(db.Integer, db.ForeignKey("invoices.id"), nullable=False)
    amount = db.Column(db.Float, nullable=False)
    method = db.Column(db.String(30), default="online")
    reference_code = db.Column(db.String(80), default="")
    paid_at = db.Column(db.DateTime, default=datetime.utcnow)
    invoice = db.relationship("Invoice", backref="payments")


class Receipt(db.Model):
    __tablename__ = "receipts"
    id = db.Column(db.Integer, primary_key=True)
    invoice_id = db.Column(db.Integer, db.ForeignKey("invoices.id"), nullable=False)
    receipt_number = db.Column(db.String(50), unique=True, nullable=False)
    issued_by = db.Column(db.String(120), default="System")
    issued_at = db.Column(db.DateTime, default=datetime.utcnow)
    invoice = db.relationship("Invoice", backref="receipts")


class MeterTariff(db.Model):
    __tablename__ = "meter_tariffs"
    id = db.Column(db.Integer, primary_key=True)
    hostel_id = db.Column(db.Integer, db.ForeignKey("hostels.id"), nullable=False)
    tariff_name = db.Column(db.String(80), default="Standard Commercial")
    rate_per_unit = db.Column(db.Float, nullable=False)
    hostel = db.relationship("Hostel", backref="tariffs")


class SubMeter(db.Model):
    __tablename__ = "sub_meters"
    id = db.Column(db.Integer, primary_key=True)
    room_id = db.Column(db.Integer, db.ForeignKey("rooms.id"), unique=True, nullable=False)
    meter_number = db.Column(db.String(50), nullable=False)
    last_reading = db.Column(db.Float, default=0.0)
    room = db.relationship("Room", backref="sub_meter")


class MeterReading(db.Model):
    __tablename__ = "meter_readings"
    id = db.Column(db.Integer, primary_key=True)
    hostel_id = db.Column(db.Integer, db.ForeignKey("hostels.id"), nullable=False)
    room_id = db.Column(db.Integer, db.ForeignKey("rooms.id"), nullable=False)
    billing_month = db.Column(db.String(20), nullable=False)
    prev_reading = db.Column(db.Float, nullable=False)
    curr_reading = db.Column(db.Float, nullable=False)
    units_consumed = db.Column(db.Float, nullable=False)
    rate_per_unit = db.Column(db.Float, nullable=False)
    total_bill = db.Column(db.Float, nullable=False)
    ai_scanned = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    hostel = db.relationship("Hostel", backref="meter_readings")
    room = db.relationship("Room", backref="meter_readings")


class MeterPhoto(db.Model):
    __tablename__ = "meter_photos"
    id = db.Column(db.Integer, primary_key=True)
    meter_reading_id = db.Column(db.Integer, db.ForeignKey("meter_readings.id"), nullable=False)
    file_name = db.Column(db.String(200), nullable=False)
    ocr_confidence = db.Column(db.String(30), default="high")
    reading = db.relationship("MeterReading", backref="photos")


class ElectricityShare(db.Model):
    __tablename__ = "electricity_shares"
    id = db.Column(db.Integer, primary_key=True)
    meter_reading_id = db.Column(db.Integer, db.ForeignKey("meter_readings.id"), nullable=False)
    tenancy_id = db.Column(db.Integer, db.ForeignKey("tenancies.id"), nullable=False)
    shared_amount = db.Column(db.Float, nullable=False)
    reading = db.relationship("MeterReading", backref="shares")
    tenancy = db.relationship("Tenancy", backref="electricity_shares")


class ComplaintCategory(db.Model):
    __tablename__ = "complaint_categories"
    id = db.Column(db.Integer, primary_key=True)
    hostel_id = db.Column(db.Integer, db.ForeignKey("hostels.id"), nullable=False)
    name = db.Column(db.String(80), nullable=False)
    sla_hours = db.Column(db.Integer, default=24)
    hostel = db.relationship("Hostel", backref="complaint_categories")


class Complaint(db.Model):
    __tablename__ = "complaints"
    id = db.Column(db.Integer, primary_key=True)
    hostel_id = db.Column(db.Integer, db.ForeignKey("hostels.id"), nullable=False)
    tenant_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    room_id = db.Column(db.Integer, db.ForeignKey("rooms.id"), nullable=True)
    category = db.Column(db.String(60), default="General")
    priority = db.Column(db.String(20), default="medium")
    description = db.Column(db.Text, nullable=False)
    status = db.Column(db.String(20), default="open")  # open | in_progress | resolved
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    hostel = db.relationship("Hostel", backref="complaints")
    tenant = db.relationship("User", backref="complaints")
    room = db.relationship("Room", backref="complaints")


class ComplaintComment(db.Model):
    __tablename__ = "complaint_comments"
    id = db.Column(db.Integer, primary_key=True)
    complaint_id = db.Column(db.Integer, db.ForeignKey("complaints.id"), nullable=False)
    author_name = db.Column(db.String(120), nullable=False)
    note = db.Column(db.Text, nullable=False)
    complaint = db.relationship("Complaint", backref="comments")


class Vendor(db.Model):
    __tablename__ = "vendors"
    id = db.Column(db.Integer, primary_key=True)
    hostel_id = db.Column(db.Integer, db.ForeignKey("hostels.id"), nullable=False)
    name = db.Column(db.String(120), nullable=False)
    service_type = db.Column(db.String(80), default="Maintenance")
    phone = db.Column(db.String(30), default="")
    hostel = db.relationship("Hostel", backref="vendors")


class MaintenanceTask(db.Model):
    __tablename__ = "maintenance_tasks"
    id = db.Column(db.Integer, primary_key=True)
    hostel_id = db.Column(db.Integer, db.ForeignKey("hostels.id"), nullable=False)
    vendor_id = db.Column(db.Integer, db.ForeignKey("vendors.id"), nullable=True)
    title = db.Column(db.String(150), nullable=False)
    status = db.Column(db.String(20), default="pending")
    hostel = db.relationship("Hostel", backref="maintenance_tasks")
    vendor = db.relationship("Vendor", backref="tasks")


class ExpenseCategory(db.Model):
    __tablename__ = "expense_categories"
    id = db.Column(db.Integer, primary_key=True)
    hostel_id = db.Column(db.Integer, db.ForeignKey("hostels.id"), nullable=False)
    name = db.Column(db.String(80), nullable=False)
    hostel = db.relationship("Hostel", backref="expense_categories")


class Expense(db.Model):
    __tablename__ = "expenses"
    id = db.Column(db.Integer, primary_key=True)
    hostel_id = db.Column(db.Integer, db.ForeignKey("hostels.id"), nullable=False)
    title = db.Column(db.String(150), nullable=False)
    category = db.Column(db.String(60), default="General")
    amount = db.Column(db.Float, nullable=False)
    expense_date = db.Column(db.String(30), nullable=False)
    hostel = db.relationship("Hostel", backref="expenses")


class MessMenu(db.Model):
    __tablename__ = "mess_menus"
    id = db.Column(db.Integer, primary_key=True)
    hostel_id = db.Column(db.Integer, db.ForeignKey("hostels.id"), nullable=False)
    day_of_week = db.Column(db.String(20), nullable=False)
    breakfast = db.Column(db.String(150), nullable=False)
    lunch = db.Column(db.String(150), nullable=False)
    dinner = db.Column(db.String(150), nullable=False)
    hostel = db.relationship("Hostel", backref="mess_menus")


class MealPlan(db.Model):
    __tablename__ = "meal_plans"
    id = db.Column(db.Integer, primary_key=True)
    hostel_id = db.Column(db.Integer, db.ForeignKey("hostels.id"), nullable=False)
    plan_name = db.Column(db.String(80), default="3-Time Full Board")
    monthly_fee = db.Column(db.Float, default=6000.0)
    hostel = db.relationship("Hostel", backref="meal_plans")


class MealAttendance(db.Model):
    __tablename__ = "meal_attendance"
    id = db.Column(db.Integer, primary_key=True)
    tenant_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    meal_date = db.Column(db.String(30), nullable=False)
    meal_slot = db.Column(db.String(20), default="Dinner")
    opted_in = db.Column(db.Boolean, default=True)
    tenant = db.relationship("User", backref="meal_attendances")


class VacateNotice(db.Model):
    __tablename__ = "vacate_notices"
    id = db.Column(db.Integer, primary_key=True)
    tenancy_id = db.Column(db.Integer, db.ForeignKey("tenancies.id"), nullable=False)
    expected_vacant_date = db.Column(db.String(30), nullable=False)
    status = db.Column(db.String(20), default="approved")
    tenancy = db.relationship("Tenancy", backref="vacate_notices")


class DepositSettlement(db.Model):
    __tablename__ = "deposit_settlements"
    id = db.Column(db.Integer, primary_key=True)
    tenancy_id = db.Column(db.Integer, db.ForeignKey("tenancies.id"), nullable=False)
    security_deposit = db.Column(db.Float, nullable=False)
    deductions = db.Column(db.Float, default=0.0)
    net_refund = db.Column(db.Float, nullable=False)
    settled_at = db.Column(db.DateTime, default=datetime.utcnow)
    tenancy = db.relationship("Tenancy", backref="settlements")


class StaffShift(db.Model):
    __tablename__ = "staff_shifts"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    shift_label = db.Column(db.String(60), default="Day Shift")
    timings = db.Column(db.String(60), default="09:00 - 18:00")
    user = db.relationship("User", backref="shifts")


class Announcement(db.Model):
    __tablename__ = "announcements"
    id = db.Column(db.Integer, primary_key=True)
    hostel_id = db.Column(db.Integer, db.ForeignKey("hostels.id"), nullable=False)
    title = db.Column(db.String(150), nullable=False)
    body = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    hostel = db.relationship("Hostel", backref="announcements")


class VisitorLog(db.Model):
    __tablename__ = "visitor_logs"
    id = db.Column(db.Integer, primary_key=True)
    hostel_id = db.Column(db.Integer, db.ForeignKey("hostels.id"), nullable=False)
    visitor_name = db.Column(db.String(120), nullable=False)
    purpose = db.Column(db.String(150), default="Guest Visit")
    visit_date = db.Column(db.String(30), nullable=False)
    hostel = db.relationship("Hostel", backref="visitors")


class NotificationLog(db.Model):
    __tablename__ = "notification_logs"
    id = db.Column(db.Integer, primary_key=True)
    hostel_id = db.Column(db.Integer, db.ForeignKey("hostels.id"), nullable=False)
    channel = db.Column(db.String(30), default="system")
    message = db.Column(db.String(255), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    hostel = db.relationship("Hostel", backref="notifications")


class AuditLog(db.Model):
    __tablename__ = "audit_logs"
    id = db.Column(db.Integer, primary_key=True)
    hostel_id = db.Column(db.Integer, db.ForeignKey("hostels.id"), nullable=False)
    actor_email = db.Column(db.String(150), nullable=False)
    action = db.Column(db.String(200), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    hostel = db.relationship("Hostel", backref="audit_logs")