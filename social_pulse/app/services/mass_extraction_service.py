from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.models.extraction_job import ExtractionJob
from app.models.social_post import SocialPost
from app.services.extraction_service import ExtractionServiceError, extract_comments_for_post
from app.services.platform_service import detect_platform


def _now():
    return datetime.now(timezone.utc)


def _create_post_for_job(db: Session, url: str, platform: str) -> SocialPost:
    post = SocialPost(
        platform=platform,
        url=url,
        author_name=None,
        post_text=None,
        status="pending",
        extraction_status="pending",
        analysis_status="pending",
    )

    db.add(post)
    db.flush()

    return post


def create_mass_jobs(db: Session, urls_text: str, mode: str = "official_api") -> dict:
    urls = []

    for line in (urls_text or "").splitlines():
        value = line.strip()
        if value:
            urls.append(value)

    created = 0
    skipped = 0

    for url in urls:
        platform = detect_platform(url)

        if platform == "unknown":
            skipped += 1
            continue

        existing_post = db.query(SocialPost).filter(SocialPost.url == url).first()

        if existing_post:
            post = existing_post
        else:
            post = _create_post_for_job(db=db, url=url, platform=platform)

        job = ExtractionJob(
            post_id=post.id,
            platform=platform,
            source_url=url,
            mode=mode,
            status="pending",
        )

        db.add(job)
        created += 1

    db.commit()

    return {
        "ok": True,
        "created": created,
        "skipped": skipped,
    }


def process_pending_jobs(db: Session, limit: int = 10) -> dict:
    jobs = (
        db.query(ExtractionJob)
        .filter(ExtractionJob.status == "pending")
        .order_by(ExtractionJob.id.asc())
        .limit(limit)
        .all()
    )

    processed = 0
    completed = 0
    failed = 0
    requires_assisted = 0

    for job in jobs:
        processed += 1
        job.status = "running"
        job.started_at = _now()
        db.commit()

        try:
            if job.mode == "official_api":
                result = extract_comments_for_post(db, job.post_id, limit=300)

                job.status = "completed"
                job.total_comments = int(result.get("total_extracted") or 0)
                job.raw_result = result
                completed += 1

            else:
                job.status = "requires_assisted_import"
                job.error_message = "Modo no automático. Requiere carga asistida."
                requires_assisted += 1

        except ExtractionServiceError as exc:
            message = str(exc)

            if (
                "permission" in message.lower()
                or "permis" in message.lower()
                or "page public content access" in message.lower()
                or "requires_credentials" in message.lower()
                or "no está implementada" in message.lower()
                or "token" in message.lower()
                or "expired" in message.lower()
                or "vencido" in message.lower()
            ):
                job.status = "requires_assisted_import"
                job.error_message = message
                requires_assisted += 1
            else:
                job.status = "failed"
                job.error_message = message
                failed += 1

        except Exception as exc:
            job.status = "failed"
            job.error_message = str(exc)
            failed += 1

        job.finished_at = _now()
        db.commit()

    return {
        "ok": True,
        "processed": processed,
        "completed": completed,
        "failed": failed,
        "requires_assisted": requires_assisted,
    }


def list_jobs(db: Session, limit: int = 100):
    return db.query(ExtractionJob).order_by(ExtractionJob.id.desc()).limit(limit).all()