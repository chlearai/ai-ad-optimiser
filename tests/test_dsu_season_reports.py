from datetime import date
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from backend.db.models import DsuBudgetEntry, DsuMonthlySpendFixed
from backend.services import dsu_data


def google_row(campaign_id, day, cost_micros):
    return SimpleNamespace(
        campaign=SimpleNamespace(id=campaign_id, status=2),
        segments=SimpleNamespace(date=day),
        metrics=SimpleNamespace(cost_micros=cost_micros),
    )


class DsuSeasonReportTests(TestCase):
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
            patch.object(dsu_data, "fetch_dsu_cumulative_range", return_value=[]),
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
            google_row(24532121515, "2026-12-02", 500_000_000),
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
            self.assertIn("campaign.id IN (24524607080)", query)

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
