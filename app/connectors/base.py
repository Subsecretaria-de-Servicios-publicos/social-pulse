from dataclasses import dataclass, field
from typing import Any

class ConnectorResult(dict):
    pass


class BaseConnector:
    platform = "base"

    def extract(self, url: str) -> ConnectorResult:
        raise NotImplementedError

@dataclass
class ExtractedUser:
    platform: str
    external_user_id: str | None = None
    username: str | None = None
    display_name: str | None = None
    profile_url: str | None = None
    raw_data: dict[str, Any] = field(default_factory=dict)


@dataclass
class ExtractedComment:
    external_comment_id: str | None
    author: ExtractedUser
    comment_text: str | None
    like_count: int = 0
    reply_count: int = 0
    commented_at: str | None = None
    raw_data: dict[str, Any] = field(default_factory=dict)


@dataclass
class ExtractedPostData:
    post_text: str | None = None
    author_name: str | None = None
    external_post_id: str | None = None
    comments: list[ExtractedComment] = field(default_factory=list)
    raw_data: dict[str, Any] = field(default_factory=dict)