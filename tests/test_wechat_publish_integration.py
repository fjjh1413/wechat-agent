import asyncio
import json
from pathlib import Path

import httpx

from wechat_agent.domain import WeChatDraftArticle
from wechat_agent.wechat.client import WeChatClient
from wechat_agent.wechat.media_pipeline import ArticleContentFormat
from wechat_agent.wechat.publisher import WeChatPublisher
from wechat_agent.wechat.token_cache import InMemoryWeChatTokenCache


def test_wechat_publisher_runs_against_mock_wechat_server(tmp_path: Path) -> None:
    async def run() -> None:
        body_image = tmp_path / "body.png"
        cover_image = tmp_path / "cover.jpg"
        body_image.write_bytes(b"body image")
        cover_image.write_bytes(b"cover image")

        requests: list[tuple[str, str, dict[str, str]]] = []
        draft_payloads: list[dict[str, object]] = []
        token_calls = 0

        def handler(request: httpx.Request) -> httpx.Response:
            nonlocal token_calls
            path = request.url.path
            query = dict(request.url.params)
            requests.append((request.method, path, query))

            if path == "/cgi-bin/token":
                token_calls += 1
                assert query["grant_type"] == "client_credential"
                assert query["appid"] == "appid"
                assert query["secret"] == "secret"
                return httpx.Response(
                    200,
                    json={"access_token": "mock-token", "expires_in": 7200},
                )

            assert query["access_token"] == "mock-token"
            if path == "/cgi-bin/media/uploadimg":
                return httpx.Response(
                    200,
                    json={"errcode": 0, "url": "https://mmbiz.qpic.cn/body.png"},
                )
            if path == "/cgi-bin/material/add_material":
                assert query["type"] == "thumb"
                return httpx.Response(200, json={"errcode": 0, "media_id": "thumb-media-id"})
            if path == "/cgi-bin/draft/add":
                draft_payload = json.loads(request.content.decode("utf-8"))
                draft_payloads.append(draft_payload)
                return httpx.Response(200, json={"errcode": 0, "media_id": "draft-media-id"})
            if path == "/cgi-bin/freepublish/submit":
                assert json.loads(request.content.decode("utf-8")) == {
                    "media_id": "draft-media-id"
                }
                return httpx.Response(200, json={"errcode": 0, "publish_id": "publish-id"})
            if path == "/cgi-bin/freepublish/get":
                assert json.loads(request.content.decode("utf-8")) == {
                    "publish_id": "publish-id"
                }
                return httpx.Response(
                    200,
                    json={
                        "errcode": 0,
                        "publish_id": "publish-id",
                        "publish_status": 0,
                        "article_id": "article-id",
                    },
                )
            return httpx.Response(404, json={"errcode": 404, "errmsg": "not found"})

        token_cache = InMemoryWeChatTokenCache()
        transport = httpx.MockTransport(handler)
        async with httpx.AsyncClient(transport=transport) as http_client:
            publisher = WeChatPublisher(
                app_id="appid",
                app_secret="secret",
                base_url="https://api.weixin.qq.com",
                content_format=ArticleContentFormat.HTML,
                image_base_dir=tmp_path,
                cover_image_path=cover_image,
                http_client=http_client,
                token_cache=token_cache,
            )
            article = WeChatDraftArticle(
                title="Mock server article",
                digest="Digest",
                content='<p>Body</p><img src="body.png" alt="Chart">',
                thumb_media_id="old-thumb-media-id",
            )

            submission = await publisher.publish(article)
            client = WeChatClient(
                app_id="appid",
                app_secret="secret",
                http_client=http_client,
                token_cache=token_cache,
            )
            access_token = await client.get_access_token()
            status = await client.get_publish_status(access_token, submission.publish_id)

        assert submission.draft_media_id == "draft-media-id"
        assert submission.publish_id == "publish-id"
        assert status["publish_status"] == 0
        assert status["article_id"] == "article-id"
        assert token_calls == 1
        assert [path for _method, path, _query in requests] == [
            "/cgi-bin/token",
            "/cgi-bin/media/uploadimg",
            "/cgi-bin/material/add_material",
            "/cgi-bin/draft/add",
            "/cgi-bin/freepublish/submit",
            "/cgi-bin/freepublish/get",
        ]
        article_payload = draft_payloads[0]["articles"][0]
        assert article_payload["thumb_media_id"] == "thumb-media-id"
        assert "https://mmbiz.qpic.cn/body.png" in article_payload["content"]
        assert 'src="body.png"' not in article_payload["content"]

    asyncio.run(run())
