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
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle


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


def _collect_highlighted_posts(ranking: list[dict[str, Any]]) -> list[Any]:
    posts: list[Any] = []
    for row in ranking:
        for entry in row.get("entries", []) or []:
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


def build_measurement_ranking_pdf(run: Any, ranking: list[dict[str, Any]], progress: dict[str, Any]) -> bytes:
    """Genera el informe PDF del ranking de influencia por período."""
    buffer = BytesIO()
    title = f"Informe de influencia digital - {run.name}"

    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        rightMargin=1.35 * cm,
        leftMargin=1.35 * cm,
        topMargin=1.25 * cm,
        bottomMargin=1.25 * cm,
        title=title,
    )

    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "ReportTitle",
        parent=styles["Title"],
        fontName="Helvetica-Bold",
        fontSize=17,
        leading=21,
        alignment=TA_LEFT,
        textColor=colors.HexColor("#0f172a"),
        spaceAfter=8,
    )
    h2_style = ParagraphStyle(
        "SectionTitle",
        parent=styles["Heading2"],
        fontName="Helvetica-Bold",
        fontSize=12,
        leading=15,
        textColor=colors.HexColor("#0f172a"),
        spaceBefore=10,
        spaceAfter=7,
    )
    body_style = ParagraphStyle(
        "Body",
        parent=styles["BodyText"],
        fontName="Helvetica",
        fontSize=8.5,
        leading=11.5,
        textColor=colors.HexColor("#1f2937"),
        spaceAfter=5,
    )
    small_style = ParagraphStyle(
        "Small",
        parent=styles["BodyText"],
        fontName="Helvetica",
        fontSize=7.4,
        leading=9.5,
        textColor=colors.HexColor("#64748b"),
    )
    table_small = ParagraphStyle(
        "TableSmall",
        parent=styles["BodyText"],
        fontName="Helvetica",
        fontSize=7,
        leading=8.5,
        textColor=colors.HexColor("#111827"),
    )

    story: list[Any] = []
    story.append(_paragraph(title, title_style))
    period_text = f"Período analizado: {run.period_start.strftime('%d/%m/%Y')} al {run.period_end.strftime('%d/%m/%Y')}"
    if getattr(run, "locality_filter", None):
        period_text += f" · Localidad: {run.locality_filter}"
    period_text += f" · Estado: {run.status}"
    story.append(_paragraph(period_text, small_style))
    story.append(Spacer(1, 8))

    top = ranking[0] if ranking else None
    total_followers = sum(row.get("followers", 0) or 0 for row in ranking)
    total_posts = sum(row.get("posts", 0) or 0 for row in ranking)
    total_interactions = sum(row.get("interactions", 0) or 0 for row in ranking)
    total_highlighted = sum(row.get("highlighted_posts", 0) or 0 for row in ranking)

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
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#eef2ff")),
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

    story.append(_paragraph("Resumen ejecutivo", h2_style))
    if top:
        summary = (
            f"El medio mejor posicionado en el período es {top['outlet'].name}, "
            f"con un score de {_float(top.get('score_total'))}. "
            f"El ranking se calculó usando alcance base, interacciones del período, engagement relativo, "
            f"actividad, conversación, viralidad y presencia web cuando esté cargada. Se registraron {total_highlighted} publicaciones destacadas "
            f"como evidencia cualitativa del comportamiento observado."
        )
    else:
        summary = "No hay datos cargados para generar conclusiones del período."
    story.append(_paragraph(summary, body_style))

    story.append(_paragraph("Fórmula del índice", h2_style))
    story.append(
        _paragraph(
            "25% alcance base, 25% interacciones del período, 20% engagement relativo, "
            "15% actividad/publicaciones/notas web, 10% conversación/comentarios y 5% viralidad/compartidos o visualizaciones.",
            body_style,
        )
    )

    story.append(_paragraph("Ranking de influencia digital", h2_style))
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

    posts = _collect_highlighted_posts(ranking)
    story.append(_paragraph("Publicaciones destacadas", h2_style))
    if not posts:
        story.append(_paragraph("No se cargaron publicaciones destacadas para esta medición.", body_style))
    else:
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

    story.append(Spacer(1, 8))
    story.append(_paragraph("Nota metodológica", h2_style))
    story.append(
        _paragraph(
            "El informe utiliza los datos cargados manualmente en la medición del sistema. "
            "Las publicaciones destacadas no reemplazan las métricas agregadas: sirven como evidencia para interpretar picos de alcance, conversación o viralidad.",
            small_style,
        )
    )

    doc.build(story)
    return buffer.getvalue()


def build_report_filename(run: Any) -> str:
    raw = f"informe_medios_{run.id}_{run.name}_{run.period_start}_{run.period_end}"
    clean = re.sub(r"[^a-zA-Z0-9_-]+", "_", raw).strip("_").lower()
    return f"{clean[:120]}.pdf"
