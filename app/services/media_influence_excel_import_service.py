from __future__ import annotations

import math
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.media import MediaMetricsSnapshot, MediaOutlet
from app.models.media_measurement import MediaMeasurementEntry, MediaMeasurementRun
from app.services.media_measurement_service import calculate_entry_fields, recalculate_measurement_scores
from app.services.media_service import get_or_create_outlet, normalize_url


@dataclass
class InfluenceWorkbookImportResult:
    run_id: int
    run_name: str
    rows_processed: int = 0
    outlets_created: int = 0
    outlets_updated: int = 0
    entries_created: int = 0
    metric_snapshots_created: int = 0
    skipped: int = 0
    warnings: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "run_name": self.run_name,
            "rows_processed": self.rows_processed,
            "outlets_created": self.outlets_created,
            "outlets_updated": self.outlets_updated,
            "entries_created": self.entries_created,
            "metric_snapshots_created": self.metric_snapshots_created,
            "skipped": self.skipped,
            "warnings": self.warnings,
        }


def _clean_text(value: Any) -> str:
    if value is None:
        return ""
    return " ".join(str(value).replace("\n", " ").split()).strip()


def _norm_key(value: Any) -> str:
    text = _clean_text(value).lower()
    text = unicodedata.normalize("NFKD", text)
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return " ".join(text.split())


def _safe_int(value: Any) -> int:
    if value is None or value == "":
        return 0
    try:
        if isinstance(value, str):
            text = value.strip().replace(".", "").replace(",", ".")
            if text in {"-", "—", "s/d", "sd"}:
                return 0
            return max(int(round(float(text))), 0)
        if isinstance(value, float) and math.isnan(value):
            return 0
        return max(int(round(float(value))), 0)
    except Exception:
        return 0


def _safe_float(value: Any) -> float:
    if value is None or value == "":
        return 0.0
    try:
        if isinstance(value, str):
            text = value.strip().replace("%", "").replace(",", ".")
            if text in {"-", "—", "s/d", "sd"}:
                return 0.0
            return max(float(text), 0.0)
        if isinstance(value, float) and math.isnan(value):
            return 0.0
        return max(float(value), 0.0)
    except Exception:
        return 0.0


def _engagement_percent(value: Any) -> float:
    """Devuelve engagement expresado como porcentaje humano: 0.8 significa 0,8%."""
    number = _safe_float(value)
    if 0 < number <= 1:
        # En la planilla original los datos aparecen como 0.8, 1.2, etc.
        # Si en algún Excel viene como formato porcentual 0.012, se conserva como 1.2%.
        # Para este caso, 0.8 debe interpretarse como 0,8%, no como 80%.
        return number
    return number


def _find_header(headers: dict[str, int], *needles: str) -> int | None:
    normalized_needles = [_norm_key(n) for n in needles]
    for key, idx in headers.items():
        if all(needle in key for needle in normalized_needles):
            return idx
    return None


def _cell(row: tuple[Any, ...], idx: int | None) -> Any:
    if idx is None or idx >= len(row):
        return None
    return row[idx]


def _estimated_interactions(followers: int, engagement_percent: float) -> int:
    if not followers or not engagement_percent:
        return 0
    return max(int(round(followers * (engagement_percent / 100.0))), 0)


def _upsert_outlet_from_row(
    db: Session,
    *,
    medio: str,
    localidad: str,
    tipo: str,
    website_url: str,
) -> tuple[MediaOutlet, bool]:
    outlet, created = get_or_create_outlet(db, medio, localidad, website_url)
    notes_parts = []
    if outlet.notes:
        notes_parts.append(outlet.notes)
    marker = "Importado desde planilla de influencia"
    if marker not in (outlet.notes or ""):
        notes_parts.append(marker)
    if tipo and f"Tipo de medio: {tipo}" not in " | ".join(notes_parts):
        notes_parts.append(f"Tipo de medio: {tipo}")
    outlet.notes = " | ".join(part for part in notes_parts if part) or None
    outlet.is_active = True
    db.add(outlet)
    return outlet, created


def _create_entry_and_snapshot(
    db: Session,
    *,
    run: MediaMeasurementRun,
    outlet: MediaOutlet,
    platform: str,
    followers_count: int = 0,
    posts_count: int = 0,
    reactions_count: int = 0,
    comments_count: int = 0,
    shares_count: int = 0,
    views_count: int = 0,
    notes: str | None = None,
    raw_data: dict[str, Any] | None = None,
) -> tuple[MediaMeasurementEntry, MediaMetricsSnapshot]:
    entry = MediaMeasurementEntry(
        measurement_run_id=run.id,
        media_outlet_id=outlet.id,
        social_account_id=None,
        platform=platform,
        followers_count=max(followers_count, 0),
        posts_count=max(posts_count, 0),
        reactions_count=max(reactions_count, 0),
        comments_count=max(comments_count, 0),
        shares_count=max(shares_count, 0),
        views_count=max(views_count, 0),
        notes=notes,
    )
    calculate_entry_fields(entry)
    db.add(entry)

    snapshot = MediaMetricsSnapshot(
        media_outlet_id=outlet.id,
        social_account_id=None,
        platform=platform,
        followers_count=max(followers_count, 0),
        posts_count=max(posts_count, 0),
        likes_count=max(reactions_count, 0),
        comments_count=max(comments_count, 0),
        shares_count=max(shares_count, 0),
        views_count=max(views_count, 0),
        engagement_rate=entry.engagement_rate or 0.0,
        source="influence_excel_import",
        raw_data=raw_data or {},
    )
    db.add(snapshot)
    return entry, snapshot


def import_influence_workbook(
    db: Session,
    file_path: str | Path,
    *,
    name: str,
    period_start: date,
    period_end: date,
    created_by_user_id: int | None = None,
) -> InfluenceWorkbookImportResult:
    """Importa la planilla Analisis_Influencia_Medios_Salta_FINAL_v2.xlsx.

    La hoja esperada es "Datos" con columnas:
    Medio, Localidad, Tipo, URL Web, Seguidores Facebook, Engagement Facebook,
    Seguidores Instagram, Engagement Instagram, Seguidores TikTok, Vistas prom. TikTok,
    Visitas/mes Web y Páginas por sesión.
    """
    try:
        from openpyxl import load_workbook
    except ImportError as exc:
        raise RuntimeError("Falta instalar openpyxl. Ejecutá: pip install openpyxl") from exc

    clean_name = _clean_text(name)
    if not clean_name:
        raise ValueError("El nombre de la medición es obligatorio.")
    if period_end < period_start:
        raise ValueError("La fecha hasta no puede ser menor que la fecha desde.")

    workbook = load_workbook(filename=str(file_path), data_only=True)
    if "Datos" not in workbook.sheetnames:
        raise ValueError("El Excel debe tener una hoja llamada 'Datos'.")
    sheet = workbook["Datos"]
    rows = list(sheet.iter_rows(values_only=True))
    if not rows:
        raise ValueError("La hoja 'Datos' está vacía.")

    header_row_idx = None
    headers: dict[str, int] = {}
    for idx, row in enumerate(rows[:20]):
        candidate = {_norm_key(cell): col for col, cell in enumerate(row) if _clean_text(cell)}
        if any("medio" == key or key.startswith("medio ") for key in candidate):
            header_row_idx = idx
            headers = candidate
            break
    if header_row_idx is None:
        raise ValueError("No se encontró la fila de encabezados con la columna 'Medio'.")

    idx_medio = _find_header(headers, "medio")
    idx_localidad = _find_header(headers, "localidad")
    idx_tipo = _find_header(headers, "tipo")
    idx_web_url = _find_header(headers, "url", "web") or _find_header(headers, "web")
    idx_fb_followers = _find_header(headers, "seguidores", "facebook")
    idx_fb_engagement = _find_header(headers, "engagement", "facebook")
    idx_ig_followers = _find_header(headers, "seguidores", "instagram")
    idx_ig_engagement = _find_header(headers, "engagement", "instagram")
    idx_tt_followers = _find_header(headers, "seguidores", "tiktok")
    idx_tt_views = _find_header(headers, "vistas", "tiktok")
    idx_web_visits = _find_header(headers, "visitas", "mes", "web") or _find_header(headers, "visitas", "web")
    idx_pages_session = _find_header(headers, "paginas", "sesion")
    idx_excel_score = _find_header(headers, "indice", "influencia")
    idx_excel_class = _find_header(headers, "clasificacion")

    if idx_medio is None:
        raise ValueError("No se pudo mapear la columna Medio.")

    run = MediaMeasurementRun(
        name=clean_name,
        period_start=period_start,
        period_end=period_end,
        locality_filter=None,
        platforms=["FACEBOOK", "INSTAGRAM", "TIKTOK", "WEB"],
        status="IN_PROGRESS",
        created_by_user_id=created_by_user_id,
    )
    db.add(run)
    db.flush()

    result = InfluenceWorkbookImportResult(run_id=run.id, run_name=run.name)

    for row_number, row in enumerate(rows[header_row_idx + 1 :], start=header_row_idx + 2):
        medio = _clean_text(_cell(row, idx_medio))
        if not medio:
            continue
        if medio.lower().startswith("totales") or medio.lower().startswith("total"):
            continue

        localidad = _clean_text(_cell(row, idx_localidad))
        tipo = _clean_text(_cell(row, idx_tipo))
        website_url = normalize_url(_cell(row, idx_web_url))

        has_any_metric = any(
            _safe_float(_cell(row, idx))
            for idx in [idx_fb_followers, idx_fb_engagement, idx_ig_followers, idx_ig_engagement, idx_tt_followers, idx_tt_views, idx_web_visits, idx_pages_session]
            if idx is not None
        )
        if not has_any_metric and not website_url:
            result.skipped += 1
            result.warnings.append(f"Fila {row_number}: '{medio}' sin métricas ni web; se omitió.")
            continue

        outlet, created = _upsert_outlet_from_row(
            db,
            medio=medio,
            localidad=localidad,
            tipo=tipo,
            website_url=website_url,
        )
        if created:
            result.outlets_created += 1
        else:
            result.outlets_updated += 1
        result.rows_processed += 1

        excel_score = _safe_float(_cell(row, idx_excel_score)) if idx_excel_score is not None else 0.0
        excel_class = _clean_text(_cell(row, idx_excel_class)) if idx_excel_class is not None else ""
        common_raw = {
            "excel_row": row_number,
            "tipo_medio": tipo,
            "excel_score": excel_score,
            "excel_classification": excel_class,
            "source_file_format": "Analisis_Influencia_Medios_Salta_FINAL_v2",
        }

        fb_followers = _safe_int(_cell(row, idx_fb_followers))
        fb_engagement_percent = _engagement_percent(_cell(row, idx_fb_engagement))
        fb_interactions = _estimated_interactions(fb_followers, fb_engagement_percent)
        if fb_followers or fb_engagement_percent:
            _create_entry_and_snapshot(
                db,
                run=run,
                outlet=outlet,
                platform="FACEBOOK",
                followers_count=fb_followers,
                reactions_count=fb_interactions,
                notes=f"Engagement Facebook importado: {fb_engagement_percent:g}%" if fb_engagement_percent else None,
                raw_data={**common_raw, "engagement_percent": fb_engagement_percent, "estimated_interactions": fb_interactions},
            )
            result.entries_created += 1
            result.metric_snapshots_created += 1

        ig_followers = _safe_int(_cell(row, idx_ig_followers))
        ig_engagement_percent = _engagement_percent(_cell(row, idx_ig_engagement))
        ig_interactions = _estimated_interactions(ig_followers, ig_engagement_percent)
        if ig_followers or ig_engagement_percent:
            _create_entry_and_snapshot(
                db,
                run=run,
                outlet=outlet,
                platform="INSTAGRAM",
                followers_count=ig_followers,
                reactions_count=ig_interactions,
                notes=f"Engagement Instagram importado: {ig_engagement_percent:g}%" if ig_engagement_percent else None,
                raw_data={**common_raw, "engagement_percent": ig_engagement_percent, "estimated_interactions": ig_interactions},
            )
            result.entries_created += 1
            result.metric_snapshots_created += 1

        tt_followers = _safe_int(_cell(row, idx_tt_followers))
        tt_views = _safe_int(_cell(row, idx_tt_views))
        if tt_followers or tt_views:
            _create_entry_and_snapshot(
                db,
                run=run,
                outlet=outlet,
                platform="TIKTOK",
                followers_count=tt_followers,
                views_count=tt_views,
                notes="Vistas promedio de TikTok importadas desde planilla." if tt_views else None,
                raw_data={**common_raw, "average_tiktok_views": tt_views},
            )
            result.entries_created += 1
            result.metric_snapshots_created += 1

        web_visits = _safe_int(_cell(row, idx_web_visits))
        pages_session = _safe_float(_cell(row, idx_pages_session))
        if web_visits or pages_session or website_url:
            notes = []
            if pages_session:
                notes.append(f"Páginas por sesión: {pages_session:g}")
            if website_url:
                notes.append(f"Web: {website_url}")
            _create_entry_and_snapshot(
                db,
                run=run,
                outlet=outlet,
                platform="WEB",
                followers_count=web_visits,
                views_count=web_visits,
                notes=" | ".join(notes) or None,
                raw_data={**common_raw, "monthly_web_visits": web_visits, "pages_per_session": pages_session, "website_url": website_url},
            )
            result.entries_created += 1
            result.metric_snapshots_created += 1

    if result.entries_created == 0:
        db.rollback()
        raise ValueError("No se pudieron importar métricas. Revisá que la hoja 'Datos' tenga valores cargados.")

    db.commit()
    recalculate_measurement_scores(db, run.id)
    db.refresh(run)
    return result
