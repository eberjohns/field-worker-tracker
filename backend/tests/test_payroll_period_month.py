"""One payroll run per calendar month and country (DEC-79, owner 9 Dec 2026; audit 2026-12-09 H1).

The server refuses any other period and a second run for a month unless the earlier one was
cancelled; a draft can be re-run (replaced) or cancelled, an approved run is final."""

from datetime import date

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from fw.main import app
from fw.modules.payroll.models import PayrollRun
from fw.modules.payroll.repository import PayrollRepository
from fw.rules.payroll import is_calendar_month, month_bounds, periods_overlap
from tests.test_payroll_api import _cleanup_period, _create_test_user

COUNTRY = "SA"
OCT = (date(2031, 10, 1), date(2031, 10, 31))
NOV = (date(2031, 11, 1), date(2031, 11, 30))
SHIFTED = (date(2031, 10, 31), date(2031, 11, 29))  # what the old dialog prefilled east of UTC


def _body(period: tuple[date, date]) -> dict[str, str]:
    return {"period_start": str(period[0]), "period_end": str(period[1]), "country": COUNTRY}


async def _cleanup(session: AsyncSession) -> None:
    for period in (OCT, NOV, SHIFTED):
        await _cleanup_period(session, *period, country=COUNTRY)


def test_period_rules() -> None:
    assert month_bounds(2032, 2) == (date(2032, 2, 1), date(2032, 2, 29))
    assert month_bounds(2031, 2) == (date(2031, 2, 1), date(2031, 2, 28))
    assert is_calendar_month(*OCT)
    assert is_calendar_month(*NOV)
    assert not is_calendar_month(*SHIFTED)
    assert not is_calendar_month(date(2031, 10, 1), date(2031, 10, 30))
    assert not is_calendar_month(date(2031, 10, 1), date(2031, 11, 30))
    assert periods_overlap(*OCT, *SHIFTED)
    assert periods_overlap(*NOV, *SHIFTED)
    assert not periods_overlap(*OCT, *NOV)


@pytest.mark.asyncio
async def test_only_whole_months_and_one_run_per_month(db_session: AsyncSession) -> None:
    session = db_session
    await _cleanup(session)
    _, token = await _create_test_user(session, None, "ADMIN")
    h = {"Authorization": f"Bearer {token}"}
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
            # Not a calendar month: refused at once, also by the background job route.
            for url in ("/api/v1/payroll/runs", "/api/v1/payroll/runs/jobs"):
                r = await c.post(url, headers=h, json=_body(SHIFTED))
                assert r.status_code == 422, r.text
                assert r.json()["code"] == "PAYROLL_PERIOD_NOT_MONTH"

            # A month: a draft; generating it again re-runs it (run 2 replaces run 1).
            r1 = await c.post("/api/v1/payroll/runs", headers=h, json=_body(OCT))
            assert r1.status_code == 201, r1.text
            r2 = await c.post("/api/v1/payroll/runs", headers=h, json=_body(OCT))
            assert r2.status_code == 201, r2.text
            assert r2.json()["run_no"] == 2
            runs = (
                (
                    await session.execute(
                        select(PayrollRun).where(
                            PayrollRun.period_start == OCT[0], PayrollRun.country == COUNTRY
                        )
                    )
                )
                .scalars()
                .all()
            )
            assert [(r.run_no, r.status) for r in runs] == [(2, "DRAFT")]

            # Cancel it: kept as CANCELLED; the month can be generated again (run 3).
            run_id = r2.json()["id"]
            cancelled = await c.post(
                f"/api/v1/payroll/runs/{run_id}/cancel", headers=h, json={"reason": "Wrong data"}
            )
            assert cancelled.status_code == 200, cancelled.text
            assert cancelled.json()["status"] == "CANCELLED"
            assert await PayrollRepository.get_latest_run_for_period(session, *OCT, COUNTRY) is None
            denied = await c.post(f"/api/v1/payroll/runs/{run_id}/approve", headers=h)
            assert denied.status_code == 409
            assert denied.json()["code"] == "PAYROLL_RUN_CANCELLED"
            r3 = await c.post("/api/v1/payroll/runs", headers=h, json=_body(OCT))
            assert r3.status_code == 201, r3.text
            assert r3.json()["run_no"] == 3
            listed = await c.get("/api/v1/payroll/runs", headers=h, params={"country": COUNTRY})
            mine = {
                r["run_no"]: r["status"] for r in listed.json() if r["period_start"] == str(OCT[0])
            }
            assert mine == {2: "CANCELLED", 3: "DRAFT"}

            # Approved: final. No second run for the month, and it can't be cancelled.
            ok = await c.post(f"/api/v1/payroll/runs/{r3.json()['id']}/approve", headers=h)
            assert ok.status_code == 200, ok.text
            again = await c.post("/api/v1/payroll/runs", headers=h, json=_body(OCT))
            assert again.status_code == 409
            assert again.json()["code"] == "PAYROLL_ALREADY_APPROVED"
            no_cancel = await c.post(f"/api/v1/payroll/runs/{r3.json()['id']}/cancel", headers=h)
            assert no_cancel.status_code == 409
    finally:
        await _cleanup(session)


@pytest.mark.asyncio
async def test_an_older_odd_period_draft_blocks_until_cancelled(db_session: AsyncSession) -> None:
    """A draft saved before DEC-79 for 31 Oct - 29 Nov: it can't be approved, it blocks both
    months it touches, and cancelling it frees them."""
    session = db_session
    await _cleanup(session)
    _, token = await _create_test_user(session, None, "ADMIN")
    h = {"Authorization": f"Bearer {token}"}
    legacy = PayrollRun(
        period_start=SHIFTED[0], period_end=SHIFTED[1], country=COUNTRY, status="DRAFT", run_no=1
    )
    session.add(legacy)
    await session.commit()
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
            no = await c.post(f"/api/v1/payroll/runs/{legacy.id}/approve", headers=h)
            assert no.status_code == 422
            assert no.json()["code"] == "PAYROLL_PERIOD_NOT_MONTH"
            for period in (OCT, NOV):
                clash = await c.post("/api/v1/payroll/runs", headers=h, json=_body(period))
                assert clash.status_code == 409, clash.text
                assert clash.json()["code"] == "PAYROLL_PERIOD_OVERLAP"
                assert "Cancel that draft first" in clash.json()["detail"]

            assert (
                await c.post(f"/api/v1/payroll/runs/{legacy.id}/cancel", headers=h)
            ).status_code == 200
            nov = await c.post("/api/v1/payroll/runs", headers=h, json=_body(NOV))
            assert nov.status_code == 201, nov.text
    finally:
        await _cleanup(session)


@pytest.mark.asyncio
async def test_approval_refuses_an_overlap_with_an_approved_run(db_session: AsyncSession) -> None:
    """An approved odd-period run (from before DEC-79) overlapping October: October's draft can't
    be approved, so the shared day is never paid twice."""
    session = db_session
    await _cleanup(session)
    _, token = await _create_test_user(session, None, "ADMIN")
    h = {"Authorization": f"Bearer {token}"}
    draft = PayrollRun(period_start=OCT[0], period_end=OCT[1], country=COUNTRY, status="DRAFT")
    approved = PayrollRun(
        period_start=SHIFTED[0], period_end=SHIFTED[1], country=COUNTRY, status="APPROVED"
    )
    session.add_all([draft, approved])
    await session.commit()
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
            r = await c.post(f"/api/v1/payroll/runs/{draft.id}/approve", headers=h)
            assert r.status_code == 409, r.text
            assert r.json()["code"] == "PAYROLL_PERIOD_OVERLAP"
            # And a new November draft is refused while the approved run covers part of it.
            nov = await c.post("/api/v1/payroll/runs", headers=h, json=_body(NOV))
            assert nov.status_code == 409
            assert nov.json()["code"] == "PAYROLL_PERIOD_OVERLAP"
    finally:
        await _cleanup(session)
