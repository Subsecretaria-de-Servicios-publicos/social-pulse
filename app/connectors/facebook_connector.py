import requests

from app.config import settings
from app.connectors.base import ExtractedComment, ExtractedPostData, ExtractedUser
from app.connectors.meta_utils import extract_facebook_object_id


class FacebookConnectorError(RuntimeError):
    pass


class FacebookConnector:
    def __init__(self):
        self.api_version = settings.META_API_VERSION
        self.access_token = settings.META_ACCESS_TOKEN
        self.base_url = f"https://graph.facebook.com/{self.api_version}"

    def _require_token(self):
        if not self.access_token:
            raise FacebookConnectorError(
                "Falta META_ACCESS_TOKEN en .env. Para extraer automáticamente desde Facebook necesitás un token válido de Meta Graph API."
            )

    def _get(self, path: str, params: dict | None = None) -> dict:
        self._require_token()

        params = params or {}
        params["access_token"] = self.access_token

        url = f"{self.base_url}/{path.lstrip('/')}"
        response = requests.get(url, params=params, timeout=30)

        if response.status_code >= 400:
            raise FacebookConnectorError(
                f"Meta Graph API respondió error {response.status_code}: {response.text}"
            )

        return response.json()

    def _get_post_or_photo_data(self, object_id: str) -> dict:
        field_attempts = [
            "id,message,created_time,from{name,id},permalink_url",
            "id,message,created_time,from{name,id}",
            "id,name,created_time,from{name,id},permalink_url",
            "id,name,created_time,from{name,id}",
            "id,created_time,from{name,id}",
            "id,name",
            "id",
        ]

        last_error = None

        for fields in field_attempts:
            try:
                return self._get(object_id, params={"fields": fields})
            except FacebookConnectorError as exc:
                last_error = exc
                text = str(exc)

                if "nonexisting field" in text or "Tried accessing nonexisting field" in text:
                    continue

                raise

        raise FacebookConnectorError(
            f"No pude leer los datos básicos del objeto de Facebook. Último error: {last_error}"
        )

    def _get_reaction_count(self, object_id: str, reaction_type: str) -> int:
        """
        Devuelve conteo agregado por tipo de reacción.
        Puede devolver 0 si Meta no habilita ese tipo/campo para el objeto.
        """
        try:
            payload = self._get(
                f"{object_id}/reactions",
                params={
                    "type": reaction_type,
                    "limit": 0,
                    "summary": "total_count",
                },
            )
        except FacebookConnectorError:
            return 0

        summary = payload.get("summary") or {}
        return int(summary.get("total_count") or 0)

    def _get_reaction_summary(self, object_id: str) -> dict:
        """
        Conteos agregados de reacciones principales.
        No intenta traer la lista completa de usuarios que reaccionaron.
        """
        types = ["LIKE", "LOVE", "CARE", "HAHA", "WOW", "SAD", "ANGRY"]

        result = {}
        total = 0

        for reaction_type in types:
            count = self._get_reaction_count(object_id, reaction_type)
            result[reaction_type.lower()] = count
            total += count

        result["total"] = total
        return result

    def _get_comments(self, object_id: str, limit: int = 100) -> list[ExtractedComment]:
        comments: list[ExtractedComment] = []
        next_url = None

        params = {
            "fields": "id,message,created_time,like_count,comment_count,from{name,id}",
            "limit": min(limit, 100),
            "order": "reverse_chronological",
        }

        while True:
            if next_url:
                response = requests.get(next_url, timeout=30)

                if response.status_code >= 400:
                    raise FacebookConnectorError(
                        f"Error paginando comentarios Facebook {response.status_code}: {response.text}"
                    )

                payload = response.json()
            else:
                payload = self._get(f"{object_id}/comments", params=params)

            for item in payload.get("data", []):
                author_data = item.get("from") or {}

                comment_reactions = self._get_reaction_summary(item.get("id"))
                item["reaction_summary"] = comment_reactions

                external_user_id = author_data.get("id")
                display_name = author_data.get("name") or "Usuario no disponible"

                author = ExtractedUser(
                    platform="facebook",
                    external_user_id=external_user_id,
                    display_name=display_name,
                    raw_data=author_data,
                )

                comments.append(
                    ExtractedComment(
                        external_comment_id=item.get("id"),
                        author=author,
                        comment_text=item.get("message"),
                        like_count=int(item.get("like_count") or 0),
                        reply_count=int(item.get("comment_count") or 0),
                        commented_at=item.get("created_time"),
                        raw_data=item,
                    )
                )

            paging = payload.get("paging") or {}
            next_url = paging.get("next")

            if not next_url:
                break

            if len(comments) >= limit:
                comments = comments[:limit]
                break

        return comments

    def extract_from_url(self, url: str, limit: int = 100) -> ExtractedPostData:
        object_id = extract_facebook_object_id(url)

        if not object_id:
            if "/share/" in url:
                raise FacebookConnectorError(
                    "El link de Facebook es un link compartido tipo /share/... y no contiene el ID numérico real de la publicación. Abrilo en el navegador, copiá el link final del reel/post y cargalo nuevamente. Ejemplo válido: https://www.facebook.com/reel/123456789012345"
                )

            raise FacebookConnectorError(
                "No pude obtener el ID de Facebook desde el link. Probá con un link tipo /reel/{id}, /posts/{id}, /videos/{id}, /watch/?v={id}, /photo/?fbid={id} o facebook:PAGE_ID_POST_ID."
            )

        post_data = self._get_post_or_photo_data(object_id)
        comments = self._get_comments(object_id, limit=limit)
        reaction_summary = self._get_reaction_summary(object_id)

        from_data = post_data.get("from") or {}

        raw_data = dict(post_data or {})
        raw_data["reaction_summary"] = reaction_summary

        return ExtractedPostData(
            post_text=post_data.get("message") or post_data.get("name"),
            author_name=from_data.get("name"),
            external_post_id=post_data.get("id") or object_id,
            comments=comments,
            raw_data=raw_data,
        )