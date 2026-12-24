from fastapi import APIRouter, Depends

from app.core.auth import AuthContext, get_auth
from app.services.ai_status import provider_status

router = APIRouter()


@router.get("/status")
async def ai_status(ctx: AuthContext = Depends(get_auth)):
    """Report the effective AI provider so the UI can label its own output."""
    return provider_status()
