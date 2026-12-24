import unittest
from backend.services.mantri_new_lead import messages, observe


class MantriTest(unittest.TestCase):
    def test_delay(self):
        old = ["Existing","123","old@example.com","","","l:1"]
        new = ["Example","p:+91123","new@example.com","","","l:2"]
        state = observe(None, messages([old]), 1)
        self.assertEqual(list(state.values()),[0])
        self.assertEqual(observe(state,messages([old,new[:2]]),3),state)
        rows = messages([old,new,new])
        self.assertEqual(list(rows.values())[1],"Name: Example\nMobile number: +91123\nEmail Id: new@example.com")
        updated = observe(state, rows, 10)
        self.assertEqual(list(updated.values()),[0,310])
        self.assertEqual(observe(updated,messages([new,old]),50),updated)

    def test_delivery(self):
        from unittest.mock import patch
        from datetime import timedelta
        from sqlalchemy import create_engine
        from sqlalchemy.orm import Session
        from backend.services import mantri_new_lead as m
        from backend.db.models import Account
        engine = create_engine("sqlite://")
        for model in (m.RoboAgent, m.RoboAgentVersion, m.RoboRun):
            model.__table__.create(engine)
        with Session(engine) as db:
            a = m.RoboAgent(slug=m.SLUG, name="Mantri", type="lead_routing", runs_on="windows_task")
            db.add(a)
            db.flush()
            db.add(m.RoboAgentVersion(agent_id=a.id,version=1,prompt="old",status="published",author="system"))
            m.install(db,a)
            m.install(db,a)
            db.commit()
            self.assertEqual(db.query(m.RoboAgentVersion).filter_by(status="published").one().prompt,m.PROMPT)
            now = m.utcnow()
            rows = [["New","p:+91123","new@example.com","","","l:2"]]
            db.add(m.Watch(id=1, entries=m.observe({},m.messages(rows),now.timestamp())))
            db.commit()
            with patch.object(m,"read_rows",return_value=rows), patch.object(m,"utcnow") as clock:
                clock.return_value=now+timedelta(seconds=299)
                self.assertEqual(m.poll(db,a,[],False)["rows"],[])
                clock.return_value=now+timedelta(seconds=300)
                item, = m.poll(db,a,[],False)["rows"]
                self.assertEqual(m.poll(db,a,[item["id"]],False)["rows"],[])
                self.assertEqual(m.poll(db,a,[],False)["pending"],0)

    def test_midnight(self):
        a = ["A","123","a@example.com","","","1","2026-12-19T18:29:59Z"]
        b = ["B","123","b@example.com","","","2","2026-12-19T18:30:00Z"]
        c = ["C","123","c@example.com","","","3","2026-12-20T08:00:00+05:30"]
        result = list(messages([c,b,a,b],numbered=True).values())
        self.assertEqual([x["number"] for x in result],[2,1,1])
        self.assertEqual([x["day"] for x in result],["2026-12-20","2026-12-20","2026-12-19"])
