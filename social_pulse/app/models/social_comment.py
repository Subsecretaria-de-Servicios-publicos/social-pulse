from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from ..db import Base


class SocialComment(Base):
    __tablename__ = "social_comments"
    __table_args__ = (
        UniqueConstraint("post_id", "external_comment_id", name="social_comments_post_external_uk"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    post_id: Mapped[int] = mapped_column(ForeignKey("social_posts.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("social_users.id"), nullable=True, index=True)
    external_comment_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    parent_comment_id: Mapped[int | None] = mapped_column(ForeignKey("social_comments.id"), nullable=True)
    comment_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    like_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    reply_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    commented_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    raw_data: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    post = relationship("SocialPost", back_populates="comments")
    user = relationship("SocialUser", back_populates="comments")
    analysis = relationship("CommentAnalysis", back_populates="comment", cascade="all, delete-orphan", uselist=False)


Index("social_comments_post_created_idx", SocialComment.post_id, SocialComment.created_at)
