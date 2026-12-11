"""Approved Sakhaa coverage snapshot for the Mantri Webcity daily MIS."""

ROWS = (
    ("Generic Nurture · 21-day Controller", "Controller · Email / WhatsApp handoffs", 29, 73, 21, 52, "Matched cohort for 6–10 December 2026 IST. Step counts for this cohort are unavailable."),
    ("Generic · Dispatch D02", "No outreach", 2, 25, 25, 0, "Current flow: trigger and exit only. Historical WhatsApp totals from Sakhaa: 17 provider accepted, 8 delivered, 7 read, 10 failed."),
    ("Generic · Dispatch D03", "Email", 14, 22, 22, 0, "Email step reached 11, 10 sent, 1 step failure."),
    ("Generic · Dispatch D05", "WhatsApp", 13, 20, 20, 0, "WhatsApp step reached 10. Sakhaa Step Performance shows 7 failures."),
    ("Generic · Dispatch D07", "Email", 13, 0, 0, 0, "0 handoffs reached."),
    ("Generic · Dispatch D08", "WhatsApp", 13, 0, 0, 0, "0 handoffs reached."),
    ("Generic · Dispatch D10", "Email", 13, 0, 0, 0, "0 handoffs reached."),
    ("Generic · Dispatch D14", "WhatsApp", 13, 0, 0, 0, "0 handoffs reached."),
    ("Generic · Dispatch D18", "Email", 13, 0, 0, 0, "0 handoffs reached."),
    ("Generic · Dispatch D21", "WhatsApp", 13, 0, 0, 0, "0 handoffs reached."),
    ("Website Enquiry → Thank You (Email + WhatsApp)", "Email / WhatsApp", 4, None, 7, None, "Email step reached 7, 3 sent. WhatsApp step reached 7. 3 exited, 4 failed."),
    ("Contacted or Closed Lost → Close Initial Call Task", "CRM workflow", 3, None, 31, None, "Close Initial Call Task reached 31. 31 exited."),
    ("WhatsApp Callback Request → Sales Representative Task", "CRM workflow", 4, None, 2, None, "Create Task 2, Notify Team 2. 2 exited."),
    ("Deal Reassigned to Manager → Replace Sales Assignment Task", "CRM workflow", 4, None, 2, None, "Close Earlier Tasks 2, Assign Sales Executive 2. 2 exited."),
    ("Deal Reassigned → Replace Owner Call Task", "CRM workflow", 4, None, 5, None, "Close Earlier Tasks 5, Call Lead task step 5. 5 exited."),
    ("New Lead Assigned to Manager → Create Sales Assignment Task", "CRM workflow", 4, None, 3, None, "Assign Sales Executive 3, Notify Owner 3. 3 exited."),
    ("New Lead → Create Owner Call Task and Notify", "CRM workflow", 4, None, 89, None, "Call Lead task step 89, Notify Owner 89. 89 exited."),
    ("Site Visit Scheduled → Notify Jessica (Front Office)", "CRM workflow", 3, None, 5, None, "Notify Front Office reached 5. 5 exited."),
    ("Person Qualified with Deal → Notify Apoorva for Review", "CRM workflow", 3, None, 11, None, "Notify Team reached 11. 11 exited."),
    ("Deal Reassigned → Notify New Owner", "CRM workflow", 3, None, 7, None, "Notify Team reached 7. 7 exited."),
    ("Person Qualified → Create Owner Follow-up Task", "CRM workflow", 2, None, 11, None, "Create Task reached 11. 11 completed."),
    ("Lost → Review Loss Reason and Follow-up Eligibility", "CRM workflow", 3, None, 9, None, "Create Task 9, Notify Team 9. 1 completed, 8 failed."),
    ("Agreement Done → Create Handover Task and Notify Managers", "CRM workflow", 3, None, 0, None, "0 reached."),
    ("Documentation → Create Missing Documents Follow-up Task", "CRM workflow", 2, None, 0, None, "0 reached."),
    ("Booking Confirmed → Create Documentation Task", "CRM workflow", 2, None, 0, None, "0 reached."),
    ("Negotiation → Create Apoorva Review Task", "CRM workflow", 2, None, 0, None, "0 reached."),
    ("Cost Sheet Shared → Create Deal Owner Follow-up Task", "CRM workflow", 2, None, 0, None, "0 reached."),
    ("Booking Confirmed Outcome → Create Shailesh Verification Task", "CRM workflow", 3, None, 0, None, "0 reached."),
    ("Confirmed Site Visit List", "CRM workflow", 2, None, 5, None, "Add to Site Visit Confirmed reached 5. 5 completed."),
)


def automation_coverage():
    return {
        "checked_on": "2026-12-11",
        "flows": [
            {
                "name": name,
                "type": kind,
                "card_count": cards,
                "total_leads": leads,
                "total_entered": entered,
                "not_entered": missed,
                "outcomes": outcomes,
            }
            for name, kind, cards, leads, entered, missed, outcomes in ROWS
        ],
    }
