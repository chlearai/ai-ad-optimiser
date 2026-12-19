from pathlib import Path

from fastapi import APIRouter, Depends
from fastapi.responses import FileResponse

from backend.routes.auth import require_admin_or_superadmin
from backend.services.exotel_balances import connections

router = APIRouter()


@router.get("/exotel", include_in_schema=False)
def exotel_page():
    return FileResponse(Path(__file__).resolve().parents[2] / "frontend" / "exotel.html")


@router.get("/api/exotel/balances", dependencies=[Depends(require_admin_or_superadmin)])
async def balances():
    return await connections()
