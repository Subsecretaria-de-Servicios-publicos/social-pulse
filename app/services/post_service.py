from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..models import SocialComment, SocialPost
from .platform_service import detect_platform


def create_post(db: Session, url: str, post_text: str | None = None, author_name: str | None = None) -> SocialPost:
    post = SocialPost(
        platform=detect_platform(url),
        url=url.strip(),
        post_text=post_text.strip() if post_text else None,
        author_name=author_name.strip() if author_name else None,
        status="active",
    )
    db.add(post)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        existing = db.scalar(select(SocialPost).where(SocialPost.url == url.strip()))
        if existing:
            return existing
        raise
    db.refresh(post)
    return post


def list_posts(db: Session) -> list[SocialPost]:
    return list(db.scalars(select(SocialPost).order_by(SocialPost.created_at.desc())).all())


def get_post(db: Session, post_id: int) -> SocialPost | None:
    return db.get(SocialPost, post_id)


def post_stats(db: Session, post_id: int) -> dict:
    total = db.scalar(select(func.count(SocialComment.id)).where(SocialComment.post_id == post_id)) or 0
    return {"comments_total": total}
