from datetime import datetime

from sqlalchemy import (
    Boolean,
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


class MediaOutlet(Base):
    __tablename__ = "media_outlets"

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False, unique=True, index=True)
    locality: Mapped[str | None] = mapped_column(String(120), nullable=True, index=True)
    website_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, index=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    social_accounts = relationship(
        "MediaSocialAccount",
        back_populates="media_outlet",
        cascade="all, delete-orphan",
    )
    contacts = relationship(
        "MediaContact",
        back_populates="media_outlet",
        cascade="all, delete-orphan",
    )
    metric_snapshots = relationship(
        "MediaMetricsSnapshot",
        back_populates="media_outlet",
        cascade="all, delete-orphan",
    )
    website_snapshots = relationship(
        "MediaWebsiteSnapshot",
        back_populates="media_outlet",
        cascade="all, delete-orphan",
        order_by="MediaWebsiteSnapshot.checked_at.desc()",
    )
    influence_scores = relationship(
        "MediaInfluenceScore",
        back_populates="media_outlet",
        cascade="all, delete-orphan",
    )


class MediaSocialAccount(Base):
    __tablename__ = "media_social_accounts"
    __table_args__ = (
        UniqueConstraint("media_outlet_id", "platform", name="uq_media_social_account_platform"),
        Index("media_social_accounts_platform_idx", "platform"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    media_outlet_id: Mapped[int] = mapped_column(ForeignKey("media_outlets.id", ondelete="CASCADE"), nullable=False, index=True)
    platform: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    url: Mapped[str] = mapped_column(Text, nullable=False)
    username: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    external_id: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, index=True)
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    media_outlet = relationship("MediaOutlet", back_populates="social_accounts")
    metric_snapshots = relationship(
        "MediaMetricsSnapshot",
        back_populates="social_account",
        cascade="all, delete-orphan",
    )


class MediaContact(Base):
    __tablename__ = "media_contacts"
    __table_args__ = (
        Index("media_contacts_outlet_name_idx", "media_outlet_id", "full_name"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    media_outlet_id: Mapped[int] = mapped_column(ForeignKey("media_outlets.id", ondelete="CASCADE"), nullable=False, index=True)
    full_name: Mapped[str] = mapped_column(String(255), nullable=False)
    phone: Mapped[str | None] = mapped_column(String(80), nullable=True)
    role: Mapped[str | None] = mapped_column(String(120), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    media_outlet = relationship("MediaOutlet", back_populates="contacts")


class MediaMetricsSnapshot(Base):
    __tablename__ = "media_metrics_snapshots"
    __table_args__ = (
        Index("media_metrics_outlet_collected_idx", "media_outlet_id", "collected_at"),
        Index("media_metrics_account_collected_idx", "social_account_id", "collected_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    media_outlet_id: Mapped[int] = mapped_column(ForeignKey("media_outlets.id", ondelete="CASCADE"), nullable=False, index=True)
    social_account_id: Mapped[int | None] = mapped_column(ForeignKey("media_social_accounts.id", ondelete="SET NULL"), nullable=True, index=True)
    platform: Mapped[str] = mapped_column(String(40), nullable=False, index=True)

    followers_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    following_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    posts_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    likes_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    views_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    comments_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    shares_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    engagement_rate: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)

    collected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False, index=True)
    source: Mapped[str] = mapped_column(String(80), nullable=False, default="manual")
    raw_data: Mapped[dict | None] = mapped_column(JSONB, nullable=True)

    media_outlet = relationship("MediaOutlet", back_populates="metric_snapshots")
    social_account = relationship("MediaSocialAccount", back_populates="metric_snapshots")


class MediaInfluenceScore(Base):
    __tablename__ = "media_influence_scores"
    __table_args__ = (
        Index("media_influence_score_total_idx", "score_total"),
        Index("media_influence_outlet_calculated_idx", "media_outlet_id", "calculated_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    media_outlet_id: Mapped[int] = mapped_column(ForeignKey("media_outlets.id", ondelete="CASCADE"), nullable=False, index=True)

    score_total: Mapped[float] = mapped_column(Float, nullable=False, default=0.0, index=True)
    score_reach: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    score_engagement: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    score_activity: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    score_multiplatform: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    score_growth: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    score_territorial: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)

    calculated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False, index=True)
    details: Mapped[dict | None] = mapped_column(JSONB, nullable=True)

    media_outlet = relationship("MediaOutlet", back_populates="influence_scores")



class MediaWebsiteSnapshot(Base):
    __tablename__ = "media_website_snapshots"
    __table_args__ = (
        Index("media_website_snapshots_outlet_checked_idx", "media_outlet_id", "checked_at"),
        Index("media_website_snapshots_online_idx", "is_online"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    media_outlet_id: Mapped[int] = mapped_column(ForeignKey("media_outlets.id", ondelete="CASCADE"), nullable=False, index=True)

    url: Mapped[str] = mapped_column(Text, nullable=False)
    final_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    http_status: Mapped[int | None] = mapped_column(Integer, nullable=True)
    is_online: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, index=True)
    has_https: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    response_time_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    content_type: Mapped[str | None] = mapped_column(String(255), nullable=True)
    page_size_bytes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    page_title: Mapped[str | None] = mapped_column(String(500), nullable=True)
    meta_description: Mapped[str | None] = mapped_column(Text, nullable=True)
    canonical_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    has_rss: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    rss_urls: Mapped[list | None] = mapped_column(JSONB, nullable=True)
    h1_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    social_links: Mapped[dict | None] = mapped_column(JSONB, nullable=True)

    technical_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    content_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    raw_data: Mapped[dict | None] = mapped_column(JSONB, nullable=True)

    checked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False, index=True)

    media_outlet = relationship("MediaOutlet", back_populates="website_snapshots")
