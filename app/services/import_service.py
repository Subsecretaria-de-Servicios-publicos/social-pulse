from app.db import SessionLocal
from sqlalchemy.orm import Session

from app.models.social_comment import SocialComment
from app.models.social_post import SocialPost
from app.models.social_user import SocialUser
from app.models.analysis_result import CommentAnalysis
from app.services.manual_analysis_service import (
    _normalize_name,
    _upsert_manual_user,
    parse_comments_text,
)


def import_comments_from_json_text(
    db: Session,
    post_id: int,
    json_text: str,
) -> dict:
    """
    Importador compatible con:
    - JSON válido
    - texto crudo copiado desde Facebook/Instagram/TikTok/X

    Antes sólo aceptaba JSON. Ahora reutiliza parse_comments_text(),
    que limpia líneas como:
    - 1 sem
    - Responder
    - GIF
    - Sticker
    """

    post = db.get(SocialPost, post_id)

    if not post:
        raise ValueError("La publicación no existe.")

    platform = post.platform or "manual"

    parsed_comments = parse_comments_text(json_text)

    # Borrar análisis previos de comentarios de esta publicación.
    existing_comment_ids = [
        row.id
        for row in db.query(SocialComment.id)
        .filter(SocialComment.post_id == post.id)
        .all()
    ]

    if existing_comment_ids:
        db.query(CommentAnalysis).filter(
            CommentAnalysis.comment_id.in_(existing_comment_ids)
        ).delete(synchronize_session=False)

    # Borrar comentarios previos de esta publicación para evitar duplicados.
    db.query(SocialComment).filter(
        SocialComment.post_id == post.id
    ).delete(synchronize_session=False)

    db.flush()

    imported = 0

    for index, item in enumerate(parsed_comments, start=1):
        author_name = _normalize_name(item.get("author_name"))

        user = _upsert_manual_user(
            db=db,
            platform=platform,
            author_name=author_name,
        )

        comment = SocialComment(
            post_id=post.id,
            user_id=user.id,
            external_comment_id=item.get("external_comment_id") or f"manual:{post.id}:{index}",
            parent_comment_id=None,
            comment_text=item.get("comment_text"),
            like_count=int(item.get("like_count") or 0),
            reply_count=int(item.get("reply_count") or 0),
            commented_at=None,
            raw_data=item.get("raw_data") or {"source": "manual_import"},
        )

        db.add(comment)
        imported += 1

    post.extraction_status = "manual_loaded"
    post.analysis_status = "pending"

    db.commit()

    return {
        "ok": True,
        "post_id": post.id,
        "parsed": len(parsed_comments),
        "imported": imported,
        "analysis_status": post.analysis_status,
        "extraction_status": post.extraction_status,
    }