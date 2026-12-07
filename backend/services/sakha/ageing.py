"""Count each active CRM Person once in the current lead ageing report."""
from bisect import bisect_left
from datetime import timedelta
import re

from backend.services.sakha.client import as_utc
from backend.services.sakha.metrics import IST, stage_index


STAGES = (
    "New Enquiry", "Lead", "Contact Attempted", "Contacted", "Qualification Pending",
    "Lead Qualified", "Site Visit Scheduled", "Site Visit Completed", "Unit Shortlisted",
    "Cost Sheet Shared", "Negotiation", "Booking Confirmed", "Documentation", "Agreement Done",
    "Won", "Lost",
)
BUCKETS = ("0–1 days", "2–5 days", "6–10 days", "11–15 days", "More than 15 days")
UPPER_BOUNDS = (1, 5, 10, 15)
AGEING_RECORDS = ("persons", "deals", "pipelines", "deal-stage-events")
TEST_NAME = re.compile(r"(?<![a-z0-9])(?:test(?:lead|person)?|dummy|qa)(?![a-z])", re.I)
TEST_SOURCES = {"test", "test lead", "test submission", "dummy", "qa"}


def normalize(value):
    return " ".join(re.sub(r"[^a-z0-9]+", " ", str(value or "").lower()).split())


STAGE_LABELS = {normalize(stage): stage for stage in STAGES}
STAGE_LABELS.update({
    "new": "New Enquiry",
    "new inquiry": "New Enquiry",
    "qualified": "Lead Qualified",
    "closed won": "Won",
    "closed lost": "Lost",
    "dead": "Lost",
})


def is_test_person(person):
    return (
        person.get("is_test") is True
        or normalize(person.get("source")) in TEST_SOURCES
        or bool(TEST_NAME.search(person.get("display_name") or ""))
    )


def deal_stages(snapshot):
    """Choose a current deal per Person, preferring an open deal to a historical outcome."""
    stages = stage_index(snapshot["pipelines"])
    latest_entry = {}
    for event in snapshot["deal-stage-events"]:
        key = (event["deal_id"], event["to_stage_id"])
        when = as_utc(event["changed_at"])
        if key not in latest_entry or when > latest_entry[key]:
            latest_entry[key] = when

    current = {}
    for deal in snapshot["deals"]:
        person_id = deal.get("person_id")
        if not person_id or deal.get("deleted_at"):
            continue
        stage_id = deal.get("stage_id")
        pipeline_stage = stages.get(stage_id, {})
        status = STAGE_LABELS.get(normalize(deal.get("status")))
        kind = STAGE_LABELS.get(normalize(pipeline_stage.get("kind")))
        outcome = status or kind
        stage = outcome or STAGE_LABELS.get(normalize(pipeline_stage.get("name")), "Other Status")
        terminal = stage in ("Won", "Lost")
        closed_at = as_utc(deal.get("won_at" if stage == "Won" else "lost_at")) if terminal else None
        entered = (
            closed_at or latest_entry.get((deal["id"], stage_id))
            or as_utc(deal.get("updated_at") or deal.get("created_at"))
        )
        priority = (not terminal, entered.timestamp() if entered else float("-inf"), deal["id"])
        if person_id not in current or priority > current[person_id][0]:
            current[person_id] = (priority, stage, entered)
    return current


def build_lead_ageing(snapshot, as_of):
    as_of = as_utc(as_of)
    today = as_of.astimezone(IST).date()
    linked = deal_stages(snapshot)
    counts = {stage: [0] * len(BUCKETS) for stage in (*STAGES, "Other Status")}
    for person in snapshot["persons"]:
        if person.get("deleted_at") or is_test_person(person):
            continue
        created = as_utc(person["created_at"])
        deal = linked.get(person["id"])
        if deal and deal[2]:
            _, stage, entered = deal
            age = (as_of - entered) // timedelta(days=1)
        else:
            stage = deal[1] if deal else STAGE_LABELS.get(
                normalize(person.get("lifecycle_status")), "Other Status",
            )
            age = (today - created.astimezone(IST).date()).days
        counts[stage][bisect_left(UPPER_BOUNDS, max(0, age))] += 1

    rows = [
        {"stage": stage, "counts": values, "total": sum(values)}
        for stage, values in counts.items()
        if stage != "Other Status" or any(values)
    ]
    totals = [sum(column) for column in zip(*counts.values())]
    return {"buckets": list(BUCKETS), "rows": rows, "totals": {"counts": totals, "total": sum(totals)}}
