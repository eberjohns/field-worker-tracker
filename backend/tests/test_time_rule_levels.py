"""The shared time-rule resolver (DEC-71, owner 2 Dec 2026): levels, precedence, mixed days and
the crew break. Pure tests of ``fw.rules.time_rules.resolve_day_schedule``."""

from datetime import date, time
from uuid import UUID, uuid4

from fw.rules.time_rules import (
    BREAK_FROM_DEFAULT,
    BREAK_FROM_SALARY,
    BREAK_FROM_TIME_RULE,
    DefaultTimes,
    TimeRuleDefinition,
    TimeRuleLevel,
    WorkerContext,
    is_default_rule,
    missing_default_fields,
    planned_sources,
    resolve_day_schedule,
    rule_level,
)

DAY = date(2026, 7, 7)
DEFAULTS = DefaultTimes(
    accommodation_start=time(5, 0),
    first_site_start=time(6, 0),
    break_minutes=30,
    last_site_end=time(15, 30),
    accommodation_end=time(17, 0),
)
EMP = uuid4()
SITE_A, SITE_B, SITE_C = uuid4(), uuid4(), uuid4()


def _worker(**kw) -> WorkerContext:
    return WorkerContext(employee_id=kw.pop("employee_id", EMP), country="AE", **kw)


def _rule(name: str, scope: str = "COMPANY", **kw) -> TimeRuleDefinition:
    base = {"id": uuid4(), "name": name, "country": "AE", "scope_type": scope}
    base.setdefault("start_date", date(2026, 1, 1))
    base.update(kw)
    return TimeRuleDefinition(**base)


DEFAULT_RULE = _rule(
    "Standard day",
    accommodation_start=time(5, 30),
    first_site_start=time(6, 30),
    break_minutes=60,
    last_site_end=time(16, 0),
    accommodation_end=time(17, 0),
)
SEASON = _rule(
    "Summer",
    start_date=date(2026, 6, 15),
    end_date=date(2026, 9, 15),
    first_site_start=time(6, 0),
    break_minutes=150,
)


def _sites(*s: UUID) -> frozenset[UUID]:
    return frozenset(s)


def _resolve(rules, sites=(SITE_A,), crew_break=None, **worker):
    return resolve_day_schedule(rules, _worker(**worker), DAY, list(sites), DEFAULTS, crew_break)


# --- levels ------------------------------------------------------------------------------------


def test_levels_from_scope_and_end_date() -> None:
    assert rule_level("COMPANY", None) == TimeRuleLevel.COMPANY_DEFAULT
    assert rule_level("COMPANY", date(2026, 9, 1)) == TimeRuleLevel.COMPANY_SEASON
    assert rule_level("WORKSITES", None) == TimeRuleLevel.WORKSITES
    assert rule_level("DRIVERS", None) == TimeRuleLevel.DRIVERS
    assert rule_level("EMPLOYEE", date(2026, 9, 1)) == TimeRuleLevel.EMPLOYEE
    assert rule_level("TEAM", None) is None  # removed
    assert is_default_rule("COMPANY", None) and not is_default_rule("COMPANY", date(2026, 9, 1))
    assert missing_default_fields(_rule("Bare", break_minutes=30)) == [
        "accommodation_start",
        "first_site_start",
        "last_site_end",
        "accommodation_end",
    ]
    assert missing_default_fields(SEASON) == []  # a season may set only some fields
    assert missing_default_fields(DEFAULT_RULE) == []


def test_client_example_and_no_accommodation() -> None:
    rule = _rule(
        "Company Standard",
        accommodation_start=time(5, 0),
        first_site_start=time(6, 0),
        break_minutes=30,
        last_site_end=time(15, 30),
        accommodation_end=time(17, 0),
    )
    s = _resolve([rule])
    assert (s.planned_total_minutes, s.planned_worked_minutes) == (720, 540)
    assert s.winning_rule_id == rule.id
    s = _resolve([rule], has_accommodation=False)
    assert (s.planned_total_minutes, s.planned_worked_minutes) == (570, 540)


def test_precedence_across_all_five_levels() -> None:
    """Employee > Drivers > Worksites > Company season > Company default; each level sets only
    the fields it fills and inherits the rest."""
    site_rule = _rule(
        "Site A hours", "WORKSITES", worksite_ids=_sites(SITE_A), last_site_end=time(15, 0)
    )
    drivers = _rule("Drivers", "DRIVERS", accommodation_start=time(4, 45))
    person = _rule("Personal", "EMPLOYEE", scope_employee_id=EMP, accommodation_end=time(18, 0))
    rules = [DEFAULT_RULE, SEASON, site_rule, drivers, person]

    s = _resolve(rules, is_driver=True)
    src = {k: v.rule_name for k, v in s.winning_sources.items()}
    assert s.accommodation_end == time(18, 0) and src["accommodation_end"] == "Personal"
    assert s.accommodation_start == time(4, 45) and src["accommodation_start"] == "Drivers"
    assert s.last_site_end == time(15, 0) and src["last_site_end"] == "Site A hours"
    assert s.first_site_start == time(6, 0) and src["first_site_start"] == "Summer"
    assert s.break_minutes == 150 and src["break_minutes"] == "Summer"
    assert s.winning_rule_id == person.id

    # Not a driver: the drivers rule is excluded; the default fills accommodation start.
    s = _resolve(rules)
    assert s.accommodation_start == time(5, 30)
    assert s.winning_sources["accommodation_start"].level == TimeRuleLevel.COMPANY_DEFAULT
    # Another employee: the personal rule doesn't apply.
    s = _resolve(rules, employee_id=uuid4())
    assert s.accommodation_end == time(17, 0)
    # A site the worksite rule doesn't cover: the season and the default only.
    s = _resolve(rules, sites=(SITE_B,))
    assert s.last_site_end == time(16, 0)
    # Outside the season: the default.
    s = resolve_day_schedule(rules, _worker(), date(2026, 10, 1), [SITE_A], DEFAULTS)
    assert (s.first_site_start, s.break_minutes) == (time(6, 30), 60)


def test_within_a_level_the_later_start_wins() -> None:
    old = _rule("Site old", "WORKSITES", worksite_ids=_sites(SITE_A), first_site_start=time(7, 0))
    new = _rule(
        "Site new",
        "WORKSITES",
        worksite_ids=_sites(SITE_A),
        start_date=date(2026, 7, 1),
        first_site_start=time(7, 30),
    )
    assert _resolve([DEFAULT_RULE, old, new]).first_site_start == time(7, 30)


def test_points_no_rule_sets_come_from_the_default_settings() -> None:
    s = _resolve([_rule("Season only", end_date=date(2026, 12, 31), last_site_end=time(14, 0))])
    assert s.first_site_start == DEFAULTS.first_site_start
    assert s.winning_sources["first_site_start"].scope_type == "DEFAULT"
    assert s.break_minutes == 30 and s.break_source == BREAK_FROM_DEFAULT


# --- mixed day ---------------------------------------------------------------------------------


def test_mixed_day_starts_from_first_site_ends_from_last_longest_break() -> None:
    a = _rule(
        "Outdoor",
        "WORKSITES",
        worksite_ids=_sites(SITE_A),
        accommodation_start=time(4, 30),
        first_site_start=time(5, 30),
        break_minutes=120,
        last_site_end=time(14, 0),
        accommodation_end=time(15, 0),
    )
    b = _rule(
        "Indoor",
        "WORKSITES",
        worksite_ids=_sites(SITE_B),
        accommodation_start=time(6, 0),
        first_site_start=time(7, 0),
        break_minutes=45,
        last_site_end=time(17, 0),
        accommodation_end=time(18, 0),
    )
    s = _resolve([DEFAULT_RULE, a, b], sites=(SITE_A, SITE_C, SITE_B))
    assert (s.accommodation_start, s.first_site_start) == (time(4, 30), time(5, 30))
    assert (s.last_site_end, s.accommodation_end) == (time(17, 0), time(18, 0))
    assert s.break_minutes == 120 and s.winning_sources["break_minutes"].rule_name == "Outdoor"
    assert s.winning_sources["first_site_start"].worksite_id == SITE_A
    assert s.winning_sources["last_site_end"].worksite_id == SITE_B
    assert s.site_ids == [SITE_A, SITE_C, SITE_B]

    # Reverse order: the start comes from B, the end from A.
    s = _resolve([DEFAULT_RULE, a, b], sites=(SITE_B, SITE_A))
    assert (s.first_site_start, s.last_site_end) == (time(7, 0), time(14, 0))
    # The middle site's default break (60) is shorter than the outdoor 120.
    s = _resolve([DEFAULT_RULE, b], sites=(SITE_B, SITE_C))
    assert s.break_minutes == 60  # site C falls to the company default's 60 > 45


# --- crew break --------------------------------------------------------------------------------


def test_crew_break_unless_a_season_or_worksite_break_is_longer() -> None:
    # No longer rule: the crew break (salary structure) wins over the default rule's 60.
    s = resolve_day_schedule([DEFAULT_RULE], _worker(), DAY, [SITE_A], DEFAULTS, 45)
    assert s.break_minutes == 45 and s.break_source == BREAK_FROM_SALARY
    assert planned_sources(s)["break_minutes"]["kind"] == BREAK_FROM_SALARY
    # The season's 150 is longer: it wins.
    s = _resolve([DEFAULT_RULE, SEASON], crew_break=45)
    assert s.break_minutes == 150 and s.break_source == BREAK_FROM_TIME_RULE
    # A crew break longer than the season's: the crew break.
    s = _resolve([DEFAULT_RULE, SEASON], crew_break=180)
    assert s.break_minutes == 180 and s.break_source == BREAK_FROM_SALARY
    # A worksite rule's longer break wins too.
    site = _rule("Hot site", "WORKSITES", worksite_ids=_sites(SITE_A), break_minutes=90)
    s = resolve_day_schedule([DEFAULT_RULE, site], _worker(), DAY, [SITE_A], DEFAULTS, 45)
    assert s.break_minutes == 90 and s.winning_sources["break_minutes"].rule_name == "Hot site"
    # The company default's longer break does not beat the crew break.
    long_default = _rule(
        "Long default",
        break_minutes=120,
        **{
            k: getattr(DEFAULT_RULE, k)
            for k in (
                "accommodation_start",
                "first_site_start",
                "last_site_end",
                "accommodation_end",
            )
        },
    )
    s = resolve_day_schedule([long_default], _worker(), DAY, [SITE_A], DEFAULTS, 45)
    assert s.break_minutes == 45


def test_employee_or_drivers_break_wins_outright() -> None:
    person = _rule("Personal", "EMPLOYEE", scope_employee_id=EMP, break_minutes=20)
    s = _resolve([DEFAULT_RULE, SEASON, person], crew_break=45)
    assert s.break_minutes == 20 and s.winning_sources["break_minutes"].rule_name == "Personal"
    drivers = _rule("Drivers", "DRIVERS", break_minutes=0)
    s = _resolve([DEFAULT_RULE, SEASON, drivers], crew_break=45, is_driver=True)
    assert s.break_minutes == 0


def test_a_rules_zero_break_stays_zero_and_sources_name_level_and_site() -> None:
    ramadan = _rule(
        "Ramadan",
        start_date=date(2026, 7, 1),
        end_date=date(2026, 7, 31),
        break_minutes=0,
        last_site_end=time(14, 0),
        standard_hours_change_minutes=-120,
    )
    site = _rule("Site A", "WORKSITES", worksite_ids=_sites(SITE_A), first_site_start=time(7, 15))
    s = _resolve([DEFAULT_RULE, ramadan, site])
    assert s.break_minutes == 0 and s.standard_hours_change_minutes == -120
    sources = planned_sources(s, {SITE_A: "12A00001 Park"})
    assert sources["break_minutes"]["label"] == "Ramadan"
    assert sources["break_minutes"]["level_label"] == "Company season"
    assert sources["first_site_start"]["site"] == "12A00001 Park"
    assert sources["first_site_start"]["level"] == "WORKSITES"
    assert sources["accommodation_start"]["level_label"] == "Company default"


def test_a_day_without_sites_ignores_worksite_rules() -> None:
    site = _rule("Site A", "WORKSITES", worksite_ids=_sites(SITE_A), first_site_start=time(8, 0))
    s = _resolve([DEFAULT_RULE, site], sites=())
    assert s.first_site_start == time(6, 30)
    (why,) = [m for m in s.matched_rules if m.rule_name == "Site A"]
    assert why.status == "EXCLUDED"
