import logging

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from facebook.graph import reply_to_comment

router = APIRouter(prefix="/api", tags=["reply"])
logger = logging.getLogger("facebook_webhook")


class ReplyRequest(BaseModel):
    comment_id: str = Field(..., min_length=1, description="Identifiant du commentaire")
    message: str = Field(..., min_length=1, description="Texte de la réponse")


class ReplyResponse(BaseModel):
    id: str


@router.post("/reply", response_model=ReplyResponse)
async def reply(request: ReplyRequest):
    """Publie une réponse sous un commentaire Facebook."""
    try:
        result = await reply_to_comment(request.comment_id, request.message)
    except RuntimeError as exc:
        logger.error("Réponse au commentaire %s impossible : %s", request.comment_id, exc)
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    return ReplyResponse(id=result["id"])