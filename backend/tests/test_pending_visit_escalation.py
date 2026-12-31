"""One escalation rule for pending visits (client feedback, 22 Dec 2026).

- "3+ days escalated only" showed visits under 3 days: the API ignored the web's filter.
- Visits pending 3 to 6 days weren't marked escalated, and the list, the dashboard count and the
  report each had their own rule (UTC date or the site's, >= or > 3, the setting or a fixed 3).

Now `VisitEscalation` is the rule everywhere: OPEN and at least `pending_visit_escalation_days`
(3) past the due date, in the worksite's country date.
"""

from datetime import timedelta
from decimal import Decimal

import pytest
from httpx import ASGITransport, AsyncClient

from fw.core.clock import site_today
from fw.core.db import async_session_factory
from fw.main import create_app
from fw.modules.attendance.models import PendingVisit
from fw.modules.jobs.models import WorksiteSupervisor
from fw.modules.scheduling.models import ScheduledWork
from tests.test_batch6_features import db_required
from tests.test_dec57_scope import _person, _site

pytestmark = [db_required, pytest.mark.asyncio]

# Age in days -> status. With the default 3 days, the OPEN ones aged 3 or more are escalated.
VISITS = [(0, "OPEN"), (2, "OPEN"), (3, "OPEN"), (5, "OPEN"), (6, "OPEN"), (10, "OPEN")]
VISITS += [(11, "EXPLAINED")]
ESCALATED_AGES = [3, 5, 6, 10]  # newest due date first (youngest), as the list sorts


async def test_one_escalation_rule_for_list_filter_dashboard_and_report() -> None:
    today = site_today("AE")
    async with async_session_factory() as session:
        sup, sup_token = await _person(session, "SUPERVISOR", "Esc Sup")
        worker, _ = await _person(session, "WORKER", "Esc Worker")
        site, item = await _site(session, "Esc Site")
        session.add(WorksiteSupervisor(worksite_id=site.id, supervisor_id=sup.id))
        for age, status in VISITS:
            sw = ScheduledWork(
                work_date=today - timedelta(days=age),
                employee_id=worker.id,
                job_item_id=item.id,
                worksite_id=site.id,
                assigned_hours=Decimal("8.00"),
                status="ACTIVE",
            )
            session.add(sw)
            await session.flush()
            session.add(
                PendingVisit(
                    scheduled_work_id=sw.id,
                    worksite_id=site.id,
                    employee_id=worker.id,
                    due_date=sw.work_date,
                    detected_on=sw.work_date,
                    status=status,
                )
            )
        await session.commit()

    auth = {"Authorization": f"Bearer {sup_token}"}
    async with AsyncClient(transport=ASGITransport(app=create_app()), base_url="http://test") as c:
        everything = (await c.get("/api/v1/pending-visits", headers=auth)).json()
        assert everything["escalation_days"] == 3
        assert len(everything["items"]) == len(VISITS)
        marked = sorted(i["age_days"] for i in everything["items"] if i["is_escalated"])
        assert marked == sorted(ESCALATED_AGES), everything["items"]
        assert everything["escalated_count"] == len(ESCALATED_AGES)

        # The web's "3+ days escalated only" filter.
        res = await c.get("/api/v1/pending-visits", headers=auth, params={"escalated_only": True})
        assert res.status_code == 200, res.text
        only = res.json()
        assert [i["age_days"] for i in only["items"]] == ESCALATED_AGES
        assert all(i["is_escalated"] and i["status"] == "OPEN" for i in only["items"])

        summary = (await c.get("/api/v1/dashboard/summary", headers=auth)).json()
        assert summary["pending_visits_escalated_count"] == len(ESCALATED_AGES)

        report = await c.get(
            "/api/v1/reports/pending-visits",
            headers=auth,
            params={"worksite_id": str(site.id), "page_size": 100},
        )
        assert report.status_code == 200, report.text
        rows = report.json()["data"]
        assert len(rows) == len(VISITS)
        escalated_rows = sorted(r["age_days"] for r in rows if r["is_escalated"] == "YES")
        assert escalated_rows == sorted(ESCALATED_AGES), rows
