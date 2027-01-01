"""Who must be given an accommodation answer (owner, 2 Jan 2027; client feedback 22 Dec 2026).

The client: "Make accommodation selection optional for Engineers and other roles that do not require
location tracking, unless administratively necessary." The owner's rule: a new **Worker** needs an
explicit answer, a company accommodation or *self accommodation* (no silent blank). Supervisors,
Superintendents and Engineers may be left without one. Self accommodation is stored as no
accommodation; ``SELF`` is how an import row says so. Pure: no I/O.
"""

SELF_ACCOMMODATION = "SELF"
ACCOMMODATION_CHOICE_REQUIRED = "ACCOMMODATION_CHOICE_REQUIRED"

# Roles whose new employees need the answer.
ACCOMMODATION_ANSWER_ROLES: frozenset[str] = frozenset({"WORKER"})


def accommodation_answer_required(role: str | None) -> bool:
    """True when a new employee with this role must be given an accommodation or self."""
    return (role or "").strip().upper() in ACCOMMODATION_ANSWER_ROLES
