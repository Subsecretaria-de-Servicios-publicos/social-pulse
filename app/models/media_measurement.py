from datetime import date, datetime

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base


class MediaMeasurementRun(Base):
    __tablename__ = "media_measurement_runs"
    __table_args__ = (
        Index("media_measurement_runs_period_idx", "period_start", "period_end"),
        Index("media_measurement_runs_status_idx", "status"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    period_start: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    period_end: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    locality_filter: Mapped[str | None] = mapped_column(String(120), nullable=True, index=True)
    platforms: Mapped[list[str] | None] = mapped_column(JSONB, nullable=True)
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="DRAFT", index=True)
    created_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
    finalized_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    entries = relationship(
        "MediaMeasurementEntry",
        back_populates="measurement_run",
        cascade="all, delete-orphan",
        order_by="MediaMeasurementEntry.platform.asc(), MediaMeasurementEntry.id.asc()",
    )


class MediaMeasurementEntry(Base):
    __tablename__ = "media_measurement_entries"
    __table_args__ = (
        UniqueConstraint("measurement_run_id", "media_outlet_id", "platform", name="uq_media_measurement_entry_outlet_platform"),
        Index("media_measurement_entries_run_platform_idx", "measurement_run_id", "platform"),
        Index("media_measurement_entries_completed_idx", "measurement_run_id", "is_completed"),
        Index("media_measurement_entries_score_idx", "measurement_run_id", "influence_score"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    measurement_run_id: Mapped[int] = mapped_column(ForeignKey("media_measurement_runs.id", ondelete="CASCADE"), nullable=False, index=True)
    media_outlet_id: Mapped[int] = mapped_column(ForeignKey("media_outlets.id", ondelete="CASCADE"), nullable=False, index=True)
    social_account_id: Mapped[int | None] = mapped_column(ForeignKey("media_social_accounts.id", ondelete="SET NULL"), nullable=True, index=True)
    platform: Mapped[str] = mapped_column(String(40), nullable=False, index=True)

    followers_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    posts_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    reactions_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    comments_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    shares_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    views_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    engagement_rate: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    influence_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0, index=True)
    is_completed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, index=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    measurement_run = relationship("MediaMeasurementRun", back_populates="entries")
    media_outlet = relationship("MediaOutlet")
    social_account = relationship("MediaSocialAccount")
    highlighted_posts = relationship(
        "MediaMeasurementPost",
        back_populates="entry",
        cascade="all, delete-orphan",
        order_by="MediaMeasurementPost.post_date.desc().nullslast(), MediaMeasurementPost.id.desc()",
    )


class MediaMeasurementPost(Base):
    __tablename__ = "media_measurement_posts"
    __table_args__ = (
        Index("media_measurement_posts_entry_idx", "measurement_entry_id"),
        Index("media_measurement_posts_outlet_platform_idx", "media_outlet_id", "platform"),
        Index("media_measurement_posts_topic_idx", "topic"),
        Index("media_measurement_posts_impact_idx", "impact_level"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    measurement_entry_id: Mapped[int] = mapped_column(ForeignKey("media_measurement_entries.id", ondelete="CASCADE"), nullable=False, index=True)
    media_outlet_id: Mapped[int] = mapped_column(ForeignKey("media_outlets.id", ondelete="CASCADE"), nullable=False, index=True)
    platform: Mapped[str] = mapped_column(String(40), nullable=False, index=True)

    post_url: Mapped[str] = mapped_column(String(1000), nullable=False)
    post_title: Mapped[str | None] = mapped_column(String(500), nullable=True)
    post_date: Mapped[date | None] = mapped_column(Date, nullable=True, index=True)
    topic: Mapped[str | None] = mapped_column(String(120), nullable=True, index=True)
    sentiment: Mapped[str | None] = mapped_column(String(30), nullable=True, index=True)
    impact_level: Mapped[str | None] = mapped_column(String(30), nullable=True, index=True)

    reactions_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    comments_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    shares_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    views_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    entry = relationship("MediaMeasurementEntry", back_populates="highlighted_posts")
    media_outlet = relationship("MediaOutlet")
