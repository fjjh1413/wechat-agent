from fastapi.testclient import TestClient

from wechat_agent.api.app import create_app


def test_health_route_returns_ok() -> None:
    client = TestClient(create_app())

    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_create_draft_blocks_publish_without_human_review() -> None:
    client = TestClient(create_app())

    response = client.post(
        "/wechat/drafts",
        json={
            "publish": True,
            "human_reviewed": False,
            "article": {
                "title": "Draft title",
                "content": "<p>content</p>",
                "thumb_media_id": "cover-media-id",
            },
        },
    )

    assert response.status_code == 409
    assert response.json()["detail"] == "human_reviewed=true is required before publishing"
