from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from wechat_agent.domain import SourceDocument

TRACKING_QUERY_PREFIXES = ("utm_",)
TRACKING_QUERY_KEYS = {"fbclid", "gclid", "yclid", "mc_cid", "mc_eid"}
AUTHORITATIVE_SUFFIXES = (".gov", ".edu")
AUTHORITATIVE_HOSTS = {"nih.gov", "who.int", "oecd.org", "worldbank.org"}


def normalize_url(url: str) -> str:
    parsed = urlsplit(url)
    scheme = parsed.scheme.lower() or "https"
    hostname = (parsed.hostname or "").lower()
    port = parsed.port
    netloc = hostname
    if port and not ((scheme == "https" and port == 443) or (scheme == "http" and port == 80)):
        netloc = f"{hostname}:{port}"

    query_pairs = [
        (key, value)
        for key, value in parse_qsl(parsed.query, keep_blank_values=True)
        if not key.lower().startswith(TRACKING_QUERY_PREFIXES)
        and key.lower() not in TRACKING_QUERY_KEYS
    ]
    query = urlencode(sorted(query_pairs))
    path = parsed.path or "/"
    return urlunsplit((scheme, netloc, path, query, ""))


def score_source(*, url: str, content: str, provider_score: float | None = None) -> float:
    base = _clamp(provider_score if provider_score is not None else 0.5)
    content_bonus = 0.0 if not content else 0.05 + min(len(content) / 6000, 0.10)
    host = urlsplit(url).hostname or ""
    authority_bonus = 0.1 if _is_authoritative_host(host.lower()) else 0.0
    return round(_clamp(base + content_bonus + authority_bonus), 2)


def deduplicate_sources(sources: list[SourceDocument]) -> list[SourceDocument]:
    by_url: dict[str, SourceDocument] = {}
    for source in sources:
        key = normalize_url(str(source.url))
        existing = by_url.get(key)
        if existing is None or _source_rank(source) > _source_rank(existing):
            by_url[key] = source
    return sorted(by_url.values(), key=_source_rank, reverse=True)


def _source_rank(source: SourceDocument) -> tuple[float, int]:
    return (source.credibility_score, len(source.content))


def _is_authoritative_host(host: str) -> bool:
    if host in AUTHORITATIVE_HOSTS:
        return True
    return any(host.endswith(suffix) for suffix in AUTHORITATIVE_SUFFIXES)


def _clamp(value: float) -> float:
    return max(0.0, min(1.0, value))
