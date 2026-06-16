from collections.abc import Generator

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from .config import settings

engine = create_engine(
    settings.database_url,
    pool_pre_ping=True,
    pool_size=5,
    max_overflow=10,
    future=True,
)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)


class Base(DeclarativeBase):
    pass


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_db() -> None:
    from .models import (  # noqa: F401
        analysis_result,
        global_report,
        manual_analysis,
        media,
        media_measurement,
        report,
        social_comment,
        social_post,
        social_reaction,
        social_user,
        user,
    )

    Base.metadata.create_all(bind=engine)
    ensure_default_admin()


def ensure_default_admin() -> None:
    from sqlalchemy import select

    from .config import settings
    from .models.user import User
    from .security import hash_password

    default_email = settings.default_admin_email.strip().lower()
    default_password = settings.default_admin_password

    with SessionLocal() as db:
        admin_exists = db.scalar(select(User).where(User.role == "ADMIN"))
        if admin_exists:
            return

        user = User(
            email=default_email,
            full_name=settings.default_admin_name,
            password_hash=hash_password(default_password),
            role="ADMIN",
            is_active=True,
            must_change_password=True,
        )
        db.add(user)
        db.commit()
