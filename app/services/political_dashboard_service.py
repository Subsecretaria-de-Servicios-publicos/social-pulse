from collections import Counter
from types import SimpleNamespace

from sqlalchemy.orm import Session

from app.models.analysis_result import CommentAnalysis
from app.models.global_report import GlobalReport
from app.models.manual_analysis import BatchReport
from app.models.social_comment import SocialComment
from app.models.social_post import SocialPost


def _pct(value: int, total: int) -> float:
    if total <= 0:
        return 0.0

    return round((value * 100) / total, 1)


def _is_support(analysis: CommentAnalysis | None) -> bool:
    if not analysis:
        return False

    note = (analysis.summary_note or "").lower()
    tone = (analysis.political_tone or "").lower()

    return (
        analysis.sentiment == "positive"
        or "apoyo" in note
        or "validación" in tone
        or "validacion" in tone
    )


def _is_demand(analysis: CommentAnalysis | None) -> bool:
    if not analysis:
        return False

    note = (analysis.summary_note or "").lower()
    topic = (analysis.topic or "").lower()
    tone = (analysis.political_tone or "").lower()

    return (
        topic == "demanda ciudadana"
        or "demanda" in note
        or "pedido ciudadano" in tone
    )


def _is_hard_critical(comment_text: str | None, analysis: CommentAnalysis | None) -> bool:
    low = (comment_text or "").lower()

    hard_words = [
        "ley de lemas",
        "corrup",
        "robo",
        "robar",
        "mal manejo",
        "hambre",
        "wichi",
        "wichis",
        "asesino",
        "asesinando",
        "abandono",
        "fuera",
        "salí del taper",
        "sali del taper",
        "no podes",
        "no podés",
        "inutil",
        "inútil",
        "inutiles",
        "inútiles",
        "sinvergüenza",
        "sinverguenza",
        "atorrante",
        "plata",
        "litio",
        "nefasto",
        "cara dura",
        "impune",
    ]

    if any(word in low for word in hard_words):
        return True

    if analysis:
        note = (analysis.summary_note or "").lower()
        topic = (analysis.topic or "").lower()

        if "alerta" in note:
            return True

        if topic in [
            "corrupción",
            "corrupción / uso de recursos públicos",
            "ley de lemas",
            "denuncia social grave",
            "reclamo territorial",
        ]:
            return True

    return False


def get_political_dashboard_data(db: Session) -> dict:
    total_posts = db.query(SocialPost).count()
    total_comments = db.query(SocialComment).count()

    rows = (
        db.query(SocialComment, CommentAnalysis)
        .outerjoin(CommentAnalysis, CommentAnalysis.comment_id == SocialComment.id)
        .all()
    )

    sentiment_counter = Counter()
    topic_counter = Counter()
    tone_counter = Counter()

    support_count = 0
    demand_count = 0
    critical_count = 0
    alert_count = 0
    pending_count = 0

    for comment, analysis in rows:
        if not analysis:
            pending_count += 1
            sentiment_counter["pending"] += 1
            continue

        sentiment = analysis.sentiment or "neutral"
        topic = analysis.topic or "general"
        tone = analysis.political_tone or "neutral / informativo / ambiguo"

        sentiment_counter[sentiment] += 1
        topic_counter[topic] += 1
        tone_counter[tone] += 1

        is_support = _is_support(analysis)
        is_demand = _is_demand(analysis)
        is_critical = _is_hard_critical(comment.comment_text, analysis)

        if is_support:
            support_count += 1

        if is_demand:
            demand_count += 1

        if is_critical and not is_demand:
            critical_count += 1

        if is_critical or is_demand:
            alert_count += 1

    positive = sentiment_counter.get("positive", 0)
    negative = sentiment_counter.get("negative", 0)
    neutral = sentiment_counter.get("neutral", 0)

    positive_pct = _pct(positive, total_comments)
    negative_pct = _pct(negative, total_comments)
    neutral_pct = _pct(neutral, total_comments)

    if alert_count >= 10 or negative_pct >= 25:
        risk_level = "alto"
    elif alert_count >= 4 or negative_pct >= 10:
        risk_level = "medio"
    else:
        risk_level = "bajo"

    if positive_pct >= 45 and negative_pct < 15:
        climate = "favorable"
    elif negative_pct >= 30:
        climate = "crítico"
    elif neutral_pct >= 60:
        climate = "mayoritariamente neutro"
    else:
        climate = "mixto"

    political_topics = {
        key: value
        for key, value in topic_counter.items()
        if key not in [
            "general",
            "ruido / baja calidad",
            "interacción liviana",
            "sin texto",
        ]
    }

    interaction_quality = {
        key: value
        for key, value in topic_counter.items()
        if key in [
            "general",
            "ruido / baja calidad",
            "interacción liviana",
            "sin texto",
        ]
    }

    latest_posts = (
        db.query(SocialPost)
        .order_by(SocialPost.id.desc())
        .limit(8)
        .all()
    )

    latest_global_reports_raw = [
        SimpleNamespace(
            id=report.id,
            title=report.title,
            created_at=report.created_at,
            report_type="global",
            batch_id=None,
        )
        for report in (
            db.query(GlobalReport)
            .order_by(GlobalReport.created_at.desc(), GlobalReport.id.desc())
            .limit(5)
            .all()
        )
    ]

    latest_batch_reports_raw = [
        SimpleNamespace(
            id=report.id,
            title=report.title,
            created_at=report.created_at,
            report_type="batch",
            batch_id=report.batch_id,
        )
        for report in (
            db.query(BatchReport)
            .order_by(BatchReport.created_at.desc(), BatchReport.id.desc())
            .limit(5)
            .all()
        )
    ]

    latest_global_reports = sorted(
        latest_global_reports_raw + latest_batch_reports_raw,
        key=lambda item: (item.created_at, item.id),
        reverse=True,
    )[:5]

    return {
        "total_posts": total_posts,
        "total_comments": total_comments,
        "positive": positive,
        "negative": negative,
        "neutral": neutral,
        "pending": pending_count,
        "positive_pct": positive_pct,
        "negative_pct": negative_pct,
        "neutral_pct": neutral_pct,
        "support_count": support_count,
        "demand_count": demand_count,
        "critical_count": critical_count,
        "alert_count": alert_count,
        "risk_level": risk_level,
        "climate": climate,
        "political_topics": Counter(political_topics).most_common(8),
        "interaction_quality": Counter(interaction_quality).most_common(8),
        "tones": tone_counter.most_common(8),
        "latest_posts": latest_posts,
        "latest_global_reports": latest_global_reports,
    }