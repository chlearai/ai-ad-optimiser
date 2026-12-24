from unittest import TestCase

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from backend.db.models import LeadSquaredLead
from backend.services import lsq_mirror


class PaidSourceTests(TestCase):
    def test_shared_sources_are_recognised_and_use_the_campaign_course(self):
        for is_dsi, campaign in (
            (False, "CHLEAR_DSU_BBA_Bangalore_Search_Ads_20261120"),
            (True, "chlear_dns_dscasc_search_bba"),
        ):
            for source in ("CHL-GGL", " chl-meta "):
                record = lsq_mirror._parse_lsq_record({
                    "Source": "Direct Traffic", "mx_Student_Source": source,
                    "SourceCampaign": campaign, "mx_Application_Course": "MBA",
                }, include_dsi_course_columns=is_dsi)
                self.assertEqual(record["course"], "BBA")
                includes = lsq_mirror._is_dsi_included_lead if is_dsi else lsq_mirror._is_ggl_or_programmatic
                self.assertTrue(includes(record))

    def test_existing_mirror_records_reclassify_and_meta_is_excluded(self):
        engine = create_engine("sqlite://")
        LeadSquaredLead.__table__.create(engine)
        with Session(engine) as db:
            for account_id, prefix in ((1, "CHLEAR_DSU"), (2, "CHLEAR_DSI")):
                db.add_all([
                    LeadSquaredLead(account_id=account_id, source="CHL-GGL", source_campaign=f"{prefix}_BCA", course="MBA", created_on="2026-12-04"),
                    LeadSquaredLead(account_id=account_id, source="CHL-Meta", source_campaign=f"{prefix}_BCA", course="BCA", created_on="2026-12-04"),
                    LeadSquaredLead(account_id=account_id, source="CHL-GGL", course="MBA", created_on="2026-12-04"),
                    LeadSquaredLead(account_id=account_id, source="CHL-GGL", source_campaign="DSU_BBA" if account_id == 2 else "DSI_BBA", course="BBA", created_on="2026-12-04"),
                ])
            db.commit()

            for account_id in (1, 2):
                args = (db, account_id, "2026-12-04", "2026-12-04")
                self.assertEqual(lsq_mirror.count_leads_by_course(*args), {"BCA": 1, "Unmapped": 1})
                self.assertCountEqual([lead["course"] for lead in lsq_mirror.get_lead_details(*args)], ["BCA", "Unmapped"])

            dsu_details = lsq_mirror.get_lead_details(db, 1, "2026-12-04", "2026-12-04", include_meta=True)
            meta, = (row for row in dsu_details if row["source"] == "CHL-Meta")
            self.assertEqual(meta["course"], "BCA")
            dsi_details = lsq_mirror.get_lead_details(db, 2, "2026-12-04", "2026-12-04", include_meta=True)
            self.assertCountEqual([row["course"] for row in dsi_details], ["BCA", "BCA", "Unmapped"])
            self.assertEqual(sum(row["source"] == "CHL-Meta" for row in dsi_details), 1)
