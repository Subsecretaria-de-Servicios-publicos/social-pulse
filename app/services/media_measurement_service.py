from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from sqlalchemy import func, or_
from sqlalchemy.orm import Session, joinedload

from app.models.media import MediaOutlet, MediaSocialAccount
from app.models.media_measurement import MediaMeasurementEntry, MediaMeasurementPost, MediaMeasurementRun

PLATFORMS = ("FACEBOOK", "INSTAGRAM", "TIKTOK", "WEB")
VALID_STATUSES = ("DRAFT", "IN_PROGRESS", "FINALIZED")
SENTIMENTS = ("POSITIVO", "NEGATIVO", "NEUTRAL", "MIXTO")
IMPACT_LEVELS = ("ALTO", "MEDIO", "BAJO")


@dataclass
class MeasurementCreationResult:
    run: MediaMeasurementRun
    entries_created: int
    outlets_included: int


def normalize_platforms(platforms: list[str] | tuple[str, ...] | None) -> list[str]:
    if not platforms:
        return list(PLATFORMS)
    result: list[str] = []
    for platform in platforms:
        p = str(platform or "").strip().upper()
        if p in PLATFORMS and p not in result:
            result.append(p)
    return result or list(PLATFORMS)


def parse_iso_date(value: str, field_name: str) -> date:
    try:
        return date.fromisoformat(str(value or "").strip())
    except ValueError as exc:
        raise ValueError(f"{field_name} debe tener formato AAAA-MM-DD.") from exc


def parse_optional_iso_date(value: str | None, field_name: str = "Fecha") -> date | None:
    clean = str(value or "").strip()
    if not clean:
        return None
    return parse_iso_date(clean, field_name)


def normalize_choice(value: str | None, valid: tuple[str, ...]) -> str | None:
    clean = " ".join(str(value or "").split()).strip().upper()
    return clean if clean in valid else None


def clean_text(value: Any, max_len: int | None = None) -> str | None:
    text = " ".join(str(value or "").split()).strip()
    if not text:
        return None
    return text[:max_len] if max_len else text


def list_localities(db: Session) -> list[str]:
    return [
        row[0]
        for row in db.query(MediaOutlet.locality)
        .filter(MediaOutlet.locality.isnot(None))
        .distinct()
        .order_by(MediaOutlet.locality.asc())
        .all()
        if row[0]
    ]


def list_measurement_runs(db: Session, page: int = 1, per_page: int = 20) -> dict[str, Any]:
    query = db.query(MediaMeasurementRun)
    total = query.count()
    pages = max((total + per_page - 1) // per_page, 1)
    page = min(max(page, 1), pages)
    items = (
        query.order_by(MediaMeasurementRun.created_at.desc(), MediaMeasurementRun.id.desc())
        .offset((page - 1) * per_page)
        .limit(per_page)
        .all()
    )
    counts_by_run = dict(
        db.query(MediaMeasurementEntry.measurement_run_id, func.count(MediaMeasurementEntry.id))
        .group_by(MediaMeasurementEntry.measurement_run_id)
        .all()
    )
    completed_by_run = dict(
        db.query(MediaMeasurementEntry.measurement_run_id, func.count(MediaMeasurementEntry.id))
        .filter(MediaMeasurementEntry.is_completed.is_(True))
        .group_by(MediaMeasurementEntry.measurement_run_id)
        .all()
    )
    return {
        "items": items,
        "total": total,
        "pages": pages,
        "page": page,
        "counts_by_run": counts_by_run,
        "completed_by_run": completed_by_run,
    }


def create_measurement_run(
    db: Session,
    *,
    name: str,
    period_start: date,
    period_end: date,
    locality_filter: str | None,
    platforms: list[str] | None,
    created_by_user_id: int | None = None,
) -> MeasurementCreationResult:
    clean_name = " ".join(str(name or "").split()).strip()
    if not clean_name:
        raise ValueError("El nombre de la medición es obligatorio.")
    if period_end < period_start:
        raise ValueError("La fecha hasta no puede ser menor que la fecha desde.")

    selected_platforms = normalize_platforms(platforms)
    locality = " ".join(str(locality_filter or "").split()).strip() or None

    run = MediaMeasurementRun(
        name=clean_name,
        period_start=period_start,
        period_end=period_end,
        locality_filter=locality,
        platforms=selected_platforms,
        status="IN_PROGRESS",
        created_by_user_id=created_by_user_id,
    )
    db.add(run)
    db.flush()

    outlets_query = db.query(MediaOutlet).options(joinedload(MediaOutlet.social_accounts)).filter(MediaOutlet.is_active.is_(True))
    if locality:
        outlets_query = outlets_query.filter(MediaOutlet.locality == locality)
    outlets = outlets_query.order_by(MediaOutlet.name.asc()).all()

    entries_created = 0
    outlets_included: set[int] = set()
    for outlet in outlets:
        accounts_by_platform = {account.platform: account for account in outlet.social_accounts if account.is_active}
        for platform in selected_platforms:
            account = accounts_by_platform.get(platform)
            if platform == "WEB":
                if not outlet.website_url:
                    continue
                social_account_id = None
            else:
                if not account:
                    continue
                social_account_id = account.id
            db.add(
                MediaMeasurementEntry(
                    measurement_run_id=run.id,
                    media_outlet_id=outlet.id,
                    social_account_id=social_account_id,
                    platform=platform,
                )
            )
            entries_created += 1
            outlets_included.add(outlet.id)

    db.commit()
    db.refresh(run)
    return MeasurementCreationResult(run=run, entries_created=entries_created, outlets_included=len(outlets_included))


def get_measurement_run(db: Session, run_id: int) -> MediaMeasurementRun | None:
    return (
        db.query(MediaMeasurementRun)
        .options(
            joinedload(MediaMeasurementRun.entries).joinedload(MediaMeasurementEntry.media_outlet),
            joinedload(MediaMeasurementRun.entries).joinedload(MediaMeasurementEntry.social_account),
        )
        .filter(MediaMeasurementRun.id == run_id)
        .first()
    )


def list_measurement_entries(
    db: Session,
    run_id: int,
    *,
    q: str = "",
    platform: str = "",
    completed: str = "",
) -> list[MediaMeasurementEntry]:
    query = (
        db.query(MediaMeasurementEntry)
        .join(MediaOutlet, MediaOutlet.id == MediaMeasurementEntry.media_outlet_id)
        .options(
            joinedload(MediaMeasurementEntry.media_outlet),
            joinedload(MediaMeasurementEntry.social_account),
            joinedload(MediaMeasurementEntry.highlighted_posts),
        )
        .filter(MediaMeasurementEntry.measurement_run_id == run_id)
    )
    q = " ".join(str(q or "").split()).strip()
    if q:
        like = f"%{q}%"
        query = query.filter(or_(MediaOutlet.name.ilike(like), MediaOutlet.locality.ilike(like)))
    platform = str(platform or "").strip().upper()
    if platform in PLATFORMS:
        query = query.filter(MediaMeasurementEntry.platform == platform)
    completed = str(completed or "").strip().lower()
    if completed == "yes":
        query = query.filter(MediaMeasurementEntry.is_completed.is_(True))
    elif completed == "no":
        query = query.filter(MediaMeasurementEntry.is_completed.is_(False))

    return query.order_by(MediaOutlet.name.asc(), MediaMeasurementEntry.platform.asc()).all()


def safe_int(value: Any) -> int:
    try:
        if value is None or value == "":
            return 0
        return max(int(float(str(value).replace(",", "."))), 0)
    except (TypeError, ValueError):
        return 0


def calculate_entry_fields(entry: MediaMeasurementEntry) -> None:
    interactions = (entry.reactions_count or 0) + (entry.comments_count or 0) + (entry.shares_count or 0)
    if entry.platform == "WEB":
        # Para WEB, followers_count se usa como audiencia/visitas estimadas del período si se carga.
        # Si no existe esa estimación, se usa views_count como base mínima para engagement relativo.
        base = entry.followers_count or entry.views_count or 0
        entry.engagement_rate = round((interactions / base), 6) if base else 0.0
    else:
        entry.engagement_rate = round((interactions / entry.followers_count), 6) if entry.followers_count else 0.0
    entry.is_completed = any(
        [
            entry.followers_count,
            entry.posts_count,
            entry.reactions_count,
            entry.comments_count,
            entry.shares_count,
            entry.views_count,
        ]
    )


def update_entries_from_form(db: Session, run_id: int, form: Any) -> int:
    run = db.get(MediaMeasurementRun, run_id)
    if not run:
        raise ValueError("Medición no encontrada.")
    if run.status == "FINALIZED":
        raise ValueError("La medición ya está finalizada. No se pueden modificar datos.")

    entries = db.query(MediaMeasurementEntry).filter(MediaMeasurementEntry.measurement_run_id == run_id).all()
    updated = 0
    for entry in entries:
        prefix = f"entry_{entry.id}_"
        entry.followers_count = safe_int(form.get(prefix + "followers_count"))
        entry.posts_count = safe_int(form.get(prefix + "posts_count"))
        entry.reactions_count = safe_int(form.get(prefix + "reactions_count"))
        entry.comments_count = safe_int(form.get(prefix + "comments_count"))
        entry.shares_count = safe_int(form.get(prefix + "shares_count"))
        entry.views_count = safe_int(form.get(prefix + "views_count"))
        entry.notes = str(form.get(prefix + "notes") or "").strip() or None
        calculate_entry_fields(entry)
        db.add(entry)
        updated += 1

    run.updated_at = datetime.utcnow()
    db.add(run)
    db.commit()
    recalculate_measurement_scores(db, run_id)
    return updated


def recalculate_measurement_scores(db: Session, run_id: int) -> None:
    entries = db.query(MediaMeasurementEntry).filter(MediaMeasurementEntry.measurement_run_id == run_id).all()
    if not entries:
        return

    max_followers = max([(entry.followers_count or 0) if entry.platform != "WEB" else max(entry.followers_count or 0, entry.views_count or 0) for entry in entries] + [1])
    max_interactions = max([
        (entry.reactions_count or 0) + (entry.comments_count or 0) + (entry.shares_count or 0) for entry in entries
    ] + [1])
    max_posts = max([entry.posts_count or 0 for entry in entries] + [1])
    max_comments = max([entry.comments_count or 0 for entry in entries] + [1])
    max_viral = max([(entry.shares_count or 0) + (entry.views_count or 0) for entry in entries] + [1])

    for entry in entries:
        interactions = (entry.reactions_count or 0) + (entry.comments_count or 0) + (entry.shares_count or 0)
        viral = (entry.shares_count or 0) + (entry.views_count or 0)
        reach_base = (entry.followers_count or 0) if entry.platform != "WEB" else max(entry.followers_count or 0, entry.views_count or 0)
        reach_score = (reach_base / max_followers) * 100 if max_followers else 0
        interactions_score = (interactions / max_interactions) * 100 if max_interactions else 0
        engagement_score = min((entry.engagement_rate or 0) * 100, 100)
        activity_score = ((entry.posts_count or 0) / max_posts) * 100 if max_posts else 0
        conversation_score = ((entry.comments_count or 0) / max_comments) * 100 if max_comments else 0
        virality_score = (viral / max_viral) * 100 if max_viral else 0

        entry.influence_score = round(
            reach_score * 0.25
            + interactions_score * 0.25
            + engagement_score * 0.20
            + activity_score * 0.15
            + conversation_score * 0.10
            + virality_score * 0.05,
            2,
        )
        db.add(entry)
    db.commit()


def finalize_measurement_run(db: Session, run_id: int) -> MediaMeasurementRun:
    run = db.get(MediaMeasurementRun, run_id)
    if not run:
        raise ValueError("Medición no encontrada.")
    recalculate_measurement_scores(db, run_id)
    run.status = "FINALIZED"
    run.finalized_at = datetime.utcnow()
    db.add(run)
    db.commit()
    db.refresh(run)
    return run


def get_measurement_progress(db: Session, run_id: int) -> dict[str, int | float]:
    total = db.query(MediaMeasurementEntry).filter(MediaMeasurementEntry.measurement_run_id == run_id).count()
    completed = (
        db.query(MediaMeasurementEntry)
        .filter(MediaMeasurementEntry.measurement_run_id == run_id, MediaMeasurementEntry.is_completed.is_(True))
        .count()
    )
    pending = max(total - completed, 0)
    percent = round((completed / total) * 100, 1) if total else 0
    return {"total": total, "completed": completed, "pending": pending, "percent": percent}


def get_measurement_ranking(db: Session, run_id: int, *, show: str = "with_data") -> list[dict[str, Any]]:
    """Ranking agrupado por medio.

    show:
    - with_data: oculta medios sin ninguna fila cargada. Es el valor por defecto para evitar ranking lleno de ceros.
    - all: muestra todos los medios generados para la medición.
    - pending: muestra solo medios sin datos.
    """
    recalculate_measurement_scores(db, run_id)
    entries = (
        db.query(MediaMeasurementEntry)
        .options(
            joinedload(MediaMeasurementEntry.media_outlet),
            joinedload(MediaMeasurementEntry.social_account),
            joinedload(MediaMeasurementEntry.highlighted_posts),
        )
        .filter(MediaMeasurementEntry.measurement_run_id == run_id)
        .all()
    )
    by_outlet: dict[int, dict[str, Any]] = {}
    for entry in entries:
        outlet = entry.media_outlet
        bucket = by_outlet.setdefault(
            outlet.id,
            {
                "outlet": outlet,
                "entries": [],
                "followers": 0,
                "posts": 0,
                "reactions": 0,
                "comments": 0,
                "shares": 0,
                "views": 0,
                "score_total": 0.0,
                "platforms": set(),
                "completed_entries": 0,
                "highlighted_posts": 0,
            },
        )
        bucket["entries"].append(entry)
        bucket["followers"] += entry.followers_count or 0
        bucket["posts"] += entry.posts_count or 0
        bucket["reactions"] += entry.reactions_count or 0
        bucket["comments"] += entry.comments_count or 0
        bucket["shares"] += entry.shares_count or 0
        bucket["views"] += entry.views_count or 0
        bucket["score_total"] += entry.influence_score or 0
        bucket["platforms"].add(entry.platform)
        if entry.is_completed:
            bucket["completed_entries"] += 1
        bucket["highlighted_posts"] += len(entry.highlighted_posts or [])

    normalized_show = str(show or "with_data").strip().lower()
    ranking = []
    for bucket in by_outlet.values():
        entry_count = max(len(bucket["entries"]), 1)
        interactions = bucket["reactions"] + bucket["comments"] + bucket["shares"]
        engagement_base = bucket["followers"] or bucket["views"] or 0
        engagement = round((interactions / engagement_base), 6) if engagement_base else 0.0
        has_data = bool(
            bucket["followers"]
            or bucket["posts"]
            or bucket["reactions"]
            or bucket["comments"]
            or bucket["shares"]
            or bucket["views"]
        )
        if normalized_show == "with_data" and not has_data:
            continue
        if normalized_show == "pending" and has_data:
            continue
        ranking.append(
            {
                **bucket,
                "platforms": sorted(bucket["platforms"]),
                "interactions": interactions,
                "engagement_rate": engagement,
                "score_total": round(bucket["score_total"] / entry_count, 2),
                "has_data": has_data,
                "entries_count": entry_count,
            }
        )
    ranking.sort(key=lambda item: (item["has_data"], item["score_total"]), reverse=True)
    return ranking


def get_entry_for_posts(db: Session, run_id: int, entry_id: int) -> MediaMeasurementEntry | None:
    return (
        db.query(MediaMeasurementEntry)
        .options(
            joinedload(MediaMeasurementEntry.measurement_run),
            joinedload(MediaMeasurementEntry.media_outlet),
            joinedload(MediaMeasurementEntry.social_account),
        )
        .filter(MediaMeasurementEntry.measurement_run_id == run_id, MediaMeasurementEntry.id == entry_id)
        .first()
    )


def list_entry_posts(db: Session, entry_id: int) -> list[MediaMeasurementPost]:
    return (
        db.query(MediaMeasurementPost)
        .filter(MediaMeasurementPost.measurement_entry_id == entry_id)
        .order_by(MediaMeasurementPost.post_date.desc().nullslast(), MediaMeasurementPost.id.desc())
        .all()
    )


def create_entry_post(
    db: Session,
    *,
    entry: MediaMeasurementEntry,
    post_url: str,
    post_title: str | None,
    post_date: str | None,
    topic: str | None,
    sentiment: str | None,
    impact_level: str | None,
    reactions_count: Any,
    comments_count: Any,
    shares_count: Any,
    views_count: Any,
    notes: str | None,
) -> MediaMeasurementPost:
    run = entry.measurement_run
    if run.status == "FINALIZED":
        raise ValueError("La medición ya está finalizada. No se pueden agregar publicaciones.")
    url = clean_text(post_url, 1000)
    if not url:
        raise ValueError("El link de la publicación es obligatorio.")
    if not (url.startswith("http://") or url.startswith("https://")):
        raise ValueError("El link de la publicación debe comenzar con http:// o https://.")

    post = MediaMeasurementPost(
        measurement_entry_id=entry.id,
        media_outlet_id=entry.media_outlet_id,
        platform=entry.platform,
        post_url=url,
        post_title=clean_text(post_title, 500),
        post_date=parse_optional_iso_date(post_date, "Fecha de publicación"),
        topic=clean_text(topic, 120),
        sentiment=normalize_choice(sentiment, SENTIMENTS),
        impact_level=normalize_choice(impact_level, IMPACT_LEVELS),
        reactions_count=safe_int(reactions_count),
        comments_count=safe_int(comments_count),
        shares_count=safe_int(shares_count),
        views_count=safe_int(views_count),
        notes=clean_text(notes),
    )
    db.add(post)
    run.updated_at = datetime.utcnow()
    db.add(run)
    db.commit()
    db.refresh(post)
    return post


def delete_entry_post(db: Session, *, run_id: int, entry_id: int, post_id: int) -> None:
    entry = get_entry_for_posts(db, run_id, entry_id)
    if not entry:
        raise ValueError("Fila de medición no encontrada.")
    if entry.measurement_run.status == "FINALIZED":
        raise ValueError("La medición ya está finalizada. No se pueden eliminar publicaciones.")
    post = (
        db.query(MediaMeasurementPost)
        .filter(MediaMeasurementPost.id == post_id, MediaMeasurementPost.measurement_entry_id == entry_id)
        .first()
    )
    if not post:
        raise ValueError("Publicación no encontrada.")
    db.delete(post)
    entry.measurement_run.updated_at = datetime.utcnow()
    db.add(entry.measurement_run)
    db.commit()


def delete_measurement_run(db: Session, run_id: int) -> bool:
    """Elimina una medición completa y sus datos asociados.

    Se borran explícitamente publicaciones destacadas y filas de carga para no depender
    de cascadas ya existentes en bases que fueron evolucionando sin migraciones.
    """
    run = db.get(MediaMeasurementRun, run_id)
    if not run:
        return False

    entry_ids = [
        row[0]
        for row in db.query(MediaMeasurementEntry.id)
        .filter(MediaMeasurementEntry.measurement_run_id == run_id)
        .all()
    ]
    if entry_ids:
        db.query(MediaMeasurementPost).filter(MediaMeasurementPost.measurement_entry_id.in_(entry_ids)).delete(synchronize_session=False)
        db.query(MediaMeasurementEntry).filter(MediaMeasurementEntry.id.in_(entry_ids)).delete(synchronize_session=False)

    db.delete(run)
    db.commit()
    return True
