from datetime import date
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from backend.db.models import DsuBudgetEntry, DsuMonthlySpendFixed
from backend.services import dsu_data, dsu_meta


def google_row(campaign_id, day, cost_micros, name=""):
    return SimpleNamespace(
        campaign=SimpleNamespace(id=campaign_id, status=2, name=name),
        segments=SimpleNamespace(date=day),
        metrics=SimpleNamespace(cost_micros=cost_micros),
    )


class DsuSeasonReportTests(TestCase):
    def setUp(self):
        self.enterContext(patch.object(dsu_data, "_fetch_dsu_meta", return_value=([], {}, None)))

    def test_meta_spend_uses_campaign_id_and_ignores_other_brands(self):
        account = Mock()
        account.api_get.return_value = {"currency": "INR"}
        account.get_campaigns.return_value = [
            {"id": "1", "name": "CHLEAR_DSU_BTech_Bangalore_Meta_Leads", "status": "ACTIVE"},
            {"id": "2", "name": "CHLEAR_DSU_BCA_Meta", "status": "PAUSED"},
            {"id": "3", "name": "CHLEAR_DSI_BBA_Meta", "status": "ACTIVE"},
        ]
        account.get_insights.return_value = [
            {"campaign_id": "1", "campaign_name": "Former name", "date_start": "2026-12-10", "spend": "42.25"},
            {"campaign_id": "3", "campaign_name": "CHLEAR_DSI_BBA_Meta", "date_start": "2026-12-10", "spend": "99"},
            {"campaign_id": "4", "campaign_name": "CHLEAR_DSU_General", "date_start": "2026-12-10", "spend": "16"},
        ]
        with patch("facebook_business.adobjects.adaccount.AdAccount", return_value=account):
            rows, statuses, error = dsu_meta._read("act_1", "fixture", "2026-12-09", "2026-12-11", 0)
        self.assertEqual(rows, [("2026-12-10", "B.Tech", 42.25), ("2026-12-10", "Unmapped", 16)])
        self.assertEqual(statuses, {"B.Tech": "Live", "BCA": "Paused"})
        self.assertIsNone(error)

    def test_meta_spend_and_attribution_reconcile_across_four_reports(self):
        start, end = "2026-12-02", "2026-12-11"
        google = [(end, "B.Tech", 118)]
        meta = ([(end, "B.Tech", 42)], {"B.Tech": "Live"}, None)
        leads = [
            {"course": "B.Tech", "source": "CHL-GGL", "application_status": "Application Submitted"},
            {"course": "B.Tech", "student_source": "CHL-Meta", "application_status": "Application Fee Paid"},
        ]
        with (
            patch.object(dsu_data, "_fetch_dsu_meta", return_value=meta),
            patch.object(dsu_data, "_fetch_dsu_season_daily_spend", return_value=google),
            patch.object(dsu_data, "_fetch_lsq_leads", return_value={"B.Tech": 1}),
            patch.object(dsu_data, "_fetch_lsq_lead_details", return_value=leads),
            patch.object(dsu_data, "_fetch_google_ads_campaign_status", return_value={}),
            patch.object(dsu_data, "dsu_season_spend_end", return_value=end),
        ):
            course, = dsu_data.fetch_dsu_daily_range(start, end)
            apps = dsu_data.fetch_dsu_application_mis(start, end)["grand_total"]
            budget = dsu_data.fetch_dsu_budget_mis(start, end)
            month = dsu_data.fetch_dsu_monthly_summary()["grand_total"]

        self.assertEqual((course["google_leads"], course["meta_leads"], course["leads"]), (1, 1, 2))
        self.assertEqual(course["cpl"], 80)
        self.assertEqual((apps["google_submitted"], apps["meta_submitted"], apps["submitted"]), (1, 1, 2))
        self.assertEqual(apps["cpa"], 80)
        self.assertEqual(budget["campus4_rows"][0]["meta_status"], "Live")
        for row in (course, apps, budget["grand_total"], month):
            self.assertEqual((row["google_spend"], row["meta_spend"]), (118, 42))
        self.assertEqual(month["total_spend"], 160)
        self.assertEqual(budget["grand_total"]["remaining"], -160)

    def test_submitted_applications_use_supported_paid_sources_and_statuses(self):
        def lead(source, student_source="", status="application submitted"):
            return {"source": source, "student_source": student_source,
                    "application_status": status, "course": "BBA"}

        leads = [lead("GGL-BBA"), lead("Direct Traffic", "CHL-GGL"),
                 lead("Programmatic"), lead("META-BBA"), lead("GGL-BBA", status="started")]
        with (
            patch.object(dsu_data, "_fetch_lsq_lead_details", return_value=leads),
            patch.object(dsu_data, "_fetch_dsu_season_spend_by_course", return_value={"BBA": 114}),
        ):
            report = dsu_data.fetch_dsu_application_mis("2026-12-02", "2026-12-03")

        bba = next(row for row in report["campus3_rows"] if row["course"] == "BBA")
        for row in (bba, report["campus3_total"], report["grand_total"]):
            self.assertEqual(row["google_submitted"], 2)
            self.assertEqual(row["meta_submitted"], 0)
            self.assertEqual(row["submitted"], 2)
            self.assertEqual(row["cpa"], 57)

    def test_same_season_spend_reconciles_across_all_reports(self):
        campaign = SimpleNamespace(id=123, name="CHLEAR_DSU_BCA_Search", status=3)
        day = SimpleNamespace(date="2026-12-03")
        cost = SimpleNamespace(cost_micros=200_000_000)
        rows = [google_row(24524607080, "2026-12-02", 96_250_000),
                SimpleNamespace(campaign=campaign, segments=day, metrics=cost)]
        ads = SimpleNamespace(search=lambda **_: rows)
        with (
            patch.object(dsu_data, "_get_dsu_google_ads_service", return_value=ads),
            patch.object(dsu_data, "_dsu_report_today", return_value=date(2026, 12, 4)),
            patch.object(dsu_data, "_fetch_lsq_leads", return_value={}),
            patch.object(dsu_data, "_fetch_lsq_lead_details", return_value=[]),
            patch.object(dsu_data, "_fetch_google_ads_spend_safe", return_value={"BBA": 999}),
            patch.object(dsu_data, "_fetch_legacy_spend", return_value={"B.Com": 999}),
        ):
            start, end = "2026-12-02", "2026-12-03"
            daily = dsu_data.fetch_dsu_daily_range(start, end)
            cumulative = dsu_data.fetch_dsu_cumulative_range(start, end)
            applications = dsu_data.fetch_dsu_application_mis(start, end)
            budget = dsu_data.fetch_dsu_budget_mis(start, end)
            monthly = dsu_data.fetch_dsu_monthly_summary()

        self.assertEqual(round(sum(row["spend"] for row in daily)), 350)
        self.assertEqual(round(sum(row["spend"] for row in cumulative)), 350)
        self.assertEqual(applications["grand_total"]["spend"], 350)
        self.assertEqual(budget["grand_total"]["spend"], 350)
        self.assertEqual(monthly["grand_total"]["google_spend"], 350)

    def test_spend_without_a_campus_is_visible_in_the_grand_total(self):
        rows = [google_row(123, "2026-12-03", 100_000_000, "DSU B.Pharm"),
                google_row(456, "2026-12-03", 50_000_000, "DSU General Awareness")]
        ads = SimpleNamespace(search=lambda **_: rows)
        with (
            patch.object(dsu_data, "_get_dsu_google_ads_service", return_value=ads),
            patch.object(dsu_data, "_fetch_lsq_lead_details", return_value=[]),
        ):
            budget = dsu_data.fetch_dsu_budget_mis("2026-12-02", "2026-12-03")
            applications = dsu_data.fetch_dsu_application_mis("2026-12-02", "2026-12-03")

        for report in (budget, applications):
            self.assertEqual(report["grand_total"]["spend"], 177)
            self.assertEqual({row["course"]: row["spend"] for row in report["other_rows"]},
                             {"B.Pharm": 118, "Unmapped campaigns": 59})

    def test_budget_status_includes_enabled_campaigns_without_spend(self):
        def search(*, customer_id, query):
            if "metrics.cost_micros" in query:
                return [google_row(24524607080, "2026-12-02", 96_250_000)]
            return [
                SimpleNamespace(campaign=SimpleNamespace(id=campaign_id, name=name, status=status))
                for campaign_id, (name, status) in enumerate((
                    ("CHLEAR_DSU_BTech_Bangalore_Search_Ads", 2),
                    ("CHLEAR_DSU_BTech_Previous_Search_Ads", 3),
                    ("CHLEAR_DSU_BBA_Bangalore_Search_Ads", 2),
                    ("CHLEAR_DSU_BCA_Bangalore_Search_Ads", 2),
                    ("CHLEAR_DSU_BCom_Bangalore_Search_Ads", 2),
                    ("CHLEAR_DSU_MBA_Bangalore_Search_Ads", 3),
                ), start=1)
            ]

        ads = SimpleNamespace(search=search)
        with patch.object(dsu_data, "_get_dsu_google_ads_service", return_value=ads):
            budget = dsu_data.fetch_dsu_budget_mis("2026-12-02", "2026-12-02")

        rows = {row["course"]: (row["status"], row["spend"])
                for row in budget["campus4_rows"] + budget["campus3_rows"]}
        self.assertEqual(rows["B.Tech"], ("Live", 0))
        self.assertEqual(rows["BBA"], ("Live", 0))
        self.assertEqual(rows["BCA"], ("Live", 0))
        self.assertEqual(rows["B Com"], ("Live", 114))
        self.assertEqual(rows["MBA"], ("Paused", 0))

    def test_application_targets_roll_up_by_campus(self):
        with (
            patch.object(dsu_data, "_fetch_lsq_lead_details", return_value=[]),
            patch.object(dsu_data, "_fetch_dsu_season_spend_by_course", return_value={}),
        ):
            report = dsu_data.fetch_dsu_application_mis("2026-12-02", "2026-12-02")

        self.assertEqual(report["campus4_total"]["target"], 325)
        self.assertEqual(report["campus3_total"]["target"], 185)
        self.assertEqual(report["grand_total"]["target"], 510)
        self.assertTrue(all(row["target"] > 0 for row in report["campus3_rows"]))
        self.assertEqual(report["grand_total"]["submitted"], 0)

    def test_both_reports_reconcile_bcom_spend_and_season_receipts(self):
        engine = create_engine("sqlite://")
        DsuBudgetEntry.__table__.create(engine)
        DsuMonthlySpendFixed.__table__.create(engine)
        bcom_id = 24524607080
        rows = [
            google_row(bcom_id, "2026-12-01", 900_000_000),
            google_row(bcom_id, "2026-12-02", 96_250_000),
            google_row(24532121515, "2026-12-01", 500_000_000, "DSU_BBA_Search"),
        ]
        queries = []

        def search(*, customer_id, query):
            self.assertEqual(customer_id, "2909919094")
            queries.append(query)
            return rows if "metrics.cost_micros" in query else [
                SimpleNamespace(campaign=SimpleNamespace(id=bcom_id, status=2))
            ]

        ads = SimpleNamespace(search=search)
        with Session(engine) as db, (
            patch.object(dsu_data, "_get_dsu_google_ads_service", return_value=ads)
        ), patch.object(dsu_data, "_dsu_report_today", return_value=date(2026, 12, 3)):
            db.add_all([
                DsuBudgetEntry(entry_date="2026-12-01", amount=9999, campus="Campus 3"),
                DsuBudgetEntry(entry_date="2026-12-02", amount=100, campus="3"),
                DsuMonthlySpendFixed(month_key="Dec-2026", google_spend=999),
            ])
            db.commit()
            budget = dsu_data.fetch_dsu_budget_mis("2026-11-01", "2026-12-02", db)
            summary = dsu_data.fetch_dsu_monthly_summary(db)

            self.assertEqual(budget["campus3_total"]["spend"], 114)
            self.assertEqual(budget["grand_total"]["remaining"], -14)
            self.assertEqual(budget["campus4_total"]["spend"], 0)
            spending_rows = [row for row in budget["campus3_rows"] if row["spend"]]
            self.assertEqual([(row["course"], row["spend"]) for row in spending_rows], [("B Com", 114)])
            self.assertEqual(summary["grand_total"]["google_spend"], 114)
            self.assertEqual(summary["grand_total"]["available_balance"], -14)
            self.assertEqual([row["date"] for row in summary["rows"]], ["2026-12-02"])
            self.assertEqual(db.query(DsuBudgetEntry).count(), 2)
            self.assertEqual(db.query(DsuMonthlySpendFixed).one().google_spend, 999)

        spend_queries = [query for query in queries if "metrics.cost_micros" in query]
        self.assertEqual(len(spend_queries), 2)
        for query in spend_queries:
            self.assertIn("BETWEEN '2026-12-02' AND '2026-12-02'", query)
            self.assertNotIn("campaign.id IN", query)

    def test_empty_month_uses_season_start_as_first_date(self):
        with (
            patch.object(dsu_data, "_get_dsu_google_ads_service", return_value=SimpleNamespace(search=lambda **_: [])),
            patch.object(dsu_data, "_dsu_report_today", return_value=date(2026, 12, 3)),
        ):
            summary = dsu_data.fetch_dsu_monthly_summary()

        row, = summary["rows"]
        self.assertTrue(row["is_virtual"])
        self.assertEqual(row["date"], "2026-12-02")
        self.assertEqual(row["google_spend"], 0)
