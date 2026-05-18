import json
import re
from collections import Counter

from openai import OpenAI
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import settings
from ..models import CommentAnalysis, PostReport, SocialComment, SocialPost


POS_WORDS = [
    "excelente",
    "excelente iniciativa",
    "gracias",
    "felicitaciones",
    "felicidades",
    "felicito",
    "bien",
    "bien ahí",
    "bien ahi",
    "gran",
    "grande",
    "vamos",
    "vamos compañero",
    "vamos companero",
    "apoyo",
    "apoyando",
    "siempre apoyando",
    "hechos",
    "obra",
    "obras no palabras",
    "necesaria",
    "histórica",
    "historica",
    "orgullo",
    "orgullo salteño",
    "orgullo salteno",
    "bendiga",
    "bendiciones",
    "cumplió",
    "cumplio",
    "imparable",
    "desarrollo",
    "progreso",
    "gestión",
    "gestion",
    "talento",
    "dedicación",
    "dedicacion",
    "inspiran",
    "oportunidades",
    "sueños",
    "suenos",
    "campeonas",
    "salud pública",
    "salud publica",
    "política de estado",
    "politica de estado",
    "gobierno presente",
    "al lado de la gente",
    "haciendo llegar",
    "siempre al lado",
    "muy bueno",
    "genial",
    "hermoso",
    "hermosas",
    "admirable",
]


NEG_WORDS = [
    "mentiroso",
    "mentira",
    "verso",
    "robar",
    "robo",
    "corrup",
    "corrupción",
    "corrupcion",
    "vergüenza",
    "verguenza",
    "desastre",
    "campaña",
    "elecciones",
    "demora",
    "abandono",
    "ley de lemas",
    "truchas",
    "ladrón",
    "ladron",
    "hd",
    "opas",
    "mal manejo",
    "hambre",
    "asesino",
    "asesinando",
    "psicópata",
    "psicopata",
    "nefasto",
    "inútil",
    "inutil",
    "inútiles",
    "inutiles",
    "cara dura",
    "fuera",
    "no va",
    "no califico",
    "no podés",
    "no podes",
    "salí del taper",
    "sali del taper",
    "impune",
    "perfil falso",
]


TOPIC_RULES = [
    ("ley de lemas", ["ley de lemas"]),
    ("corrupción", ["robar", "robo", "corrupción", "corrupcion", "facturas", "truchas", "lusal", "cajero", "mal manejo", "plata", "litio"]),
    ("salud/discapacidad", ["discapacidad", "ips", "salud", "hospital", "ambulancia", "hambre", "wichi", "wichis", "niños", "ninos"]),
    ("demanda ciudadana", ["necesito", "necesitamos", "ayuda", "ayudame", "ayúdame", "ayudes", "recibida", "recibir", "techo", "salario", "salarios", "trabajadores", "vivienda"]),
    ("obra pública", ["obra", "obras", "autopista", "puente", "ruta", "vial", "vialidad", "gobierno presente"]),
    ("reclamo territorial", ["norte", "tartagal", "oran", "orán", "san martin", "rivadavia", "aguaray", "caldera", "cerrillos", "área metropolitana", "area metropolitana", "capital"]),
    ("electoral", ["campaña", "elecciones", "reelección", "reeleccion", "votos", "2027"]),
]


def _tone_from(sentiment: str, topic: str) -> str:
    if sentiment == "positive":
        if topic in ["obra pública", "salud/discapacidad"]:
            return "apoyo / validación de gestión"
        return "apoyo / reconocimiento"

    if sentiment == "negative" and topic == "electoral":
        return "crítica electoral"

    if sentiment == "negative" and topic == "ley de lemas":
        return "crítica electoral"

    if sentiment == "negative" and topic == "corrupción":
        return "acusación o sospecha de corrupción"

    if sentiment == "negative" and topic == "demanda ciudadana":
        return "pedido ciudadano / demanda institucional"

    if sentiment == "negative":
        return "crítica o reclamo"

    return "neutral / informativo / ambiguo"


def _heuristic_analyze(text: str) -> dict:
    raw = (text or "").strip()
    lower = raw.lower()

    if not raw:
        return {
            "sentiment": "neutral",
            "sentiment_score": 0,
            "topic": "sin texto",
            "toxicity_level": "none",
            "political_tone": "sin contenido textual",
            "summary_note": "Comentario vacío o compuesto sólo por reacción/emoji.",
        }

    pos = sum(1 for w in POS_WORDS if w in lower)
    neg = sum(1 for w in NEG_WORDS if w in lower)

    if neg > pos:
        sentiment = "negative"
        score = -min(1.0, 0.35 + neg * 0.15)
    elif pos > neg:
        sentiment = "positive"
        score = min(1.0, 0.35 + pos * 0.12)
    else:
        sentiment = "neutral"
        score = 0

    topic = "general"

    for candidate, words in TOPIC_RULES:
        if any(w in lower for w in words):
            topic = candidate
            break

    toxicity = "none"

    if any(w in lower for w in ["hd", "ladrón", "ladron", "robar", "lacra", "put", "cule", "asesino"]):
        toxicity = "high"
    elif sentiment == "negative":
        toxicity = "medium"

    return {
        "sentiment": sentiment,
        "sentiment_score": score,
        "topic": topic,
        "toxicity_level": toxicity,
        "political_tone": _tone_from(sentiment, topic),
        "summary_note": raw[:240],
    }


def _openai_analyze(text: str) -> dict | None:
    if not settings.openai_api_key:
        return None

    client = OpenAI(api_key=settings.openai_api_key)

    prompt = f"""
Clasificá el siguiente comentario en español. Respondé SOLO JSON válido con estas claves:
sentiment: positive|negative|neutral
sentiment_score: número entre -1 y 1
topic: tema breve
toxicity_level: none|low|medium|high
political_tone: tono político/social breve
summary_note: explicación breve

Criterios:
- Felicitaciones, gracias, orgullo, excelente, vamos, apoyando, aplausos o corazones son positivos.
- Reclamos de ayuda, techo, salarios, salud, atención o necesidades concretas son negativos/demanda ciudadana.
- Corrupción, robo, ley de lemas, hambre, asesino, inútil o abandono son negativos.
- Nombres sueltos, GIF, stickers o respuestas sin contenido son neutrales/ruido.

Comentario: {text}
""".strip()

    try:
        resp = client.chat.completions.create(
            model=settings.openai_model,
            messages=[{"role": "user", "content": prompt}],
            temperature=0.1,
        )

        content = resp.choices[0].message.content or "{}"
        return json.loads(content)

    except Exception:
        return None


def _clean_comment_for_classification(text: str | None) -> str:
    value = (text or "").strip()
    value = re.sub(r"\s+", " ", value)
    return value


def _is_low_value_noise(text: str) -> bool:
    low = text.lower().strip()

    if not low:
        return True

    noise_exact = {
        "gif",
        "sticker",
        "responder",
        "me gusta",
        "ver más",
        "ver mas",
        "well done clapping gif",
        "well done applause sticker",
        "ryan gosling clap gif",
        "leonardo dicaprio bravo gif",
    }

    if low in noise_exact:
        return True

    noise_fragments = [
        "gif by",
        "sticker by",
        "el gif puede contener",
        "el sticker puede contener",
        "puede contener gracias",
        "well done clapping gif",
        "well done applause sticker",
        "leonardo dicaprio bravo gif",
        "ryan gosling clap gif",
    ]

    if any(fragment in low for fragment in noise_fragments):
        return True

    letters = re.findall(r"[a-zA-ZÁÉÍÓÚáéíóúÑñÜü]", low)

    if len(letters) == 0 and len(low) <= 8:
        return True

    return False


def _is_positive_signal(text: str) -> bool:
    low = text.lower()

    positive_words = [
        "felicitaciones",
        "felicidades",
        "felicito",
        "excelente",
        "excelente iniciativa",
        "muy bueno",
        "genial",
        "vamos",
        "vamos compañero",
        "vamos companero",
        "bien ahí",
        "bien ahi",
        "orgullo",
        "orgullo salteño",
        "orgullo salteno",
        "gracias",
        "gracias gustavo",
        "bendiga",
        "bendiciones",
        "capo",
        "grande",
        "hermosas",
        "hermoso",
        "admirable",
        "apoyando",
        "siempre apoyando",
        "apoyo",
        "talento",
        "dedicación",
        "dedicacion",
        "inspiran",
        "oportunidades",
        "sueños",
        "suenos",
        "campeonas",
        "salud pública",
        "salud publica",
        "política de estado",
        "politica de estado",
        "obras no palabras",
        "gobierno presente",
        "al lado de la gente",
        "haciendo llegar",
        "siempre al lado",
        "desarrollo",
        "progreso",
        "gestión",
        "gestion",
    ]

    positive_symbols = [
        "👏",
        "🙌",
        "💪",
        "❤️",
        "❤",
        "♥",
        "💯",
        "😍",
        "😘",
        "👌",
    ]

    if any(word in low for word in positive_words):
        return True

    if any(symbol in text for symbol in positive_symbols):
        return True

    compact = re.sub(r"\s+", "", text)

    if compact and all(ch in "👏🙌💪❤️❤♥💯😍😘👌🏻🏼🏽🏾🏿" for ch in compact):
        return True

    short_positive_patterns = [
        r"^bien ahí[!¡]*$",
        r"^bien ahi[!¡]*$",
        r"^vamos compañero[!¡]*$",
        r"^vamos companero[!¡]*$",
        r"^felicitaciones[!¡]*$",
        r"^felicidades[!¡]*$",
        r"^muy bueno[!¡]*$",
        r"^excelente[!¡]*$",
        r"^genial[!¡]*$",
    ]

    for pattern in short_positive_patterns:
        if re.match(pattern, low.strip()):
            return True

    return False


def _is_negative_signal(text: str) -> bool:
    low = text.lower()

    negative_words = [
        "no a la ley de lemas",
        "ley de lemas",
        "corrup",
        "robo",
        "robar",
        "mal manejo",
        "hambre",
        "asesino",
        "asesinando",
        "psicópata",
        "psicopata",
        "nefasto",
        "inútil",
        "inutil",
        "inútiles",
        "inutiles",
        "cara dura",
        "fuera",
        "no va",
        "no califico",
        "no podés",
        "no podes",
        "salí del taper",
        "sali del taper",
        "abandono",
        "mentira",
        "verso",
        "impune",
        "falso",
        "perfil falso",
        "sinvergüenza",
        "sinverguenza",
        "atorrante",
    ]

    return any(word in low for word in negative_words)


def _is_demand_signal(text: str) -> bool:
    low = text.lower()

    # Demandas explícitas. Evitamos palabras demasiado amplias como "salud" sola,
    # porque pueden aparecer en comentarios positivos: "salud pública", "más salud", etc.
    demand_words = [
        "necesito",
        "necesitamos",
        "ayuda",
        "ayudame",
        "ayúdame",
        "ayudes",
        "quiero pedirle",
        "quisiera pedirle",
        "poder ser recibida",
        "ser recibida",
        "recibida",
        "recibir",
        "techo",
        "se me llueve",
        "salario",
        "salarios",
        "trabajadores",
        "poder adquisitivo",
        "llegar a fin de mes",
        "solicito",
        "pido",
        "pedido",
        "reclamo",
        "vivienda",
        "turno",
        "atención médica",
        "atencion medica",
        "permiso especial",
        "me ayudes",
        "me ayude",
    ]

    return any(word in low for word in demand_words)

def _is_neutral_signal(text: str) -> bool:
    low = text.lower().strip()

    neutral_patterns = {
        "saludos",
        "hola",
        "09",
    }

    if low in neutral_patterns:
        return True

    if len(low) <= 3 and not _is_positive_signal(text):
        return True

    return False


def _refine_political_classification(
    text: str | None,
    sentiment: str | None,
    topic: str | None,
    political_tone: str | None,
    summary_note: str | None = None,
) -> dict:
    clean_text = _clean_comment_for_classification(text)

    current_sentiment = (sentiment or "neutral").strip().lower()
    current_topic = (topic or "general").strip().lower()
    current_tone = (political_tone or "neutral / informativo / ambiguo").strip()

    if _is_low_value_noise(clean_text):
        return {
            "sentiment": "neutral",
            "topic": "ruido / baja calidad",
            "political_tone": "ruido técnico o contenido no analizable",
            "summary_note": "Contenido descartable o de baja calidad analítica.",
        }

    negative = _is_negative_signal(clean_text)
    demand = _is_demand_signal(clean_text)
    positive = _is_positive_signal(clean_text)

    if negative:
        low = clean_text.lower()

        if "ley de lemas" in low:
            topic = "ley de lemas"
            tone = "crítica electoral"

        elif any(w in low for w in ["corrup", "robo", "mal manejo", "plata", "litio"]):
            topic = "corrupción"
            tone = "acusación o sospecha de corrupción"

        elif any(w in low for w in ["hambre", "wichi", "wichis", "niños", "ninos", "asesino", "asesinando"]):
            topic = "denuncia social grave"
            tone = "denuncia social grave"

        else:
            topic = current_topic if current_topic != "general" else "crítica política"
            tone = "crítica o reclamo"

        return {
            "sentiment": "negative",
            "topic": topic,
            "political_tone": tone,
            "summary_note": "Comentario crítico con posible impacto político/comunicacional.",
        }

    if demand:
        return {
            "sentiment": "negative",
            "topic": "demanda ciudadana",
            "political_tone": "pedido ciudadano / demanda institucional",
            "summary_note": "Comentario con demanda ciudadana concreta que requiere seguimiento.",
        }

    if positive:
        low = clean_text.lower()

        topic = current_topic if current_topic != "general" else "apoyo / reconocimiento"

        if any(w in low for w in ["gobernador", "gustavo", "gestión", "gestion", "salud pública", "salud publica", "política de estado", "politica de estado", "obras no palabras", "gobierno presente"]):
            topic = "validación de gestión"

        return {
            "sentiment": "positive",
            "topic": topic,
            "political_tone": "apoyo / validación de gestión",
            "summary_note": "Comentario favorable o de validación política/comunicacional.",
        }

    if _is_neutral_signal(clean_text):
        return {
            "sentiment": "neutral",
            "topic": current_topic if current_topic else "general",
            "political_tone": "neutral / informativo / ambiguo",
            "summary_note": summary_note or "Comentario sin carga política fuerte.",
        }

    return {
        "sentiment": current_sentiment if current_sentiment in ["positive", "negative", "neutral"] else "neutral",
        "topic": current_topic or "general",
        "political_tone": current_tone or "neutral / informativo / ambiguo",
        "summary_note": summary_note or "Clasificación conservada.",
    }


def _political_postprocess_comment(text: str | None, author_name: str | None = None) -> dict:
    clean_text = _clean_comment_for_classification(text)
    low = clean_text.lower().strip()

    result = {
        "sentiment": "neutral",
        "topic": "general",
        "political_tone": "neutral / informativo / ambiguo",
        "political_category": "neutral",
        "political_weight": "bajo",
        "summary_note": "Interacción sin carga política fuerte.",
    }

    if _is_low_value_noise(clean_text):
        result.update(
            {
                "sentiment": "neutral",
                "topic": "ruido / baja calidad",
                "political_tone": "ruido técnico o contenido no analizable",
                "political_category": "ruido",
                "political_weight": "bajo",
                "summary_note": "Contenido descartable o mal copiado desde la red social.",
            }
        )
        return result

    words = low.split()

    has_opinion_signal = (
        _is_positive_signal(clean_text)
        or _is_negative_signal(clean_text)
        or _is_demand_signal(clean_text)
    )

    if len(words) <= 3 and not has_opinion_signal:
        result.update(
            {
                "sentiment": "neutral",
                "topic": "interacción liviana",
                "political_tone": "mención o respuesta sin contenido político suficiente",
                "political_category": "ruido",
                "political_weight": "bajo",
                "summary_note": "Mención breve sin valor analítico suficiente.",
            }
        )
        return result

    positive_symbols = ["👏", "🙌", "💪", "❤️", "❤", "♥", "💯", "😍", "👌"]

    if any(symbol in clean_text for symbol in positive_symbols) and not _is_negative_signal(clean_text):
        result.update(
            {
                "sentiment": "positive",
                "topic": "apoyo / reconocimiento",
                "political_tone": "apoyo simbólico / validación emocional",
                "political_category": "apoyo",
                "political_weight": "medio",
                "summary_note": "Comentario con señal positiva explícita.",
            }
        )
        return result

        # Si es claramente positivo y no tiene pedido explícito fuerte, debe ser positivo.
    if _is_positive_signal(clean_text) and not _is_negative_signal(clean_text) and not _is_demand_signal(clean_text):
        topic = "apoyo / reconocimiento"
        weight = "medio"

        if any(w in low for w in ["gobernador", "gustavo", "gestión", "gestion", "salud pública", "salud publica", "política de estado", "politica de estado", "obras no palabras", "gobierno presente", "haciendo llegar", "siempre al lado"]):
            topic = "validación de gestión"
            weight = "alto"

        result.update(
            {
                "sentiment": "positive",
                "topic": topic,
                "political_tone": "apoyo / validación de gestión",
                "political_category": "apoyo",
                "political_weight": weight,
                "summary_note": "Comentario favorable con valor político/comunicacional.",
            }
        )
        return result

    if _is_demand_signal(clean_text):
        result.update(
            {
                "sentiment": "negative",
                "topic": "demanda ciudadana",
                "political_tone": "pedido ciudadano / demanda institucional",
                "political_category": "demanda",
                "political_weight": "alto",
                "summary_note": "Demanda ciudadana concreta que requiere seguimiento o derivación.",
            }
        )
        return result

    if _is_positive_signal(clean_text):
        topic = "apoyo / reconocimiento"
        weight = "medio"

        if any(w in low for w in ["gobernador", "gustavo", "gestión", "gestion", "salud pública", "salud publica", "política de estado", "politica de estado", "obras no palabras", "gobierno presente", "haciendo llegar", "siempre al lado"]):
            topic = "validación de gestión"
            weight = "alto"

        result.update(
            {
                "sentiment": "positive",
                "topic": topic,
                "political_tone": "apoyo / validación de gestión",
                "political_category": "apoyo",
                "political_weight": weight,
                "summary_note": "Comentario favorable con valor político/comunicacional.",
            }
        )
        return result

    if any(w in low for w in ["obras no palabras", "gobierno presente", "al lado de la gente", "haciendo llegar", "siempre al lado"]):
        result.update(
            {
                "sentiment": "positive",
                "topic": "validación de gestión",
                "political_tone": "apoyo / validación de gestión",
                "political_category": "apoyo",
                "political_weight": "alto",
                "summary_note": "Comentario favorable que refuerza gestión, presencia o cercanía.",
            }
        )
        return result

    return result


def _final_comment_analysis_payload(comment: SocialComment, result: dict) -> dict:
    sentiment = result.get("sentiment") or "neutral"
    sentiment_score = result.get("sentiment_score")
    topic = result.get("topic") or "general"
    toxicity_level = result.get("toxicity_level") or "none"
    political_tone = result.get("political_tone") or "neutral / informativo / ambiguo"
    summary_note = result.get("summary_note") or ""

    refined = _refine_political_classification(
        text=comment.comment_text,
        sentiment=sentiment,
        topic=topic,
        political_tone=political_tone,
        summary_note=summary_note,
    )

    sentiment = refined["sentiment"]
    topic = refined["topic"]
    political_tone = refined["political_tone"]
    summary_note = refined["summary_note"]

    author_name = None

    if comment.user and comment.user.display_name:
        author_name = comment.user.display_name

    political_refined = _political_postprocess_comment(
        text=comment.comment_text,
        author_name=author_name,
    )

    if political_refined.get("political_category") != "neutral":
        sentiment = political_refined["sentiment"]
        topic = political_refined["topic"]
        political_tone = political_refined["political_tone"]
        summary_note = (
            f"{political_refined['political_category']} / "
            f"{political_refined['political_weight']} - "
            f"{political_refined['summary_note']}"
        )

        if sentiment == "positive":
            sentiment_score = 0.75
            toxicity_level = "none"
        elif sentiment == "negative":
            sentiment_score = -0.75
            toxicity_level = "medium" if political_refined["political_weight"] != "alto" else "high"
        else:
            sentiment_score = 0
            toxicity_level = "none"

    return {
        "sentiment": sentiment,
        "sentiment_score": sentiment_score,
        "topic": topic,
        "toxicity_level": toxicity_level,
        "political_tone": political_tone,
        "summary_note": summary_note,
        "raw_ai_response": {
            "initial_result": result,
            "final": {
                "sentiment": sentiment,
                "sentiment_score": sentiment_score,
                "topic": topic,
                "toxicity_level": toxicity_level,
                "political_tone": political_tone,
                "summary_note": summary_note,
            },
            "political_postprocess": political_refined,
        },
    }


def analyze_post_comments(db: Session, post_id: int) -> dict:
    post = db.get(SocialPost, post_id)

    if not post:
        raise ValueError("Publicación no encontrada")

    comments = db.scalars(
        select(SocialComment).where(SocialComment.post_id == post_id)
    ).all()

    analyzed = 0
    updated = 0
    skipped = 0

    for comment in comments:
        result = _openai_analyze(comment.comment_text or "") or _heuristic_analyze(comment.comment_text or "")
        payload = _final_comment_analysis_payload(comment, result)

        existing = db.scalar(
            select(CommentAnalysis).where(CommentAnalysis.comment_id == comment.id)
        )

        if existing:
            existing.sentiment = payload["sentiment"]
            existing.sentiment_score = payload["sentiment_score"]
            existing.topic = payload["topic"]
            existing.toxicity_level = payload["toxicity_level"]
            existing.political_tone = payload["political_tone"]
            existing.summary_note = payload["summary_note"]
            existing.model_name = settings.openai_model if settings.openai_api_key else "local-heuristic-v2"
            existing.raw_ai_response = payload["raw_ai_response"]
            updated += 1
        else:
            analysis = CommentAnalysis(
                comment_id=comment.id,
                sentiment=payload["sentiment"],
                sentiment_score=payload["sentiment_score"],
                topic=payload["topic"],
                toxicity_level=payload["toxicity_level"],
                political_tone=payload["political_tone"],
                summary_note=payload["summary_note"],
                model_name=settings.openai_model if settings.openai_api_key else "local-heuristic-v2",
                raw_ai_response=payload["raw_ai_response"],
            )

            db.add(analysis)
            analyzed += 1

    post.analysis_status = "completed"

    db.commit()

    return {
        "analyzed": analyzed,
        "updated": updated,
        "skipped": skipped,
        "total": len(comments),
    }


def _safe_pct(value: int, total: int) -> float:
    if not total:
        return 0.0
    return round((value * 100) / total, 1)


def _infer_publication_focus(text: str | None) -> str:
    low = (text or "").lower()

    if any(w in low for w in ["salud", "hospital", "médico", "medico", "safesa", "atención médica", "atencion medica"]):
        return "salud pública / gestión sanitaria"

    if any(w in low for w in ["ruta", "obra", "infraestructura", "vivienda", "puente", "pavimento"]):
        return "obra pública / infraestructura"

    if any(w in low for w in ["educación", "educacion", "escuela", "docente", "universidad", "estudiantes"]):
        return "educación / capital humano"

    if any(w in low for w in ["seguridad", "policía", "policia", "delito", "prevención", "prevencion"]):
        return "seguridad / orden público"

    if any(w in low for w in ["nación", "nacion", "convenio", "fondos", "pagos", "gestión ante nación", "gestion ante nacion"]):
        return "gestión institucional / relación Nación-Provincia"

    if any(w in low for w in ["interior", "municipio", "territorio", "barrios", "salta capital", "oran", "orán", "tartagal"]):
        return "territorio / presencia institucional"

    return "agenda pública general"


def _diffusion_level(share_count: int, total_comments: int, total_reactions: int) -> str:
    if share_count >= 100:
        return "alta"

    if share_count >= 30:
        return "media"

    if total_comments > 0 and share_count >= total_comments:
        return "media"

    if total_reactions > 0 and share_count >= max(10, int(total_reactions * 0.15)):
        return "media"

    return "baja"


def _dominant_reaction_reading(
    like_count: int,
    love_count: int,
    care_count: int,
    haha_count: int,
    wow_count: int,
    sad_count: int,
    angry_count: int,
    dislike_count: int,
) -> str:
    reaction_map = {
        "me gusta": like_count,
        "me encanta": love_count,
        "me importa": care_count,
        "me divierte": haha_count,
        "me asombra": wow_count,
        "me entristece": sad_count,
        "me enoja": angry_count,
        "no me gusta": dislike_count,
    }

    dominant_name, dominant_value = max(
        reaction_map.items(),
        key=lambda item: item[1],
    )

    if dominant_value <= 0:
        return "no hay una reacción dominante declarada"

    if dominant_name in ["me gusta", "me encanta", "me importa"]:
        return f"predomina una reacción favorable o empática: {dominant_name}"

    if dominant_name in ["me enoja", "me entristece", "no me gusta"]:
        return f"predomina una reacción sensible o adversa: {dominant_name}"

    if dominant_name in ["me divierte", "me asombra"]:
        return f"predomina una reacción ambigua o de atención: {dominant_name}"

    return f"predomina {dominant_name}"


def _build_integrated_political_reading(
    *,
    publication_focus: str,
    publication_text: str,
    climate: str,
    risk_level: str,
    support_level: str,
    diffusion_level: str,
    dominant_reaction: str,
    positive_pct: float,
    negative_pct: float,
    neutral_pct: float,
    positive_reaction_pct: float,
    negative_reaction_pct: float,
    share_count: int,
    total_comments: int,
    total_reactions: int,
    demand_count: int,
    critical_count: int,
    support_count: int,
) -> str:
    text_intro = publication_text[:280] if publication_text else "sin descripción textual cargada"

    return (
        f"La publicación se encuadra principalmente en {publication_focus}. "
        f"El texto cargado plantea: \"{text_intro}\". "
        f"Sobre esa base, la conversación muestra un clima {climate}, con "
        f"{positive_pct}% de comentarios positivos, {negative_pct}% negativos y {neutral_pct}% neutrales. "
        f"En las métricas manuales se registran {total_reactions} interacciones declaradas y "
        f"{share_count} compartidos/reposteos, con difusión {diffusion_level}. "
        f"En el plano emocional, {dominant_reaction}; las reacciones favorables representan "
        f"{positive_reaction_pct}% de las reacciones emocionales declaradas y las reacciones adversas "
        f"{negative_reaction_pct}%. "
        f"El nivel de apoyo político se estima {support_level}, mientras que el riesgo comunicacional "
        f"se estima {risk_level}. "
        f"Se detectaron {support_count} apoyos explícitos, {critical_count} críticas o alertas y "
        f"{demand_count} demandas ciudadanas concretas. "
        f"La lectura integrada permite evaluar no solo qué se comenta, sino también cuánto circula, "
        f"qué tipo de emoción pública concentra y qué oportunidad o riesgo político genera."
    )


def build_report(db: Session, post_id: int):
    post = db.get(SocialPost, post_id)

    if not post:
        raise ValueError("La publicación no existe.")

    comments = (
        db.query(SocialComment)
        .filter(SocialComment.post_id == post_id)
        .all()
    )

    analyses = (
        db.query(CommentAnalysis)
        .join(SocialComment, SocialComment.id == CommentAnalysis.comment_id)
        .filter(SocialComment.post_id == post_id)
        .all()
    )

    analysis_by_comment_id = {
        analysis.comment_id: analysis
        for analysis in analyses
    }

    total_comments = len(comments)

    sentiment_counts = {
        "positive": 0,
        "negative": 0,
        "neutral": 0,
    }

    topic_counts = {}
    tone_counts = {}

    positive_examples = []
    negative_examples = []
    neutral_examples = []

    critical_claims = []
    support_claims = []
    demand_claims = []

    active_users = {}

    for comment in comments:
        user_name = "Usuario no disponible"

        if comment.user and comment.user.display_name:
            user_name = comment.user.display_name

        if user_name not in active_users:
            active_users[user_name] = {
                "name": user_name,
                "total": 0,
                "positive": 0,
                "negative": 0,
                "neutral": 0,
            }

        active_users[user_name]["total"] += 1

        analysis = analysis_by_comment_id.get(comment.id)

        sentiment = "neutral"
        topic = "general"
        tone = "neutral / informativo / ambiguo"

        if analysis:
            sentiment = analysis.sentiment or "neutral"
            topic = analysis.topic or "general"
            tone = analysis.political_tone or "neutral / informativo / ambiguo"

        if sentiment not in sentiment_counts:
            sentiment_counts[sentiment] = 0

        sentiment_counts[sentiment] += 1

        if sentiment in active_users[user_name]:
            active_users[user_name][sentiment] += 1

        topic_counts[topic] = topic_counts.get(topic, 0) + 1
        tone_counts[tone] = tone_counts.get(tone, 0) + 1

        text = (comment.comment_text or "").strip()

        if not text:
            continue

        short_text = text[:450]
        lower_text = text.lower()

        if sentiment == "positive" and len(positive_examples) < 8:
            positive_examples.append(
                {
                    "user": user_name,
                    "text": short_text,
                    "topic": topic,
                    "tone": tone,
                }
            )

        elif sentiment == "negative" and len(negative_examples) < 8:
            negative_examples.append(
                {
                    "user": user_name,
                    "text": short_text,
                    "topic": topic,
                    "tone": tone,
                }
            )

        elif sentiment == "neutral" and len(neutral_examples) < 5:
            neutral_examples.append(
                {
                    "user": user_name,
                    "text": short_text,
                    "topic": topic,
                    "tone": tone,
                }
            )

        if any(word in lower_text for word in ["robo", "corrup", "asesino", "hambre", "ley de lemas", "inútil", "inutil", "no hicieron", "fuera", "mal manejo", "salí del taper", "sali del taper"]):
            critical_claims.append(
                {
                    "user": user_name,
                    "text": short_text,
                    "topic": topic,
                }
            )

        if any(word in lower_text for word in ["felicitaciones", "felicidades", "excelente", "orgullo", "gracias", "genial", "muy bueno", "apoyando", "vamos", "bien ahí", "bien ahi", "obras no palabras", "gobierno presente", "salud pública", "salud publica"]):
            support_claims.append(
                {
                    "user": user_name,
                    "text": short_text,
                    "topic": topic,
                }
            )

        if any(word in lower_text for word in ["necesito", "ayuda", "recibida", "salario", "trabajadores", "techo", "solicito", "pido", "vivienda", "poder adquisitivo"]):
            demand_claims.append(
                {
                    "user": user_name,
                    "text": short_text,
                    "topic": topic,
                }
            )

    positive = sentiment_counts.get("positive", 0)
    negative = sentiment_counts.get("negative", 0)
    neutral = sentiment_counts.get("neutral", 0)

    def pct(value):
        if total_comments == 0:
            return 0
        return round((value * 100) / total_comments, 1)

    positive_pct = pct(positive)
    negative_pct = pct(negative)
    neutral_pct = pct(neutral)

    sorted_topics = sorted(
        topic_counts.items(),
        key=lambda item: item[1],
        reverse=True,
    )

    sorted_tones = sorted(
        tone_counts.items(),
        key=lambda item: item[1],
        reverse=True,
    )

    sorted_users = sorted(
        active_users.values(),
        key=lambda item: item["total"],
        reverse=True,
    )[:15]

    raw_post = post.raw_data or {}
    reactions = raw_post.get("reaction_summary") or {}

    total_reactions = int(reactions.get("total") or 0)
    like_count = int(reactions.get("like") or 0)
    love_count = int(reactions.get("love") or 0)
    care_count = int(reactions.get("care") or 0)
    haha_count = int(reactions.get("haha") or 0)
    wow_count = int(reactions.get("wow") or 0)
    sad_count = int(reactions.get("sad") or 0)
    angry_count = int(reactions.get("angry") or 0)
    dislike_count = int(reactions.get("dislike") or 0)
    share_count = int(reactions.get("share") or 0)

    publication_text = (
        post.post_text
        or raw_post.get("publication_title")
        or ""
    ).strip()

    publication_focus = _infer_publication_focus(publication_text)

    emotional_reactions = (
        like_count
        + love_count
        + care_count
        + haha_count
        + wow_count
        + sad_count
        + angry_count
        + dislike_count
    )

    positive_reactions = like_count + love_count + care_count
    negative_reactions = sad_count + angry_count + dislike_count
    ambiguous_reactions = haha_count + wow_count

    positive_reaction_pct = _safe_pct(positive_reactions, emotional_reactions)
    negative_reaction_pct = _safe_pct(negative_reactions, emotional_reactions)
    ambiguous_reaction_pct = _safe_pct(ambiguous_reactions, emotional_reactions)

    diffusion_level = _diffusion_level(
        share_count=share_count,
        total_comments=total_comments,
        total_reactions=total_reactions,
    )

    dominant_reaction = _dominant_reaction_reading(
        like_count=like_count,
        love_count=love_count,
        care_count=care_count,
        haha_count=haha_count,
        wow_count=wow_count,
        sad_count=sad_count,
        angry_count=angry_count,
        dislike_count=dislike_count,
    )

    risk_score = 0

    if negative_pct >= 30:
        risk_score += 3
    elif negative_pct >= 15:
        risk_score += 2
    elif negative_pct >= 8:
        risk_score += 1

    if len(critical_claims) >= 5:
        risk_score += 3
    elif len(critical_claims) >= 2:
        risk_score += 2
    elif len(critical_claims) == 1:
        risk_score += 1

    if len(demand_claims) >= 5:
        risk_score += 2
    elif len(demand_claims) >= 2:
        risk_score += 1

    if negative_reaction_pct >= 25:
        risk_score += 2
    elif negative_reaction_pct >= 10:
        risk_score += 1

    if angry_count >= 10:
        risk_score += 2
    elif angry_count > 0:
        risk_score += 1

    if diffusion_level == "alta" and (negative_pct >= 10 or negative_reaction_pct >= 10):
        risk_score += 2
    elif diffusion_level == "media" and (negative_pct >= 15 or len(critical_claims) >= 2):
        risk_score += 1

    if risk_score >= 6:
        risk_level = "alto"
    elif risk_score >= 3:
        risk_level = "medio"
    else:
        risk_level = "bajo"

    if positive_pct >= 50 and positive_reaction_pct >= 60 and negative_pct < 15:
        climate = "predominantemente favorable y emocionalmente positivo"
    elif negative_pct >= 30 or negative_reaction_pct >= 30:
        climate = "crítico o adverso"
    elif neutral_pct >= 60 and positive_reaction_pct >= 60:
        climate = "comentarios mayormente neutros con validación emocional positiva"
    elif neutral_pct >= 60:
        climate = "mayoritariamente neutro, con interacción liviana o baja carga política"
    elif positive_pct > negative_pct:
        climate = "favorable con matices"
    elif negative_pct > positive_pct:
        climate = "mixto con focos críticos"
    else:
        climate = "mixto"

    if positive_pct >= 45 and positive_reaction_pct >= 60 and len(support_claims) >= 3:
        support_level = "alto"
    elif positive_pct >= 30 or positive_reaction_pct >= 50 or len(support_claims) >= 2:
        support_level = "medio"
    else:
        support_level = "bajo"

    topic_text = ", ".join([f"{name} ({count})" for name, count in sorted_topics[:6]]) or "sin temas dominantes"
    tone_text = ", ".join([f"{name} ({count})" for name, count in sorted_tones[:6]]) or "sin tonos dominantes"

    interaction_reading = (
        f"Interacciones declaradas: total={total_reactions}, "
        f"reacciones emocionales={emotional_reactions}, compartidos/reposteos={share_count}. "
        f"Reacciones favorables={positive_reactions} ({positive_reaction_pct}%), "
        f"reacciones adversas={negative_reactions} ({negative_reaction_pct}%), "
        f"reacciones ambiguas={ambiguous_reactions} ({ambiguous_reaction_pct}%). "
        f"{dominant_reaction}. La difusión se considera {diffusion_level}."
    )

    integrated_political_reading = _build_integrated_political_reading(
        publication_focus=publication_focus,
        publication_text=publication_text,
        climate=climate,
        risk_level=risk_level,
        support_level=support_level,
        diffusion_level=diffusion_level,
        dominant_reaction=dominant_reaction,
        positive_pct=positive_pct,
        negative_pct=negative_pct,
        neutral_pct=neutral_pct,
        positive_reaction_pct=positive_reaction_pct,
        negative_reaction_pct=negative_reaction_pct,
        share_count=share_count,
        total_comments=total_comments,
        total_reactions=total_reactions,
        demand_count=len(demand_claims),
        critical_count=len(critical_claims),
        support_count=len(support_claims),
    )

    executive_summary = (
        f"Se analizaron {total_comments} comentarios de una publicación en {post.platform}. "
        f"La publicación se encuadra en {publication_focus}. "
        f"El clima general es {climate}: {positive_pct}% positivo, {negative_pct}% negativo "
        f"y {neutral_pct}% neutral. El nivel de apoyo político se estima {support_level} "
        f"y el riesgo comunicacional se estima {risk_level}. "
        f"Los temas con mayor presencia fueron: {topic_text}. "
        f"Las métricas manuales registran {total_reactions} interacciones declaradas, "
        f"incluyendo {share_count} compartidos/reposteos. {dominant_reaction}."
    )

    public_reading = integrated_political_reading

    if risk_level == "alto":
        risk_analysis = (
            "El riesgo comunicacional es alto. La combinación de comentarios críticos, "
            "reacciones adversas, demandas ciudadanas o difusión relevante puede escalar "
            "si no se responde con información verificable, derivación institucional o aclaración pública. "
            "Este contenido requiere seguimiento prioritario."
        )

    elif risk_level == "medio":
        risk_analysis = (
            "El riesgo comunicacional es medio. La publicación no muestra una crisis dominante, "
            "pero sí focos sensibles que pueden crecer: reclamos concretos, críticas políticas, "
            "demandas territoriales, enojo o circulación significativa. Conviene monitorear y responder "
            "selectivamente."
        )

    else:
        risk_analysis = (
            "El riesgo comunicacional es bajo. La conversación no muestra una amenaza dominante, "
            "aunque deben registrarse críticas, demandas o señales de enojo para seguimiento preventivo."
        )

    if support_level == "alto":
        opportunity_analysis = (
            "La oportunidad comunicacional es alta. La publicación genera validación política, "
            "apoyo emocional o reconocimiento de gestión. Conviene reutilizar los principales argumentos "
            "de apoyo, reforzar evidencia concreta y convertir la recepción favorable en nuevas piezas "
            "de comunicación."
        )

    elif support_level == "medio":
        opportunity_analysis = (
            "La oportunidad comunicacional es media. Hay señales aprovechables de apoyo, pero conviven "
            "con neutralidad, reclamos o baja intensidad. Conviene reforzar los puntos positivos y responder "
            "demandas concretas para mejorar la percepción pública."
        )

    else:
        opportunity_analysis = (
            "La oportunidad comunicacional es baja o todavía incipiente. La publicación no concentra suficiente "
            "apoyo explícito o validación emocional. Conviene ajustar el mensaje, mejorar claridad, agregar datos "
            "o conectar el contenido con beneficios ciudadanos más concretos."
        )

    positive_block = "\n".join(
        [
            f"- {item['user']}: {item['text']}"
            for item in positive_examples
        ]
    ) or "No se detectaron ejemplos positivos relevantes."

    negative_block = "\n".join(
        [
            f"- {item['user']}: {item['text']}"
            for item in negative_examples
        ]
    ) or "No se detectaron ejemplos negativos relevantes."

    neutral_block = "\n".join(
        [
            f"- {item['user']}: {item['text']}"
            for item in neutral_examples
        ]
    ) or "No se detectaron ejemplos neutrales relevantes."

    critical_block = "\n".join(
        [
            f"- {item['user']}: {item['text']}"
            for item in critical_claims[:8]
        ]
    ) or "No se detectaron alertas críticas fuertes."

    support_block = "\n".join(
        [
            f"- {item['user']}: {item['text']}"
            for item in support_claims[:8]
        ]
    ) or "No se detectaron apoyos explícitos fuertes."

    demand_block = "\n".join(
        [
            f"- {item['user']}: {item['text']}"
            for item in demand_claims[:8]
        ]
    ) or "No se detectaron demandas ciudadanas concretas."

    recommendations = (
        f"1. Priorizar la respuesta a demandas ciudadanas concretas detectadas: {len(demand_claims)} casos.\n"
        f"2. Monitorear críticas o alertas sensibles: {len(critical_claims)} casos. "
        "No responder agresiones aisladas; sí aclarar acusaciones verificables o reclamos institucionales.\n"
        f"3. Usar los apoyos explícitos detectados: {len(support_claims)} casos, como insumo para nuevas piezas "
        "de comunicación, evitando triunfalismo excesivo.\n"
        f"4. Considerar la difusión de la publicación como {diffusion_level}. "
        "Si los compartidos son altos, reforzar consistencia del mensaje porque puede circular fuera del público original.\n"
        f"5. Tomar como eje principal de agenda: {publication_focus}. "
        "La respuesta política debe sostenerse sobre datos, territorio, acciones comprobables y beneficios ciudadanos.\n"
        f"6. Nivel de riesgo: {risk_level}. Nivel de apoyo: {support_level}. "
        "Si el riesgo supera al apoyo, responder y monitorear. Si el apoyo supera al riesgo, amplificar y ordenar narrativa.\n"
        "7. Separar comentarios de baja calidad de comentarios políticamente útiles: los núcleos de apoyo, crítica y demanda "
        "tienen más valor estratégico que el volumen neutral."
    )

    deep_analysis = (
        f"DESCRIPCIÓN / ENCUADRE DE LA PUBLICACIÓN\n"
        f"{publication_text or 'Sin descripción textual cargada.'}\n\n"
        f"EJE POLÍTICO PRINCIPAL\n"
        f"{publication_focus}\n\n"
        f"LECTURA POLÍTICA INTEGRADA\n"
        f"{public_reading}\n\n"
        f"INTERACCIONES Y DIFUSIÓN\n"
        f"{interaction_reading}\n\n"
        f"RIESGO COMUNICACIONAL\n"
        f"{risk_analysis}\n\n"
        f"OPORTUNIDAD COMUNICACIONAL\n"
        f"{opportunity_analysis}\n\n"
        f"TEMAS DOMINANTES\n"
        f"{topic_text}\n\n"
        f"TONOS DETECTADOS\n"
        f"{tone_text}\n\n"
        f"APOYOS EXPLÍCITOS\n"
        f"{support_block}\n\n"
        f"CRÍTICAS O ALERTAS\n"
        f"{critical_block}\n\n"
        f"DEMANDAS CIUDADANAS\n"
        f"{demand_block}"
    )
    report = PostReport(
        post_id=post.id,
        title=f"Informe de análisis - {post.platform} #{post.id}",
        executive_summary=executive_summary,
        positive_summary=positive_block,
        negative_summary=negative_block,
        neutral_summary=neutral_block,
        main_topics={
            "topics": dict(sorted_topics),
            "tones": dict(sorted_tones),
            "risk_level": risk_level,
            "climate": climate,
            "support_level": support_level,
            "diffusion_level": diffusion_level,
            "publication_focus": publication_focus,
            "dominant_reaction": dominant_reaction,
        },
        top_users={
            "users": sorted_users,
        },
        recommendations=recommendations,
        raw_ai_response={
            "deep_analysis": deep_analysis,
            "total_comments": total_comments,
            "sentiment_counts": sentiment_counts,
            "sentiment_percentages": {
                "positive": positive_pct,
                "negative": negative_pct,
                "neutral": neutral_pct,
            },
            "topics": dict(sorted_topics),
            "tones": dict(sorted_tones),
            "reactions": {
                "total": total_reactions,
                "like": like_count,
                "love": love_count,
                "care": care_count,
                "haha": haha_count,
                "wow": wow_count,
                "sad": sad_count,
                "angry": angry_count,
                "dislike": dislike_count,
                "share": share_count,
            },
            "interaction_analysis": {
                "emotional_reactions": emotional_reactions,
                "positive_reactions": positive_reactions,
                "negative_reactions": negative_reactions,
                "ambiguous_reactions": ambiguous_reactions,
                "positive_reaction_pct": positive_reaction_pct,
                "negative_reaction_pct": negative_reaction_pct,
                "ambiguous_reaction_pct": ambiguous_reaction_pct,
                "share_count": share_count,
                "diffusion_level": diffusion_level,
                "dominant_reaction": dominant_reaction,
            },
            "political_synthesis": {
                "publication_text": publication_text,
                "publication_focus": publication_focus,
                "support_level": support_level,
                "risk_level": risk_level,
                "climate": climate,
                "public_reading": public_reading,
                "risk_analysis": risk_analysis,
                "opportunity_analysis": opportunity_analysis,
                "interaction_reading": interaction_reading,
            },
            "risk_level": risk_level,
            "climate": climate,
            "critical_claims": critical_claims[:20],
            "support_claims": support_claims[:20],
            "demand_claims": demand_claims[:20],
        },
    )

    db.add(report)
    db.commit()
    db.refresh(report)

    return report


def dashboard_data(db: Session) -> dict:
    posts = db.scalars(
        select(SocialPost).order_by(SocialPost.created_at.desc())
    ).all()

    rows = db.execute(
        select(SocialComment, CommentAnalysis).join(CommentAnalysis, isouter=True)
    ).all()

    total_comments = len(rows)

    sentiments = Counter(
        (analysis.sentiment if analysis else "pending")
        for _, analysis in rows
    )

    unique_users = {
        comment.user_id
        for comment, _ in rows
        if comment.user_id
    }

    return {
        "posts": posts,
        "total_posts": len(posts),
        "total_comments": total_comments,
        "positive": sentiments.get("positive", 0),
        "negative": sentiments.get("negative", 0),
        "neutral": sentiments.get("neutral", 0),
        "pending": sentiments.get("pending", 0),
        "unique_users": len(unique_users),
    }