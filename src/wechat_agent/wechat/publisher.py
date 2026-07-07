from wechat_agent.agent.workflow import PublicationSubmission
from wechat_agent.domain import WeChatDraftArticle
from wechat_agent.wechat.client import WeChatClient


class WeChatPublisher:
    def __init__(
        self,
        *,
        app_id: str,
        app_secret: str,
        base_url: str,
    ) -> None:
        self.app_id = app_id
        self.app_secret = app_secret
        self.base_url = base_url

    async def publish(self, article: WeChatDraftArticle) -> PublicationSubmission:
        async with WeChatClient(
            app_id=self.app_id,
            app_secret=self.app_secret,
            base_url=self.base_url,
        ) as client:
            access_token = await client.get_access_token()
            draft_media_id = await client.add_draft(access_token, [article])
            publish_id = await client.publish_draft(access_token, draft_media_id)
        return PublicationSubmission(
            draft_media_id=draft_media_id,
            publish_id=publish_id,
        )
