from fastapi import APIRouter, Depends

from app.api import account, ai, auth, paste, reports, slack, sync
from app.core.auth import get_auth

# Everything except sign-up/sign-in requires a signed-in session. Endpoints also
# take the AuthContext themselves to scope data; this router-level dependency is
# a backstop so a new endpoint cannot be exposed by forgetting it.
_signed_in = [Depends(get_auth)]

api_router = APIRouter()
api_router.include_router(account.router, prefix="/account", tags=["account"])
api_router.include_router(auth.router, prefix="/auth", tags=["auth"], dependencies=_signed_in)
api_router.include_router(slack.router, prefix="/slack", tags=["slack"], dependencies=_signed_in)
api_router.include_router(sync.router, prefix="/sync", tags=["sync"], dependencies=_signed_in)
api_router.include_router(paste.router, prefix="/reports/from-text", tags=["reports"], dependencies=_signed_in)
api_router.include_router(reports.router, prefix="/reports", tags=["reports"], dependencies=_signed_in)
api_router.include_router(ai.router, prefix="/ai", tags=["ai"], dependencies=_signed_in)
