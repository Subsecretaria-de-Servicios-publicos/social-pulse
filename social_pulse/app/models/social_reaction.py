from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from ..db import Base


class SocialReaction(Base):
    __tablename__ = "social_reactions"

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    post_id: Mapped[int | None] = mapped_column(ForeignKey("social_posts.id", ondelete="CASCADE"), nullable=True, index=True)
    comment_id: Mapped[int | None] = mapped_column(ForeignKey("social_comments.id", ondelete="CASCADE"), nullable=True, index=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("social_users.id"), nullable=True, index=True)
    reaction_type: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    raw_data: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    post = relationship("SocialPost", back_populates="reactions")
    user = relationship("SocialUser", back_populates="reactions")
