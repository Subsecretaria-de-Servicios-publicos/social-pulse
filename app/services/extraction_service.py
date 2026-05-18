from datetime import datetime

from sqlalchemy.orm import Session

from app.connectors.facebook_connector import FacebookConnector, FacebookConnectorError
from app.models.social_comment import SocialComment
from app.models.social_post import SocialPost
from app.models.social_user import SocialUser


class ExtractionServiceError(RuntimeError):
    pass


def _parse_dt(value: str | None):
    if not value:
        return None

    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except Exception:
        return None


def _normalize_platform(post: SocialPost) -> str:
    platform = (post.platform or "").lower().strip()
    url = (post.url or "").lower().strip()

    if "instagram.com" in url:
        return "instagram"

    if "facebook.com" in url or "fb.watch" in url:
        return "facebook"

    if "tiktok.com" in url:
        return "tiktok"

    if "x.com" in url or "twitter.com" in url:
        return "x"

    return platform


def _upsert_user(
    db: Session,
    platform: str,
    external_user_id: str | None,
    display_name: str | None,
    raw_data: dict,
):
    user = None

    if external_user_id:
        user = (
            db.query(SocialUser)
            .filter(
                SocialUser.platform == platform,
                SocialUser.external_user_id == external_user_id,
            )
            .first()
        )

    if not user:
        user = SocialUser(
            platform=platform,
            external_user_id=external_user_id,
            display_name=display_name,
            raw_data=raw_data,
        )
        db.add(user)
        db.flush()
    else:
        user.display_name = display_name or user.display_name
        user.raw_data = raw_data or user.raw_data

    return user


def _save_extracted_comments(db: Session, post: SocialPost, platform: str, extracted) -> dict:
    post.post_text = extracted.post_text or post.post_text
    post.author_name = extracted.author_name or post.author_name
    post.external_post_id = extracted.external_post_id or post.external_post_id
    post.raw_data = extracted.raw_data or post.raw_data
    post.extraction_status = "completed"

    inserted = 0
    updated = 0

    for item in extracted.comments:
        user = _upsert_user(
            db=db,
            platform=platform,
            external_user_id=item.author.external_user_id,
            display_name=item.author.display_name,
            raw_data=item.author.raw_data,
        )

        existing = None

        if item.external_comment_id:
            existing = (
                db.query(SocialComment)
                .filter(
                    SocialComment.post_id == post.id,
                    SocialComment.external_comment_id == item.external_comment_id,
                )
                .first()
            )

        if existing:
            existing.user_id = user.id
            existing.comment_text = item.comment_text
            existing.like_count = item.like_count
            existing.reply_count = item.reply_count
            existing.commented_at = _parse_dt(item.commented_at)
            existing.raw_data = item.raw_data
            updated += 1
        else:
            comment = SocialComment(
                post_id=post.id,
                user_id=user.id,
                external_comment_id=item.external_comment_id,
                comment_text=item.comment_text,
                like_count=item.like_count,
                reply_count=item.reply_count,
                commented_at=_parse_dt(item.commented_at),
                raw_data=item.raw_data,
            )
            db.add(comment)
            inserted += 1

    db.commit()

    return {
        "ok": True,
        "platform": platform,
        "inserted": inserted,
        "updated": updated,
        "total_extracted": len(extracted.comments),
    }


def extract_comments_for_post(db: Session, post_id: int, limit: int = 100) -> dict:
    post = db.get(SocialPost, post_id)

    if not post:
        raise ExtractionServiceError("Publicación no encontrada.")

    url = (post.url or "").lower().strip()
    platform = (post.platform or "").lower().strip()

    # La URL manda sobre el campo platform, porque puede haber sido detectado mal al cargar.
    if "instagram.com" in url:
        post.platform = "instagram"
        post.extraction_status = "requires_credentials"
        db.commit()

        raise ExtractionServiceError(
            "La publicación cargada es de Instagram. Para extraer comentarios automáticamente desde Instagram no alcanza con el link público. Se necesita Instagram Graph API, una cuenta profesional vinculada a una página de Facebook, META_ACCESS_TOKEN y obtener el IG Media ID. Este conector todavía no está implementado."
        )

    if "tiktok.com" in url:
        post.platform = "tiktok"
        post.extraction_status = "not_implemented"
        db.commit()

        raise ExtractionServiceError(
            "La publicación cargada es de TikTok. La extracción automática para TikTok todavía no está implementada. Requiere API aprobada o importador asistido."
        )

    if "x.com" in url or "twitter.com" in url:
        post.platform = "x"
        post.extraction_status = "not_implemented"
        db.commit()

        raise ExtractionServiceError(
            "La publicación cargada es de X/Twitter. La extracción automática para X todavía no está implementada. Requiere X API y credenciales de desarrollador."
        )

    if url.startswith("facebook:") or "facebook.com" in url or "fb.watch" in url or platform == "facebook":
        post.platform = "facebook"

        connector = FacebookConnector()

        try:
            extracted = connector.extract_from_url(post.url, limit=limit)
        except FacebookConnectorError as exc:
            post.extraction_status = "failed"
            db.commit()
            raise ExtractionServiceError(str(exc))

        return _save_extracted_comments(
            db=db,
            post=post,
            platform="facebook",
            extracted=extracted,
        )

    post.extraction_status = "not_supported"
    db.commit()

    raise ExtractionServiceError(
        f"No pude detectar una plataforma soportada para esta publicación. Plataforma recibida: '{post.platform}'. URL: '{post.url}'."
    )