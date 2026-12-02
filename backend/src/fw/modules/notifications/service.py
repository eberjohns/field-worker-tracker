"""Service layer for Notifications and Alerts."""

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from fw.core.clock import site_today
from fw.core.errors import AppError
from fw.modules.audit import AuditService
from fw.modules.identity.models import User
from fw.modules.notifications.models import Alert
from fw.modules.org.service import OrgService


class NotificationService:
    """Service for creating, querying, and resolving alerts."""

    @staticmethod
    async def create_alert(
        session: AsyncSession,
        alert_type: str,
        title: str,
        message: str,
        ref_type: str,
        ref_id: UUID | None = None,
        employee_id: UUID | None = None,
        target_user_id: UUID | None = None,
        target_role: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> Alert:
        """Create a new open alert (deduplicates against existing open alert with same type and ref)."""
        if ref_type and ref_id:
            existing = await session.execute(
                select(Alert).where(
                    Alert.alert_type == alert_type,
                    Alert.ref_type == ref_type,
                    Alert.ref_id == ref_id,
                    Alert.status == "OPEN",
                )
            )
            existing_alert = existing.scalars().first()
            if existing_alert:
                return existing_alert

        alert = Alert(
            alert_type=alert_type,
            title=title,
            message=message,
            ref_type=ref_type,
            ref_id=ref_id,
            employee_id=employee_id,
            target_user_id=target_user_id,
            target_role=target_role,
            details=details or {},
            status="OPEN",
        )
        session.add(alert)
        await session.flush()
        return alert

    @staticmethod
    async def resolve_alert(
        session: AsyncSession,
        alert_id: UUID,
        resolved_by: User,
        note: str | None = None,
    ) -> Alert:
        """Mark an alert as resolved.

        Audit 2026-12-01 M3: only an alert the user can see (the alert list's rule) can be
        resolved; anything else is 404. Each resolve is written to the audit log.
        """
        stmt = select(Alert).where(Alert.id == alert_id)
        if resolved_by.role != "ADMIN":
            stmt = stmt.where(or_(*await NotificationService._visible_to(session, resolved_by)))
        alert = (await session.execute(stmt)).scalar_one_or_none()
        if not alert:
            raise AppError(code="NOT_FOUND", message="Alert not found", status_code=404)

        if alert.status == "RESOLVED":
            return alert

        alert.status = "RESOLVED"
        alert.resolved_at = datetime.now(UTC)
        alert.resolved_by_user_id = resolved_by.id
        await AuditService.log_action(
            session=session,
            action="ALERT_RESOLVED",
            entity_type="alert",
            entity_id=str(alert.id),
            diff={"alert_type": alert.alert_type, "title": alert.title, "status": "RESOLVED"},
            actor_user_id=resolved_by.id,
            actor_role=resolved_by.role,
            reason=note,
        )
        await session.flush()
        return alert

    @staticmethod
    async def resolve_alerts_for_ref(
        session: AsyncSession,
        ref_type: str,
        ref_id: UUID,
        resolved_by_user_id: UUID | None = None,
    ) -> int:
        """Resolve all open alerts pointing to a specific reference object."""
        stmt = select(Alert).where(
            Alert.ref_type == ref_type,
            Alert.ref_id == ref_id,
            Alert.status == "OPEN",
        )
        alerts = (await session.execute(stmt)).scalars().all()
        now = datetime.now(UTC)
        count = 0
        for a in alerts:
            a.status = "RESOLVED"
            a.resolved_at = now
            a.resolved_by_user_id = resolved_by_user_id
            count += 1
        if count > 0:
            await session.flush()
        return count

    @staticmethod
    async def get_open_alerts(
        session: AsyncSession,
        user: User,
    ) -> list[Alert]:
        """Fetch open alerts visible to the given user based on their role and reporting scope."""
        if user.role == "ADMIN":
            stmt = select(Alert).where(Alert.status == "OPEN").order_by(Alert.created_at.desc())
            return list((await session.execute(stmt)).scalars().all())

        conditions = await NotificationService._visible_to(session, user)
        stmt = (
            select(Alert)
            .where(Alert.status == "OPEN", or_(*conditions))
            .order_by(Alert.created_at.desc())
        )
        return list((await session.execute(stmt)).scalars().all())

    @staticmethod
    async def _visible_to(session: AsyncSession, user: User) -> list[Any]:
        """Which alerts a non-Admin sees: targeted at them or their role, or about an employee
        in their reporting scope (their own employee when they have no scope)."""
        scoped_ids = await OrgService.get_scoped_employee_ids(session, user)
        conditions: list[Any] = [
            Alert.target_user_id == user.id,
            Alert.target_role == user.role,
        ]
        if scoped_ids:
            conditions.append(Alert.employee_id.in_(scoped_ids))
        elif user.employee_id:
            conditions.append(Alert.employee_id == user.employee_id)
        return conditions

    @staticmethod
    async def check_document_expiry_alerts(session: AsyncSession) -> int:
        """Keep DOC_EXPIRY alerts in line with the documents that are expired or expiring.

        Same selection as the Documents page and the dashboard (``OrgService.due_documents``).
        Runs daily, after an import commit or rollback and after a document is added or edited
        (owner, 1 Dec 2026). Raises an alert per due document, refreshes an open alert whose
        expiry changed or that has now expired, and resolves open alerts for documents that are
        renewed, deactivated or belong to an inactive employee. Returns the alerts created."""
        lead_days = await OrgService.document_expiry_lead_days(session)
        today = site_today()
        due = await OrgService.due_documents(session, lead_days)
        open_alerts = {
            a.ref_id: a
            for a in (
                await session.execute(
                    select(Alert).where(Alert.alert_type == "DOC_EXPIRY", Alert.status == "OPEN")
                )
            )
            .scalars()
            .all()
        }
        created_count = 0
        due_ids: set[UUID] = set()
        for doc, emp_name, tally_id in due:
            due_ids.add(doc.id)
            days_left = (doc.expiry_date - today).days
            who = f"{emp_name} ({tally_id})" if tally_id else emp_name
            if days_left < 0:
                title = f"Expired Document: {who} ({doc.document_type})"
                message = (
                    f"{doc.document_type} for {who} expired on {doc.expiry_date} "
                    f"({-days_left} days ago)."
                )
            else:
                title = f"Expiring Document: {who} ({doc.document_type})"
                message = (
                    f"{doc.document_type} for {who} expires on {doc.expiry_date} "
                    f"({days_left} days left)."
                )
            details = {
                "document_id": str(doc.id),
                "document_type": doc.document_type,
                "expiry_date": str(doc.expiry_date),
                "days_left": days_left,
                "expired": days_left < 0,
                "tally_id": tally_id,
            }
            alert = open_alerts.get(doc.id)
            if alert is not None:
                if (alert.details or {}).get("days_left") != days_left or alert.title != title:
                    alert.title, alert.message, alert.details = title, message, details
                continue
            await NotificationService.create_alert(
                session=session,
                alert_type="DOC_EXPIRY",
                title=title,
                message=message,
                ref_type="EMPLOYEE_DOCUMENT",
                ref_id=doc.id,
                employee_id=doc.employee_id,
                target_role="ADMIN",
                details=details,
            )
            created_count += 1
        now = datetime.now(UTC)
        for ref_id, alert in open_alerts.items():
            if ref_id not in due_ids:
                alert.status = "RESOLVED"
                alert.resolved_at = now
        await session.flush()
        return created_count
