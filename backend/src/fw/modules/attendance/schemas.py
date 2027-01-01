from datetime import date, datetime, time
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field


class AttendanceCalculationSnapshot(BaseModel):
    id: UUID
    version_no: int
    input_hash: str
    calculated_at: datetime
    engine_version: str
    reason: str

    # Planned
    planned_accommodation_departure: time | None = None
    planned_first_site_start: time | None = None
    planned_break_minutes: int
    planned_last_site_end: time | None = None
    planned_accommodation_return: time | None = None
    planned_total_minutes: int
    planned_worked_minutes: int
    standard_hours_minutes: int

    # Actual
    accommodation_departure_at: datetime | None = None
    first_site_entry_at: datetime | None = None
    break_minutes_used: int
    break_source: str
    last_site_exit_at: datetime | None = None
    accommodation_return_at: datetime | None = None

    # Durations & variations
    elapsed_site_minutes: int
    shift_span_minutes: int
    unaccounted_minutes: int
    worked_minutes: int
    required_minutes: int
    variation_minutes: int
    shortfall_minutes: int
    grace_minutes: int
    grace_applied: bool
    satisfied: bool

    # Movement
    productive_minutes: int
    transit_minutes: int
    offsite_minutes: int
    idle_minutes: int

    # Overtime
    ot1_minutes: int
    ot2_minutes: int
    ot_threshold_minutes: int
    day_type: str

    # Counts & status
    assigned_count: int
    completed_count: int
    business_status: str
    flags: list[str] = Field(default_factory=list)
    review_reasons: list[str] = Field(default_factory=list)

    # Snapshots
    visits_snapshot: list[dict[str, Any]] = Field(default_factory=list)
    gaps_snapshot: list[dict[str, Any]] = Field(default_factory=list)
    inputs_snapshot: dict[str, Any] = Field(default_factory=dict)
    source_event_ids: list[UUID] = Field(default_factory=list)


class AttendanceCommentResponse(BaseModel):
    id: UUID
    attendance_id: UUID
    author_user_id: UUID
    author_name: str
    # Who wrote it (client feedback, 22 Dec 2026): role, and designation (the employee's
    # Trade/Designation, else the role's name).
    author_role: str | None = None
    author_designation: str | None = None
    comment_type: str
    comment_text: str
    scheduled_work_id: UUID | None = None
    created_at: datetime


class AttendanceApprovalResponse(BaseModel):
    id: UUID
    attendance_id: UUID
    reviewer_user_id: UUID
    reviewer_name: str
    # The approver's details shown with the decision (client feedback, 22 Dec 2026).
    reviewer_role: str | None = None
    reviewer_designation: str | None = None
    decision: str
    comment: str | None = None
    calculation_id: UUID
    created_at: datetime


class AttendanceRecordResponse(BaseModel):
    id: UUID
    read_only: bool = False  # seen through a worksite only (DEC-57): view and comment
    employee_id: UUID
    employee_name: str
    tally_id: str
    # The employee's country and its IANA time zone: every time of the day is shown in it.
    employee_country: str
    time_zone: str
    supervisor_name: str | None = None
    work_date: date
    business_status: str
    review_status: str
    locked: bool
    created_at: datetime
    updated_at: datetime
    current_calculation: AttendanceCalculationSnapshot | None = None
    comments: list[AttendanceCommentResponse] = Field(default_factory=list)
    approvals: list[AttendanceApprovalResponse] = Field(default_factory=list)
    # From when the day may be approved or rejected: its scheduled end plus grace, in the
    # employee's country time (client feedback, 22 Dec 2026). Before it, decisions get 409.
    decision_opens_at: datetime | None = None
    # Owner, 2 Jan 2027: what varies beyond its limit (undecided days only), and whether the
    # supervisor (or anyone above) has explained it. Approval waits while needed and not given.
    explanation_needed: list["ExplanationReasonRead"] = Field(default_factory=list)
    explanation_given: bool = False


class ExplanationReasonRead(BaseModel):
    kind: str = Field(description="WORKED, START, END or BREAK")
    minutes: int = Field(description="Signed: positive = later / more than planned")
    limit: int
    text: str


AttendanceRecordResponse.model_rebuild()


class AttendanceListResponse(BaseModel):
    items: list[AttendanceRecordResponse]
    total: int


class AttendanceTimelineItem(BaseModel):
    item_id: str
    item_type: str  # SITE_VISIT | ACCOMMODATION_VISIT | TRACKING_GAP | PING_BURST
    label: str
    place_name: str | None = None
    started_at: datetime
    ended_at: datetime | None = None
    duration_minutes: int
    is_inferred: bool
    flags: list[str] = Field(default_factory=list)
    details: dict[str, Any] = Field(default_factory=dict)


class AttendanceTimelineResponse(BaseModel):
    attendance_id: UUID
    employee_id: UUID
    employee_name: str
    work_date: date
    # The employee's IANA time zone: the items' times are shown in it (the API sends instants).
    time_zone: str
    timeline_items: list[AttendanceTimelineItem]


class AttendanceCommentCreateRequest(BaseModel):
    comment_type: str
    comment_text: str
    scheduled_work_id: UUID | None = None


class AttendanceDecisionRequest(BaseModel):
    decision: str  # APPROVED | REJECTED
    comment: str | None = None


class AttendanceManualTimesRequest(BaseModel):
    """Times for a day the phone did not record (site-local, HH:MM), with a required reason."""

    employee_id: UUID
    work_date: date
    first_site_entry: time
    last_site_exit: time
    accommodation_departure: time | None = None
    accommodation_return: time | None = None
    reason: str = Field(min_length=1, max_length=1000)


class AttendanceRecalculateRequest(BaseModel):
    employee_id: UUID | None = None
    from_date: date
    to_date: date
    reason: str = "MANUAL"


class AttendanceRecalculateResponse(BaseModel):
    recalculated_count: int
    message: str


class PendingVisitExplainRequest(BaseModel):
    explanation: str


class PendingVisitRescheduleRequest(BaseModel):
    work_date: date
    employee_ids: list[UUID]


class PendingVisitCloseRequest(BaseModel):
    reason: str


class PendingVisitResponse(BaseModel):
    id: UUID
    scheduled_work_id: UUID
    occurrence_id: UUID | None = None
    worksite_id: UUID
    worksite_name: str | None = None
    job_number: str | None = None
    job_item_id: UUID | None = None
    job_item_name: str | None = None
    sub_item_code: str | None = None
    item_description: str | None = None
    employee_id: UUID
    employee_name: str | None = None
    tally_id: str | None = None
    supervisor_id: UUID | None = None
    supervisor_name: str | None = None
    due_date: date
    work_date: date | None = None
    detected_on: date
    age_days: int
    status: str  # OPEN | EXPLAINED | RESCHEDULED | CLOSED
    is_escalated: bool
    explanation_comment_id: UUID | None = None
    latest_explanation: str | None = None
    rescheduled_to_scheduled_work_id: UUID | None = None
    closed_by_user_id: UUID | None = None
    closed_by_name: str | None = None
    closed_reason: str | None = None
    closed_at: datetime | None = None
    created_at: datetime


class PendingVisitListResponse(BaseModel):
    items: list[PendingVisitResponse]
    open_count: int
    explained_count: int
    rescheduled_count: int
    closed_count: int
    escalated_count: int
    total_count: int
    # pending_visit_escalation_days: an OPEN visit this many days past due is escalated.
    escalation_days: int = 3
