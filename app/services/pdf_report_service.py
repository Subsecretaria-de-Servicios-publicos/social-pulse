import re
from io import BytesIO
from textwrap import wrap

from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import cm
from app.utils.datetime import format_app_datetime

from reportlab.platypus import (
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)


def _safe(value, default=""):
    if value is None:
        return default
    return str(value)

def _clean_pdf_text(value) -> str:
    """
    Limpia caracteres que ReportLab/Helvetica no renderiza bien.
    Evita cuadros negros en el PDF.
    """
    text = _safe(value)

    replacements = {
        "👍": "[me gusta]",
        "👎": "[no me gusta]",
        "❤️": "[me encanta]",
        "❤": "[me encanta]",
        "💪": "[fuerza]",
        "👏": "[aplausos]",
        "👏🏻": "[aplausos]",
        "🙌": "[aplausos]",
        "🙏": "[agradecimiento]",
        "😍": "[positivo]",
        "😘": "[afecto]",
        "💯": "[100]",
        "♟️": "[ajedrez]",
        "♟": "[ajedrez]",
        "😂": "[risa]",
        "😮": "[asombro]",
        "😢": "[tristeza]",
        "😡": "[enojo]",
        "🥰": "[me importa]",
        "🖤": "[corazon]",
        "♥️": "[corazon]",
        "♥": "[corazon]",
        "🧡": "[corazon]",
        "💗": "[corazon]",
    }

    for old, new in replacements.items():
        text = text.replace(old, new)

    # Eliminar variaciones de emoji y caracteres invisibles.
    text = text.replace("\ufe0f", "")
    text = text.replace("\u200d", "")

    # Eliminar emojis/símbolos fuera del plano básico que Helvetica no soporta.
    text = re.sub(r"[\U00010000-\U0010ffff]", "", text)

    # Normalizar espacios.
    text = re.sub(r"[ \t]+", " ", text)

    return text.strip()


def _clean_pdf_html(value) -> str:
    return _clean_pdf_text(value).replace("\n", "<br/>")


def _paragraph(text, style):
    return Paragraph(_clean_pdf_html(text), style)


def build_post_report_pdf(report) -> bytes:
    buffer = BytesIO()

    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        rightMargin=1.6 * cm,
        leftMargin=1.6 * cm,
        topMargin=1.4 * cm,
        bottomMargin=1.4 * cm,
        title=report.title or "Informe de análisis",
    )

    styles = getSampleStyleSheet()

    title_style = ParagraphStyle(
        "ReportTitle",
        parent=styles["Title"],
        fontName="Helvetica-Bold",
        fontSize=18,
        leading=22,
        alignment=TA_LEFT,
        spaceAfter=10,
    )

    h2_style = ParagraphStyle(
        "SectionTitle",
        parent=styles["Heading2"],
        fontName="Helvetica-Bold",
        fontSize=13,
        leading=16,
        textColor=colors.HexColor("#0f172a"),
        spaceBefore=12,
        spaceAfter=8,
    )

    body_style = ParagraphStyle(
        "Body",
        parent=styles["BodyText"],
        fontName="Helvetica",
        fontSize=9.5,
        leading=13,
        textColor=colors.HexColor("#1f2937"),
        spaceAfter=6,
    )

    small_style = ParagraphStyle(
        "Small",
        parent=styles["BodyText"],
        fontName="Helvetica",
        fontSize=8,
        leading=10,
        textColor=colors.HexColor("#64748b"),
    )

    raw = report.raw_ai_response or {}
    sentiment = raw.get("sentiment_percentages") or {}
    reactions = raw.get("reactions") or {}
    main_topics = report.main_topics or {}
    topics = main_topics.get("topics") or {}
    tones = main_topics.get("tones") or {}
    top_users = report.top_users or {}
    users = top_users.get("users") or []

    story = []

    story.append(_paragraph(report.title or "Informe de análisis", title_style))
    story.append(_paragraph(f"Publicación #{report.post_id} - Generado el {format_app_datetime(report.created_at)}", small_style))
    story.append(Spacer(1, 8))

    kpi_data = [
        ["Comentarios", "Positivos", "Negativos", "Neutrales", "Riesgo"],
        [
            _safe(raw.get("total_comments", 0)),
            f"{_safe(sentiment.get('positive', 0))}%",
            f"{_safe(sentiment.get('negative', 0))}%",
            f"{_safe(sentiment.get('neutral', 0))}%",
            _safe(raw.get("risk_level", "-")),
        ],
    ]

    kpi_table = Table(kpi_data, colWidths=[3.1 * cm] * 5)
    kpi_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#f1f5f9")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.HexColor("#475569")),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTNAME", (0, 1), (-1, 1), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 8),
                ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#dbe3ef")),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
                ("TOPPADDING", (0, 0), (-1, -1), 8),
            ]
        )
    )

    story.append(kpi_table)
    story.append(Spacer(1, 10))

    story.append(_paragraph("Resumen ejecutivo", h2_style))
    story.append(_paragraph(report.executive_summary, body_style))

    story.append(_paragraph("Interacciones declaradas", h2_style))

    reaction_data = [
        ["Tipo", "Cantidad", "Tipo", "Cantidad"],
        ["Me gusta", reactions.get("like", 0), "Me encanta", reactions.get("love", 0)],
        ["Me importa", reactions.get("care", 0), "Me divierte", reactions.get("haha", 0)],
        ["Me asombra", reactions.get("wow", 0), "Me entristece", reactions.get("sad", 0)],
        ["Me enoja", reactions.get("angry", 0), "No me gusta", reactions.get("dislike", 0)],
        ["Compartidos", reactions.get("share", 0), "Total", reactions.get("total", 0)],
    ]

    reaction_table = Table(reaction_data, colWidths=[4.2 * cm, 3 * cm, 4.2 * cm, 3 * cm])
    reaction_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#f8fafc")),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 8),
                ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#e2e8f0")),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )

    story.append(reaction_table)

    story.append(_paragraph("Análisis profundo", h2_style))
    story.append(_paragraph(raw.get("deep_analysis", "Sin análisis profundo disponible."), body_style))

    story.append(_paragraph("Temas principales", h2_style))
    if topics:
        topics_text = "<br/>".join([f"- {k}: {v}" for k, v in topics.items()])
    else:
        topics_text = "Sin temas detectados."
    story.append(_paragraph(topics_text, body_style))

    story.append(_paragraph("Tonos detectados", h2_style))
    if tones:
        tones_text = "<br/>".join([f"- {k}: {v}" for k, v in tones.items()])
    else:
        tones_text = "Sin tonos detectados."
    story.append(_paragraph(tones_text, body_style))

    story.append(_paragraph("Usuarios más activos", h2_style))
    if users:
        user_rows = [["Usuario", "Total", "Pos.", "Neg.", "Neu."]]
        for user in users[:20]:
            user_rows.append(
                [
                    _clean_pdf_text(user.get("name", "-")),
                    _safe(user.get("total", 0)),
                    _safe(user.get("positive", 0)),
                    _safe(user.get("negative", 0)),
                    _safe(user.get("neutral", 0)),
                ]
            )

        user_table = Table(user_rows, colWidths=[7.5 * cm, 2 * cm, 2 * cm, 2 * cm, 2 * cm])
        user_table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#f1f5f9")),
                    ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                    ("FONTSIZE", (0, 0), (-1, -1), 8),
                    ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#e2e8f0")),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                    ("TOPPADDING", (0, 0), (-1, -1), 5),
                ]
            )
        )
        story.append(user_table)
    else:
        story.append(_paragraph("Sin usuarios detectados.", body_style))

    story.append(_paragraph("Recomendaciones estratégicas", h2_style))
    story.append(_paragraph(report.recommendations or "Sin recomendaciones disponibles.", body_style))

    doc.build(story)

    pdf_bytes = buffer.getvalue()
    buffer.close()

    return pdf_bytes

def build_global_report_pdf(report) -> bytes:
    buffer = BytesIO()

    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        rightMargin=1.6 * cm,
        leftMargin=1.6 * cm,
        topMargin=1.4 * cm,
        bottomMargin=1.4 * cm,
        title=report.title or "Informe global",
    )

    styles = getSampleStyleSheet()

    title_style = ParagraphStyle(
        "GlobalReportTitle",
        parent=styles["Title"],
        fontName="Helvetica-Bold",
        fontSize=18,
        leading=22,
        alignment=TA_LEFT,
        spaceAfter=10,
    )

    h2_style = ParagraphStyle(
        "GlobalSectionTitle",
        parent=styles["Heading2"],
        fontName="Helvetica-Bold",
        fontSize=13,
        leading=16,
        textColor=colors.HexColor("#0f172a"),
        spaceBefore=12,
        spaceAfter=8,
    )

    body_style = ParagraphStyle(
        "GlobalBody",
        parent=styles["BodyText"],
        fontName="Helvetica",
        fontSize=9.5,
        leading=13,
        textColor=colors.HexColor("#1f2937"),
        spaceAfter=6,
    )

    small_style = ParagraphStyle(
        "GlobalSmall",
        parent=styles["BodyText"],
        fontName="Helvetica",
        fontSize=8,
        leading=10,
        textColor=colors.HexColor("#64748b"),
    )

    raw = report.raw_data or {}
    strategic_conclusion = raw.get("strategic_conclusion") or ""
    sentiment = raw.get("sentiment_percentages") or {}
    reactions = raw.get("reactions") or {}
    topics = raw.get("topics") or {}
    political_topics = raw.get("political_topics") or {}
    interaction_quality = raw.get("interaction_quality") or {}
    tones = raw.get("tones") or {}
    platforms = raw.get("platforms") or {}
    commenter_ranking = raw.get("commenter_ranking") or []
    publication_summaries = raw.get("publication_summaries") or []
    commenter_ranking_analysis = raw.get("commenter_ranking_analysis") or (
        "El ranking de usuarios que más comentaron permite detectar actores digitales recurrentes y priorizar seguimiento."
    )

    story = []

    story.append(_paragraph(report.title or "Informe global", title_style))
    story.append(_paragraph(f"Generado el {format_app_datetime(report.created_at)}", small_style))
    story.append(Spacer(1, 8))

    kpi_data = [
        ["Publicaciones", "Comentarios", "Positivos", "Negativos", "Neutrales", "Riesgo"],
        [
            _clean_pdf_text(raw.get("total_posts", 0)),
            _clean_pdf_text(raw.get("total_comments", 0)),
            f"{_clean_pdf_text(sentiment.get('positive', 0))}%",
            f"{_clean_pdf_text(sentiment.get('negative', 0))}%",
            f"{_clean_pdf_text(sentiment.get('neutral', 0))}%",
            _clean_pdf_text(raw.get("risk_level", "-")),
        ],
    ]

    kpi_table = Table(kpi_data, colWidths=[2.55 * cm] * 6)
    kpi_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#f1f5f9")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.HexColor("#475569")),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTNAME", (0, 1), (-1, 1), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 7.5),
                ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#dbe3ef")),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
                ("TOPPADDING", (0, 0), (-1, -1), 7),
            ]
        )
    )

    story.append(kpi_table)
    story.append(Spacer(1, 10))

    story.append(_paragraph("Resumen ejecutivo", h2_style))
    story.append(_paragraph(report.executive_summary, body_style))

    story.append(_paragraph("Análisis profundo", h2_style))
    story.append(_paragraph(report.deep_analysis, body_style))

    story.append(_paragraph("Publicaciones analizadas", h2_style))
    if publication_summaries:
        publication_rows = [["#", "Plataforma", "Publicación", "Comentarios", "Pos.", "Neg.", "Neu."]]
        for item in publication_summaries[:40]:
            publication_rows.append(
                [
                    _safe(item.get("post_id", "-")),
                    _clean_pdf_text(item.get("platform", "-")),
                    _clean_pdf_text(item.get("title", "Sin texto")),
                    _safe(item.get("total_comments", 0)),
                    _safe(item.get("positive", 0)),
                    _safe(item.get("negative", 0)),
                    _safe(item.get("neutral", 0)),
                ]
            )

        publication_table = Table(
            publication_rows,
            colWidths=[1.0 * cm, 2.2 * cm, 7.2 * cm, 2.0 * cm, 1.2 * cm, 1.2 * cm, 1.2 * cm],
            repeatRows=1,
        )
        publication_table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#f1f5f9")),
                    ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                    ("FONTSIZE", (0, 0), (-1, -1), 6.8),
                    ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#e2e8f0")),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                    ("TOPPADDING", (0, 0), (-1, -1), 4),
                ]
            )
        )
        story.append(publication_table)
    else:
        story.append(_paragraph("No se registraron publicaciones analizadas en este informe.", body_style))

    story.append(_paragraph("Plataformas relevadas", h2_style))
    platforms_text = "<br/>".join([f"- {k}: {v}" for k, v in platforms.items()]) or "Sin plataformas."
    story.append(_paragraph(platforms_text, body_style))

    story.append(_paragraph("Temas políticos relevantes", h2_style))
    topics_text = "<br/>".join([f"- {k}: {v}" for k, v in political_topics.items()]) or "Sin temas políticos relevantes detectados."
    story.append(_paragraph(topics_text, body_style))

    story.append(_paragraph("Calidad de interacción", h2_style))
    quality_text = "<br/>".join([f"- {k}: {v}" for k, v in interaction_quality.items()]) or "Sin ruido o interacción liviana significativa."
    story.append(_paragraph(quality_text, body_style))

    story.append(_paragraph("Tonos detectados", h2_style))
    tones_text = "<br/>".join([f"- {k}: {v}" for k, v in tones.items()]) or "Sin tonos detectados."
    story.append(_paragraph(tones_text, body_style))

    story.append(_paragraph("Usuarios más activos", h2_style))
    story.append(_paragraph(commenter_ranking_analysis, body_style))

    if commenter_ranking:
        user_rows = [["Usuario", "Total", "Pos.", "Neg.", "Neu."]]
        for item in commenter_ranking[:20]:
            user_rows.append(
                [
                    _clean_pdf_text(item.get("name", "-")),
                    _safe(item.get("total", 0)),
                    _safe(item.get("positive", 0)),
                    _safe(item.get("negative", 0)),
                    _safe(item.get("neutral", 0)),
                ]
            )

        user_table = Table(
            user_rows,
            colWidths=[7.5 * cm, 2 * cm, 2 * cm, 2 * cm, 2 * cm],
            repeatRows=1,
        )
        user_table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#f1f5f9")),
                    ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                    ("FONTSIZE", (0, 0), (-1, -1), 7.2),
                    ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#e2e8f0")),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                    ("TOPPADDING", (0, 0), (-1, -1), 4),
                ]
            )
        )
        story.append(user_table)
    else:
        story.append(_paragraph("Sin usuarios detectados.", body_style))

    story.append(_paragraph("Interacciones acumuladas", h2_style))

    reaction_data = [
        ["Tipo", "Cantidad", "Tipo", "Cantidad"],
        ["Me gusta", reactions.get("like", 0), "Me encanta", reactions.get("love", 0)],
        ["Me importa", reactions.get("care", 0), "Me divierte", reactions.get("haha", 0)],
        ["Me asombra", reactions.get("wow", 0), "Me entristece", reactions.get("sad", 0)],
        ["Me enoja", reactions.get("angry", 0), "No me gusta", reactions.get("dislike", 0)],
        ["Compartidos", reactions.get("share", 0), "Total", reactions.get("total", 0)],
    ]

    reaction_table = Table(reaction_data, colWidths=[4.2 * cm, 3 * cm, 4.2 * cm, 3 * cm])
    reaction_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#f8fafc")),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 8),
                ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#e2e8f0")),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )

    story.append(reaction_table)

    story.append(_paragraph("Recomendaciones estratégicas", h2_style))
    story.append(_paragraph(report.recommendations or "Sin recomendaciones disponibles.", body_style))

    story.append(_paragraph("Conclusión estratégica", h2_style))
    story.append(_paragraph(strategic_conclusion or "Sin conclusión estratégica disponible.", body_style))

    doc.build(story)

    pdf_bytes = buffer.getvalue()
    buffer.close()

    return pdf_bytes