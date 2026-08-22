import json
import frappe
from frappe.utils import add_days, add_months, flt, getdate, nowdate, today


@frappe.whitelist()
def get_billing_preview(plans, member=None, mode="One-Time / Package", months=1, discounts=None):
    if isinstance(plans, str):
        plans = json.loads(plans)
    if isinstance(discounts, str):
        discounts = json.loads(discounts) if discounts else {}
    discounts = discounts or {}
    from gym_management.gym_erp_system.gym_subscription import get_start_date
    qty = get_qty(mode, months)
    lines = []
    total = 0
    local_group_end = {}
    for plan_name in plans:
        plan = frappe.db.get_value(
            "Gym Plan", plan_name,
            ["plan_name", "plan_group", "duration_in_months", "monthly_fee", "one_time_charge"], as_dict=True
        )
        if not plan:
            continue
        if plan.one_time_charge:
            gross_amount = flt(plan.monthly_fee)
            net_amount, discount_amount = apply_line_discount(gross_amount, discounts.get(plan_name))
            total += net_amount
            lines.append({
                "plan": plan.plan_name,
                "one_time": 1,
                "start_date": None,
                "end_date": None,
                "gross_amount": gross_amount,
                "discount_amount": discount_amount,
                "amount": net_amount,
            })
            continue
        base_start = get_start_date(member, plan.plan_group, today()) if member else getdate(today())
        if plan.plan_group in local_group_end and local_group_end[plan.plan_group] >= base_start:
            start_date = add_days(local_group_end[plan.plan_group], 1)
        else:
            start_date = base_start
        months_total = (plan.duration_in_months or 1) * qty
        end_date = add_days(add_months(start_date, months_total), -1)
        local_group_end[plan.plan_group] = getdate(end_date)
        gross_amount = flt(plan.monthly_fee) * qty
        net_amount, discount_amount = apply_line_discount(gross_amount, discounts.get(plan_name))
        total += net_amount
        lines.append({
            "plan": plan.plan_name,
            "one_time": 0,
            "start_date": start_date,
            "end_date": end_date,
            "gross_amount": gross_amount,
            "discount_amount": discount_amount,
            "amount": net_amount,
        })
    return {"total_amount": total, "lines": lines}


def apply_line_discount(gross_amount, discount):
    if not discount:
        return gross_amount, 0
    discount_type = discount.get("type")
    value = flt(discount.get("value"))
    if not discount_type or discount_type == "None" or value <= 0:
        return gross_amount, 0
    if discount_type == "Percentage":
        if value > 100:
            frappe.throw("Discount percentage cannot exceed 100%.")
        discount_amount = gross_amount * value / 100
    elif discount_type == "Fixed Amount":
        discount_amount = value
    else:
        return gross_amount, 0
    if discount_amount > gross_amount:
        frappe.throw(
            "Discount (Rs {0}) cannot exceed the item amount (Rs {1}).".format(discount_amount, gross_amount)
        )
    return gross_amount - discount_amount, discount_amount


def get_qty(mode, months):
    if mode != "Pay in Advance":
        return 1
    months = int(months or 0)
    if months < 1:
        frappe.throw("Months in Advance must be at least 1.")
    return months


@frappe.whitelist()
def sell_membership(
    plans, member=None, is_new_member=0, full_name=None, phone=None, email=None,
    national_id_cnic=None, gender=None, height_cm=None, weight_kg=None,
    fitness_goal=None, preferred_workout_time=None, medical_conditions=None,
    emergency_contact_name=None, emergency_contact_phone=None,
    mode="One-Time / Package", months=1, discounts=None, amount_received=0,
    mode_of_payment="Cash", payment_due_date=None,
):
    if isinstance(plans, str):
        plans = json.loads(plans)
    if isinstance(discounts, str):
        discounts = json.loads(discounts) if discounts else {}
    discounts = discounts or {}
    if not plans:
        frappe.throw("Select at least one plan.")

    if int(is_new_member or 0):
        if not full_name or not phone or not email:
            frappe.throw("Full Name, Phone, and Email are required to register a new member.")
        member_doc = frappe.new_doc("Gym Member")
        member_doc.full_name = full_name
        member_doc.phone = phone
        member_doc.email = email
        member_doc.national_id_cnic = national_id_cnic
        member_doc.gender = gender
        member_doc.height_cm = height_cm
        member_doc.weight_kg = weight_kg
        member_doc.fitness_goal = fitness_goal
        member_doc.preferred_workout_time = preferred_workout_time
        member_doc.medical_conditions = medical_conditions
        member_doc.emergency_contact_name = emergency_contact_name
        member_doc.emergency_contact_phone = emergency_contact_phone
        member_doc.joining_date = nowdate()
        member_doc.insert(ignore_permissions=True)
        member = member_doc.name

        if flt(weight_kg) or flt(height_cm):
            frappe.get_doc({
                "doctype": "Gym Fitness Log",
                "member": member,
                "log_date": nowdate(),
                "weight_kg": weight_kg,
                "height_cm": height_cm,
                "notes": "Baseline (recorded at registration)",
            }).insert(ignore_permissions=True)
    else:
        if not member:
            frappe.throw("Select an existing member or mark this as a New Member.")

    gym_member = frappe.get_doc("Gym Member", member)
    if not gym_member.customer:
        frappe.throw("This member is not linked to a Customer.")

    qty = get_qty(mode, months)

    inv = frappe.new_doc("Sales Invoice")
    inv.customer = gym_member.customer
    inv.gym_member = member

    for plan_name in plans:
        plan = frappe.get_doc("Gym Plan", plan_name)
        if plan.disabled:
            frappe.throw(f"Plan {plan.plan_name} is disabled.")
        item_qty = 1 if plan.one_time_charge else qty
        row = {"item_code": plan.item, "qty": item_qty}

        discount = discounts.get(plan_name)
        if discount:
            discount_type = discount.get("type")
            value = flt(discount.get("value"))
            if discount_type == "Percentage" and value > 0:
                if value > 100:
                    frappe.throw("Discount percentage cannot exceed 100%.")
                row["discount_percentage"] = value
            elif discount_type == "Fixed Amount" and value > 0:
                gross_line_total = flt(plan.monthly_fee) * item_qty
                if value > gross_line_total:
                    frappe.throw(
                        "Discount (Rs {0}) on {1} cannot exceed its amount (Rs {2}).".format(
                            value, plan.plan_name, gross_line_total
                        )
                    )
                # discount_amount on a Sales Invoice Item is PER UNIT, so divide the
                # intended total-line discount by qty to keep the total correct
                # regardless of how many months were bought in advance.
                row["discount_amount"] = value / item_qty

        inv.append("items", row)

    if payment_due_date:
        inv.due_date = payment_due_date

    inv.insert(ignore_permissions=True)
    inv.submit()

    payment_entry = None
    amount_received = flt(amount_received)
    if amount_received > 0:
        if amount_received > inv.grand_total:
            frappe.throw(
                "Amount received (Rs {0}) cannot exceed the invoice total (Rs {1}).".format(
                    amount_received, inv.grand_total
                )
            )
        payment_entry = create_payment_entry(inv, amount_received, mode_of_payment)

    inv.reload()
    return {
        "member": member, "invoice": inv.name, "grand_total": inv.grand_total,
        "outstanding_amount": inv.outstanding_amount, "due_date": inv.due_date,
        "payment_entry": payment_entry,
    }


def create_payment_entry(invoice, amount, mode_of_payment):
    from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry
    pe = get_payment_entry("Sales Invoice", invoice.name)
    pe.mode_of_payment = mode_of_payment
    pe.paid_amount = amount
    pe.received_amount = amount
    pe.reference_no = invoice.name
    pe.reference_date = nowdate()
    for row in pe.references:
        row.allocated_amount = amount
    if not pe.paid_to:
        pe.paid_to = get_default_cash_account()
    pe.insert(ignore_permissions=True)
    pe.submit()
    return pe.name


def get_default_cash_account():
    company = frappe.get_cached_doc("Company", "Gym ERP")
    account = company.default_cash_account or company.default_bank_account
    if not account:
        frappe.throw(
            "No Default Cash Account or Default Bank Account is set on Company 'Gym ERP'. "
            "Set one before recording payments at time of sale."
        )
    return account


@frappe.whitelist()
def record_expense(expense_date, category, amount, payment_method="Cash", paid_to=None, description=None, receipt=None):
    amount = flt(amount)
    if amount <= 0:
        frappe.throw("Amount must be greater than zero.")
    exp = frappe.new_doc("Gym Expense")
    exp.expense_date = expense_date
    exp.category = category
    exp.amount = amount
    exp.payment_method = payment_method
    exp.paid_to = paid_to
    exp.description = description
    exp.receipt = receipt
    exp.insert(ignore_permissions=True)
    exp.submit()
    return {"name": exp.name, "journal_entry": exp.journal_entry}
