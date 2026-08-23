import frappe
from frappe.utils import add_days, add_months, getdate, nowdate, today

DEFERRED_REVENUE_ACCOUNT = "Unearned Membership Revenue - GE"


def apply_deferred_revenue(doc, method=None):
    if not doc.get("gym_member"):
        return
    for item in doc.items:
        plan = frappe.db.get_value(
            "Gym Plan", {"item": item.item_code},
            ["name", "plan_group", "duration_in_months", "one_time_charge"], as_dict=True
        )
        if not plan:
            continue
        if plan.one_time_charge:
            item.enable_deferred_revenue = 0
            continue
        qty = int(item.qty or 1)
        if qty > 1:
            start_date = get_start_date(doc.gym_member, plan.plan_group, doc.posting_date or today())
            months = plan.duration_in_months or 1
            end_date = add_days(add_months(start_date, months * qty), -1)
            item.enable_deferred_revenue = 1
            item.service_start_date = start_date
            item.service_end_date = end_date
            item.deferred_revenue_account = DEFERRED_REVENUE_ACCOUNT
        else:
            item.enable_deferred_revenue = 0


def create_subscription_from_invoice(doc, method=None):
    if not doc.get("gym_member"):
        return
    for item in doc.items:
        if frappe.db.exists("Gym Subscription", {"sales_invoice_item": item.name, "docstatus": ["<", 2]}):
            continue
        plan = frappe.db.get_value(
            "Gym Plan", {"item": item.item_code},
            ["name", "plan_group", "duration_in_months", "sessions", "one_time_charge"], as_dict=True
        )
        if not plan:
            continue
        if plan.one_time_charge:
            continue
        qty = int(item.qty or 1)
        start_date = get_start_date(doc.gym_member, plan.plan_group, doc.posting_date or today())
        months = plan.duration_in_months or 1
        end_date = add_days(add_months(start_date, months * qty), -1)
        current_date = getdate(nowdate())
        status = "Scheduled" if getdate(start_date) > current_date else "Active"
        total_sessions = (plan.sessions or 0) * qty
        sub = frappe.get_doc({
            "doctype": "Gym Subscription",
            "member": doc.gym_member,
            "gym_plan": plan.name,
            "start_date": start_date,
            "end_date": end_date,
            "status": status,
            "total_sessions": total_sessions,
            "sessions_used": 0,
            "sales_invoice": doc.name,
            "sales_invoice_item": item.name,
        })
        sub.flags.ignore_permissions = True
        sub.insert()
        sub.submit()


def cancel_from_invoice(doc, method=None):
    subscriptions = frappe.get_all(
        "Gym Subscription", filters={"sales_invoice": doc.name, "docstatus": 1}, pluck="name"
    )
    for name in subscriptions:
        sub = frappe.get_doc("Gym Subscription", name)
        sub.flags.ignore_permissions = True
        sub.cancel()


def get_start_date(member, plan_group, posting_date):
    last_end = frappe.db.sql("""
        select max(s.end_date) from `tabGym Subscription` s
        join `tabGym Plan` p on p.name = s.gym_plan
        where s.member=%s and p.plan_group=%s and s.docstatus=1
          and s.status in ('Active', 'Scheduled', 'Frozen')
    """, (member, plan_group))
    if last_end and last_end[0][0]:
        last_end_date = getdate(last_end[0][0])
        post_date = getdate(posting_date)
        if last_end_date >= post_date:
            return add_days(last_end_date, 1)
    return getdate(posting_date)


def update_expired_subscriptions():
    current_date = nowdate()
    expired_subs = frappe.get_all(
        "Gym Subscription",
        filters={"status": "Active", "end_date": ["<", current_date], "docstatus": 1},
        pluck="name",
    )
    for name in expired_subs:
        frappe.db.set_value("Gym Subscription", name, "status", "Expired")
    scheduled_subs = frappe.get_all(
        "Gym Subscription",
        filters={"status": "Scheduled", "start_date": ["<=", current_date], "docstatus": 1},
        pluck="name",
    )
    for name in scheduled_subs:
        frappe.db.set_value("Gym Subscription", name, "status", "Active")
    # Auto-resume subscriptions whose freeze period has ended
    frozen_subs = frappe.get_all(
        "Gym Subscription",
        filters={"status": "Frozen", "freeze_end_date": ["<=", current_date], "docstatus": 1},
        pluck="name",
    )
    for name in frozen_subs:
        frappe.db.set_value("Gym Subscription", name, "status", "Active")
    frappe.db.commit()


@frappe.whitelist()
def freeze_subscription(subscription, freeze_days):
    freeze_days = int(freeze_days)
    if freeze_days <= 0:
        frappe.throw("Freeze days must be greater than zero.")
    sub = frappe.get_doc("Gym Subscription", subscription)
    if sub.status != "Active":
        frappe.throw("Only an Active subscription can be frozen.")
    new_end_date = add_days(sub.end_date, freeze_days)
    frappe.db.set_value("Gym Subscription", subscription, {
        "status": "Frozen",
        "freeze_start_date": nowdate(),
        "freeze_end_date": add_days(nowdate(), freeze_days),
        "end_date": new_end_date,
    })
    frappe.db.commit()
    return subscription


@frappe.whitelist()
def resume_subscription(subscription):
    sub = frappe.get_doc("Gym Subscription", subscription)
    if sub.status != "Frozen":
        frappe.throw("Only a Frozen subscription can be resumed.")
    current_date = getdate(nowdate())
    planned_freeze_end = getdate(sub.freeze_end_date)
    if current_date < planned_freeze_end:
        unused_days = (planned_freeze_end - current_date).days
        new_end_date = add_days(sub.end_date, -unused_days)
    else:
        new_end_date = sub.end_date
    frappe.db.set_value("Gym Subscription", subscription, {
        "status": "Active",
        "freeze_end_date": nowdate(),
        "end_date": new_end_date,
    })
    frappe.db.commit()
    return subscription


@frappe.whitelist()
def cancel_subscription(subscription, reason=None):
    sub = frappe.get_doc("Gym Subscription", subscription)
    if sub.status in ("Cancelled", "Expired"):
        frappe.throw("This subscription is already {0}.".format(sub.status))
    frappe.db.set_value("Gym Subscription", subscription, {
        "status": "Cancelled",
        "cancelled_on": nowdate(),
        "cancel_reason": reason or "",
    })
    frappe.db.commit()
    return subscription
