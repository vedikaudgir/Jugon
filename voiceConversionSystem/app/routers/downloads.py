from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.dependencies import get_current_user
from app.database.session import get_db
from app.models.user import User
from app.routers.generations import _generation_audio

router = APIRouter(prefix="/downloads", tags=["downloads"])


@router.get("/generations/{generation_id}")
def download_generation(
    generation_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return _generation_audio(generation_id, user, db, attachment=True)
