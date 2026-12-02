"""API routes."""

from fastapi import APIRouter

from fw.api.attendance import router as attendance_router
from fw.api.audit import router as audit_router
from fw.api.auth import router as auth_router
from fw.api.background_jobs import router as background_jobs_router
from fw.api.dashboard import router as dashboard_router
from fw.api.documents import router as documents_router
from fw.api.employees import router as employees_router
from fw.api.imports import router as imports_router
from fw.api.jobs import router as jobs_router
from fw.api.live import router as live_router
from fw.api.lookups import router as lookups_router
from fw.api.org_entities import router as org_entities_router
from fw.api.pending_visits import router as pending_visits_router
from fw.api.salary import router as salary_router
from fw.api.scheduled_jobs import router as scheduled_jobs_router
from fw.api.scheduling import router as scheduling_router
from fw.api.settings import router as settings_router
from fw.api.time_rules import router as time_rules_router
from fw.api.users import router as users_router
from fw.modules.archive import archive_router, retention_router
from fw.modules.budget import budget_router
from fw.modules.notifications import alert_router
from fw.modules.payroll import payroll_router
from fw.modules.reports import reports_router
from fw.modules.sync import devices_router, mobile_router

api_v1_router = APIRouter(prefix="/api/v1")
api_v1_router.include_router(auth_router)
api_v1_router.include_router(employees_router)
api_v1_router.include_router(users_router)
api_v1_router.include_router(org_entities_router)
api_v1_router.include_router(devices_router)
api_v1_router.include_router(mobile_router)
api_v1_router.include_router(audit_router)
api_v1_router.include_router(settings_router)
api_v1_router.include_router(time_rules_router)
api_v1_router.include_router(lookups_router)
api_v1_router.include_router(imports_router)
api_v1_router.include_router(salary_router)
api_v1_router.include_router(payroll_router)
api_v1_router.include_router(budget_router)
api_v1_router.include_router(jobs_router)
api_v1_router.include_router(scheduling_router)
api_v1_router.include_router(attendance_router)
api_v1_router.include_router(live_router)
api_v1_router.include_router(pending_visits_router)
api_v1_router.include_router(documents_router)
api_v1_router.include_router(dashboard_router)
api_v1_router.include_router(alert_router)
api_v1_router.include_router(reports_router)
api_v1_router.include_router(archive_router)
api_v1_router.include_router(retention_router)
api_v1_router.include_router(scheduled_jobs_router)
api_v1_router.include_router(background_jobs_router)

__all__ = ["api_v1_router"]
