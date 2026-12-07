"""Lead ageing uses one row per real CRM Person."""
from datetime import datetime, timezone
import unittest

from backend.services.sakha.ageing import build_lead_ageing


class LeadAgeingTests(unittest.TestCase):
    def test_all_people_count_once_and_test_deals_do_not_leak_into_totals(self):
        snapshot = {
            "persons": [
                {"id": "new", "lifecycle_status": "new", "created_at": "2026-12-06T19:00:00Z"},
                {"id": "lost", "lifecycle_status": "closed_lost", "created_at": "2026-12-03T12:00:00Z"},
                {"id": "qualified", "lifecycle_status": "qualified", "created_at": "2026-11-01T00:00:00Z",
                 "source": "referral", "preferred_project": "Other"},
                {"id": "dummy", "display_name": "Webcity Test 2", "created_at": "2026-12-07T00:00:00Z"},
                {"id": "flagged", "is_test": True, "created_at": "2026-12-07T00:00:00Z"},
                {"id": "unknown", "lifecycle_status": "new_custom_status", "created_at": "2026-11-01T00:00:00Z"},
                {"id": "removed", "deleted_at": "2026-12-07T00:00:00Z"},
            ],
            "deals": [
                {"id": "current", "person_id": "qualified", "status": "open", "stage_id": "visit",
                 "updated_at": "2026-12-07T00:00:00Z"},
                {"id": "older", "person_id": "qualified", "status": "lost", "stage_id": "lost",
                 "lost_at": "2026-12-06T00:00:00Z"},
                {"id": "test", "person_id": "dummy", "status": "won", "stage_id": "won"},
                {"id": "orphan", "person_id": "missing", "status": "won", "stage_id": "won"},
            ],
            "pipelines": [{"id": "sales", "stages": [{"id": "visit", "name": "Site Visit Scheduled"}]}],
            "deal-stage-events": [
                {"deal_id": "current", "to_stage_id": "visit", "changed_at": "2026-11-26T00:00:00Z"},
            ],
        }
        report = build_lead_ageing(snapshot, datetime(2026, 12, 7, 5, tzinfo=timezone.utc))
        rows = {row["stage"]: row for row in report["rows"]}
        self.assertEqual(rows["New Enquiry"]["counts"], [1, 0, 0, 0, 0])
        self.assertEqual(rows["Site Visit Scheduled"]["counts"], [0, 0, 0, 1, 0])
        self.assertEqual(rows["Lost"]["counts"], [0, 1, 0, 0, 0])
        self.assertEqual(rows["Other Status"]["counts"], [0, 0, 0, 0, 1])
        self.assertEqual(rows["Won"]["total"], 0)
        self.assertEqual(report["totals"], {"counts": [1, 1, 0, 1, 1], "total": 4})
