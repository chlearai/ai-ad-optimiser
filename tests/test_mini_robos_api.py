import os
from hashlib import sha256
import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient


ROOT = "/api/mini-robos"
AGENT = ROOT + "/agents/managed"


class MiniRobosApiTests(unittest.TestCase):
    def test_mantri_sender_scope(self):
        path = ROOT + "/mantri-new-lead/poll"
        key = "fixture-only"
        with patch.dict(os.environ, {"MANTRI_SNAPSHOT_HASH": sha256(key.encode()).hexdigest()}):
            for headers in ({}, {"X-Mantri-Sender": "wrong"}, {"X-Robo-Sender-Key": key}):
                self.assertEqual(self.client.post(path, headers=headers).status_code, 401)
            result = self.client.post(path, headers={"X-Mantri-Sender": key})
            self.assertEqual(result.json(), {"state": "paused"})

    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory(dir=Path.cwd())
        cls.addClassCleanup(temp.cleanup)
        database_path = Path(temp.name) / "mini_robos.sqlite3"
        env = patch.dict(os.environ, {"DATABASE_URL": "", "ADOPTIMA_DB_PATH": str(database_path), "ENABLE_API_DOCS": "false"})
        cls.enterClassContext(env)

        from backend.app import app
        from backend.db import database
        from backend.db.mini_robos_models import RoboAgent, RoboAgentVersion, RoboAgentKey, RoboAudit, RoboRun
        from backend.db.models import Account, AccountType, User, UserAccountAssignment
        cls.User = User
        from backend.routes.auth import create_access_token

        if Path(database.DB_PATH) != database_path or database.get_active_db() != "sqlite":
            raise RuntimeError("Run the Mini Robos API module in a separate test process")
        cls.addClassCleanup(database.engine.dispose)
        database.Base.metadata.create_all(database.engine)
        cls.sessions = database.SessionLocal
        cls.Agent, cls.Version, cls.Key, cls.Audit, cls.Run = RoboAgent, RoboAgentVersion, RoboAgentKey, RoboAudit, RoboRun
        cls.client = TestClient(app, follow_redirects=False)
        cls.addClassCleanup(cls.client.close)
        cls.create_token = staticmethod(create_access_token)

        with cls.sessions() as db:
            account = Account(name="Managed client", account_type=AccountType.META, external_id="local-fixture")
            db.add(account)
            dsu = Account(name="DSU", account_type=AccountType.META, external_id="dsu-fixture")
            dsi = Account(name="DSI", account_type=AccountType.META, external_id="dsi-fixture")
            db.add_all([dsu, dsi])
            db.flush()
            cls.account_id = account.id
            cls.dsu_id, cls.dsi_id = dsu.id, dsi.id
            roles = (("owner", "superadmin", False, False, False), ("admin", "admin", False, False, False), ("view", "user", True, False, True),
                     ("edit", "newuser", True, True, True), ("outside", "user", True, True, False),
                     ("edit_only", "user", False, True, True))
            for name, role, access, edit, linked in roles:
                row = User(email=f"{name}@example.test", hashed_password="unused", role=role, onboarding_completed=True,
                           access_mini_robos=access, edit_mini_robos=edit)
                if linked:
                    row.assigned_accounts.append(UserAccountAssignment(account_id=account.id))
                if name == "view":
                    row.assigned_accounts.append(UserAccountAssignment(account_id=dsu.id))
                db.add(row)
            db.commit()

    def setUp(self):
        with self.sessions() as db:
            for table in (self.Run, self.Key, self.Audit, self.Version, self.Agent):
                db.query(table).delete()
            for slug, client in (("managed", self.account_id), ("internal", None)):
                agent = self.Agent(slug=slug, name=slug, account_id=client, type="other", runs_on="apps_script")
                db.add(agent)
                db.flush()
                db.add(self.Version(agent_id=agent.id, version=1, status="published", author="system", rules=["Observe the slot."]))
            db.commit()

    def auth(self, user="owner"):
        return {"Authorization": "Bearer " + self.create_token({"sub": f"{user}@example.test"})}

    def key(self, path=AGENT):
        response = self.client.post(path + "/keys", headers=self.auth("edit" if path == AGENT else "owner"))
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.headers["cache-control"], "no-store")
        row = response.json()
        return row["id"], {"X-Robo-Key": row["key"]}

    def test_auto_agents_pages_keep_existing_links_working(self):
        for path in ("/auto-agents", "/auto-agents/managed", "/mini-robos", "/mini-robos/managed"):
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 200)
                self.assertIn("<title>Auto Agents", response.text)

    def test_access_flags_account_scope_and_write_permissions(self):
        self.assertEqual(self.client.get(ROOT + "/agents").status_code, 401)
        self.assertEqual(self.client.get(ROOT + "/agents", headers=self.auth("edit_only")).status_code, 403)
        self.assertEqual(self.client.get(AGENT, headers=self.auth("outside")).status_code, 404)
        self.assertEqual(self.client.get(ROOT + "/agents/internal", headers=self.auth("view")).status_code, 404)
        self.assertEqual(self.client.get(AGENT, headers=self.auth("view")).status_code, 200)
        self.assertEqual(self.client.put(AGENT + "/draft", json={}, headers=self.auth("view")).status_code, 403)
        self.assertEqual(self.client.put(AGENT + "/draft", json={}, headers=self.auth("edit")).status_code, 200)
        rows = self.client.get(ROOT + "/agents", headers=self.auth()).json()["agents"]
        self.assertEqual({row["slug"] for row in rows}, {"managed", "internal"})
        rows = self.client.get(ROOT + "/agents", headers=self.auth("view")).json()["agents"]
        self.assertEqual([row["slug"] for row in rows], ["managed"])

    def test_dsu_and_dsi_projects_are_visible_before_robos_and_respect_account_access(self):
        dsu = {"id": self.dsu_id, "name": "DSU"}
        dsi = {"id": self.dsi_id, "name": "DSI"}
        for user, expected in (("owner", [dsi, dsu]), ("admin", [dsi, dsu]),
                               ("view", [dsu]), ("outside", [])):
            with self.subTest(user=user):
                data = self.client.get(ROOT + "/agents", headers=self.auth(user)).json()
                self.assertEqual(data.get("projects"), expected)
                self.assertFalse(any(row["account_id"] in (self.dsu_id, self.dsi_id) for row in data["agents"]))

    def test_dsi_report_robo_publishes_the_prompt_with_generation_on_hold(self):
        from backend.services import mini_robos

        with self.sessions() as db:
            scheduler = SimpleNamespace(get_jobs=lambda: [])
            mini_robos.seed_agents(db, scheduler)
            mini_robos.seed_agents(db, scheduler)
            agent = db.query(self.Agent).filter_by(slug="dsi-reports").one()
            self.assertEqual(agent.account_id, self.dsi_id)
            self.assertIsNone(agent.schedule)
            version = db.query(self.Version).filter_by(agent_id=agent.id).one()
            self.assertEqual(version.status, "published")
            for section in ("Course Performance", "Lead Pivot", "Application MIS", "Budget MIS"):
                self.assertIn(section, version.prompt)
            self.assertIn("Leave the reporting start date unset", version.prompt)
            self.assertIn("Keep Meta reporting on hold", version.prompt)

        path = ROOT + "/agents/dsi-reports"
        self.assertEqual(self.client.get(path, headers=self.auth()).status_code, 200)
        self.assertEqual(self.client.get(path, headers=self.auth("view")).status_code, 404)
        self.assertEqual(self.client.post(path + "/generate-reports", headers=self.auth()).status_code, 404)

    def test_dsu_one_registers_once_with_the_intake_prompt(self):
        from backend.services import mini_robos

        with self.sessions() as db:
            scheduler = SimpleNamespace(get_jobs=lambda: [])
            mini_robos.seed_agents(db, scheduler)
            mini_robos.seed_agents(db, scheduler)
            agent = db.query(self.Agent).filter_by(slug="dsu-one").one()
            self.assertEqual((agent.account_id, agent.name, agent.runs_on),
                             (self.dsu_id, "One", "ops_app_job"))
            self.assertEqual(agent.job_ref, "dsu_one_intake")
            version = db.query(self.Version).filter_by(agent_id=agent.id).one()
            self.assertEqual(version.status, "published")
            for key in ("1214563917695357", "1spLDSpy-0OJGB7X62LZaoi0BkSivvhYd9C8wGLqtsDg", "71625", "CHL-Meta"):
                self.assertIn(key, version.prompt)

    def test_dsu_report_robo_publishes_the_prompt_and_downloads_four_reports(self):
        from openpyxl import load_workbook
        from backend.services import mini_robos

        with self.sessions() as db:
            scheduler = SimpleNamespace(get_jobs=lambda: [])
            mini_robos.seed_agents(db, scheduler)
            mini_robos.seed_agents(db, scheduler)
            agent = db.query(self.Agent).filter_by(slug="dsu-reports").one()
            self.assertEqual(agent.account_id, self.dsu_id)
            self.assertIsNone(agent.schedule)
            version = db.query(self.Version).filter_by(agent_id=agent.id).one()
            self.assertEqual(version.status, "published")
            self.assertIn("CHL-GGL", version.prompt)
            self.assertIn("Report CHL-Meta leads and applications separately", version.prompt)

        path = ROOT + "/agents/dsu-reports/generate-reports"
        self.assertEqual(self.client.post(path, headers=self.auth("outside")).status_code, 404)
        period = {"rows": [{"course": "BCA", "leads": 1, "spend": 118, "cpl": 118}],
                  "total": {"leads": 1, "spend": 118, "cpl": 118}}
        finance = {"campus4_rows": [], "campus3_rows": [], "campus4_total": {"course": "Total", "spend": 0},
                   "campus3_total": {"course": "Total", "spend": 118}, "grand_total": {"course": "Grand Total", "spend": 118}}
        monthly = {"rows": [{"date": "2026-12-02", "invoice": "=1+1", "google_spend": 118}],
                   "grand_total": {"google_spend": 118}}
        with (
            patch("backend.routes.dsu_report.dsu_performance", return_value={"daily": period, "cumulative": period}),
            patch("backend.services.dsu_data.fetch_dsu_application_mis", return_value=finance),
            patch("backend.services.dsu_data.fetch_dsu_budget_mis", return_value=finance),
            patch("backend.services.dsu_data.fetch_dsu_monthly_summary", return_value=monthly),
            patch("backend.services.dsu_data.dsu_season_spend_end", return_value="2026-12-03"),
        ):
            response = self.client.post(path, headers=self.auth("view"))
        self.assertEqual(response.status_code, 200)
        workbook = load_workbook(BytesIO(response.content), read_only=True)
        self.assertEqual(workbook.sheetnames, ["Course Performance", "Applications", "Budget", "Monthly Summary"])
        self.assertTrue(any(row[:8] == ("BCA", 1, 0, 1, 118, 118, None, 118)
                            for row in workbook["Course Performance"].values))
        self.assertEqual([cell.data_type for row in workbook["Monthly Summary"] for cell in row
                          if cell.value == "=1+1"], ["s"])
        workbook.close()
        runs = self.client.get(ROOT + "/agents/dsu-reports/runs", headers=self.auth("view")).json()
        self.assertEqual(runs["runs"][0]["output_count"], 4)

    def test_admin_cannot_edit_robos_or_grant_the_tick(self):
        headers = self.auth("admin")
        self.assertEqual(self.client.get(AGENT, headers=headers).status_code, 200)
        for method, path, body in (
            ("PUT", "/profile", {"name": "Name"}), ("PUT", "/draft", {}),
            ("POST", "/publish", {}), ("POST", "/versions/1/rollback", {}),
            ("POST", "/pause", {"reason": "test"}), ("POST", "/resume", {"reason": "test"}),
            ("POST", "/run-now", None), ("POST", "/keys", None), ("DELETE", "/keys/1", None),
            ("PUT", "/alerts", {"alert_recipients": []}),
        ):
            with self.subTest(path=path):
                self.assertEqual(self.client.request(method, AGENT + path, headers=headers, json=body).status_code, 403)
        self.assertEqual(self.client.put(AGENT + "/draft", headers=self.auth(), json={}).status_code, 200)

        with self.sessions() as db:
            view_id = db.query(self.User).filter_by(email="view@example.test").one().id
        route = "/api/auth/users/" + str(view_id)
        with patch("backend.routes.auth.send_onboarding_email") as send:
            self.assertEqual(self.client.post("/api/auth/users", headers=headers, json={
                "email": "new-fixture@example.test", "full_name": "Fixture", "edit_mini_robos": True,
            }).status_code, 403)
            send.assert_not_called()
        for tick in (True, False):
            self.assertEqual(self.client.put(route, headers=headers, json={"edit_mini_robos": tick}).status_code, 403)
        self.assertEqual(self.client.put(route, headers=self.auth(), json={"edit_mini_robos": False}).status_code, 200)

    def test_alert_recipients_and_sender_retry_limit(self):
        from backend.db.mini_robos_models import RoboAlert

        self.assertEqual(self.client.put(AGENT + "/alerts", headers=self.auth("edit"),
                                        json={"alert_recipients": ["invalid"]}).status_code, 422)
        self.assertEqual(self.client.put(AGENT + "/alerts", headers=self.auth("edit"),
                                        json={"alert_recipients": ["15550100000", "10002@g.us"]}).status_code, 200)
        with self.sessions() as db:
            agent = db.query(self.Agent).filter_by(slug="managed").one()
            row = RoboAlert(agent_id=agent.id, kind="opened", text="Fixture alert", recipients=agent.alert_recipients)
            db.add(row)
            db.commit()
            alert_id = row.id
        path = ROOT + "/alerts"
        with patch.dict(os.environ, {"MINI_ROBOS_SENDER_KEY_HASH": ""}):
            self.assertEqual(self.client.get(path + "/pending").status_code, 503)
        fixture = "synthetic-reporter-input"
        with patch.dict(os.environ, {"MINI_ROBOS_SENDER_KEY_HASH": sha256(fixture.encode()).hexdigest()}):
            self.assertEqual(self.client.get(path + "/pending").status_code, 401)
            self.assertEqual(self.client.get(path + "/pending", headers={"X-Robo-Sender-Key": "wrong"}).status_code, 401)
            headers = {"X-Robo-Sender-Key": fixture}
            result = path + f"/{alert_id}/result"
            self.assertEqual(self.client.post(result, json={"status": "sent"}).status_code, 401)
            self.assertEqual(self.client.get(path + "/pending", headers=headers).json()["alerts"][0]["id"], alert_id)
            for attempt in range(1, 4):
                response = self.client.post(result, headers=headers, json={"status": "failed", "error": "Bridge timeout"})
                self.assertEqual(response.json(), {"status": "failed" if attempt == 3 else "pending", "attempts": attempt})
            self.assertEqual(self.client.get(path + "/pending", headers=headers).json()["alerts"], [])
            self.assertEqual(self.client.post(result, headers=headers, json={"status": "sent"}).json()["attempts"], 3)
        with self.sessions() as db:
            db.query(RoboAlert).delete()
            db.commit()

    def test_heartbeat_key_revocation_size_and_idempotent_finish(self):
        endpoint = ROOT + "/heartbeat"
        finish = {"event": "finish", "status": "succeeded", "output_count": 1}
        self.assertEqual(self.client.post(endpoint, json=finish, headers={"X-Robo-Key": "a" * 43}).status_code, 401)
        key_id, headers = self.key()
        self.assertEqual(self.client.post(endpoint, content=b"x" * 8193, headers=headers).status_code, 413)
        self.assertEqual(self.client.post(endpoint, content=iter([b"x" * 4096, b"x" * 4097]), headers=headers).status_code, 413)
        start = self.client.post(endpoint, json={"event": "start"}, headers=headers)
        self.assertEqual(start.status_code, 200)
        run_id = start.json()["run_id"]
        for _ in range(2):
            response = self.client.post(endpoint, json=finish | {"run_id": run_id, "message": headers["X-Robo-Key"] + "x" * 2100},
                                        headers=headers)
            self.assertEqual(response.status_code, 200)
        with self.sessions() as db:
            [run] = db.query(self.Run).all()
            self.assertEqual(run.output_count, 1)
            self.assertEqual(len(run.message), 2000)
            self.assertTrue(run.message.startswith("[redacted]"))
            self.assertFalse(db.get(self.Key, key_id).key_hash == headers["X-Robo-Key"])
        self.assertNotIn("key", self.client.get(AGENT + "/keys", headers=self.auth("edit")).json()["keys"][0])
        self.assertEqual(self.client.delete(AGENT + f"/keys/{key_id}", headers=self.auth("edit")).status_code, 200)
        self.assertEqual(self.client.post(endpoint, json=finish, headers=headers).status_code, 401)

    def test_config_requires_a_matching_reporter_key_and_live_sync(self):
        _, headers = self.key()
        self.assertEqual(self.client.get(AGENT + "/config", headers=self.auth()).status_code, 401)
        self.assertEqual(self.client.get(AGENT + "/config", headers=headers).status_code, 404)
        self.assertEqual(self.client.get(ROOT + "/agents/internal/config", headers=headers).status_code, 401)
        update = self.client.put(AGENT + "/profile", headers=self.auth("edit"), json={"name": "Managed", "live_sync": True})
        self.assertEqual(update.status_code, 200)
        draft = self.client.put(AGENT + "/draft", headers=self.auth("edit"), json={"rules": ["New draft"]})
        self.assertEqual(draft.status_code, 200)
        response = self.client.get(AGENT + "/config", headers=headers)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["rules"], ["Observe the slot."])
        self.assertEqual(response.headers["cache-control"], "no-store")
        with patch("backend.routes.mini_robos.REPORTS_PER_HOUR", 1):
            self.assertEqual(self.client.get(AGENT + "/config", headers=headers).status_code, 429)

    def test_recipient_change_confirmation_and_rollback_create_new_version(self):
        headers = self.auth("edit")
        draft = {"prompt": "Updated prompt", "recipients": ["Team A"]}
        self.assertEqual(self.client.put(AGENT + "/draft", headers=headers, json=draft).status_code, 200)
        self.assertEqual(self.client.put(AGENT + "/draft", headers=headers, json=draft).status_code, 200)
        response = self.client.post(AGENT + "/publish", headers=headers, json={})
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["detail"]["to"], ["Team A"])
        stale = {"confirm_recipients": True, "recipient_diff": {"from": [], "to": ["Team B"]}}
        self.assertEqual(self.client.post(AGENT + "/publish", headers=headers, json=stale).status_code, 409)
        response = self.client.post(AGENT + "/publish", headers=headers, json={"confirm_recipients": True})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["version"], 2)
        route = AGENT + "/versions/1/rollback"
        self.assertEqual(self.client.post(route, headers=headers, json={}).status_code, 409)
        response = self.client.post(route, headers=headers, json={"confirm_recipients": True})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["version"], 3)
        versions = self.client.get(AGENT + "/versions", headers=headers).json()["versions"]
        self.assertEqual([row["version"] for row in versions], [3, 2, 1])
        self.assertEqual(versions[0]["rules"], versions[2]["rules"])
        self.assertEqual(versions[1]["recipients"], ["Team A"])

    def test_pause_resume_and_run_now_only_dispatch_registered_job(self):
        headers = self.auth("edit")
        self.assertEqual(self.client.post(AGENT + "/pause", headers=headers, json={"reason": " "}).status_code, 422)
        self.assertEqual(self.client.post(AGENT + "/run-now", headers=headers).status_code, 400)
        self.assertEqual(self.client.post(AGENT + "/pause", headers=headers, json={"reason": "Maintenance"}).status_code, 200)
        self.assertEqual(self.client.get(AGENT, headers=headers).json()["status"], "paused")
        self.assertEqual(self.client.post(AGENT + "/resume", headers=headers, json={"reason": "Done"}).status_code, 200)
        with self.sessions() as db:
            agent = db.query(self.Agent).filter_by(slug="managed").one()
            agent.runs_on = "ops_app_job"
            agent.job_ref = "synthetic"
            db.commit()
        runner = Mock(running=True)
        with patch("backend.services.mini_robos.get_job", return_value=(runner, SimpleNamespace(id="synthetic"))):
            self.assertEqual(self.client.post(AGENT + "/run-now", headers=headers).status_code, 200)
        runner.modify_job.assert_called_once()
        self.assertEqual(runner.modify_job.call_args.args, ("synthetic",))
        audit = self.client.get(AGENT + "/audit", headers=self.auth("view")).json()["audit"]
        self.assertEqual([row["action"] for row in audit], ["run_now", "resume", "pause"])
