"""Managed lists (DEC-60, ADR-030): staff types and grade codes.

Here rather than in ``fw.modules.lookups`` because Settings also shows values in use on employees,
job items and revision lines, which live in higher modules. Dropdowns get the active values only.
Staff types are added and deactivated by Admin; grade codes come only from active salary revisions.
"""

from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from fw.core.clock import site_countries, site_today
from fw.core.db import get_db
from fw.core.errors import AppError
from fw.modules.identity import User, get_current_user, require_role
from fw.modules.jobs import JobsService
from fw.modules.lookups import (
    DesignationGrades,
    DesignationRolesUpdate,
    GradeLevelUpdate,
    LookupFilterOption,
    LookupService,
    LookupValueCreate,
    LookupValueRead,
    LookupValueUpdate,
    LookupValueUsage,
)
from fw.modules.org import OrgService
from fw.modules.payroll import PayrollService
from fw.modules.settings import SettingsService
from fw.rules.lookups import GRADE_CODE, STAFF_GRADE_DESCRIPTION, sort_values, value_key

router = APIRouter(tags=["lookups"])


async def _in_use(session: AsyncSession, list_key: str) -> list[str]:
    if list_key == GRADE_CODE:
        return await PayrollService.list_grade_codes(session)
    return await OrgService.get_unique_staff_grades(session) + (
        await JobsService.get_unique_staff_grades(session)
    )


async def lookup_options(session: AsyncSession, list_key: str) -> list[str]:
    """Dropdown values: the active list plus any value in use that is not in the list at all."""
    rows = await LookupService.list_values(session, list_key, include_inactive=True)
    known = {r.value_key for r in rows}
    values = [r.value for r in rows if r.is_active]
    for v in await _in_use(session, list_key):
        if value_key(v) not in known:
            known.add(value_key(v))
            values.append(v)
    return sort_values(list_key, values)


@router.get("/lookups/grade_code/for-designation", response_model=DesignationGrades)
async def grades_for_designation(
    designation: str | None = Query(None, description="A staff grade description"),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db, scope="function"),
) -> DesignationGrades:
    """The active grade codes to offer for a designation (client feedback, 22 Dec 2026): its
    grade level and the adjacent ones, e.g. Team Leader -> G3 offers G2, G3 and G4. A designation
    with no level (or none given) offers every active grade."""
    level, codes = await LookupService.grades_for_designation(session, designation)
    return DesignationGrades(
        designation=designation, grade_level=level, grade_codes=codes, filtered=level is not None
    )


@router.put(
    "/lookups/staff_grade_description/{value_id}/grade-level", response_model=LookupValueRead
)
async def set_designation_grade_level(
    value_id: UUID,
    payload: GradeLevelUpdate,
    current_user: User = Depends(require_role("ADMIN")),
    session: AsyncSession = Depends(get_db, scope="function"),
) -> LookupValueRead:
    """Map a designation to a grade level, or clear it (Admin, Settings > Managed Lists).
    422 ``UNKNOWN_GRADE_LEVEL`` when no active grade code has that level."""
    row = await LookupService.set_grade_level(
        session,
        value_id,
        payload.grade_level,
        payload.version,
        actor_user_id=current_user.id,
        actor_role=current_user.role,
    )
    return LookupValueRead.model_validate(row)


@router.put("/lookups/staff_grade_description/{value_id}/roles", response_model=LookupValueRead)
async def set_designation_roles(
    value_id: UUID,
    payload: DesignationRolesUpdate,
    current_user: User = Depends(require_role("ADMIN")),
    session: AsyncSession = Depends(get_db, scope="function"),
) -> LookupValueRead:
    """Set the roles a designation fits, or [] for every role (Admin, Settings > Managed Lists;
    owner, 2 Jan 2027). The new-employee form lists a designation only for its roles, and the API
    and the import refuse other pairs. 422 ``INVALID_ROLE`` for an unknown role."""
    row = await LookupService.set_roles(
        session,
        value_id,
        payload.roles,
        payload.version,
        actor_user_id=current_user.id,
        actor_role=current_user.role,
    )
    return LookupValueRead.model_validate(row)


@router.get("/lookups/{list_key}", response_model=list[LookupValueRead])
async def list_lookup_values(
    list_key: str,
    include_inactive: bool = Query(False),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db, scope="function"),
) -> list[LookupValueRead]:
    """Values of a managed list (any signed-in role; codes and names only, no money).

    Default (dropdowns): the active values. ``include_inactive`` (Settings > Managed Lists): every
    value, plus values in use that are not in the list, with ``id`` null and source ``IN_USE``.
    """
    rows = await LookupService.list_values(session, list_key, include_inactive=True)
    if not include_inactive:
        return [LookupValueRead.model_validate(r) for r in rows if r.is_active]
    out = [LookupValueRead.model_validate(r) for r in rows]
    known = {r.value_key for r in rows}
    extra = [v for v in await _in_use(session, list_key) if value_key(v) not in known]
    for v in sort_values(list_key, {value_key(v): v for v in extra}.values()):
        out.append(LookupValueRead(id=None, value=v, is_active=True, source="IN_USE"))
    order = {v: i for i, v in enumerate(sort_values(list_key, [o.value for o in out]))}
    return sorted(out, key=lambda o: order[o.value])


@router.get("/lookups/{list_key}/filter-options", response_model=list[LookupFilterOption])
async def lookup_filter_options(
    list_key: str,
    source: Literal["employees", "job_items"] = Query(...),
    worksite_id: UUID | None = Query(None, description="job_items: one worksite's items"),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db, scope="function"),
) -> list[LookupFilterOption]:
    """Options for a filter (owner, 1 Dec 2026): the distinct values present in the data being
    filtered, each flagged ``retired`` when the list has it deactivated. Create and edit dropdowns
    use ``GET /lookups/{list_key}`` (active values) instead."""
    rows = await LookupService.list_values(session, list_key, include_inactive=True)
    active = {r.value_key for r in rows if r.is_active}
    retired = {r.value_key for r in rows if not r.is_active} - active
    if source == "employees":
        counts = await OrgService.employee_value_counts(session, list_key, active_only=False)
    else:
        counts = await JobsService.item_value_counts(
            session, list_key, active_only=False, worksite_id=worksite_id
        )
    return [
        LookupFilterOption(value=v, retired=value_key(v) in retired)
        for v in sort_values(list_key, list(counts))
    ]


@router.get("/lookups/{list_key}/{value_id}/usage", response_model=LookupValueUsage)
async def lookup_value_usage(
    list_key: str,
    value_id: UUID,
    current_user: User = Depends(require_role("ADMIN")),
    session: AsyncSession = Depends(get_db, scope="function"),
) -> LookupValueUsage:
    """What uses a value (Admin, shown in the deactivate confirm): active employees, active job
    items on active worksites, and the countries whose budget-only roles list it."""
    rows = await LookupService.list_values(session, list_key, include_inactive=True)
    row = next((r for r in rows if r.id == value_id), None)
    if row is None:
        raise AppError(code="NOT_FOUND", message="Value not found.", status_code=404)
    key = row.value_key
    emp = await OrgService.employee_value_counts(session, list_key, active_only=True)
    items = await JobsService.item_value_counts(session, list_key, active_only=True)
    budget: list[str] = []
    if list_key == STAFF_GRADE_DESCRIPTION:
        for country in site_countries():
            raw = await SettingsService.get_setting(
                session,
                "budget_only_staff_types",
                country=country,
                as_of=site_today(country),
                default=[],
            )
            if isinstance(raw, list) and any(value_key(str(x)) == key for x in raw):
                budget.append(country)
    return LookupValueUsage(
        value=row.value,
        employees=sum(n for v, n in emp.items() if value_key(v) == key),
        job_items=sum(n for v, n in items.items() if value_key(v) == key),
        budget_only_countries=budget,
        is_last_active=row.is_active and sum(1 for r in rows if r.is_active) <= 1,
    )


@router.post(
    "/lookups/{list_key}",
    response_model=LookupValueRead,
    status_code=status.HTTP_201_CREATED,
)
async def add_lookup_value(
    list_key: str,
    payload: LookupValueCreate,
    current_user: User = Depends(require_role("ADMIN")),
    session: AsyncSession = Depends(get_db, scope="function"),
) -> LookupValueRead:
    """Add a staff type (Admin, Settings > Managed Lists). Duplicates are refused; near matches
    need ``confirm_near_match``. Grade codes are refused (422 ``GRADE_FROM_REVISION_ONLY``)."""
    row = await LookupService.add_value(
        session,
        list_key,
        payload.value,
        payload.confirm_near_match,
        actor_user_id=current_user.id,
        actor_role=current_user.role,
    )
    return LookupValueRead.model_validate(row)


@router.patch("/lookups/{list_key}/{value_id}", response_model=LookupValueRead)
async def update_lookup_value(
    list_key: str,
    value_id: UUID,
    payload: LookupValueUpdate,
    current_user: User = Depends(require_role("ADMIN")),
    session: AsyncSession = Depends(get_db, scope="function"),
) -> LookupValueRead:
    """Deactivate or reactivate a staff type (Admin). Never deleted; records keep theirs.

    Grade codes are refused: they follow the active salary revisions."""
    row = await LookupService.set_active(
        session,
        list_key,
        value_id,
        payload.is_active,
        payload.version,
        actor_user_id=current_user.id,
        actor_role=current_user.role,
    )
    return LookupValueRead.model_validate(row)
