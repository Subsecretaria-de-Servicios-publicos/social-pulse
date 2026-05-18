from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Text, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from ..db import Base


class PostReport(Base):
    __tablename__ = "post_reports"

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    post_id: Mapped[int] = mapped_column(ForeignKey("social_posts.id", ondelete="CASCADE"), nullable=False, index=True)
    title: Mapped[str | None] = mapped_column(Text, nullable=True)
    executive_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    positive_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    negative_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    neutral_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    main_topics: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    top_users: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    recommendations: Mapped[str | None] = mapped_column(Text, nullable=True)
    raw_ai_response: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    post = relationship("SocialPost", back_populates="reports")
