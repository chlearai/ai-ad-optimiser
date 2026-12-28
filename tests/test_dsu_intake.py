import unittest
from unittest.mock import Mock, patch
from types import SimpleNamespace

from backend.services import dsu_intake as job


class Ledger:
    def __init__(self):
        self.rows = {}

    def index(self):
        return dict(self.rows)

    def append(self, row):
        assert row[12] not in self.rows
        self.rows[row[12]] = (2, row)
        return 2

    def mark(self, n, row, status, contact="", note=""):
        row[8:12] = [status, contact, "checked", note]


class Intake(unittest.TestCase):
    def setUp(self):
        self.sheet = Ledger()
        self.crm = Mock()
        self.lead = dict(id="1234567890123456789", form_id=job.FORM, campaign_name="DSU BTech",
                         created_time="2026-12-28T00:00:00+0000", field_data=[
                             {"name": k, "values": [v]} for k, v in {
                                 "full_name": "Example", "phone_number": "+919000000000",
                                 "email": "example@example.invalid",
                                 "which_b.tech_course_are_you_interested_in?": "CSE",
                                 "what_is_your_current_12th_/_puc_status?": "completed",
                                 "which_entrance_exam_are_you_taking_or_have_you_taken?": "Other",
                                 "education_level": "School"}.items()])

    def sync(self):
        return job.reconcile(self.sheet, self.crm, [self.lead] * 2)

    def test_created_once(self):
        self.crm.lookup.side_effect = [None, ("Existing", "7", "uid")]
        self.crm.create.return_value = "uid"
        self.assertEqual(self.sync(), 1)
        self.assertEqual(self.sync(), 0)
        row = self.sheet.rows[self.lead["id"]][1]
        self.assertEqual(row[0], "2026-12-28 05:30:00")
        self.assertEqual(row[8:10], ["Created", "7"])
        self.assertEqual(len(row), len(job.HEADERS))
        self.crm.create.assert_called_once()

    def test_ambiguous_save_is_not_retried(self):
        self.crm.lookup.return_value = None
        self.crm.create.side_effect = TimeoutError
        with self.assertRaises(TimeoutError):
            self.sync()
        self.sync()
        self.crm.create.assert_called_once()
        self.assertEqual(self.sheet.rows[self.lead["id"]][1][8], "Review")

    def test_resume_pending(self):
        row = job.lead_row(self.lead)
        self.sheet.append(row)
        self.crm.lookup.return_value = ("Existing", "8", "uid")
        self.sync()
        self.assertEqual(row[8:10], ["Existing", "8"])
        self.crm.create.assert_not_called()

    def test_edited_row(self):
        row = job.lead_row(self.lead)
        self.sheet.append(row)
        row[2] = "+918000000000"
        self.sync()
        self.assertEqual(row[8], "Review")
        self.crm.lookup.assert_not_called()

    def test_form_mismatch(self):
        self.lead["form_id"] = "other"
        with self.assertRaises(job.Stop):
            self.sync()
        self.assertFalse(self.sheet.rows)

    def test_missing_campaign(self):
        self.lead.pop("campaign_name")
        self.sync()
        self.assertEqual(self.sheet.rows[self.lead["id"]][1][8], "Review")
        self.crm.lookup.assert_not_called()

    def test_conflicting_contacts(self):
        crm = job.CRM(SimpleNamespace(id=1, name="DSU", lsq_base_url="https://api-in21.leadsquared.com/v2",
                                      lsq_access_key="fixture", lsq_secret_key="fixture"))
        crm.call = Mock(side_effect=[[{"ProspectID": "1"}], [{"ProspectID": "2"}]])
        self.assertEqual(crm.lookup(job.lead_row(self.lead))[0], "Review")
        self.assertEqual(crm.call.call_count, 2)

    def test_raw_write(self):
        sheet = object.__new__(job.Sheet)
        sheet.call = Mock()
        row = job.lead_row(self.lead)
        row[1] = "=1+1"
        sheet.index = Mock(return_value={row[12]: (2, row)})
        self.assertEqual(sheet.append(row), 2)
        self.assertEqual(sheet.call.call_args.kwargs["params"]["valueInputOption"], "RAW")
