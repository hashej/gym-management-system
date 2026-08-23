app_name = "gym_management"
app_title = "Gym Management"
app_publisher = "Frappe"
app_description = "Gym Management System"
app_email = "admin@example.com"
app_license = "mit"

doc_events = {
    "Sales Invoice": {
        "validate": "gym_management.gym_erp_system.gym_subscription.apply_deferred_revenue",
        "on_submit": "gym_management.gym_erp_system.gym_subscription.create_subscription_from_invoice",
        "on_cancel": "gym_management.gym_erp_system.gym_subscription.cancel_from_invoice"
    }
}

scheduler_events = {
    "daily": [
        "gym_management.gym_erp_system.gym_subscription.update_expired_subscriptions"
    ]
}

fixtures = [
    {"doctype": "Custom Field", "filters": [["dt", "=", "Sales Invoice"], ["fieldname", "=", "gym_member"]]}
]
