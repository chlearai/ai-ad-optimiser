"""Mantri follow-up queues and recorded milestones for a single lead cohort."""
from collections import defaultdict
from datetime import timedelta

from backend.services.sakha.client import as_utc, iso
from backend.services.sakha.metrics import (
    DEFAULT_TARGETS, IST, current_open, day_window, first_milestone, in_period,
    is_stage, outbound_touches, stage_index, stage_movements, work_minutes,
)


def build_follow_up(snapshot, as_of, stage_map, targets, days=7):
    end = as_of.astimezone(IST).date()
    start = end - timedelta(days=days - 1)
    window = day_window(start, end)
    people = {p["id"]: p for p in snapshot["persons"] if not p.get("is_test")
              and in_period(p["created_at"], window) and as_utc(p["created_at"]) <= as_of}
    owners = {u["id"]: u["name"] for u in snapshot["users"]}
    deals = [d for d in snapshot["deals"] if d.get("person_id") in people]
    deals_by_person = defaultdict(list)
    for deal in deals:
        deals_by_person[deal["person_id"]].append(deal)
    activities = [a for a in snapshot["activities"] if a.get("occurred_at")
                  and as_utc(a["occurred_at"]) <= as_of]
    touches = outbound_touches(activities, people)
    stages = stage_index(snapshot["pipelines"])
    moves = stage_movements(deals, [e for e in snapshot["deal-stage-events"]
                                  if e.get("changed_at") and as_utc(e["changed_at"]) <= as_of])
    slots = ("qualified", "visit_scheduled", "visit_completed", "won")
    totals = {key: set() for key in slots}
    visited_and_won = set()
    queues = {key: [] for key in ("contact", "whatsapp", "visit", "after_visit")}
    target = targets.get("first_contact_minutes", DEFAULT_TARGETS["first_contact_minutes"])
    wa = {}
    visits = defaultdict(dict)
    for activity in activities:
        pid = activity.get("person_id")
        when = as_utc(activity["occurred_at"])
        outcome = activity.get("outcome")
        if activity.get("type") == "site_visit" and outcome in {"scheduled", "completed"}:
            deal_id = activity.get("deal_id")
            if not deal_id and len(deals_by_person.get(pid, [])) == 1:
                deal_id = deals_by_person[pid][0]["id"]
            if deal_id:
                slot = f"visit_{outcome}"
                visits[deal_id][slot] = min(when, visits[deal_id].get(slot, when))
        if pid not in people or activity.get("direction") != "outbound" or activity.get("type") != "whatsapp":
            continue
        if when >= as_utc(people[pid]["created_at"]) and (pid not in wa or when > as_utc(wa[pid]["occurred_at"])):
            wa[pid] = activity

    for pid, person in people.items():
        created = as_utc(person["created_at"])
        row = {"lead": person.get("display_name") or "Unnamed lead", "person_id": pid,
               "owner": owners.get(person.get("owner_user_id"), "Unassigned")}
        elapsed = work_minutes(created, touches.get(pid, as_of), targets)
        if elapsed > target and (pid in touches or person.get("lifecycle_status") != "dead"):
            status = "First outreach logged late" if pid in touches else "No first outreach logged"
            queues["contact"].append({**row, "detail": f"{status}. {round(elapsed - target)} working minutes over target.",
                                      "when": iso(touches.get(pid) or created)})
        latest = wa.get(pid)
        if latest and latest.get("outcome") in {"failed", "skipped", "sent", "accepted", "queued", "undelivered"}:
            outcome = latest["outcome"]
            queues["whatsapp"].append({**row, "detail": f"Latest logged WhatsApp outcome: {outcome}.",
                                       "when": iso(latest["occurred_at"])})
        for deal in deals_by_person[pid]:
            reached = {key: first_milestone(deal, moves, stages, key, stage_map) for key in slots}
            for key, when in visits.get(deal["id"], {}).items():
                if when >= created:
                    reached[key] = min(when, reached[key] or when)
            for key, when in reached.items():
                if when and created <= when <= as_of:
                    totals[key].add(pid)
            visited, won = reached["visit_completed"], reached["won"]
            if visited and won and created <= visited <= won <= as_of:
                visited_and_won.add(pid)
            if not current_open(deal, stages, moves, stage_map):
                continue
            stage = stages.get(deal.get("stage_id"), {}).get("name") or "Stage unavailable"
            deal_row = {**row, "owner": owners.get(deal.get("owner_user_id"), row["owner"]),
                        "deal_id": deal["id"], "detail": stage}
            if visited and created <= visited <= as_of:
                queues["after_visit"].append({**deal_row, "when": iso(visited)})
            elif reached["qualified"] and created <= reached["qualified"] <= as_of and not reached["visit_scheduled"]:
                queues["visit"].append({**deal_row, "when": iso(reached["qualified"])})

    for queue in queues.values():
        queue.sort(key=lambda row: row["when"] or "")
    return {
        "start": str(start), "end": str(end), "as_of": iso(as_of), "target_minutes": target,
        "queues": queues, "funnel": {"leads": len(people), "contacted": len(touches),
                                     **{key: len(ids) for key, ids in totals.items()}},
        "visited_and_won": len(visited_and_won),
        "mapped": {key: bool(totals[key]) or any(is_stage(stage, key, stage_map) for stage in stages.values())
                   for key in slots},
    }
