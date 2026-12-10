from datetime import date


def calculate_meter_bill(prev_reading: float, curr_reading: float, rate_per_unit: float) -> dict:
    """Sub-meter units consumed aur bijli bill calculate karta hai."""
    if curr_reading < prev_reading:
        raise ValueError("Nayi meter reading purani reading se kam nahi ho sakti.")

    units_consumed = round(curr_reading - prev_reading, 2)
    total_bill = round(units_consumed * rate_per_unit, 2)
    abnormal_spike = units_consumed > 250  # High usage alert flag

    return {
        "prev_reading": prev_reading,
        "curr_reading": curr_reading,
        "units_consumed": units_consumed,
        "rate_per_unit": rate_per_unit,
        "total_bill": total_bill,
        "abnormal_spike": abnormal_spike,
    }


def calculate_late_fee(
    base_rent: float,
    electricity_bill: float,
    rent_due_day: int,
    late_fee_per_day: float,
    is_paid: bool,
    current_day: int | None = None,
) -> dict:
    """Due date (e.g., 5 tareekh) ke baad late fee aur total payable nikalta hai."""
    today_day = current_day if current_day is not None else date.today().day
    late_days = 0 if is_paid else max(0, today_day - rent_due_day)
    late_fee = round(late_days * late_fee_per_day, 2)
    total_payable = round(base_rent + electricity_bill + late_fee, 2)

    return {
        "rent_amount": round(base_rent, 2),
        "electricity_amount": round(electricity_bill, 2),
        "late_days": late_days,
        "late_fee": late_fee,
        "total_amount": total_payable,
    }


def calculate_move_out_settlement(
    security_deposit: float,
    unpaid_rent: float = 0.0,
    final_electricity_bill: float = 0.0,
    damage_charges: float = 0.0,
) -> dict:
    """Tenant ke jaane par deposit mein se dues/damages kat kar final refund nikalta hai."""
    total_deductions = round(unpaid_rent + final_electricity_bill + damage_charges, 2)
    net_refund = round(security_deposit - total_deductions, 2)

    return {
        "security_deposit": round(security_deposit, 2),
        "unpaid_rent": round(unpaid_rent, 2),
        "final_electricity_bill": round(final_electricity_bill, 2),
        "damage_charges": round(damage_charges, 2),
        "total_deductions": total_deductions,
        "net_refund": max(0.0, net_refund),
        "extra_due_from_tenant": abs(min(0.0, net_refund)),
    }