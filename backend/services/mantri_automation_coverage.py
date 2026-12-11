"""Approved Sakhaa coverage snapshot for the Mantri Webcity daily MIS."""

ROWS = (
    ("Generic Nurture · 21-day Controller", 73, 21, 52, "Matched cohort for 6–10 December 2026 IST. Step counts for this cohort are unavailable."),
    ("Generic · Dispatch D02", 25, 25, 0, "Current flow: trigger and exit only. Historical Sakhaa Step Performance for the removed WhatsApp action (d2-no_visit-send): 21 reached, 0 in the Sent column, 7 in Read, 10 in Failed."),
    ("Generic · Dispatch D03", 22, 22, 0, "Email step reached 11, 10 sent, 1 step failure."),
    ("Generic · Dispatch D05", 20, 20, 0, "WhatsApp step reached 10, 0 sends recorded, 7 step failures."),
    ("Generic · Dispatch D07", 0, 0, 0, "0 handoffs reached."),
    ("Generic · Dispatch D08", 0, 0, 0, "0 handoffs reached."),
    ("Generic · Dispatch D10", 0, 0, 0, "0 handoffs reached."),
    ("Generic · Dispatch D14", 0, 0, 0, "0 handoffs reached."),
    ("Generic · Dispatch D18", 0, 0, 0, "0 handoffs reached."),
    ("Generic · Dispatch D21", 0, 0, 0, "0 handoffs reached."),
    ("Website Enquiry → Thank You (Email + WhatsApp)", None, 7, None, "Email step reached 7, 3 sent. WhatsApp step reached 7, 0 sends recorded. 3 exited, 4 failed."),
    ("Form Answers → Budget and Timeline (Higher Range)", None, 0, None, "0 reached."),
    ("Contacted or Closed Lost → Close Initial Call Task", None, 31, None, "Close Initial Call Task reached 31. 31 exited."),
    ("WhatsApp Callback Request → Sales Representative Task", None, 2, None, "Create Task 2, Notify Team 2. 2 exited."),
    ("Deal Reassigned to Manager → Replace Sales Assignment Task", None, 2, None, "Close Earlier Tasks 2, Assign Sales Executive 2. 2 exited."),
    ("Deal Reassigned → Replace Owner Call Task", None, 5, None, "Close Earlier Tasks 5, Call Lead task step 5. 5 exited."),
    ("New Lead Assigned to Manager → Create Sales Assignment Task", None, 3, None, "Assign Sales Executive 3, Notify Owner 3. 3 exited."),
    ("New Lead → Create Owner Call Task and Notify", None, 89, None, "Call Lead task step 89, Notify Owner 89. 89 exited."),
    ("Site Visit Scheduled → Notify Jessica (Front Office)", None, 5, None, "Notify Front Office reached 5. 5 exited."),
    ("Person Qualified with Deal → Notify Apoorva for Review", None, 11, None, "Notify Team reached 11. 11 exited."),
    ("Deal Reassigned → Notify New Owner", None, 7, None, "Notify Team reached 7. 7 exited."),
    ("Person Qualified → Create Owner Follow-up Task", None, 11, None, "Create Task reached 11. 11 completed."),
    ("Lost → Review Loss Reason and Follow-up Eligibility", None, 9, None, "Create Task 9, Notify Team 9. 1 completed, 8 failed."),
    ("Agreement Done → Create Handover Task and Notify Managers", None, 0, None, "0 reached."),
    ("Documentation → Create Missing Documents Follow-up Task", None, 0, None, "0 reached."),
    ("Booking Confirmed → Create Documentation Task", None, 0, None, "0 reached."),
    ("Negotiation → Create Apoorva Review Task", None, 0, None, "0 reached."),
    ("Cost Sheet Shared → Create Deal Owner Follow-up Task", None, 0, None, "0 reached."),
    ("Booking Confirmed Outcome → Create Shailesh Verification Task", None, 0, None, "0 reached."),
    ("Confirmed Site Visit List", None, 5, None, "Add to Site Visit Confirmed reached 5. 5 completed."),
)


def automation_coverage():
    return {
        "checked_on": "2026-12-11",
        "flows": [
            {
                "name": name,
                "total_leads": leads,
                "total_entered": entered,
                "not_entered": missed,
                "outcomes": outcomes,
            }
            for name, leads, entered, missed, outcomes in ROWS
        ],
    }
