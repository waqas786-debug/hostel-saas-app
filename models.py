from datetime import datetime
from flask_sqlalchemy import SQLAlchemy

db = SQLAlchemy()


class Hostel(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(140), nullable=False)
    slug = db.Column(db.String(100), unique=True, nullable=False)
    logo_text = db.Column(db.String(8), default="PG")
    primary_color = db.Column(db.String(20), default="#4f46e5")
    secondary_color = db.Column(db.String(20), default="#3730a3")
    address = db.Column(db.String(255), default="")
    phone = db.Column(db.String(50), default="")
    electricity_rate = db.Column(db.Float, default=55.0)
    rent_due_day = db.Column(db.Integer, default=5)
    late_fee_per_day = db.Column(db.Float, default=100.0)
    receipt_footer = db.Column(db.String(255), default="Official Receipt")


class User(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    hostel_id = db.Column(db.Integer, db.ForeignKey("hostel.id"), nullable=False)
    role = db.Column(db.String(32), default="tenant")
    full_name = db.Column(db.String(120), nullable=False)
    email = db.Column(db.String(140), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    phone = db.Column(db.String(50), default="")
    cnic_number = db.Column(db.String(50), default="")
    is_active = db.Column(db.Boolean, default=True)


class UserProfile(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    guardian_name = db.Column(db.String(120), default="")
    guardian_phone = db.Column(db.String(50), default="")


class Building(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    hostel_id = db.Column(db.Integer, db.ForeignKey("hostel.id"), nullable=False)
    name = db.Column(db.String(120), nullable=False)
    code = db.Column(db.String(40), default="BLK-A")


class Floor(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    hostel_id = db.Column(db.Integer, db.ForeignKey("hostel.id"), nullable=False)
    building_id = db.Column(db.Integer, db.ForeignKey("building.id"), nullable=True)
    name = db.Column(db.String(120), nullable=False)
    level_number = db.Column(db.Integer, default=1)


class Room(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    hostel_id = db.Column(db.Integer, db.ForeignKey("hostel.id"), nullable=False)
    floor_id = db.Column(db.Integer, db.ForeignKey("floor.id"), nullable=True)
    room_number = db.Column(db.String(50), nullable=False)
    room_type = db.Column(db.String(80), default="Shared Room")
    capacity = db.Column(db.Integer, default=2)
    base_rate = db.Column(db.Float, default=18000.0)


class RoomAmenity(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    room_id = db.Column(db.Integer, db.ForeignKey("room.id"), nullable=False)
    title = db.Column(db.String(120), nullable=False)
    status = db.Column(db.String(32), default="working")


class Bed(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    hostel_id = db.Column(db.Integer, db.ForeignKey("hostel.id"), nullable=False)
    room_id = db.Column(db.Integer, db.ForeignKey("room.id"), nullable=False)
    bed_code = db.Column(db.String(60), nullable=False)
    monthly_rent = db.Column(db.Float, default=18000.0)
    status = db.Column(db.String(32), default="vacant")
    expected_vacant_date = db.Column(db.String(32), default="")
    room = db.relationship("Room", backref=db.backref("beds", lazy=True))


class BedAssignmentHistory(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    bed_id = db.Column(db.Integer, db.ForeignKey("bed.id"), nullable=False)
    tenant_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    assigned_on = db.Column(db.String(32), default="")


class Tenancy(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    hostel_id = db.Column(db.Integer, db.ForeignKey("hostel.id"), nullable=False)
    tenant_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    bed_id = db.Column(db.Integer, db.ForeignKey("bed.id"), nullable=True)
    join_date = db.Column(db.String(32), default="")
    leave_date = db.Column(db.String(32), default="")
    deposit_amount = db.Column(db.Float, default=0.0)
    deposit_status = db.Column(db.String(32), default="held")
    is_active = db.Column(db.Boolean, default=True)
    tenant = db.relationship("User", foreign_keys=[tenant_id])
    bed = db.relationship("Bed", backref=db.backref("tenancies", lazy=True))


class LeaseAgreement(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    tenancy_id = db.Column(db.Integer, db.ForeignKey("tenancy.id"), nullable=False)
    agreement_code = db.Column(db.String(64), default="LEASE-01")
    start_date = db.Column(db.String(32), default="")
    notice_days = db.Column(db.Integer, default=30)


class LeaseClause(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    lease_id = db.Column(db.Integer, db.ForeignKey("lease_agreement.id"), nullable=False)
    heading = db.Column(db.String(120), default="")
    details = db.Column(db.String(300), default="")


class BillingCycle(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    hostel_id = db.Column(db.Integer, db.ForeignKey("hostel.id"), nullable=False)
    month_label = db.Column(db.String(20), nullable=False)
    is_closed = db.Column(db.Boolean, default=False)


class LateFeeRule(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    hostel_id = db.Column(db.Integer, db.ForeignKey("hostel.id"), nullable=False)
    grace_days = db.Column(db.Integer, default=5)
    daily_penalty = db.Column(db.Float, default=100.0)


class Invoice(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    hostel_id = db.Column(db.Integer, db.ForeignKey("hostel.id"), nullable=False)
    tenancy_id = db.Column(db.Integer, db.ForeignKey("tenancy.id"), nullable=False)
    billing_month = db.Column(db.String(20), nullable=False)
    rent_amount = db.Column(db.Float, default=0.0)
    electricity_amount = db.Column(db.Float, default=0.0)
    late_fee = db.Column(db.Float, default=0.0)
    total_amount = db.Column(db.Float, default=0.0)
    paid_amount = db.Column(db.Float, default=0.0)
    status = db.Column(db.String(20), default="pending")
    receipt_number = db.Column(db.String(64), default="")
    paid_at = db.Column(db.DateTime, nullable=True)
    tenancy = db.relationship("Tenancy", foreign_keys=[tenancy_id])


class InvoiceLineItem(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    invoice_id = db.Column(db.Integer, db.ForeignKey("invoice.id"), nullable=False)
    label = db.Column(db.String(140), default="")
    amount = db.Column(db.Float, default=0.0)


class Payment(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    invoice_id = db.Column(db.Integer, db.ForeignKey("invoice.id"), nullable=False)
    amount = db.Column(db.Float, default=0.0)
    method = db.Column(db.String(40), default="online")
    reference_code = db.Column(db.String(80), default="")


class Receipt(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    invoice_id = db.Column(db.Integer, db.ForeignKey("invoice.id"), nullable=False)
    receipt_number = db.Column(db.String(80), default="")
    issued_by = db.Column(db.String(40), default="system")


class MeterTariff(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    hostel_id = db.Column(db.Integer, db.ForeignKey("hostel.id"), nullable=False)
    tariff_name = db.Column(db.String(100), default="Standard")
    rate_per_unit = db.Column(db.Float, default=55.0)


class SubMeter(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    room_id = db.Column(db.Integer, db.ForeignKey("room.id"), nullable=False)
    meter_number = db.Column(db.String(60), default="MTR-01")
    last_reading = db.Column(db.Float, default=0.0)
    room = db.relationship("Room", backref=db.backref("sub_meter", uselist=False))


class MeterReading(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    hostel_id = db.Column(db.Integer, db.ForeignKey("hostel.id"), nullable=False)
    room_id = db.Column(db.Integer, db.ForeignKey("room.id"), nullable=False)
    billing_month = db.Column(db.String(20), default="2026-12")
    prev_reading = db.Column(db.Float, default=0.0)
    curr_reading = db.Column(db.Float, default=0.0)
    units_consumed = db.Column(db.Float, default=0.0)
    rate_per_unit = db.Column(db.Float, default=55.0)
    total_bill = db.Column(db.Float, default=0.0)
    room = db.relationship("Room", foreign_keys=[room_id])


class MeterPhoto(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    meter_reading_id = db.Column(db.Integer, db.ForeignKey("meter_reading.id"), nullable=False)
    file_path = db.Column(db.String(255), default="")


class ElectricityShare(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    meter_reading_id = db.Column(db.Integer, db.ForeignKey("meter_reading.id"), nullable=False)
    tenancy_id = db.Column(db.Integer, db.ForeignKey("tenancy.id"), nullable=False)
    share_amount = db.Column(db.Float, default=0.0)


class ComplaintCategory(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    hostel_id = db.Column(db.Integer, db.ForeignKey("hostel.id"), nullable=False)
    name = db.Column(db.String(100), default="General")
    sla_hours = db.Column(db.Integer, default=24)


class Complaint(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    hostel_id = db.Column(db.Integer, db.ForeignKey("hostel.id"), nullable=False)
    tenant_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    room_id = db.Column(db.Integer, db.ForeignKey("room.id"), nullable=True)
    category = db.Column(db.String(80), default="General")
    priority = db.Column(db.String(24), default="medium")
    description = db.Column(db.Text, nullable=False)
    status = db.Column(db.String(24), default="open")


class ComplaintComment(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    complaint_id = db.Column(db.Integer, db.ForeignKey("complaint.id"), nullable=False)
    author_name = db.Column(db.String(120), default="")
    note = db.Column(db.String(300), default="")


class Vendor(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    hostel_id = db.Column(db.Integer, db.ForeignKey("hostel.id"), nullable=False)
    name = db.Column(db.String(120), nullable=False)
    service_type = db.Column(db.String(80), default="General")
    phone = db.Column(db.String(50), default="")


class MaintenanceTask(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    hostel_id = db.Column(db.Integer, db.ForeignKey("hostel.id"), nullable=False)
    vendor_id = db.Column(db.Integer, db.ForeignKey("vendor.id"), nullable=True)
    title = db.Column(db.String(160), nullable=False)
    status = db.Column(db.String(32), default="pending")


class ExpenseCategory(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    hostel_id = db.Column(db.Integer, db.ForeignKey("hostel.id"), nullable=False)
    name = db.Column(db.String(100), default="General")


class Expense(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    hostel_id = db.Column(db.Integer, db.ForeignKey("hostel.id"), nullable=False)
    title = db.Column(db.String(160), nullable=False)
    category = db.Column(db.String(80), default="General")
    amount = db.Column(db.Float, default=0.0)
    expense_date = db.Column(db.String(32), default="")


class MessMenu(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    hostel_id = db.Column(db.Integer, db.ForeignKey("hostel.id"), nullable=False)
    day_of_week = db.Column(db.String(24), nullable=False)
    breakfast = db.Column(db.String(160), default="")
    lunch = db.Column(db.String(160), default="")
    dinner = db.Column(db.String(160), default="")


class MealPlan(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    hostel_id = db.Column(db.Integer, db.ForeignKey("hostel.id"), nullable=False)
    plan_name = db.Column(db.String(100), default="Standard")
    monthly_fee = db.Column(db.Float, default=6000.0)


class MealAttendance(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    tenant_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    meal_date = db.Column(db.String(32), default="")
    meal_slot = db.Column(db.String(60), default="Dinner")
    opted_in = db.Column(db.Boolean, default=True)


class VacateNotice(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    tenancy_id = db.Column(db.Integer, db.ForeignKey("tenancy.id"), nullable=False)
    expected_vacant_date = db.Column(db.String(32), default="")
    reason = db.Column(db.String(120), default="Vacate Notice")


class DepositSettlement(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    tenancy_id = db.Column(db.Integer, db.ForeignKey("tenancy.id"), nullable=False)
    security_deposit = db.Column(db.Float, default=0.0)
    deductions = db.Column(db.Float, default=0.0)
    net_refund = db.Column(db.Float, default=0.0)


class StaffShift(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    shift_label = db.Column(db.String(80), default="Day Shift")
    timings = db.Column(db.String(80), default="09:00 AM - 05:00 PM")


class Announcement(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    hostel_id = db.Column(db.Integer, db.ForeignKey("hostel.id"), nullable=False)
    title = db.Column(db.String(160), nullable=False)
    body = db.Column(db.Text, nullable=False)


class VisitorLog(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    hostel_id = db.Column(db.Integer, db.ForeignKey("hostel.id"), nullable=False)
    visitor_name = db.Column(db.String(120), nullable=False)
    purpose = db.Column(db.String(160), default="")
    visit_date = db.Column(db.String(32), default="")


class NotificationLog(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    hostel_id = db.Column(db.Integer, db.ForeignKey("hostel.id"), nullable=False)
    channel = db.Column(db.String(40), default="system")
    message = db.Column(db.String(255), default="")


class AuditLog(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    hostel_id = db.Column(db.Integer, db.ForeignKey("hostel.id"), nullable=False)
    actor_email = db.Column(db.String(140), default="system")
    action = db.Column(db.String(255), default="")


class LaundryRequest(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    hostel_id = db.Column(db.Integer, db.ForeignKey("hostel.id"), nullable=False)
    tenant_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    clothes_count = db.Column(db.Integer, default=5)
    notes = db.Column(db.String(255), default="")
    status = db.Column(db.String(32), default="received")
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    tenant = db.relationship("User", foreign_keys=[tenant_id])


class RoomChangeRequest(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    hostel_id = db.Column(db.Integer, db.ForeignKey("hostel.id"), nullable=False)
    tenant_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    current_bed_id = db.Column(db.Integer, db.ForeignKey("bed.id"), nullable=True)
    requested_bed_id = db.Column(db.Integer, db.ForeignKey("bed.id"), nullable=True)
    reason = db.Column(db.String(255), nullable=False)
    status = db.Column(db.String(32), default="pending")
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    tenant = db.relationship("User", foreign_keys=[tenant_id])
    current_bed = db.relationship("Bed", foreign_keys=[current_bed_id])
    requested_bed = db.relationship("Bed", foreign_keys=[requested_bed_id])


class FeedbackRating(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    hostel_id = db.Column(db.Integer, db.ForeignKey("hostel.id"), nullable=False)
    tenant_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    area = db.Column(db.String(64), default="Mess & Dining")
    rating = db.Column(db.Integer, default=5)
    comment = db.Column(db.String(300), default="")
    sentiment = db.Column(db.String(32), default="Positive")
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    tenant = db.relationship("User", foreign_keys=[tenant_id])


class LostAndFoundItem(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    hostel_id = db.Column(db.Integer, db.ForeignKey("hostel.id"), nullable=False)
    reported_by_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=True)
    item_type = db.Column(db.String(32), default="lost")
    title = db.Column(db.String(120), nullable=False)
    location_detail = db.Column(db.String(160), default="")
    status = db.Column(db.String(32), default="open")
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class AssetItem(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    hostel_id = db.Column(db.Integer, db.ForeignKey("hostel.id"), nullable=False)
    room_id = db.Column(db.Integer, db.ForeignKey("room.id"), nullable=True)
    asset_name = db.Column(db.String(120), nullable=False)
    tag_code = db.Column(db.String(64), default="AST-01")
    condition_status = db.Column(db.String(32), default="good")
    room = db.relationship("Room", foreign_keys=[room_id])


class MenuVote(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    hostel_id = db.Column(db.Integer, db.ForeignKey("hostel.id"), nullable=False)
    tenant_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    day_of_week = db.Column(db.String(32), nullable=False)
    dish_choice = db.Column(db.String(140), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)