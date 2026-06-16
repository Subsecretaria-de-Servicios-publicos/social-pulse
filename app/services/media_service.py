from __future__ import annotations

import math
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session, joinedload

from app.models.media import (
    MediaContact,
    MediaInfluenceScore,
    MediaMetricsSnapshot,
    MediaOutlet,
    MediaSocialAccount,
)

PLATFORMS = ("FACEBOOK", "INSTAGRAM", "TIKTOK", "WEB")
LOCALITY_WEIGHTS = {
    "capital": 100,
    "salta": 100,
    "orán": 85,
    "oran": 85,
    "tartagal": 80,
    "metán": 75,
    "metan": 75,
    "cafayate": 70,
    "j. v. gonzález": 65,
    "j v gonzález": 65,
    "j v gonzalez": 65,
}


@dataclass
class ImportResult:
    created: int = 0
    updated: int = 0
    social_accounts_upserted: int = 0
    contacts_created: int = 0
    skipped: int = 0
    errors: list[str] | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "created": self.created,
            "updated": self.updated,
            "social_accounts_upserted": self.social_accounts_upserted,
            "contacts_created": self.contacts_created,
            "skipped": self.skipped,
            "errors": self.errors or [],
        }


def clean_text(value: Any) -> str:
    if value is None:
        return ""
    return str(value).strip()


def normalize_name(value: str) -> str:
    return re.sub(r"\s+", " ", clean_text(value))


def normalize_url(value: Any) -> str:
    text = clean_text(value)
    if not text:
        return ""
    if text.lower() in {"no", "s/d", "sd", "sin datos", "-"}:
        return ""
    if text.startswith("@"):  # usuario suelto; se guarda como url relativa visible
        return text
    if not re.match(r"^https?://", text, flags=re.I):
        if "." in text or "/" in text:
            text = "https://" + text
    return text


def username_from_url(url: str) -> str:
    url = clean_text(url)
    if not url:
        return ""
    if url.startswith("@"):
        return url[1:].strip()
    try:
        parsed = urlparse(url if re.match(r"^https?://", url, flags=re.I) else "https://" + url)
        path = parsed.path.strip("/")
        if not path:
            return ""
        first = path.split("/")[0]
        return first.strip("@")
    except Exception:
        return ""


def _header_index(row: tuple[Any, ...]) -> dict[str, int]:
    aliases = {
        "medio": "medio",
        "medios": "medio",
        "nombre": "medio",
        "localidad": "localidad",
        "zona": "localidad",
        "web": "web",
        "sitio": "web",
        "sitio web": "web",
        "facebook": "facebook",
        "fb": "facebook",
        "instagram": "instagram",
        "ig": "instagram",
        "tiktok": "tiktok",
        "tik tok": "tiktok",
        "contacto": "contacto",
        "telefono": "telefono",
        "teléfono": "telefono",
        "celular": "telefono",
    }
    result: dict[str, int] = {}
    for idx, cell in enumerate(row):
        key = clean_text(cell).lower()
        key = aliases.get(key, key)
        if key:
            result[key] = idx
    return result


def _cell(row: tuple[Any, ...], headers: dict[str, int], key: str) -> str:
    idx = headers.get(key)
    if idx is None or idx >= len(row):
        return ""
    return clean_text(row[idx])


def get_or_create_outlet(db: Session, name: str, locality: str = "", website_url: str = "") -> tuple[MediaOutlet, bool]:
    normalized = normalize_name(name)
    outlet = db.scalar(select(MediaOutlet).where(func.lower(MediaOutlet.name) == normalized.lower()))
    if outlet:
        changed = False
        if locality and outlet.locality != locality:
            outlet.locality = locality
            changed = True
        if website_url and outlet.website_url != website_url:
            outlet.website_url = website_url
            changed = True
        if changed:
            db.add(outlet)
        return outlet, False

    outlet = MediaOutlet(name=normalized, locality=locality or None, website_url=website_url or None)
    db.add(outlet)
    db.flush()
    return outlet, True


def upsert_social_account(db: Session, outlet: MediaOutlet, platform: str, url: str) -> bool:
    platform = platform.upper().strip()
    url = normalize_url(url)
    if not url:
        return False

    account = db.scalar(
        select(MediaSocialAccount).where(
            MediaSocialAccount.media_outlet_id == outlet.id,
            MediaSocialAccount.platform == platform,
        )
    )
    username = username_from_url(url)
    if account:
        account.url = url
        account.username = username or account.username
        account.is_active = True
        db.add(account)
    else:
        db.add(
            MediaSocialAccount(
                media_outlet_id=outlet.id,
                platform=platform,
                url=url,
                username=username or None,
                is_active=True,
            )
        )
    return True


def import_media_excel(db: Session, file_path: str | Path) -> ImportResult:
    try:
        from openpyxl import load_workbook
    except ImportError as exc:
        raise RuntimeError("Falta instalar openpyxl. Ejecutá: pip install openpyxl") from exc

    result = ImportResult(errors=[])
    workbook = load_workbook(filename=str(file_path), data_only=True)
    sheet = workbook.active
    rows = list(sheet.iter_rows(values_only=True))
    if not rows:
        return result

    header_row_idx = 0
    headers: dict[str, int] = {}
    for idx, row in enumerate(rows[:10]):
        candidate = _header_index(row)
        if "medio" in candidate:
            headers = candidate
            header_row_idx = idx
            break
    if "medio" not in headers:
        raise ValueError("No se encontró la columna 'Medio' en el Excel.")

    last_outlet: MediaOutlet | None = None

    for row_number, row in enumerate(rows[header_row_idx + 1 :], start=header_row_idx + 2):
        medio = normalize_name(_cell(row, headers, "medio"))
        localidad = normalize_name(_cell(row, headers, "localidad"))
        web = normalize_url(_cell(row, headers, "web"))
        facebook = normalize_url(_cell(row, headers, "facebook"))
        instagram = normalize_url(_cell(row, headers, "instagram"))
        tiktok = normalize_url(_cell(row, headers, "tiktok"))
        contacto = normalize_name(_cell(row, headers, "contacto"))
        telefono = normalize_name(_cell(row, headers, "telefono"))

        if not any([medio, localidad, web, facebook, instagram, tiktok, contacto, telefono]):
            continue

        # Caso contacto: filas que traen persona/teléfono sin datos suficientes de medio principal.
        if contacto and not medio and last_outlet:
            db.add(MediaContact(media_outlet_id=last_outlet.id, full_name=contacto, phone=telefono or None))
            result.contacts_created += 1
            continue

        if not medio:
            result.skipped += 1
            result.errors.append(f"Fila {row_number}: sin nombre de medio.")
            continue

        # Evita cargar filas de texto administrativo como si fueran medios.
        if medio.lower() in {"redes sociales", "contactos", "contacto", "medios"}:
            result.skipped += 1
            continue

        outlet, created = get_or_create_outlet(db, medio, localidad, web)
        last_outlet = outlet
        if created:
            result.created += 1
        else:
            result.updated += 1

        for platform, url in (
            ("FACEBOOK", facebook),
            ("INSTAGRAM", instagram),
            ("TIKTOK", tiktok),
        ):
            if upsert_social_account(db, outlet, platform, url):
                result.social_accounts_upserted += 1

        if contacto:
            existing_contact = db.scalar(
                select(MediaContact).where(
                    MediaContact.media_outlet_id == outlet.id,
                    func.lower(MediaContact.full_name) == contacto.lower(),
                )
            )
            if not existing_contact:
                db.add(MediaContact(media_outlet_id=outlet.id, full_name=contacto, phone=telefono or None))
                result.contacts_created += 1

    db.commit()
    return result


def list_media_outlets(db: Session, q: str = "", locality: str = "", page: int = 1, per_page: int = 20) -> dict[str, Any]:
    query = db.query(MediaOutlet).options(joinedload(MediaOutlet.social_accounts)).filter(MediaOutlet.is_active.is_(True))
    q = clean_text(q)
    locality = clean_text(locality)
    if q:
        like = f"%{q}%"
        query = query.filter(or_(MediaOutlet.name.ilike(like), MediaOutlet.website_url.ilike(like)))
    if locality:
        query = query.filter(MediaOutlet.locality == locality)

    total = query.count()
    pages = max(math.ceil(total / per_page), 1)
    page = min(max(page, 1), pages)
    items = (
        query.order_by(MediaOutlet.name.asc())
        .offset((page - 1) * per_page)
        .limit(per_page)
        .all()
    )
    localities = [r[0] for r in db.query(MediaOutlet.locality).filter(MediaOutlet.is_active.is_(True), MediaOutlet.locality.isnot(None)).distinct().order_by(MediaOutlet.locality.asc()).all()]
    return {"items": items, "total": total, "pages": pages, "page": page, "localities": localities}


def get_media_dashboard(db: Session) -> dict[str, Any]:
    total_outlets = db.query(MediaOutlet).filter(MediaOutlet.is_active.is_(True)).count()
    total_accounts = db.query(MediaSocialAccount).filter(MediaSocialAccount.is_active.is_(True)).count()
    active_accounts = db.query(MediaSocialAccount).filter(MediaSocialAccount.is_active.is_(True)).count()
    by_platform = {
        platform: db.query(MediaSocialAccount).filter(MediaSocialAccount.platform == platform, MediaSocialAccount.is_active.is_(True)).count()
        for platform in ("FACEBOOK", "INSTAGRAM", "TIKTOK")
    }
    by_platform["WEB"] = db.query(MediaOutlet).filter(MediaOutlet.is_active.is_(True), MediaOutlet.website_url.isnot(None), MediaOutlet.website_url != "").count()
    by_locality = db.query(MediaOutlet.locality, func.count(MediaOutlet.id)).filter(MediaOutlet.is_active.is_(True)).group_by(MediaOutlet.locality).order_by(func.count(MediaOutlet.id).desc()).all()
    latest_scores = get_latest_ranking(db, limit=5)
    missing_networks = []
    for outlet in db.query(MediaOutlet).options(joinedload(MediaOutlet.social_accounts)).filter(MediaOutlet.is_active.is_(True)).order_by(MediaOutlet.name.asc()).limit(100).all():
        present = {a.platform for a in outlet.social_accounts if a.is_active}
        if outlet.website_url:
            present.add("WEB")
        missing = [p for p in PLATFORMS if p not in present]
        if missing:
            missing_networks.append({"outlet": outlet, "missing": missing})
    return {
        "total_outlets": total_outlets,
        "total_accounts": total_accounts,
        "active_accounts": active_accounts,
        "by_platform": by_platform,
        "by_locality": by_locality,
        "latest_scores": latest_scores,
        "missing_networks": missing_networks[:10],
    }


def latest_metrics_by_outlet(db: Session) -> dict[int, dict[str, MediaMetricsSnapshot]]:
    snapshots = (
        db.query(MediaMetricsSnapshot)
        .order_by(MediaMetricsSnapshot.media_outlet_id.asc(), MediaMetricsSnapshot.platform.asc(), MediaMetricsSnapshot.collected_at.desc())
        .all()
    )
    result: dict[int, dict[str, MediaMetricsSnapshot]] = {}
    for snap in snapshots:
        result.setdefault(snap.media_outlet_id, {})
        result[snap.media_outlet_id].setdefault(snap.platform, snap)
    return result


def calculate_influence_scores(db: Session) -> list[MediaInfluenceScore]:
    outlets = db.query(MediaOutlet).options(joinedload(MediaOutlet.social_accounts)).filter(MediaOutlet.is_active.is_(True)).all()
    metrics = latest_metrics_by_outlet(db)

    max_followers = 1
    max_activity = 1
    totals: dict[int, dict[str, Any]] = {}

    for outlet in outlets:
        platform_metrics = metrics.get(outlet.id, {})
        followers = sum(m.followers_count or 0 for m in platform_metrics.values())
        activity = sum((m.posts_count or 0) + (m.comments_count or 0) + (m.shares_count or 0) for m in platform_metrics.values())
        engagement_values = [m.engagement_rate or 0 for m in platform_metrics.values() if m.engagement_rate is not None]
        avg_engagement = sum(engagement_values) / len(engagement_values) if engagement_values else 0
        account_platforms = {a.platform for a in outlet.social_accounts if a.is_active}
        if outlet.website_url:
            account_platforms.add("WEB")
        totals[outlet.id] = {
            "followers": followers,
            "activity": activity,
            "avg_engagement": avg_engagement,
            "platforms": account_platforms,
        }
        max_followers = max(max_followers, followers)
        max_activity = max(max_activity, activity)

    created_scores: list[MediaInfluenceScore] = []
    for outlet in outlets:
        t = totals.get(outlet.id, {})
        followers = t.get("followers", 0)
        activity = t.get("activity", 0)
        avg_engagement = t.get("avg_engagement", 0)
        platforms = t.get("platforms", set())

        score_reach = min((followers / max_followers) * 100, 100) if max_followers else 0
        score_engagement = min(avg_engagement * 100, 100)
        score_activity = min((activity / max_activity) * 100, 100) if max_activity else 0
        score_multiplatform = min((len(platforms) / len(PLATFORMS)) * 100, 100)
        score_growth = 0.0  # se activa cuando existan dos o más mediciones históricas por medio
        locality_key = clean_text(outlet.locality).lower()
        score_territorial = LOCALITY_WEIGHTS.get(locality_key, 60 if locality_key else 40)

        score_total = (
            score_reach * 0.35
            + score_engagement * 0.25
            + score_activity * 0.15
            + score_multiplatform * 0.10
            + score_growth * 0.10
            + score_territorial * 0.05
        )

        score = MediaInfluenceScore(
            media_outlet_id=outlet.id,
            score_total=round(score_total, 2),
            score_reach=round(score_reach, 2),
            score_engagement=round(score_engagement, 2),
            score_activity=round(score_activity, 2),
            score_multiplatform=round(score_multiplatform, 2),
            score_growth=round(score_growth, 2),
            score_territorial=round(score_territorial, 2),
            details={
                "followers_total": followers,
                "activity_total": activity,
                "platforms": sorted(platforms),
                "formula": "35 alcance + 25 engagement + 15 actividad + 10 multiplataforma + 10 crecimiento + 5 territorio",
            },
        )
        db.add(score)
        created_scores.append(score)

    db.commit()
    return created_scores


def get_latest_ranking(db: Session, limit: int = 50) -> list[MediaInfluenceScore]:
    latest_ids = (
        db.query(func.max(MediaInfluenceScore.id).label("id"))
        .group_by(MediaInfluenceScore.media_outlet_id)
        .subquery()
    )
    return (
        db.query(MediaInfluenceScore)
        .join(latest_ids, MediaInfluenceScore.id == latest_ids.c.id)
        .options(joinedload(MediaInfluenceScore.media_outlet))
        .order_by(MediaInfluenceScore.score_total.desc())
        .limit(limit)
        .all()
    )


def save_manual_metrics(
    db: Session,
    outlet_id: int,
    platform: str,
    followers_count: int = 0,
    posts_count: int = 0,
    likes_count: int = 0,
    comments_count: int = 0,
    shares_count: int = 0,
    views_count: int = 0,
) -> MediaMetricsSnapshot:
    outlet = db.get(MediaOutlet, outlet_id)
    if not outlet:
        raise ValueError("Medio no encontrado.")
    platform = platform.upper().strip()
    account = None
    if platform != "WEB":
        account = db.scalar(
            select(MediaSocialAccount).where(
                MediaSocialAccount.media_outlet_id == outlet_id,
                MediaSocialAccount.platform == platform,
            )
        )
    interactions = likes_count + comments_count + shares_count
    if platform == "WEB":
        # En sitio web, followers_count puede representar audiencia/visitas estimadas.
        engagement_rate = (interactions / followers_count) if followers_count else 0.0
    else:
        engagement_rate = (interactions / followers_count) if followers_count else 0.0
    snap = MediaMetricsSnapshot(
        media_outlet_id=outlet_id,
        social_account_id=account.id if account else None,
        platform=platform,
        followers_count=max(followers_count, 0),
        posts_count=max(posts_count, 0),
        likes_count=max(likes_count, 0),
        comments_count=max(comments_count, 0),
        shares_count=max(shares_count, 0),
        views_count=max(views_count, 0),
        engagement_rate=round(engagement_rate, 6),
        source="manual",
        raw_data={"loaded_from": "admin_media_metrics_form"},
    )
    db.add(snap)
    db.commit()
    db.refresh(snap)
    return snap


def get_media_outlet(db: Session, outlet_id: int) -> MediaOutlet | None:
    return (
        db.query(MediaOutlet)
        .options(joinedload(MediaOutlet.social_accounts), joinedload(MediaOutlet.contacts))
        .filter(MediaOutlet.id == outlet_id)
        .first()
    )


def social_account_urls(outlet: MediaOutlet | None) -> dict[str, str]:
    result = {"FACEBOOK": "", "INSTAGRAM": "", "TIKTOK": ""}
    if not outlet:
        return result
    for account in outlet.social_accounts:
        if account.platform in result and account.is_active:
            result[account.platform] = account.url or ""
    return result


def sync_media_social_accounts(db: Session, outlet: MediaOutlet, urls: dict[str, str]) -> None:
    for platform in ("FACEBOOK", "INSTAGRAM", "TIKTOK"):
        url = normalize_url(urls.get(platform, ""))
        existing = db.scalar(
            select(MediaSocialAccount).where(
                MediaSocialAccount.media_outlet_id == outlet.id,
                MediaSocialAccount.platform == platform,
            )
        )
        if url:
            upsert_social_account(db, outlet, platform, url)
        elif existing:
            existing.is_active = False
            db.add(existing)


def create_media_outlet(
    db: Session,
    *,
    name: str,
    locality: str = "",
    website_url: str = "",
    facebook_url: str = "",
    instagram_url: str = "",
    tiktok_url: str = "",
    notes: str = "",
    is_active: bool = True,
) -> MediaOutlet:
    name = normalize_name(name)
    if not name:
        raise ValueError("El nombre del medio es obligatorio.")

    existing = db.scalar(select(MediaOutlet).where(func.lower(MediaOutlet.name) == name.lower()))
    if existing:
        raise ValueError("Ya existe un medio con ese nombre.")

    outlet = MediaOutlet(
        name=name,
        locality=normalize_name(locality) or None,
        website_url=normalize_url(website_url) or None,
        notes=clean_text(notes) or None,
        is_active=is_active,
    )
    db.add(outlet)
    db.flush()
    sync_media_social_accounts(
        db,
        outlet,
        {"FACEBOOK": facebook_url, "INSTAGRAM": instagram_url, "TIKTOK": tiktok_url},
    )
    db.commit()
    db.refresh(outlet)
    return outlet


def update_media_outlet(
    db: Session,
    outlet_id: int,
    *,
    name: str,
    locality: str = "",
    website_url: str = "",
    facebook_url: str = "",
    instagram_url: str = "",
    tiktok_url: str = "",
    notes: str = "",
    is_active: bool = True,
) -> MediaOutlet:
    outlet = get_media_outlet(db, outlet_id)
    if not outlet:
        raise ValueError("No se encontró el medio solicitado.")

    name = normalize_name(name)
    if not name:
        raise ValueError("El nombre del medio es obligatorio.")

    duplicated = db.scalar(
        select(MediaOutlet).where(
            func.lower(MediaOutlet.name) == name.lower(),
            MediaOutlet.id != outlet_id,
        )
    )
    if duplicated:
        raise ValueError("Ya existe otro medio con ese nombre.")

    outlet.name = name
    outlet.locality = normalize_name(locality) or None
    outlet.website_url = normalize_url(website_url) or None
    outlet.notes = clean_text(notes) or None
    outlet.is_active = is_active
    db.add(outlet)
    db.flush()
    sync_media_social_accounts(
        db,
        outlet,
        {"FACEBOOK": facebook_url, "INSTAGRAM": instagram_url, "TIKTOK": tiktok_url},
    )
    db.commit()
    db.refresh(outlet)
    return outlet


def deactivate_media_outlet(db: Session, outlet_id: int) -> bool:
    outlet = get_media_outlet(db, outlet_id)
    if not outlet:
        return False
    outlet.is_active = False
    for account in outlet.social_accounts:
        account.is_active = False
        db.add(account)
    db.add(outlet)
    db.commit()
    return True
