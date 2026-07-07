from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field

from wechat_agent.domain import SourceDocument, WeChatDraftArticle


class WorkflowStep(StrEnum):
    RESEARCH = "research"
    OUTLINE = "outline"
    DRAFT = "draft"
    FACT_CHECK = "fact_check"
    REVIEW = "review"
    WECHAT_DRAFT = "wechat_draft"
    PUBLISH = "publish"


class ArticleWorkflowState(BaseModel):
    model_config = ConfigDict(extra="forbid")

    topic: str = Field(min_length=1)
    sources: list[SourceDocument] = Field(default_factory=list)
    article: WeChatDraftArticle | None = None
    completed_steps: list[WorkflowStep] = Field(default_factory=list)
    human_reviewed: bool = False


def initialize_workflow(topic: str) -> ArticleWorkflowState:
    return ArticleWorkflowState(topic=topic, completed_steps=[WorkflowStep.RESEARCH])
