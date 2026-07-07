import pytest
from pydantic import ValidationError

from wechat_agent.domain import WeChatDraftArticle
from wechat_agent.wechat.payloads import build_draft_payload, build_publish_payload


def test_build_draft_payload_excludes_optional_none_values() -> None:
    article = WeChatDraftArticle(
        title="AI workflow notes",
        content="<p>Hello</p>",
        thumb_media_id="cover-media-id",
        author=None,
        digest=None,
    )

    payload = build_draft_payload([article])

    assert payload == {
        "articles": [
            {
                "title": "AI workflow notes",
                "content": "<p>Hello</p>",
                "thumb_media_id": "cover-media-id",
                "need_open_comment": 0,
                "only_fans_can_comment": 0,
            }
        ]
    }


def test_build_draft_payload_rejects_empty_articles() -> None:
    with pytest.raises(ValueError, match="at least one article"):
        build_draft_payload([])


def test_build_draft_payload_rejects_more_than_eight_articles() -> None:
    articles = [
        WeChatDraftArticle(title=f"title-{index}", content="<p>x</p>", thumb_media_id="media")
        for index in range(9)
    ]

    with pytest.raises(ValueError, match="at most 8"):
        build_draft_payload(articles)


def test_article_content_size_is_validated() -> None:
    with pytest.raises(ValidationError, match="20,000"):
        WeChatDraftArticle(
            title="too long",
            content="x" * 20_001,
            thumb_media_id="cover-media-id",
        )


def test_build_publish_payload_trims_media_id() -> None:
    assert build_publish_payload("  draft-media-id  ") == {"media_id": "draft-media-id"}
