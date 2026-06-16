import json
import re
from collections import Counter

from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from app.models.analysis_result import CommentAnalysis
from app.models.manual_analysis import AnalysisBatch, AnalysisBatchItem, BatchReport
from app.models.social_comment import SocialComment
from app.models.social_post import SocialPost
from app.models.social_user import SocialUser
from app.services.analysis_service import analyze_post_comments, build_report
from app.services.platform_service import detect_platform
from app.utils.datetime import format_app_datetime


# ============================================================
# Usuarios manuales
# ============================================================

def _normalize_name(value: str | None) -> str:
    value = (value or "").strip()
    value = re.sub(r"\s+", " ", value)
    return value or "Usuario no disponible"


def _manual_external_user_id(platform: str, author_name: str) -> str:
    clean = _normalize_name(author_name).lower()
    clean = re.sub(r"[^a-z0-9áéíóúñü ]+", "", clean)
    clean = clean.replace(" ", "_")
    return f"manual:{platform}:{clean}"


def _upsert_manual_user(db: Session, platform: str, author_name: str) -> SocialUser:
    author_name = _normalize_name(author_name)
    external_user_id = _manual_external_user_id(platform, author_name)

    user = (
        db.query(SocialUser)
        .filter(
            SocialUser.platform == platform,
            SocialUser.external_user_id == external_user_id,
        )
        .first()
    )

    if user:
        user.display_name = author_name
        return user

    user = SocialUser(
        platform=platform,
        external_user_id=external_user_id,
        username=None,
        display_name=author_name,
        profile_url=None,
        raw_data={"source": "manual"},
    )

    db.add(user)
    db.flush()

    return user


# ============================================================
# Parser de comentarios manuales
# ============================================================

def parse_comments_text(comments_text: str) -> list[dict]:
    """
    Parser de comentarios pegados manualmente.

    Objetivo:
    - Preservar la mayor cantidad posible de comentarios visibles.
    - No decidir si un comentario es apoyo, crítica, demanda, ruido o ironía.
    - No hacer análisis político en esta capa.
    - Dejar el análisis a analysis_service.py.

    Acepta:
    1) JSON:
       [{"author_name": "Juan", "comment_text": "Excelente", "like_count": 3}]

    2) Texto simple:
       Juan Pérez: Excelente propuesta.
       María Gómez - No estoy de acuerdo.

    3) Copiado directo desde Facebook:
       Autor
       Comentario
       1 día
       Responder
    """
    text = (comments_text or "").strip()

    if not text:
        return []

    if text.startswith("["):
        return _parse_json_comments(text)

    raw_lines = [
        (line or "").strip()
        for line in text.splitlines()
        if (line or "").strip()
    ]

    facebook_result = _parse_facebook_copied_comments(raw_lines)

    if facebook_result:
        return facebook_result

    clean_lines = _clean_pasted_social_lines(text)

    inline_result = _parse_inline_comments(clean_lines)

    if inline_result:
        return inline_result

    return _parse_block_comments(clean_lines)


def _parse_json_comments(text: str) -> list[dict]:
    payload = json.loads(text)

    if not isinstance(payload, list):
        raise ValueError("El JSON de comentarios debe ser una lista.")

    result = []

    for item in payload:
        if not isinstance(item, dict):
            continue

        comment_text = (
            item.get("comment_text")
            or item.get("message")
            or item.get("text")
            or ""
        ).strip()

        author_name = (
            item.get("author_name")
            or item.get("author")
            or item.get("name")
            or "Usuario no disponible"
        )

        clean_text = _clean_comment_text(comment_text)

        if not clean_text:
            clean_text = "[comentario sin texto visible]"

        result.append(
            {
                "author_name": _normalize_name(author_name),
                "comment_text": clean_text,
                "like_count": int(item.get("like_count") or 0),
                "reply_count": int(
                    item.get("reply_count")
                    or item.get("comment_count")
                    or 0
                ),
                "raw_data": {
                    "source": "json_manual_import",
                    "raw": item,
                },
            }
        )

    return result


def _is_time_line(line: str) -> bool:
    value = (line or "").strip().lower()

    if not value:
        return False

    patterns = [
        r"^\d+\s*seg$",
        r"^\d+\s*segundo[s]?$",
        r"^\d+\s*min$",
        r"^\d+\s*minuto[s]?$",
        r"^\d+\s*h$",
        r"^\d+\s*hora[s]?$",
        r"^\d+\s*día[s]?$",
        r"^\d+\s*dia[s]?$",
        r"^\d+\s*sem$",
        r"^\d+\s*semana[s]?$",
        r"^\d+\s*mes$",
        r"^\d+\s*mese[s]?$",
        r"^ayer$",
        r"^hoy$",
    ]

    return any(re.match(pattern, value) for pattern in patterns)


def _is_boundary_line(line: str) -> bool:
    low = (line or "").strip().lower()

    if not low:
        return True

    if _is_time_line(low):
        return True

    return low in {
        "responder",
        "editado",
    }


def _is_deleted_or_system_line(line: str) -> bool:
    low = (line or "").strip().lower()

    if not low:
        return False

    system_fragments = [
        "se eliminó el comentario",
        "se elimino el comentario",
        "comentario eliminado",
        "el comentario fue eliminado",
        "ver más comentarios",
        "ver mas comentarios",
        "ver más respuestas",
        "ver mas respuestas",
        "ocultar respuestas",
        "más relevantes",
        "mas relevantes",
        "todos los comentarios",
        "comentar como",
        "escribe un comentario",
        "ordena por",
    ]

    return any(fragment in low for fragment in system_fragments)


def _is_noise_line(line: str) -> bool:
    """
    Ruido puramente técnico del copiado.

    Importante:
    No se descartan GIFs, stickers, emojis, comentarios cortos ni frases
    aparentemente inútiles. Eso lo debe resolver la IA/análisis posterior.
    """
    value = (line or "").strip()
    low = value.lower()

    if not value:
        return True

    exact_noise = {
        "responder",
        "editado",
        "me gusta",
        "ver más",
        "ver mas",
        "ocultar",
        "autor",
        "comentar",
        "compartir",
        "·",
        ".",
    }

    if low in exact_noise:
        return True

    if _is_time_line(value):
        return True

    if _is_deleted_or_system_line(value):
        return True

    return False


def _clean_comment_text(value: str) -> str:
    text = (value or "").strip()

    text = re.sub(r"\s+", " ", text)
    text = text.replace(" .", ".")
    text = text.replace(" ,", ",")
    text = text.replace(" !", "!")
    text = text.replace(" ?", "?")
    text = text.replace("  ·", "")
    text = text.replace(" · ", " ")
    text = text.strip(" ·")

    return text.strip()


def _clean_author_name(value: str) -> str:
    name = (value or "").strip()
    name = re.sub(r"\s+", " ", name)
    name = name.replace("  ·", "")
    name = name.replace(" · ", " ")
    name = name.strip(" ·")
    return _normalize_name(name)


def _clean_pasted_social_lines(text: str) -> list[str]:
    clean_lines = []

    for line in text.splitlines():
        value = (line or "").strip()

        if not value:
            continue

        if _is_noise_line(value):
            continue

        clean_lines.append(value)

    return clean_lines


def _looks_like_author(line: str) -> bool:
    """
    Heurística estructural para detectar nombres de usuario.

    No analiza contenido político.
    No usa palabras como 'gestión', 'ruta', 'excelente', etc.
    """
    value = (line or "").strip()

    if not value:
        return False

    if _is_noise_line(value):
        return False

    if len(value) > 80:
        return False

    words = value.split()

    if len(words) < 1 or len(words) > 7:
        return False

    letters = re.findall(r"[A-Za-zÁÉÍÓÚáéíóúÑñÜü]", value)

    if len(letters) < 2:
        return False

    if re.fullmatch(r"[\W_]+", value, flags=re.UNICODE):
        return False

    if any(mark in value for mark in [".", "!", "?", "¿", "¡", ":"]):
        return False

    if len(value) > 45 and len(words) >= 5:
        return False

    return True


def _looks_like_comment(line: str) -> bool:
    """
    Heurística estructural para detectar comentarios.

    No clasifica sentimiento, tema ni tono.
    """
    value = (line or "").strip()

    if not value:
        return False

    if _is_noise_line(value):
        return False

    if len(value) > 80:
        return True

    if any(mark in value for mark in [".", "!", "?", "¿", "¡"]):
        return True

    if re.fullmatch(r"[\W_]+", value, flags=re.UNICODE):
        return True

    if not _looks_like_author(value):
        return True

    return False


def _should_preserve_comment_text(text: str) -> bool:
    """
    Solo se descartan textos realmente vacíos o líneas técnicas.
    Todo lo demás se conserva para análisis posterior.
    """
    value = _clean_comment_text(text)

    if not value:
        return False

    if _is_noise_line(value):
        return False

    if _is_deleted_or_system_line(value):
        return False

    return True


def _parse_facebook_copied_comments(raw_lines: list[str]) -> list[dict]:
    """
    Parser para texto copiado desde Facebook.

    Regla principal:
    Autor
    Comentario o interacción visible
    Fecha
    Responder

    Se preserva:
    - Texto largo
    - Texto corto
    - Emojis
    - GIFs/stickers copiados como texto
    - Respuestas a comentarios
    - Comentarios sin texto visible como placeholder
    """
    result = []
    block = []

    def flush_block():
        nonlocal block

        clean_block = [
            line.strip()
            for line in block
            if line.strip()
            and not _is_noise_line(line)
            and not _is_deleted_or_system_line(line)
        ]

        block = []

        if not clean_block:
            return

        author_name = clean_block[0]
        comment_parts = clean_block[1:]

        if not _looks_like_author(author_name):
            return

        safe_parts = []

        for idx, part in enumerate(comment_parts):
            if idx > 0 and _looks_like_author(part) and safe_parts:
                break

            safe_parts.append(part)

        comment_text = _clean_comment_text(" ".join(safe_parts))

        if not comment_text:
            comment_text = "[comentario sin texto visible al copiar desde Facebook]"

        if not _should_preserve_comment_text(comment_text):
            return

        result.append(
            {
                "author_name": _clean_author_name(author_name),
                "comment_text": comment_text,
                "like_count": 0,
                "reply_count": 0,
                "raw_data": {
                    "source": "facebook_copied_text",
                    "parser": "preserve_visible_comments_v1",
                    "raw_block": clean_block,
                },
            }
        )

    for raw_line in raw_lines:
        line = (raw_line or "").strip()

        if not line:
            continue

        if _is_boundary_line(line):
            flush_block()
            continue

        if _is_deleted_or_system_line(line):
            flush_block()
            continue

        if (
            block
            and len(block) >= 2
            and _looks_like_author(line)
            and not _looks_like_comment(line)
        ):
            flush_block()
            block.append(line)
            continue

        block.append(line)

    flush_block()

    if len(result) >= 2:
        return result

    return []


def _parse_inline_comments(lines: list[str]) -> list[dict]:
    """
    Parser para:
    Autor: comentario
    Autor - comentario
    """
    result = []

    for line in lines:
        value = (line or "").strip()

        if not value or _is_noise_line(value):
            continue

        author_name = None
        comment_text = None

        if ":" in value:
            left, right = value.split(":", 1)

            if _looks_like_author(left):
                author_name = left.strip()
                comment_text = right.strip()

        elif " - " in value:
            left, right = value.split(" - ", 1)

            if _looks_like_author(left):
                author_name = left.strip()
                comment_text = right.strip()

        if not author_name:
            continue

        comment_text = _clean_comment_text(comment_text or "")

        if not comment_text:
            comment_text = "[comentario sin texto visible]"

        if not _should_preserve_comment_text(comment_text):
            continue

        result.append(
            {
                "author_name": _clean_author_name(author_name),
                "comment_text": comment_text,
                "like_count": 0,
                "reply_count": 0,
                "raw_data": {
                    "source": "manual_inline_text",
                    "raw_line": value,
                },
            }
        )

    if len(result) >= 2:
        return result

    return []


def _parse_block_comments(lines: list[str]) -> list[dict]:
    """
    Fallback:
    Autor
    Comentario

    No existe caso inverso Comentario/Autor porque mezclaba bloques.
    """
    result = []
    i = 0

    while i < len(lines):
        current = lines[i].strip()

        if not current or _is_noise_line(current):
            i += 1
            continue

        next_line = lines[i + 1].strip() if i + 1 < len(lines) else ""

        if _looks_like_author(current):
            author_name = current
            comment_parts = []
            i += 1

            while i < len(lines):
                candidate = lines[i].strip()

                if not candidate or _is_noise_line(candidate):
                    i += 1
                    continue

                if _looks_like_author(candidate) and comment_parts:
                    break

                if _looks_like_author(candidate) and not comment_parts:
                    break

                comment_parts.append(candidate)
                i += 1

            comment_text = _clean_comment_text(" ".join(comment_parts))

            if not comment_text:
                comment_text = "[comentario sin texto visible]"

            if not _should_preserve_comment_text(comment_text):
                continue

            result.append(
                {
                    "author_name": _clean_author_name(author_name),
                    "comment_text": comment_text,
                    "like_count": 0,
                    "reply_count": 0,
                    "raw_data": {
                        "source": "manual_block_text",
                    },
                }
            )

            continue

        if next_line and _looks_like_comment(current):
            result.append(
                {
                    "author_name": "Usuario no disponible",
                    "comment_text": _clean_comment_text(current),
                    "like_count": 0,
                    "reply_count": 0,
                    "raw_data": {
                        "source": "manual_loose_text",
                    },
                }
            )

        i += 1

    return result


# ============================================================
# Listas de análisis manual
# ============================================================

def create_batch(
    db: Session,
    title: str,
    description: str | None = None,
) -> AnalysisBatch:
    batch = AnalysisBatch(
        title=(title or "Lista de análisis").strip(),
        description=(description or "").strip() or None,
        status="draft",
    )

    db.add(batch)
    db.commit()
    db.refresh(batch)

    return batch


def list_batches(db: Session):
    return db.query(AnalysisBatch).order_by(AnalysisBatch.id.desc()).all()


def get_batch(db: Session, batch_id: int) -> AnalysisBatch | None:
    return db.get(AnalysisBatch, batch_id)


def get_batch_posts(db: Session, batch_id: int):
    rows = (
        db.query(AnalysisBatchItem, SocialPost)
        .join(SocialPost, SocialPost.id == AnalysisBatchItem.post_id)
        .filter(AnalysisBatchItem.batch_id == batch_id)
        .order_by(AnalysisBatchItem.id.desc())
        .all()
    )

    return [post for _, post in rows]


def get_batch_reports(db: Session, batch_id: int):
    return (
        db.query(BatchReport)
        .filter(BatchReport.batch_id == batch_id)
        .order_by(BatchReport.id.desc())
        .all()
    )


def add_manual_post_to_batch(
    db: Session,
    batch_id: int,
    platform: str,
    url: str,
    publication_title: str,
    comments_text: str,
    like_count: int = 0,
    love_count: int = 0,
    care_count: int = 0,
    haha_count: int = 0,
    wow_count: int = 0,
    sad_count: int = 0,
    angry_count: int = 0,
    dislike_count: int = 0,
    share_count: int = 0,
):
    batch = db.get(AnalysisBatch, batch_id)

    if not batch:
        raise ValueError("La lista de análisis no existe.")

    platform = (platform or "").strip().lower()
    clean_url = (url or "").strip()

    if not platform:
        platform = detect_platform(clean_url)

    if platform == "unknown":
        platform = "manual"

    reaction_summary = {
        "like": int(like_count or 0),
        "love": int(love_count or 0),
        "care": int(care_count or 0),
        "haha": int(haha_count or 0),
        "wow": int(wow_count or 0),
        "sad": int(sad_count or 0),
        "angry": int(angry_count or 0),
        "dislike": int(dislike_count or 0),
        "share": int(share_count or 0),
    }

    reaction_summary["total"] = sum(reaction_summary.values())

    post = (
        db.query(SocialPost)
        .filter(SocialPost.url == clean_url)
        .first()
    )

    if post:
        post.platform = platform or post.platform
        post.post_text = (publication_title or "").strip() or post.post_text
        post.status = "manual_loaded"
        post.extraction_status = "manual_loaded"
        post.analysis_status = "pending"

        current_raw = dict(post.raw_data or {})
        current_raw["source"] = "manual_input"
        current_raw["publication_title"] = publication_title
        current_raw["reaction_summary"] = reaction_summary

        post.raw_data = current_raw
        flag_modified(post, "raw_data")

        db.flush()
    else:
        post = SocialPost(
            platform=platform,
            url=clean_url,
            external_post_id=None,
            author_name=None,
            author_handle=None,
            post_text=(publication_title or "").strip(),
            status="manual_loaded",
            extraction_status="manual_loaded",
            analysis_status="pending",
            raw_data={
                "source": "manual_input",
                "publication_title": publication_title,
                "reaction_summary": reaction_summary,
            },
        )

        db.add(post)
        db.flush()

    existing_batch_item = (
        db.query(AnalysisBatchItem)
        .filter(
            AnalysisBatchItem.batch_id == batch.id,
            AnalysisBatchItem.post_id == post.id,
        )
        .first()
    )

    if not existing_batch_item:
        batch_item = AnalysisBatchItem(
            batch_id=batch.id,
            post_id=post.id,
        )
        db.add(batch_item)

    comments = parse_comments_text(comments_text)

    existing_comments = (
        db.query(SocialComment)
        .filter(SocialComment.post_id == post.id)
        .all()
    )

    old_manual_comment_ids = []

    for old_comment in existing_comments:
        raw = old_comment.raw_data or {}
        external_id = old_comment.external_comment_id or ""

        if (
            external_id.startswith("manual:")
            or raw.get("source") in {
                "manual",
                "manual_text",
                "manual_import",
                "manual_inline_text",
                "manual_block_text",
                "manual_loose_text",
                "facebook_copied_text",
                "json_manual_import",
            }
        ):
            old_manual_comment_ids.append(old_comment.id)

    if old_manual_comment_ids:
        db.query(CommentAnalysis).filter(
            CommentAnalysis.comment_id.in_(old_manual_comment_ids)
        ).delete(synchronize_session=False)

        db.query(SocialComment).filter(
            SocialComment.id.in_(old_manual_comment_ids)
        ).delete(synchronize_session=False)

    db.flush()

    for index, item in enumerate(comments, start=1):
        user = _upsert_manual_user(
            db=db,
            platform=platform,
            author_name=item["author_name"],
        )

        comment = SocialComment(
            post_id=post.id,
            user_id=user.id,
            external_comment_id=f"manual:{post.id}:{index}",
            parent_comment_id=None,
            comment_text=item["comment_text"],
            like_count=int(item.get("like_count") or 0),
            reply_count=int(item.get("reply_count") or 0),
            commented_at=None,
            raw_data=item.get("raw_data") or {},
        )

        db.add(comment)

    post.extraction_status = "manual_loaded"
    post.analysis_status = "pending"

    batch.status = "draft"

    db.commit()
    db.refresh(post)

    return post


def process_batch(db: Session, batch_id: int) -> dict:
    """
    Procesa todas las publicaciones de la lista.

    Acá no se clasifica manualmente:
    se delega el análisis a analyze_post_comments() y build_report().
    """
    posts = get_batch_posts(db, batch_id)

    processed = 0

    for post in posts:
        analyze_post_comments(db, post.id)
        build_report(db, post.id)
        post.analysis_status = "completed"
        processed += 1

    batch = db.get(AnalysisBatch, batch_id)

    if batch:
        batch.status = "processed"

    db.commit()

    return {
        "ok": True,
        "processed": processed,
    }



def _comment_user_label(comment: SocialComment, fallback_platform: str | None = None) -> tuple[str, str]:
    """Devuelve nombre visible y plataforma para el ranking de comentaristas."""
    user = getattr(comment, "user", None)

    name = None
    platform = fallback_platform or "-"

    if user:
        name = (user.username or user.display_name or "").strip()
        platform = (user.platform or platform or "-").strip() or "-"

    if not name:
        raw = comment.raw_data or {}
        name = (
            raw.get("author_name")
            or raw.get("author")
            or raw.get("username")
            or raw.get("name")
            or "Usuario no disponible"
        )

    return _normalize_name(str(name)), platform


def _dominant_commenter_profile(item: dict) -> str:
    positive = int(item.get("positive") or 0)
    negative = int(item.get("negative") or 0)
    neutral = int(item.get("neutral") or 0)

    if positive > negative and positive >= neutral:
        return "apoyo recurrente"
    if negative > positive and negative >= neutral:
        return "crítica/reclamo recurrente"
    if neutral >= positive and neutral >= negative:
        return "interacción neutral o liviana"
    return "mixto"


def _build_batch_commenter_ranking(posts: list[SocialPost], comments_by_post: dict[int, list[SocialComment]], analyses_by_comment_id: dict[int, CommentAnalysis]) -> list[dict]:
    ranking_map: dict[tuple[str, str], dict] = {}

    for post in posts:
        comments = comments_by_post.get(post.id, [])
        for comment in comments:
            name, platform = _comment_user_label(comment, post.platform)
            key = (platform, name)

            item = ranking_map.setdefault(
                key,
                {
                    "name": name,
                    "platform": platform,
                    "total": 0,
                    "positive": 0,
                    "negative": 0,
                    "neutral": 0,
                },
            )

            item["total"] += 1

            analysis = analyses_by_comment_id.get(comment.id)
            sentiment = (getattr(analysis, "sentiment", None) or "neutral").lower()

            if sentiment == "positive":
                item["positive"] += 1
            elif sentiment == "negative":
                item["negative"] += 1
            else:
                item["neutral"] += 1

    ranking = sorted(
        ranking_map.values(),
        key=lambda item: (item.get("total", 0), item.get("positive", 0), item.get("negative", 0)),
        reverse=True,
    )

    for index, item in enumerate(ranking, start=1):
        item["rank"] = index
        item["dominant_profile"] = _dominant_commenter_profile(item)

    return ranking[:50]


def _format_post_datetime(value) -> str:
    if not value:
        return "-"
    try:
        return format_app_datetime(value, "%Y-%m-%d %H:%M")
    except Exception:
        return str(value)


def _short_post_text(value: str | None, limit: int = 220) -> str:
    text = (value or "").strip()
    if len(text) <= limit:
        return text
    return text[:limit].rstrip() + "..."


def _post_report_title(post: SocialPost) -> str:
    raw = post.raw_data or {}
    value = (
        raw.get("publication_title")
        or raw.get("title")
        or raw.get("post_title")
        or post.post_text
        or post.url
        or f"Publicación #{post.id}"
    )
    return _short_post_text(str(value), 220)


def _build_batch_publication_summaries(posts: list[SocialPost], comments_by_post: dict[int, list[SocialComment]], analyses_by_comment_id: dict[int, CommentAnalysis]) -> list[dict]:
    summaries = []

    for post in posts:
        comments = comments_by_post.get(post.id, [])
        positive = negative = neutral = 0
        topic_counter = Counter()

        for comment in comments:
            analysis = analyses_by_comment_id.get(comment.id)
            sentiment = (getattr(analysis, "sentiment", None) or "neutral").lower()
            if sentiment == "positive":
                positive += 1
            elif sentiment == "negative":
                negative += 1
            else:
                neutral += 1

            topic = getattr(analysis, "topic", None) or "general"
            topic_counter[topic] += 1

        summaries.append(
            {
                "post_id": post.id,
                "platform": post.platform or "manual",
                "author": post.author_name or post.author_handle or "-",
                "published_at": _format_post_datetime(post.published_at),
                "url": post.url or "-",
                "title": _post_report_title(post),
                "total_comments": len(comments),
                "positive": positive,
                "negative": negative,
                "neutral": neutral,
                "main_topic": topic_counter.most_common(1)[0][0] if topic_counter else "general",
            }
        )

    return summaries

def build_global_batch_report(db: Session, batch_id: int) -> BatchReport:
    """
    Consolida el informe global de la lista.

    El análisis político de base debe venir de:
    - CommentAnalysis
    - PostReport
    - raw_ai_response de cada informe individual

    Este servicio no reemplaza a la IA: consolida lo que ya fue procesado.
    """
    batch = db.get(AnalysisBatch, batch_id)

    if not batch:
        raise ValueError("La lista de análisis no existe.")

    posts = get_batch_posts(db, batch_id)

    total_posts = len(posts)
    total_comments = 0

    sentiment_counter = Counter()
    topic_counter = Counter()
    tone_counter = Counter()
    platform_counter = Counter()
    reaction_totals = Counter()

    relevant_comments = []
    post_report_summaries = []
    comments_by_post: dict[int, list[SocialComment]] = {}
    analyses_by_comment_id: dict[int, CommentAnalysis] = {}

    for post in posts:
        platform_counter[post.platform or "manual"] += 1

        raw = post.raw_data or {}
        reactions = raw.get("reaction_summary") or {}

        for key, value in reactions.items():
            reaction_totals[key] += int(value or 0)

        comments = (
            db.query(SocialComment)
            .filter(SocialComment.post_id == post.id)
            .all()
        )
        comments_by_post[post.id] = comments

        total_comments += len(comments)

        comment_ids = [comment.id for comment in comments]
        analyses = []
        if comment_ids:
            analyses = (
                db.query(CommentAnalysis)
                .filter(CommentAnalysis.comment_id.in_(comment_ids))
                .all()
            )
            for item in analyses:
                analyses_by_comment_id[item.comment_id] = item

        for comment in comments:
            analysis = analyses_by_comment_id.get(comment.id)

            if analysis:
                sentiment_counter[analysis.sentiment or "neutral"] += 1
                topic_counter[analysis.topic or "general"] += 1
                tone_counter[analysis.political_tone or "sin tono"] += 1

            text = (comment.comment_text or "").strip()

            if text:
                relevant_comments.append(
                    {
                        "post_id": post.id,
                        "text": text,
                    }
                )

        latest_report = (
            db.query(BatchReport)
            .filter(BatchReport.batch_id == batch.id)
            .order_by(BatchReport.id.desc())
            .first()
        )

        latest_post_reports = getattr(post, "reports", None)

        if latest_post_reports:
            for report in latest_post_reports:
                post_report_summaries.append(
                    {
                        "post_id": post.id,
                        "report_id": report.id,
                        "title": report.title,
                        "executive_summary": report.executive_summary,
                        "main_topics": report.main_topics,
                        "raw_ai_response": report.raw_ai_response,
                    }
                )

    commenter_ranking = _build_batch_commenter_ranking(
        posts=posts,
        comments_by_post=comments_by_post,
        analyses_by_comment_id=analyses_by_comment_id,
    )

    publication_summaries = _build_batch_publication_summaries(
        posts=posts,
        comments_by_post=comments_by_post,
        analyses_by_comment_id=analyses_by_comment_id,
    )

    commenter_ranking_analysis = (
        "La sección Usuarios más activos permite identificar cuentas con participación recurrente. "
        "No debe interpretarse automáticamente como influencia política, pero sí como una señal operativa para "
        "monitorear apoyos activos, críticas repetidas, demandas ciudadanas y conversación de baja intensidad."
    )

    positive = sentiment_counter.get("positive", 0)
    negative = sentiment_counter.get("negative", 0)
    neutral = sentiment_counter.get("neutral", 0)

    top_topics = topic_counter.most_common(10)
    top_tones = tone_counter.most_common(10)
    top_platforms = platform_counter.most_common()

    topics_text = ", ".join(
        [f"{topic} ({count})" for topic, count in top_topics]
    ) or "sin temas dominantes"

    tones_text = ", ".join(
        [f"{tone} ({count})" for tone, count in top_tones]
    ) or "sin tonos dominantes"

    platforms_text = ", ".join(
        [f"{platform} ({count})" for platform, count in top_platforms]
    ) or "sin plataformas"

    reaction_text = (
        f"Reacciones totales declaradas: {reaction_totals.get('total', 0)}. "
        f"Me gusta: {reaction_totals.get('like', 0)}, "
        f"Me encanta: {reaction_totals.get('love', 0)}, "
        f"Me importa: {reaction_totals.get('care', 0)}, "
        f"Me divierte: {reaction_totals.get('haha', 0)}, "
        f"Me asombra: {reaction_totals.get('wow', 0)}, "
        f"Me entristece: {reaction_totals.get('sad', 0)}, "
        f"Me enoja: {reaction_totals.get('angry', 0)}, "
        f"No me gusta: {reaction_totals.get('dislike', 0)}, "
        f"Compartidos: {reaction_totals.get('share', 0)}."
    )

    ranking_text = ", ".join(
        [f"{item.get('name', 'Usuario no disponible')} ({item.get('total', 0)})" for item in commenter_ranking[:10]]
    ) or "sin usuarios recurrentes detectados"

    publications_text = "\n".join(
        [
            f"- Publicación #{item.get('post_id')} · {item.get('platform', '-')} · "
            f"{item.get('total_comments', 0)} comentarios · "
            f"Tema principal: {item.get('main_topic', 'general')} · "
            f"{item.get('title', 'Sin texto')}"
            for item in publication_summaries[:30]
        ]
    ) or "sin publicaciones analizadas"

    executive_summary = (
        f"La lista '{batch.title}' contiene {total_posts} publicaciones "
        f"y {total_comments} comentarios importados y analizados. "
        f"El balance general muestra {positive} comentarios positivos, "
        f"{negative} negativos y {neutral} neutrales. "
        f"Los temas principales detectados fueron: {topics_text}."
    )

    deep_analysis = (
        f"INFORME GLOBAL DE LISTA\n\n"
        f"Lista: {batch.title}\n"
        f"Descripción: {batch.description or 'Sin descripción cargada.'}\n\n"
        f"VOLUMEN ANALIZADO\n"
        f"Publicaciones: {total_posts}\n"
        f"Comentarios: {total_comments}\n\n"
        f"PLATAFORMAS\n"
        f"{platforms_text}\n\n"
        f"SENTIMIENTO CONSOLIDADO\n"
        f"Positivos: {positive}\n"
        f"Negativos: {negative}\n"
        f"Neutrales: {neutral}\n\n"
        f"TEMAS DETECTADOS\n"
        f"{topics_text}\n\n"
        f"TONOS POLÍTICOS DETECTADOS\n"
        f"{tones_text}\n\n"
        f"USUARIOS MÁS ACTIVOS\n"
        f"{ranking_text}\n\n"
        f"INTERACCIONES Y REACCIONES\n"
        f"{reaction_text}\n\n"
        f"LECTURA GLOBAL\n"
        f"Este informe global consolida los resultados generados por el análisis de comentarios "
        f"y los informes individuales por publicación. La lectura estratégica debe interpretarse "
        f"en conjunto con los informes individuales, porque allí se desarrolla el análisis político "
        f"más fino de cada publicación."
    )

    recommendations = (
        "1. Revisar primero las publicaciones con mayor volumen de comentarios y compartidos.\n"
        "2. Priorizar los comentarios clasificados como crítica, demanda ciudadana, reclamo territorial "
        "o acusación institucional.\n"
        "3. Usar los comentarios de apoyo explícito para detectar argumentos comunicacionales positivos.\n"
        "4. No descartar GIFs, emojis ni stickers: deben considerarse como señales de interacción liviana "
        "o apoyo/rechazo simbólico según el análisis IA.\n"
        "5. Generar siempre informes individuales antes del informe global para que el consolidado tenga "
        "insumos políticos completos.\n"
        "6. Contrastar el volumen de reacciones con el contenido de los comentarios: una publicación puede "
        "tener alta reacción positiva y, al mismo tiempo, contener focos críticos relevantes."
    )

    sentiment_total = positive + negative + neutral
    sentiment_percentages = {
        "positive": round((positive / sentiment_total) * 100, 1) if sentiment_total else 0,
        "negative": round((negative / sentiment_total) * 100, 1) if sentiment_total else 0,
        "neutral": round((neutral / sentiment_total) * 100, 1) if sentiment_total else 0,
    }

    report = BatchReport(
        batch_id=batch.id,
        title=f"Informe global - {batch.title}",
        executive_summary=executive_summary,
        deep_analysis=deep_analysis,
        recommendations=recommendations,
        raw_data={
            "source": "global_batch_consolidation",
            "total_posts": total_posts,
            "total_comments": total_comments,
            "sentiments": dict(sentiment_counter),
            "sentiment_percentages": sentiment_percentages,
            "topics": dict(topic_counter),
            "political_topics": dict(topic_counter),
            "interaction_quality": {},
            "tones": dict(tone_counter),
            "platforms": dict(platform_counter),
            "reactions": dict(reaction_totals),
            "risk_level": "bajo" if negative <= max(1, positive * 0.15) else "medio",
            "commenter_ranking": commenter_ranking,
            "commenter_ranking_analysis": commenter_ranking_analysis,
            "publication_summaries": publication_summaries,
            "strategic_conclusion": "El informe consolida la conversación de la lista seleccionada y permite priorizar publicaciones, temas y usuarios recurrentes para seguimiento político-comunicacional.",
            "sample_comments": relevant_comments[:50],
            "post_report_summaries": post_report_summaries[:20],
        },
    )

    db.add(report)
    batch.status = "reported"

    db.commit()
    db.refresh(report)

    return report


def update_batch(
    db: Session,
    batch_id: int,
    title: str,
    description: str | None = None,
) -> AnalysisBatch:
    batch = db.get(AnalysisBatch, batch_id)

    if not batch:
        raise ValueError("La lista de análisis no existe.")

    clean_title = (title or "").strip()

    if not clean_title:
        raise ValueError("El título de la lista es obligatorio.")

    batch.title = clean_title
    batch.description = (description or "").strip() or None

    db.commit()
    db.refresh(batch)

    return batch


def delete_batch(db: Session, batch_id: int) -> dict:
    batch = db.get(AnalysisBatch, batch_id)

    if not batch:
        raise ValueError("La lista de análisis no existe.")

    db.query(BatchReport).filter(
        BatchReport.batch_id == batch_id
    ).delete(synchronize_session=False)

    db.query(AnalysisBatchItem).filter(
        AnalysisBatchItem.batch_id == batch_id
    ).delete(synchronize_session=False)

    db.delete(batch)
    db.commit()

    return {
        "ok": True,
        "deleted_batch_id": batch_id,
    }