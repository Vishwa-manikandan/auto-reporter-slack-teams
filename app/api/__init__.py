from fastapi import APIRouter, Depends

from app.api import account, ai, auth, dashboard, organization, paste, reports, schedules, slack, sync, team
from app.core.auth import get_verified_auth

# Everything except the account routes requires a signed-in session with a
# confirmed email address. Endpoints also take the AuthContext themselves to
# scope data; this router-level dependency is a backstop so a new endpoint
# cannot be exposed by forgetting it.
_verified = [Depends(get_verified_auth)]

api_router = APIRouter()
api_router.include_router(account.router, prefix="/account", tags=["account"])
# Slack redirects the browser here; it checks the session itself and answers with redirects.
api_router.include_router(auth.public_router, prefix="/auth", tags=["auth"])
api_router.include_router(auth.router, prefix="/auth", tags=["auth"], dependencies=_verified)
api_router.include_router(dashboard.router, prefix="/dashboard", tags=["dashboard"], dependencies=_verified)
api_router.include_router(schedules.router, prefix="/schedules", tags=["schedules"], dependencies=_verified)
api_router.include_router(organization.router, prefix="/organization", tags=["organization"], dependencies=_verified)
api_router.include_router(team.router, prefix="/team", tags=["team"], dependencies=_verified)
api_router.include_router(slack.router, prefix="/slack", tags=["slack"], dependencies=_verified)
api_router.include_router(sync.router, prefix="/sync", tags=["sync"], dependencies=_verified)
api_router.include_router(paste.router, prefix="/reports/from-text", tags=["reports"], dependencies=_verified)
api_router.include_router(reports.router, prefix="/reports", tags=["reports"], dependencies=_verified)
api_router.include_router(ai.router, prefix="/ai", tags=["ai"], dependencies=_verified)
