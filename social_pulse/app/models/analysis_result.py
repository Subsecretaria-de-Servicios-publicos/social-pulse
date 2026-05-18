from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Numeric, String, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from ..db import Base


class CommentAnalysis(Base):
    __tablename__ = "comment_analysis"
    __table_args__ = (UniqueConstraint("comment_id", name="comment_analysis_comment_uk"),)

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    comment_id: Mapped[int] = mapped_column(ForeignKey("social_comments.id", ondelete="CASCADE"), nullable=False, index=True)
    sentiment: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    sentiment_score: Mapped[float | None] = mapped_column(Numeric(5, 2), nullable=True)
    topic: Mapped[str | None] = mapped_column(String(120), nullable=True, index=True)
    subtopic: Mapped[str | None] = mapped_column(String(120), nullable=True)
    toxicity_level: Mapped[str | None] = mapped_column(String(40), nullable=True)
    political_tone: Mapped[str | None] = mapped_column(String(120), nullable=True)
    summary_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    model_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    raw_ai_response: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    comment = relationship("SocialComment", back_populates="analysis")
