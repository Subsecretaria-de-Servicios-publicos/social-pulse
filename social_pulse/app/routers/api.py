from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, HttpUrl
from sqlalchemy.orm import Session

from ..db import get_db
from ..services.analysis_service import analyze_post_comments, build_report
from ..services.import_service import import_comments_from_json_text
from ..services.post_service import create_post, get_post

router = APIRouter(prefix="/api", tags=["api"])


class CreatePostIn(BaseModel):
    url: HttpUrl
    post_text: str | None = None
    author_name: str | None = None


class ImportCommentsIn(BaseModel):
    comments: list[dict]


@router.post("/posts")
def api_create_post(payload: CreatePostIn, db: Session = Depends(get_db)):
    post = create_post(db, str(payload.url), payload.post_text, payload.author_name)
    return {"ok": True, "post_id": post.id, "platform": post.platform}


@router.post("/posts/{post_id}/comments/import")
def api_import_comments(post_id: int, payload: ImportCommentsIn, db: Session = Depends(get_db)):
    if not get_post(db, post_id):
        raise HTTPException(status_code=404, detail="Publicación no encontrada")
    import json
    result = import_comments_from_json_text(db, post_id, json.dumps(payload.comments, ensure_ascii=False))
    return {"ok": True, **result}


@router.post("/posts/{post_id}/analyze")
def api_analyze(post_id: int, db: Session = Depends(get_db)):
    result = analyze_post_comments(db, post_id)
    return {"ok": True, **result}


@router.post("/posts/{post_id}/report")
def api_report(post_id: int, db: Session = Depends(get_db)):
    report = build_report(db, post_id)
    return {"ok": True, "report_id": report.id}
