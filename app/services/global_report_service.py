from collections import Counter, defaultdict

from sqlalchemy.orm import Session

from app.models.analysis_result import CommentAnalysis
from app.models.global_report import GlobalReport
from app.models.social_comment import SocialComment
from app.models.social_post import SocialPost
from app.utils.datetime import format_app_datetime


def _pct(value: int, total: int) -> float:
    if total <= 0:
        return 0.0

    return round((value * 100) / total, 1)


def _short(text: str | None, limit: int = 520) -> str:
    value = (text or "").strip()

    if len(value) <= limit:
        return value

    return value[:limit].rstrip() + "..."


def _join_examples(items: list[dict], limit: int = 8) -> str:
    if not items:
        return "No se detectaron casos relevantes."

    rows = []

    for item in items[:limit]:
        rows.append(
            f"- Publicación #{item.get('post_id')} · {item.get('user')}: {item.get('text')}"
        )

    return "\n".join(rows)


def _display_user_name(comment: SocialComment) -> str:
    """Devuelve el mejor nombre disponible del usuario que comentó."""
    user = getattr(comment, "user", None)

    if user:
        for value in [
            getattr(user, "username", None),
            getattr(user, "display_name", None),
            getattr(user, "external_user_id", None),
        ]:
            value = (value or "").strip()
            if value:
                return value

    raw_data = getattr(comment, "raw_data", None) or {}
    for key in ["username", "user_name", "author", "author_name", "from_name", "name"]:
        value = str(raw_data.get(key) or "").strip()
        if value:
            return value

    return "Usuario no disponible"


def _build_commenter_ranking(ranking_data: dict[str, dict], limit: int = 20) -> list[dict]:
    rows = sorted(
        ranking_data.values(),
        key=lambda item: (item.get("total", 0), item.get("positive", 0), item.get("negative", 0)),
        reverse=True,
    )

    result = []
    for index, item in enumerate(rows[:limit], start=1):
        total = int(item.get("total") or 0)
        positive = int(item.get("positive") or 0)
        negative = int(item.get("negative") or 0)
        neutral = int(item.get("neutral") or 0)

        if negative > 0 and negative >= positive:
            dominant_profile = "crítico / demandante"
        elif positive > 0 and positive >= negative:
            dominant_profile = "apoyo / validación"
        elif neutral >= positive and neutral >= negative:
            dominant_profile = "neutral / interacción liviana"
        else:
            dominant_profile = "mixto"

        result.append(
            {
                "rank": index,
                "name": item.get("name") or "Usuario no disponible",
                "platform": item.get("platform") or "-",
                "total": total,
                "positive": positive,
                "negative": negative,
                "neutral": neutral,
                "dominant_profile": dominant_profile,
            }
        )

    return result


def _format_commenter_ranking(ranking: list[dict], limit: int = 15) -> str:
    if not ranking:
        return "No se detectaron usuarios con comentarios asociados."

    rows = []
    for item in ranking[:limit]:
        rows.append(
            "- "
            f"#{item.get('rank')} · {item.get('name')} "
            f"({item.get('platform', '-')}) — "
            f"{item.get('total', 0)} comentarios: "
            f"{item.get('positive', 0)} positivos, "
            f"{item.get('negative', 0)} negativos, "
            f"{item.get('neutral', 0)} neutrales. "
            f"Perfil dominante: {item.get('dominant_profile', 'mixto')}."
        )

    return "\n".join(rows)



def _format_dt(value) -> str:
    if not value:
        return "-"
    try:
        return format_app_datetime(value, "%Y-%m-%d %H:%M")
    except Exception:
        return str(value)


def _post_display_title(post: SocialPost, limit: int = 180) -> str:
    raw = post.raw_data or {}
    value = (
        raw.get("publication_title")
        or raw.get("title")
        or raw.get("post_title")
        or post.post_text
        or post.url
        or f"Publicación #{post.id}"
    )
    return _short(str(value), limit)


def _classify_actor(
    text: str,
    sentiment: str,
    topic: str,
    tone: str,
    summary_note: str = "",
) -> str:
    low = (text or "").lower()
    note = (summary_note or "").lower()

    if "ruido" in note:
        return "ruido / baja prioridad"

    if "demanda" in note or topic == "demanda ciudadana":
        return "demandante ciudadano"

    if "alerta" in note:
        return "crítico duro / alerta de agenda"

    if "critica" in note or "crítica" in note or sentiment == "negative":
        if any(
            w in low
            for w in [
                "corrup",
                "robo",
                "asesino",
                "hambre",
                "ley de lemas",
                "inútil",
                "inutil",
                "fuera",
                "mal manejo",
                "sinvergüenza",
                "sinverguenza",
                "atorrante",
            ]
        ):
            return "crítico duro / opositor discursivo"

        return "crítico ciudadano"

    if "apoyo" in note or sentiment == "positive":
        return "apoyo / simpatizante"

    return "observador neutral / interacción liviana"


def _is_demand_case(
    actor_type: str,
    topic: str,
    summary_note: str,
    text: str,
) -> bool:
    low = (text or "").lower()
    note = (summary_note or "").lower()

    if actor_type == "demandante ciudadano":
        return True

    if topic == "demanda ciudadana":
        return True

    if "demanda" in note:
        return True

    demand_words = [
        "necesito",
        "necesitamos",
        "ayuda",
        "ayudame",
        "ayúdame",
        "ayudes",
        "me ayude",
        "me ayudes",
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
    ]

    return any(word in low for word in demand_words)


def _is_hard_critical_case(text: str) -> bool:
    low = (text or "").lower()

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

    return any(word in low for word in hard_words)


def build_all_posts_global_report(db: Session) -> GlobalReport:
    posts = (
        db.query(SocialPost)
        .order_by(SocialPost.id.asc())
        .all()
    )

    total_posts = len(posts)
    total_comments = 0

    platform_counter = Counter()
    sentiment_counter = Counter()
    topic_counter = Counter()
    tone_counter = Counter()
    reaction_counter = Counter()
    actor_counter = Counter()
    commenter_ranking_data = defaultdict(
        lambda: {
            "name": "Usuario no disponible",
            "platform": "-",
            "total": 0,
            "positive": 0,
            "negative": 0,
            "neutral": 0,
        }
    )

    critical_claims = []
    support_claims = []
    demand_claims = []
    agenda_alerts = []
    territorial_mentions = []
    institutional_demands = []

    publication_summaries = []

    for post in posts:
        platform = post.platform or "manual"
        platform_counter[platform] += 1

        raw_post = post.raw_data or {}
        reactions = raw_post.get("reaction_summary") or {}

        for key, value in reactions.items():
            reaction_counter[key] += int(value or 0)

        comments = (
            db.query(SocialComment)
            .filter(SocialComment.post_id == post.id)
            .all()
        )

        post_sentiments = Counter()
        post_topics = Counter()
        post_total_comments = len(comments)

        total_comments += post_total_comments

        for comment in comments:
            analysis = (
                db.query(CommentAnalysis)
                .filter(CommentAnalysis.comment_id == comment.id)
                .first()
            )

            sentiment = "neutral"
            topic = "general"
            tone = "neutral / informativo / ambiguo"
            summary_note = ""

            if analysis:
                sentiment = analysis.sentiment or sentiment
                topic = analysis.topic or topic
                tone = analysis.political_tone or tone
                summary_note = analysis.summary_note or ""

            sentiment_counter[sentiment] += 1
            topic_counter[topic] += 1
            tone_counter[tone] += 1

            post_sentiments[sentiment] += 1
            post_topics[topic] += 1

            user_name = _display_user_name(comment)
            user_key = f"{platform}|{user_name}"
            commenter_data = commenter_ranking_data[user_key]
            commenter_data["name"] = user_name
            commenter_data["platform"] = platform
            commenter_data["total"] += 1
            if sentiment in ["positive", "negative", "neutral"]:
                commenter_data[sentiment] += 1
            else:
                commenter_data["neutral"] += 1

            text = _short(comment.comment_text, 520)

            if not text:
                continue

            low = text.lower()

            actor_type = _classify_actor(
                text=text,
                sentiment=sentiment,
                topic=topic,
                tone=tone,
                summary_note=summary_note,
            )

            actor_counter[actor_type] += 1

            item = {
                "post_id": post.id,
                "platform": platform,
                "user": user_name,
                "text": text,
                "sentiment": sentiment,
                "topic": topic,
                "tone": tone,
                "actor_type": actor_type,
                "summary_note": summary_note,
            }

            is_demand_case = _is_demand_case(
                actor_type=actor_type,
                topic=topic,
                summary_note=summary_note,
                text=text,
            )

            is_hard_critical_case = _is_hard_critical_case(text)

            if actor_type == "apoyo / simpatizante":
                support_claims.append(item)

            # Las demandas ciudadanas van separadas de las críticas.
            if is_demand_case:
                demand_claims.append(item)

            # Críticas relevantes: críticas duras o alertas no-demanda.
            if (
                not is_demand_case
                and (
                    actor_type in [
                        "crítico duro / opositor discursivo",
                        "crítico ciudadano",
                        "crítico duro / alerta de agenda",
                    ]
                    or is_hard_critical_case
                )
            ):
                critical_claims.append(item)

            # Alertas de agenda: críticas duras y sólo demandas con alto potencial público.
            is_sensitive_demand = (
                is_demand_case
                and any(
                    w in low
                    for w in [
                        "salario",
                        "salarios",
                        "trabajadores",
                        "poder adquisitivo",
                        "techo",
                        "vivienda",
                        "salud",
                        "dengue",
                        "chicunguña",
                        "permiso especial",
                        "recibida",
                        "ser recibida",
                    ]
                )
            )

            if is_hard_critical_case or is_sensitive_demand:
                agenda_alerts.append(item)

            territorial_keywords = [
                "cerrillos",
                "capital salteña",
                "salta capital",
                "neuquen",
                "neuquén",
                "norte",
                "chaco salteño",
                "área metropolitana",
                "area metropolitana",
                "gral paz",
                "general paz",
                "tartagal",
                "orán",
                "oran",
                "san martín",
                "san martin",
                "interior",
                "barrio",
                "localidad",
            ]

            if any(w in low for w in territorial_keywords):
                territorial_mentions.append(item)

            if is_demand_case:
                institutional_demands.append(item)

        publication_summaries.append(
            {
                "post_id": post.id,
                "platform": platform,
                "author": post.author_name or post.author_handle or "-",
                "published_at": _format_dt(post.published_at),
                "url": post.url or "-",
                "title": _post_display_title(post, limit=220),
                "total_comments": post_total_comments,
                "positive": post_sentiments.get("positive", 0),
                "negative": post_sentiments.get("negative", 0),
                "neutral": post_sentiments.get("neutral", 0),
                "sentiments": dict(post_sentiments),
                "topics": dict(post_topics),
                "main_topic": post_topics.most_common(1)[0][0] if post_topics else "general",
            }
        )

    positive = sentiment_counter.get("positive", 0)
    negative = sentiment_counter.get("negative", 0)
    neutral = sentiment_counter.get("neutral", 0)

    positive_pct = _pct(positive, total_comments)
    negative_pct = _pct(negative, total_comments)
    neutral_pct = _pct(neutral, total_comments)

    total_reactions = int(reaction_counter.get("total") or 0)
    like_total = int(reaction_counter.get("like") or 0)
    love_total = int(reaction_counter.get("love") or 0)
    sad_total = int(reaction_counter.get("sad") or 0)
    angry_total = int(reaction_counter.get("angry") or 0)
    dislike_total = int(reaction_counter.get("dislike") or 0)
    share_total = int(reaction_counter.get("share") or 0)

    if total_comments == 0:
        intensity = "sin volumen suficiente"
    elif total_comments < 30:
        intensity = "baja"
    elif total_comments < 120:
        intensity = "media"
    else:
        intensity = "alta"

    if negative_pct >= 25 or len(agenda_alerts) >= 10:
        risk_level = "alto"
    elif negative_pct >= 10 or len(agenda_alerts) >= 4:
        risk_level = "medio"
    else:
        risk_level = "bajo"

    if positive_pct >= 45 and negative_pct < 15:
        climate = "favorable"
    elif negative_pct >= 30:
        climate = "crítico"
    elif neutral_pct >= 60:
        climate = "mayoritariamente neutro con interacción liviana"
    else:
        climate = "mixto"

    platform_text = ", ".join(
        f"{name} ({count})"
        for name, count in platform_counter.most_common()
    ) or "sin plataformas"

    # Para el análisis político conviene no dejar que "ruido" domine la lectura temática.
    non_political_topics = {
        "ruido / baja calidad",
        "interacción liviana",
        "general",
        "sin texto",
    }

    political_topic_counter = Counter(
        {
            key: value
            for key, value in topic_counter.items()
            if key not in non_political_topics
        }
    )

    interaction_quality_counter = Counter(
        {
            key: value
            for key, value in topic_counter.items()
            if key in non_political_topics
        }
    )

    if political_topic_counter:
        topic_text = ", ".join(
            f"{name} ({count})"
            for name, count in political_topic_counter.most_common(10)
        )
    else:
        topic_text = "sin temas políticos relevantes"

    interaction_quality_text = ", ".join(
        f"{name} ({count})"
        for name, count in interaction_quality_counter.most_common(10)
    ) or "sin ruido o interacción liviana significativa"

    relevant_tone_counter = Counter(
        {
            key: value
            for key, value in tone_counter.items()
            if key not in [
                "ruido técnico o contenido no analizable",
                "mención o respuesta sin contenido político suficiente",
                "neutral / informativo / ambiguo",
            ]
        }
    )

    if relevant_tone_counter:
        tone_text = ", ".join(
            f"{name} ({count})"
            for name, count in relevant_tone_counter.most_common(10)
        )
    else:
        tone_text = ", ".join(
            f"{name} ({count})"
            for name, count in tone_counter.most_common(10)
        ) or "sin tonos detectados"

    actor_text = ", ".join(
        f"{name} ({count})"
        for name, count in actor_counter.most_common()
    ) or "sin actores clasificados"

    support_block = _join_examples(support_claims, limit=8)
    critical_block = _join_examples(critical_claims, limit=8)
    demand_block = _join_examples(demand_claims, limit=8)
    agenda_block = _join_examples(agenda_alerts, limit=8)
    territorial_block = _join_examples(territorial_mentions, limit=8)
    institutional_block = _join_examples(institutional_demands, limit=8)
    commenter_ranking = _build_commenter_ranking(commenter_ranking_data, limit=30)
    commenter_ranking_block = _format_commenter_ranking(commenter_ranking, limit=15)
    publications_block = "\n".join(
        [
            f"- Publicación #{item.get('post_id')} · {item.get('platform', '-')} · "
            f"{item.get('total_comments', 0)} comentarios · "
            f"Tema principal: {item.get('main_topic', 'general')} · "
            f"{item.get('title', 'Sin texto')}"
            for item in publication_summaries[:30]
        ]
    ) or "No se detectaron publicaciones analizadas."

    executive_summary = (
        f"Se analizaron {total_posts} publicaciones y {total_comments} comentarios. "
        f"El clima político digital general es {climate}, con una intensidad conversacional {intensity}. "
        f"La distribución de sentimiento muestra {positive_pct}% positivo, {negative_pct}% negativo "
        f"y {neutral_pct}% neutral. El riesgo político-comunicacional se estima {risk_level}. "
        f"Las plataformas relevadas fueron: {platform_text}. Los temas dominantes fueron: {topic_text}. "
        f"El informe detecta {len(support_claims)} apoyos explícitos, {len(critical_claims)} críticas, "
        f"{len(demand_claims)} demandas ciudadanas y {len(agenda_alerts)} alertas potenciales de agenda."
    )

    diagnosis = (
        f"El escenario analizado muestra una conversación de clima {climate}. "
        f"El dato neutral ({neutral_pct}%) no debe interpretarse como indiferencia política automática. "
        f"En redes sociales, muchos comentarios neutrales son interacciones de baja intensidad: emojis, saludos, "
        f"respuestas breves, menciones simples o expresiones sin argumento. Por eso el valor político principal "
        f"no surge del porcentaje neutral, sino de los núcleos activos: apoyos explícitos, críticas, demandas ciudadanas "
        f"y alertas de agenda. En este relevamiento, esos núcleos muestran {len(support_claims)} apoyos, "
        f"{len(critical_claims)} críticas, {len(demand_claims)} demandas ciudadanas y {len(agenda_alerts)} alertas de agenda."
    )

    actor_map = (
        f"El mapa de actores digitales se distribuye de la siguiente manera: {actor_text}. "
        f"Los apoyos/simpatizantes refuerzan la imagen positiva de gestión, cercanía o reconocimiento. "
        f"Los demandantes ciudadanos no necesariamente expresan oposición política, sino necesidades "
        f"concretas que buscan respuesta institucional. Los críticos duros u opositores discursivos "
        f"introducen marcos de confrontación más severos, asociados a corrupción, abandono, ley de lemas "
        f"o acusaciones personales."
    )

    commenter_ranking_analysis = (
        "La sección Usuarios más activos permite detectar cuentas con participación recurrente. "
        "No debe interpretarse automáticamente como influencia política, pero sí como señal de actividad "
        "conversacional: apoyos orgánicos, militancia digital, vecinos demandantes, críticos recurrentes "
        "o cuentas de baja calidad. Para priorizar seguimiento, conviene cruzar volumen de comentarios con "
        "sentimiento, tono político y tipo de demanda."
    )

    conflict_axis = (
        f"Los principales temas políticos relevantes detectados son: {topic_text}. "
        f"Además, se observa una capa de interacción de baja intensidad compuesta por: {interaction_quality_text}. "
        f"Para la lectura política, no conviene mezclar ruido, menciones simples o comentarios generales con temas de agenda. "
        f"Los temas con mayor peso estratégico son aquellos vinculados a validación de gestión, demandas ciudadanas, "
        f"críticas institucionales, territorio, reglas electorales, denuncias sociales o uso de recursos públicos."
    )

    risk_analysis = (
        f"El riesgo político-comunicacional es {risk_level}. "
        f"El riesgo no surge sólo del volumen negativo ({negative_pct}%), sino de la gravedad de ciertos "
        f"marcos discursivos: acusaciones de corrupción o robo, menciones a hambre o niñez vulnerable, "
        f"rechazo a reglas electorales, reclamos territoriales y pedidos de ayuda directa. "
        f"Estos comentarios pueden ser amplificados por actores opositores, medios, militancia digital "
        f"o usuarios afectados si encuentran oportunidad coyuntural."
    )

    opportunity_analysis = (
        "La oportunidad política está en convertir la conversación favorable y las demandas concretas "
        "en acciones de comunicación y gestión. Los comentarios de apoyo sirven para reforzar atributos "
        "de cercanía, acompañamiento y presencia. Las demandas ciudadanas deben derivarse o responderse "
        "con criterio institucional. Las críticas duras no siempre requieren respuesta directa, pero sí "
        "deben alimentar una matriz de monitoreo de agenda negativa."
    )

    agenda_analysis = (
        "Las alertas de agenda son los temas con potencial de escalar fuera de la publicación original. "
        "No dependen sólo de cantidad, sino de sensibilidad pública, posibilidad de viralización, "
        "vínculo con problemas estructurales y facilidad para ser usados por adversarios políticos. "
        "En este relevamiento, las alertas más importantes surgen de los comentarios críticos y de las "
        "demandas ciudadanas concretas."
    )

    territorial_analysis = (
        "La dimensión territorial permite observar si la conversación se concentra en menciones a barrios, "
        "localidades, interior provincial, área metropolitana o problemáticas específicas de territorio. "
        "Cuando aparece territorio, el comentario adquiere mayor valor político porque puede vincularse "
        "con demandas localizadas, presencia estatal o percepción de abandono."
    )

    action_reading = (
        "La lectura operativa recomienda clasificar cada intervención en cuatro grupos: apoyo aprovechable, "
        "demanda atendible, crítica de riesgo y ruido de baja prioridad. Esta clasificación permite definir "
        "si corresponde responder públicamente, derivar por vía institucional, monitorear en silencio o "
        "utilizar el insumo para nuevas piezas de comunicación."
    )

    strategic_conclusion = (
        f"El escenario digital analizado no configura una crisis de volumen, pero sí presenta focos cualitativos "
        f"de sensibilidad política. La conversación combina una base relevante de apoyo explícito "
        f"({len(support_claims)} casos), una capa amplia de interacción liviana o ruido, "
        f"y un conjunto reducido pero significativo de críticas, demandas ciudadanas y alertas de agenda. "
        f"El principal activo comunicacional es la validación positiva asociada a cercanía, presencia territorial, "
        f"salud pública, acompañamiento y gestión. El principal riesgo no está en la cantidad de comentarios negativos, "
        f"sino en la capacidad de algunos reclamos o acusaciones de ser amplificados por actores opositores, medios "
        f"o usuarios afectados. La estrategia recomendada es capitalizar el apoyo, responder demandas atendibles "
        f"por vía institucional y monitorear las alertas duras sin sobrerreaccionar ni amplificarlas innecesariamente."
    )

    deep_analysis = (
        "1. DIAGNÓSTICO POLÍTICO CENTRAL\n"
        f"{diagnosis}\n\n"

        "2. MAPA DE ACTORES DIGITALES\n"
        f"{actor_map}\n\n"

        "3. USUARIOS MÁS ACTIVOS\n"
        f"{commenter_ranking_analysis}\n\n"
        f"{commenter_ranking_block}\n\n"

        "5. EJES DE CONFLICTO Y TEMAS SENSIBLES\n"
        f"{conflict_axis}\n\n"

        "5.1 CALIDAD DE INTERACCIÓN\n"
        f"Además de los temas políticos, el sistema detectó la siguiente calidad de interacción: {interaction_quality_text}. "
        f"Estos elementos ayudan a medir ruido, menciones simples, comentarios generales o participación liviana, "
        f"pero no deben interpretarse como agenda política sustantiva.\n\n"

        "6. RIESGO POLÍTICO-COMUNICACIONAL\n"
        f"{risk_analysis}\n\n"

        "7. OPORTUNIDADES DE POSICIONAMIENTO\n"
        f"{opportunity_analysis}\n\n"

        "8. ALERTAS DE AGENDA\n"
        f"{agenda_analysis}\n\n"
        f"{agenda_block}\n\n"

        "9. DEMANDAS CIUDADANAS DETECTADAS\n"
        f"{demand_block}\n\n"

        "10. LECTURA TERRITORIAL\n"
        f"{territorial_analysis}\n\n"
        f"{territorial_block}\n\n"

        "11. APOYOS POLÍTICOS / VALIDACIÓN DE GESTIÓN\n"
        f"{support_block}\n\n"

        "12. CRÍTICAS RELEVANTES\n"
        f"{critical_block}\n\n"

        "13. LECTURA OPERATIVA\n"
        f"{action_reading}"
    )

    recommendations = (
        "1. Construir una matriz de seguimiento por publicación: apoyo, demanda, crítica, alerta y territorio.\n"
        "2. Responder primero demandas ciudadanas concretas; no priorizar insultos o agresiones sin pedido específico.\n"
        "3. Derivar internamente pedidos de ayuda, vivienda, salud, salarios o atención personal; esos comentarios tienen valor político alto.\n"
        "4. Separar crítica opositora de reclamo ciudadano: requieren respuestas distintas.\n"
        "5. Preparar argumentos preventivos para temas sensibles detectados: corrupción, ley de lemas, niñez vulnerable, salarios, territorio y obra pública.\n"
        "6. Usar apoyos explícitos para reforzar atributos positivos, pero evitando triunfalismo si existen demandas sociales en la misma conversación.\n"
        "7. Monitorear si los mismos temas críticos se repiten en nuevas publicaciones; la repetición indica posible agenda negativa.\n"
        "8. Cruzar comentarios por plataforma y territorio para detectar dónde crece el malestar o dónde hay mayor aceptación.\n"
        "9. Elaborar respuestas tipo para reclamos frecuentes y un circuito de derivación institucional.\n"
        "10. Generar cortes periódicos del informe para observar evolución del clima político digital."
    )

    report = GlobalReport(
        title="Informe global de análisis político digital",
        executive_summary=executive_summary,
        deep_analysis=deep_analysis,
        recommendations=recommendations,
        raw_data={
            "total_posts": total_posts,
            "total_comments": total_comments,
            "sentiments": dict(sentiment_counter),
            "sentiment_percentages": {
                "positive": positive_pct,
                "negative": negative_pct,
                "neutral": neutral_pct,
            },
            "platforms": dict(platform_counter),
            "topics": dict(topic_counter),
            "political_topics": dict(political_topic_counter),
            "interaction_quality": dict(interaction_quality_counter),
            "tones": dict(tone_counter),
            "relevant_tones": dict(relevant_tone_counter),
            "actors": dict(actor_counter),
            "reactions": dict(reaction_counter),
            "risk_level": risk_level,
            "climate": climate,
            "intensity": intensity,
            "diagnosis": diagnosis,
            "actor_map": actor_map,
            "commenter_ranking_analysis": commenter_ranking_analysis,
            "commenter_ranking": commenter_ranking,
            "conflict_axis": conflict_axis,
            "risk_analysis": risk_analysis,
            "opportunity_analysis": opportunity_analysis,
            "agenda_analysis": agenda_analysis,
            "territorial_analysis": territorial_analysis,
            "action_reading": action_reading,
            "strategic_conclusion": strategic_conclusion,
            "support_claims": support_claims[:30],
            "critical_claims": critical_claims[:30],
            "demand_claims": demand_claims[:30],
            "agenda_alerts": agenda_alerts[:30],
            "territorial_mentions": territorial_mentions[:30],
            "institutional_demands": institutional_demands[:30],
            "publication_summaries": publication_summaries,
            "total_reactions": total_reactions,
            "like_total": like_total,
            "love_total": love_total,
            "sad_total": sad_total,
            "angry_total": angry_total,
            "dislike_total": dislike_total,
            "share_total": share_total,
        },
    )

    db.add(report)
    db.commit()
    db.refresh(report)

    return report


def list_global_reports(db: Session):
    return (
        db.query(GlobalReport)
        .order_by(GlobalReport.id.desc())
        .all()
    )


def get_global_report(db: Session, report_id: int):
    return db.get(GlobalReport, report_id)