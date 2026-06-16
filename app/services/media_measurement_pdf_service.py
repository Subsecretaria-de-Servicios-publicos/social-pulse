from __future__ import annotations

import html
import re
from io import BytesIO
from typing import Any

from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

PLATFORM_LABELS = {
    "FACEBOOK": "Facebook",
    "INSTAGRAM": "Instagram",
    "TIKTOK": "TikTok",
    "WEB": "Sitio web",
}
PLATFORM_ORDER = ("FACEBOOK", "INSTAGRAM", "TIKTOK", "WEB")


def _safe(value: Any, default: str = "-") -> str:
    if value is None:
        return default
    text = str(value).strip()
    return text if text else default


def _clean_pdf_text(value: Any) -> str:
    text = _safe(value, "")
    replacements = {
        "👍": "[me gusta]",
        "👎": "[no me gusta]",
        "❤️": "[me encanta]",
        "❤": "[me encanta]",
        "😂": "[risa]",
        "😮": "[asombro]",
        "😢": "[tristeza]",
        "😡": "[enojo]",
        "🥰": "[me importa]",
    }
    for old, new in replacements.items():
        text = text.replace(old, new)
    text = text.replace("\ufe0f", "").replace("\u200d", "")
    text = re.sub(r"[\U00010000-\U0010ffff]", "", text)
    text = re.sub(r"[ \t]+", " ", text)
    return text.strip()


def _pdf_html(value: Any) -> str:
    return html.escape(_clean_pdf_text(value)).replace("\n", "<br/>")


def _paragraph(value: Any, style: ParagraphStyle) -> Paragraph:
    return Paragraph(_pdf_html(value), style)


def _num(value: Any) -> str:
    try:
        return f"{int(value or 0):,}".replace(",", ".")
    except Exception:
        return "0"


def _float(value: Any, digits: int = 2) -> str:
    try:
        return f"{float(value or 0):.{digits}f}"
    except Exception:
        return f"{0:.{digits}f}"


def _short_url(value: str | None, max_len: int = 72) -> str:
    url = _safe(value, "")
    if len(url) <= max_len:
        return url
    return url[: max_len - 3] + "..."


def _impact_weight(value: str | None) -> int:
    mapping = {"ALTO": 3, "MEDIO": 2, "BAJO": 1}
    return mapping.get(str(value or "").upper(), 0)


def _collect_highlighted_posts(ranking: list[dict[str, Any]], platform: str | None = None) -> list[Any]:
    posts: list[Any] = []
    normalized_platform = str(platform or "").upper().strip() or None
    for row in ranking:
        for entry in row.get("entries", []) or []:
            if normalized_platform and entry.platform != normalized_platform:
                continue
            posts.extend(entry.highlighted_posts or [])
    posts.sort(
        key=lambda post: (
            _impact_weight(getattr(post, "impact_level", None)),
            (getattr(post, "reactions_count", 0) or 0)
            + (getattr(post, "comments_count", 0) or 0)
            + (getattr(post, "shares_count", 0) or 0)
            + (getattr(post, "views_count", 0) or 0),
        ),
        reverse=True,
    )
    return posts


def _entry_has_data(entry: Any) -> bool:
    return bool(
        (entry.followers_count or 0)
        or (entry.posts_count or 0)
        or (entry.reactions_count or 0)
        or (entry.comments_count or 0)
        or (entry.shares_count or 0)
        or (entry.views_count or 0)
    )


def _platform_rows(ranking: list[dict[str, Any]], platform: str) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    platform = str(platform or "").upper().strip()
    for row in ranking:
        outlet = row.get("outlet")
        for entry in row.get("entries", []) or []:
            if entry.platform != platform:
                continue
            if not _entry_has_data(entry):
                continue
            interactions = (entry.reactions_count or 0) + (entry.comments_count or 0) + (entry.shares_count or 0)
            rows.append(
                {
                    "outlet": outlet,
                    "entry": entry,
                    "score_total": entry.influence_score or 0,
                    "followers": entry.followers_count or 0,
                    "posts": entry.posts_count or 0,
                    "interactions": interactions,
                    "comments": entry.comments_count or 0,
                    "shares": entry.shares_count or 0,
                    "views": entry.views_count or 0,
                    "engagement_rate": entry.engagement_rate or 0,
                    "highlighted_posts": len(entry.highlighted_posts or []),
                }
            )
    rows.sort(key=lambda item: item["score_total"], reverse=True)
    return rows


def _platform_summary_text(platform: str, rows: list[dict[str, Any]]) -> str:
    label = PLATFORM_LABELS.get(platform, platform)
    if not rows:
        return f"No hay datos cargados para {label} en esta medición."
    top = rows[0]
    total_audience = sum(row["followers"] for row in rows)
    total_interactions = sum(row["interactions"] for row in rows)
    total_views = sum(row["views"] for row in rows)
    return (
        f"En {label}, el medio mejor posicionado es {top['outlet'].name}, con un score de {_float(top['score_total'])}. "
        f"La plataforma registra {_num(len(rows))} medios con datos, {_num(total_audience)} de audiencia/seguidores, "
        f"{_num(total_interactions)} interacciones y {_num(total_views)} visualizaciones/lecturas cargadas."
    )


def _make_styles() -> dict[str, ParagraphStyle]:
    styles = getSampleStyleSheet()
    return {
        "title": ParagraphStyle(
            "ReportTitle",
            parent=styles["Title"],
            fontName="Helvetica-Bold",
            fontSize=17,
            leading=21,
            alignment=TA_LEFT,
            textColor=colors.HexColor("#0f172a"),
            spaceAfter=8,
        ),
        "h2": ParagraphStyle(
            "SectionTitle",
            parent=styles["Heading2"],
            fontName="Helvetica-Bold",
            fontSize=12,
            leading=15,
            textColor=colors.HexColor("#0f172a"),
            spaceBefore=10,
            spaceAfter=7,
        ),
        "h3": ParagraphStyle(
            "PlatformTitle",
            parent=styles["Heading3"],
            fontName="Helvetica-Bold",
            fontSize=10.5,
            leading=13,
            textColor=colors.HexColor("#0f766e"),
            spaceBefore=8,
            spaceAfter=6,
        ),
        "body": ParagraphStyle(
            "Body",
            parent=styles["BodyText"],
            fontName="Helvetica",
            fontSize=8.5,
            leading=11.5,
            textColor=colors.HexColor("#1f2937"),
            spaceAfter=5,
        ),
        "small": ParagraphStyle(
            "Small",
            parent=styles["BodyText"],
            fontName="Helvetica",
            fontSize=7.4,
            leading=9.5,
            textColor=colors.HexColor("#64748b"),
        ),
        "table_small": ParagraphStyle(
            "TableSmall",
            parent=styles["BodyText"],
            fontName="Helvetica",
            fontSize=7,
            leading=8.5,
            textColor=colors.HexColor("#111827"),
        ),
    }


def _make_doc(buffer: BytesIO, title: str) -> SimpleDocTemplate:
    return SimpleDocTemplate(
        buffer,
        pagesize=A4,
        rightMargin=1.35 * cm,
        leftMargin=1.35 * cm,
        topMargin=1.25 * cm,
        bottomMargin=1.25 * cm,
        title=title,
    )


def _append_kpis(story: list[Any], progress: dict[str, Any], ranking: list[dict[str, Any]]) -> None:
    total_followers = sum(row.get("followers", 0) or 0 for row in ranking)
    total_posts = sum(row.get("posts", 0) or 0 for row in ranking)
    total_interactions = sum(row.get("interactions", 0) or 0 for row in ranking)
    kpi_data = [
        ["Medios con datos", "Avance de carga", "Seguidores", "Publicaciones", "Interacciones"],
        [
            _num(len(ranking)),
            f"{_num(progress.get('completed'))}/{_num(progress.get('total'))} ({_float(progress.get('percent'), 1)}%)",
            _num(total_followers),
            _num(total_posts),
            _num(total_interactions),
        ],
    ]
    kpi_table = Table(kpi_data, colWidths=[3.2 * cm, 4.1 * cm, 3.2 * cm, 3.2 * cm, 3.2 * cm])
    kpi_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#ecfdf5")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.HexColor("#334155")),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTNAME", (0, 1), (-1, 1), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 7.5),
                ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#dbe3ef")),
                ("TOPPADDING", (0, 0), (-1, -1), 7),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
            ]
        )
    )
    story.append(kpi_table)
    story.append(Spacer(1, 9))


def _append_general_ranking_table(story: list[Any], ranking: list[dict[str, Any]], table_small: ParagraphStyle) -> None:
    ranking_data: list[list[Any]] = [["#", "Medio", "Fuentes", "Score", "Aud./Seg.", "Pub.", "Inter.", "Coment.", "Comp.", "Views", "Links"]]
    for idx, row in enumerate(ranking[:30], start=1):
        ranking_data.append(
            [
                str(idx),
                _paragraph(f"{row['outlet'].name}\n{row['outlet'].locality or '-'}", table_small),
                _paragraph(", ".join(row.get("platforms") or []), table_small),
                _float(row.get("score_total")),
                _num(row.get("followers")),
                _num(row.get("posts")),
                _num(row.get("interactions")),
                _num(row.get("comments")),
                _num(row.get("shares")),
                _num(row.get("views")),
                _num(row.get("highlighted_posts")),
            ]
        )
    if len(ranking_data) == 1:
        ranking_data.append(["-", "Sin datos", "-", "0", "0", "0", "0", "0", "0", "0", "0"])

    ranking_table = Table(
        ranking_data,
        colWidths=[0.65 * cm, 3.4 * cm, 2.2 * cm, 1.35 * cm, 1.55 * cm, 1.25 * cm, 1.55 * cm, 1.45 * cm, 1.35 * cm, 1.35 * cm, 1.05 * cm],
        repeatRows=1,
    )
    ranking_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#f1f5f9")),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 6.4),
                ("ALIGN", (0, 0), (0, -1), "CENTER"),
                ("ALIGN", (3, 1), (-1, -1), "RIGHT"),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#e2e8f0")),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ]
        )
    )
    story.append(ranking_table)


def _append_platform_table(story: list[Any], rows: list[dict[str, Any]], table_small: ParagraphStyle) -> None:
    data: list[list[Any]] = [["#", "Medio", "Score", "Aud./Seg.", "Pub.", "Inter.", "Coment.", "Comp.", "Views", "Eng.", "Links"]]
    for idx, row in enumerate(rows[:25], start=1):
        data.append(
            [
                str(idx),
                _paragraph(f"{row['outlet'].name}\n{row['outlet'].locality or '-'}", table_small),
                _float(row.get("score_total")),
                _num(row.get("followers")),
                _num(row.get("posts")),
                _num(row.get("interactions")),
                _num(row.get("comments")),
                _num(row.get("shares")),
                _num(row.get("views")),
                _float(row.get("engagement_rate"), 4),
                _num(row.get("highlighted_posts")),
            ]
        )
    if len(data) == 1:
        data.append(["-", "Sin datos", "0", "0", "0", "0", "0", "0", "0", "0.0000", "0"])
    table = Table(
        data,
        colWidths=[0.65 * cm, 3.6 * cm, 1.4 * cm, 1.65 * cm, 1.15 * cm, 1.45 * cm, 1.35 * cm, 1.25 * cm, 1.35 * cm, 1.25 * cm, 1.05 * cm],
        repeatRows=1,
    )
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#ecfeff")),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 6.4),
                ("ALIGN", (0, 0), (0, -1), "CENTER"),
                ("ALIGN", (2, 1), (-1, -1), "RIGHT"),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#e2e8f0")),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ]
        )
    )
    story.append(table)


def _append_posts_table(story: list[Any], posts: list[Any], body_style: ParagraphStyle, table_small: ParagraphStyle) -> None:
    if not posts:
        story.append(_paragraph("No se cargaron publicaciones destacadas para esta medición.", body_style))
        return
    post_data: list[list[Any]] = [["Medio / red", "Fecha", "Tema", "Impacto", "Métricas", "Link / descripción"]]
    for post in posts[:25]:
        metrics = (
            f"R: {_num(post.reactions_count)}\n"
            f"C: {_num(post.comments_count)}\n"
            f"Comp: {_num(post.shares_count)}\n"
            f"Views: {_num(post.views_count)}"
        )
        desc_parts = []
        if getattr(post, "post_title", None):
            desc_parts.append(post.post_title)
        desc_parts.append(_short_url(post.post_url))
        if getattr(post, "notes", None):
            desc_parts.append(post.notes)
        post_data.append(
            [
                _paragraph(f"{post.media_outlet.name}\n{post.platform}", table_small),
                post.post_date.strftime("%d/%m/%Y") if post.post_date else "-",
                _paragraph(post.topic or "-", table_small),
                _paragraph(f"{post.impact_level or '-'}\n{post.sentiment or '-'}", table_small),
                _paragraph(metrics, table_small),
                _paragraph("\n".join(desc_parts), table_small),
            ]
        )
    posts_table = Table(post_data, colWidths=[3.0 * cm, 1.7 * cm, 2.3 * cm, 2.0 * cm, 2.1 * cm, 6.0 * cm], repeatRows=1)
    posts_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#f8fafc")),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 6.5),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#e2e8f0")),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ]
        )
    )
    story.append(posts_table)


def build_measurement_ranking_pdf(run: Any, ranking: list[dict[str, Any]], progress: dict[str, Any]) -> bytes:
    """Genera informe general e incluye análisis separado por plataformas."""
    buffer = BytesIO()
    title = f"Informe de influencia digital - {run.name}"
    doc = _make_doc(buffer, title)
    styles = _make_styles()

    story: list[Any] = []
    story.append(_paragraph(title, styles["title"]))
    period_text = f"Período analizado: {run.period_start.strftime('%d/%m/%Y')} al {run.period_end.strftime('%d/%m/%Y')}"
    if getattr(run, "locality_filter", None):
        period_text += f" · Localidad: {run.locality_filter}"
    period_text += f" · Estado: {run.status}"
    story.append(_paragraph(period_text, styles["small"]))
    story.append(Spacer(1, 8))

    _append_kpis(story, progress, ranking)

    top = ranking[0] if ranking else None
    total_highlighted = sum(row.get("highlighted_posts", 0) or 0 for row in ranking)
    story.append(_paragraph("Resumen ejecutivo", styles["h2"]))
    if top:
        summary = (
            f"El medio mejor posicionado en el período es {top['outlet'].name}, con un score de {_float(top.get('score_total'))}. "
            f"El ranking general consolida redes sociales y sitio web. Además, este informe incorpora una lectura separada por plataforma "
            f"para comparar Facebook, Instagram, TikTok y Web sin mezclar lógicas de alcance diferentes. Se registraron {total_highlighted} publicaciones destacadas "
            f"como evidencia cualitativa del comportamiento observado."
        )
    else:
        summary = "No hay datos cargados para generar conclusiones del período."
    story.append(_paragraph(summary, styles["body"]))

    story.append(_paragraph("Fórmula del índice", styles["h2"]))
    story.append(
        _paragraph(
            "25% alcance base, 25% interacciones del período, 20% engagement relativo, "
            "15% actividad/publicaciones/notas web, 10% conversación/comentarios y 5% viralidad/compartidos o visualizaciones.",
            styles["body"],
        )
    )

    story.append(_paragraph("Informe general: ranking de influencia digital", styles["h2"]))
    _append_general_ranking_table(story, ranking, styles["table_small"])

    story.append(PageBreak())
    story.append(_paragraph("Informe separado por plataformas", styles["title"]))
    story.append(
        _paragraph(
            "Esta sección separa el desempeño por fuente. Permite identificar qué medio domina cada canal y evita comparar directamente métricas de naturaleza distinta, por ejemplo seguidores de Facebook contra lecturas web o visualizaciones de TikTok.",
            styles["body"],
        )
    )
    for platform in PLATFORM_ORDER:
        rows = _platform_rows(ranking, platform)
        story.append(_paragraph(PLATFORM_LABELS.get(platform, platform), styles["h3"]))
        story.append(_paragraph(_platform_summary_text(platform, rows), styles["body"]))
        _append_platform_table(story, rows, styles["table_small"])
        story.append(Spacer(1, 8))

    posts = _collect_highlighted_posts(ranking)
    story.append(_paragraph("Publicaciones destacadas", styles["h2"]))
    _append_posts_table(story, posts, styles["body"], styles["table_small"])

    story.append(Spacer(1, 8))
    story.append(_paragraph("Nota metodológica", styles["h2"]))
    story.append(
        _paragraph(
            "El informe utiliza los datos cargados manualmente o importados en la medición del sistema. "
            "El ranking general resume la influencia total por medio. Los rankings por plataforma sirven para interpretación comparativa por canal y no reemplazan la lectura consolidada.",
            styles["small"],
        )
    )

    doc.build(story)
    return buffer.getvalue()


def build_measurement_platform_pdf(run: Any, ranking: list[dict[str, Any]], progress: dict[str, Any], platform: str) -> bytes:
    """Genera un informe PDF específico para una plataforma."""
    platform = str(platform or "").upper().strip()
    if platform not in PLATFORM_ORDER:
        platform = "FACEBOOK"
    label = PLATFORM_LABELS.get(platform, platform)
    buffer = BytesIO()
    title = f"Informe de influencia por plataforma - {label} - {run.name}"
    doc = _make_doc(buffer, title)
    styles = _make_styles()
    rows = _platform_rows(ranking, platform)
    posts = _collect_highlighted_posts(ranking, platform)

    story: list[Any] = []
    story.append(_paragraph(title, styles["title"]))
    period_text = f"Período analizado: {run.period_start.strftime('%d/%m/%Y')} al {run.period_end.strftime('%d/%m/%Y')}"
    if getattr(run, "locality_filter", None):
        period_text += f" · Localidad: {run.locality_filter}"
    period_text += f" · Estado: {run.status}"
    story.append(_paragraph(period_text, styles["small"]))
    story.append(Spacer(1, 8))

    story.append(_paragraph("Resumen de plataforma", styles["h2"]))
    story.append(_paragraph(_platform_summary_text(platform, rows), styles["body"]))

    kpi_data = [
        ["Medios", "Aud./Seg.", "Publicaciones", "Interacciones", "Views"],
        [
            _num(len(rows)),
            _num(sum(row["followers"] for row in rows)),
            _num(sum(row["posts"] for row in rows)),
            _num(sum(row["interactions"] for row in rows)),
            _num(sum(row["views"] for row in rows)),
        ],
    ]
    kpi_table = Table(kpi_data, colWidths=[3.2 * cm, 3.2 * cm, 3.2 * cm, 3.2 * cm, 3.2 * cm])
    kpi_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#ecfdf5")),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTNAME", (0, 1), (-1, 1), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 7.5),
                ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#dbe3ef")),
                ("TOPPADDING", (0, 0), (-1, -1), 7),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
            ]
        )
    )
    story.append(kpi_table)
    story.append(Spacer(1, 9))

    story.append(_paragraph(f"Ranking específico de {label}", styles["h2"]))
    _append_platform_table(story, rows, styles["table_small"])

    story.append(_paragraph("Publicaciones destacadas de la plataforma", styles["h2"]))
    _append_posts_table(story, posts, styles["body"], styles["table_small"])

    story.append(Spacer(1, 8))
    story.append(_paragraph("Nota metodológica", styles["h2"]))
    story.append(
        _paragraph(
            "Este informe separa la lectura de una plataforma específica. Se recomienda usarlo junto al informe general para evitar conclusiones sesgadas por diferencias naturales entre redes sociales y sitio web.",
            styles["small"],
        )
    )

    doc.build(story)
    return buffer.getvalue()


def build_report_filename(run: Any) -> str:
    raw = f"informe_medios_{run.id}_{run.name}_{run.period_start}_{run.period_end}"
    clean = re.sub(r"[^a-zA-Z0-9_-]+", "_", raw).strip("_").lower()
    return f"{clean[:120]}.pdf"


def build_platform_report_filename(run: Any, platform: str) -> str:
    raw = f"informe_medios_{run.id}_{run.name}_{platform}_{run.period_start}_{run.period_end}"
    clean = re.sub(r"[^a-zA-Z0-9_-]+", "_", raw).strip("_").lower()
    return f"{clean[:120]}.pdf"
