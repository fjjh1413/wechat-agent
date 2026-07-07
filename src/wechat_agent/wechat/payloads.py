from collections.abc import Sequence
from typing import Any

from wechat_agent.domain import WeChatDraftArticle


def build_draft_payload(articles: Sequence[WeChatDraftArticle]) -> dict[str, list[dict[str, Any]]]:
    if not articles:
        raise ValueError("at least one article is required")
    if len(articles) > 8:
        raise ValueError("WeChat draft payloads support at most 8 articles")
    return {"articles": [article.to_wechat_payload() for article in articles]}


def build_publish_payload(media_id: str) -> dict[str, str]:
    media_id = media_id.strip()
    if not media_id:
        raise ValueError("media_id is required")
    return {"media_id": media_id}
