from collections.abc import Sequence
from difflib import SequenceMatcher
from typing import Literal, Protocol

from bs4 import BeautifulSoup
from pydantic import BaseModel, ConfigDict, Field

from wechat_agent.domain import SourceDocument, WeChatDraftArticle

QualitySeverityValue = Literal["info", "warning", "blocking"]


class QualityCheckResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    checker_name: str = Field(min_length=1, max_length=80)
    score: float = Field(ge=0.0, le=1.0)
    passed: bool
    severity: QualitySeverityValue
    message: str = Field(min_length=1)
    evidence: dict[str, str | float | int | bool | None] = Field(default_factory=dict)


class ArticleQualityReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    passed: bool
    score: float = Field(ge=0.0, le=1.0)
    issues: list[str] = Field(default_factory=list)
    blocking_issues: list[str] = Field(default_factory=list)
    needs_revision_reason: str | None = None
    checks: list[QualityCheckResult] = Field(default_factory=list)


class ArticleQualityChecker(Protocol):
    async def check(
        self,
        *,
        article: WeChatDraftArticle,
        sources: list[SourceDocument],
    ) -> ArticleQualityReport: ...


class QualityRule(Protocol):
    checker_name: str

    def check(
        self,
        *,
        article_text: str,
        sources: list[SourceDocument],
    ) -> QualityCheckResult: ...


class CompositeArticleQualityChecker:
    def __init__(self, rules: Sequence[QualityRule] | None = None) -> None:
        if rules is None:
            self.rules: list[QualityRule] = [
                FactCheckChecker(),
                CitationChecker(),
                SimilarityChecker(),
                PlatformRiskChecker(),
            ]
        else:
            self.rules = list(rules)

    async def check(
        self,
        *,
        article: WeChatDraftArticle,
        sources: list[SourceDocument],
    ) -> ArticleQualityReport:
        article_text = _plain_text(article.content)
        checks = [
            rule.check(article_text=article_text, sources=sources)
            for rule in self.rules
        ]
        issues = [
            check.message
            for check in checks
            if check.severity in {"warning", "blocking"} and not check.passed
        ]
        blocking_issues = [
            check.message
            for check in checks
            if check.severity == "blocking" and not check.passed
        ]
        score = min((check.score for check in checks), default=1.0)
        return ArticleQualityReport(
            passed=not blocking_issues,
            score=score,
            issues=issues,
            blocking_issues=blocking_issues,
            needs_revision_reason="; ".join(blocking_issues) if blocking_issues else None,
            checks=checks,
        )


class FactCheckChecker:
    checker_name = "fact_check"

    def check(
        self,
        *,
        article_text: str,
        sources: list[SourceDocument],
    ) -> QualityCheckResult:
        claims = _extract_fact_claims(article_text)
        unsupported = [
            claim
            for claim in claims
            if not _is_supported_by_sources(claim, sources)
        ]
        if unsupported:
            return QualityCheckResult(
                checker_name=self.checker_name,
                score=0.2,
                passed=False,
                severity="blocking",
                message="claim is not supported by sources",
                evidence={"claim": unsupported[0]},
            )
        return QualityCheckResult(
            checker_name=self.checker_name,
            score=1.0,
            passed=True,
            severity="info",
            message="fact claims are supported by sources",
        )


class CitationChecker:
    checker_name = "citation"

    def check(
        self,
        *,
        article_text: str,
        sources: list[SourceDocument],
    ) -> QualityCheckResult:
        if not sources and _extract_fact_claims(article_text):
            return QualityCheckResult(
                checker_name=self.checker_name,
                score=0.3,
                passed=False,
                severity="blocking",
                message="article contains factual claims but has no sources",
            )
        return QualityCheckResult(
            checker_name=self.checker_name,
            score=1.0,
            passed=True,
            severity="info",
            message="source coverage is sufficient",
        )


class SimilarityChecker:
    checker_name = "similarity"
    min_block_length = 60
    block_threshold = 0.92

    def check(
        self,
        *,
        article_text: str,
        sources: list[SourceDocument],
    ) -> QualityCheckResult:
        paragraphs = [
            paragraph.strip()
            for paragraph in article_text.splitlines()
            if len(paragraph.strip()) >= self.min_block_length
        ]
        source_texts = [_normalize_text(source.content) for source in sources]
        for paragraph in paragraphs:
            normalized = _normalize_text(paragraph)
            for source_text in source_texts:
                if not source_text:
                    continue
                ratio = SequenceMatcher(None, normalized, source_text).ratio()
                if normalized in source_text or ratio >= self.block_threshold:
                    return QualityCheckResult(
                        checker_name=self.checker_name,
                        score=0.1,
                        passed=False,
                        severity="blocking",
                        message="article paragraph is too similar to a source",
                        evidence={"similarity": round(max(ratio, 0.99), 2)},
                    )
        return QualityCheckResult(
            checker_name=self.checker_name,
            score=1.0,
            passed=True,
            severity="info",
            message="no high-similarity source passages detected",
        )


class PlatformRiskChecker:
    checker_name = "platform_risk"
    blocking_terms = (
        "100%保证",
        "稳赚不赔",
        "包治",
        "根治",
        "内幕消息",
        "绝对收益",
    )

    def check(
        self,
        *,
        article_text: str,
        sources: list[SourceDocument],
    ) -> QualityCheckResult:
        del sources
        matched = [term for term in self.blocking_terms if term in article_text]
        if matched:
            return QualityCheckResult(
                checker_name=self.checker_name,
                score=0.1,
                passed=False,
                severity="blocking",
                message="platform risk terms detected",
                evidence={"term": matched[0]},
            )
        return QualityCheckResult(
            checker_name=self.checker_name,
            score=1.0,
            passed=True,
            severity="info",
            message="no platform risk terms detected",
        )


def _plain_text(html: str) -> str:
    soup = BeautifulSoup(html, "html.parser")
    return soup.get_text("\n", strip=True)


def _extract_fact_claims(article_text: str) -> list[str]:
    normalized = (
        article_text.replace("。", "\n")
        .replace("！", "\n")
        .replace("？", "\n")
    )
    sentences = [
        sentence.strip()
        for sentence in normalized.splitlines()
        if sentence.strip()
    ]
    return [
        sentence
        for sentence in sentences
        if any(char.isdigit() for char in sentence)
    ]


def _is_supported_by_sources(claim: str, sources: list[SourceDocument]) -> bool:
    if not sources:
        return False
    normalized_claim = _normalize_text(claim)
    for source in sources:
        normalized_source = _normalize_text(source.content)
        if normalized_claim and normalized_claim in normalized_source:
            return True
        if _character_overlap(normalized_claim, normalized_source) >= 0.72:
            return True
    return False


def _normalize_text(text: str) -> str:
    return "".join(text.lower().split())


def _character_overlap(claim: str, source: str) -> float:
    if not claim or not source:
        return 0.0
    claim_chars = set(claim)
    source_chars = set(source)
    return len(claim_chars & source_chars) / len(claim_chars)
