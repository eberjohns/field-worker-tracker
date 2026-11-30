# Field Worker Tracker Backend
FastAPI + SQLAlchemy modular monolith, with a scheduler worker (`python -m fw.worker`).


## Development

### Blank Admin login (local only)
With `APP_ENV=local`, submitting the web login with **both fields blank** signs in as the active Admin (`ADMIN001` if present, otherwise the oldest active Admin). Typed credentials are checked normally.
- **Where:** `AuthService.authenticate` in `src/fw/modules/identity/service.py` (`is_dev_blank_admin`), and the hint on `web/src/routes/Login.tsx`.
- **Only** the web login (`POST /api/v1/auth/login`). The mobile login and `tools/mobile-proxy` are not affected.
- In any other `APP_ENV` (staging, production) blank credentials are rejected with 401 `UNAUTHENTICATED`. Never run `APP_ENV=local` on a shared or cloud host.
- Every blank login is still audited as a `LOGIN` of that Admin.
- Tests: `test_auth_service_blank_credentials_logs_in_admin_in_local_env` and `test_auth_service_blank_credentials_rejected_in_production` in `tests/test_auth_api.py`.
- **To remove it before release:** replace the `is_dev_blank_admin` branch with the plain username lookup and password check, put `required` back on both inputs in `Login.tsx` and remove the hint, and change the two tests to expect blank credentials to be rejected.
