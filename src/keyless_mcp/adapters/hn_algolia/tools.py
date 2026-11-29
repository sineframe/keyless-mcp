"""Compact, attributed Hacker News search results from Algolia's public API."""

import re
from typing import Annotated, Any
from urllib.parse import urlencode

from pydantic import Field

from keyless_mcp.core import (
    AdapterHttp,
    InvalidInput,
    ToolRegistry,
    UpstreamError,
    strip_html,
    truncate,
)

BASE_URL = "https://hn.algolia.com/api/v1"
TEXT_CHARS = 1500
# Algolia's documented AND/OR tag syntax, with no nested groups.
_TAG = (
    r"(?:story|comment|poll|pollopt|show_hn|ask_hn|front_page|job|"
    r"author_[A-Za-z0-9_-]{1,100}|story_[0-9]{1,20})"
)
_GROUP = rf"(?:{_TAG}|\({_TAG}(?:,{_TAG})*\))"
_TAGS = re.compile(rf"{_GROUP}(?:,{_GROUP})*")
_FIELDS = (
    "objectID,title,story_title,url,author,points,num_comments,created_at,story_id,comment_text"
)
Limit = Annotated[
    int,
    Field(strict=True, description="Results to return, 1 to 30; e.g. 5. Default 10."),
]


def _limit(value: int) -> None:
    if type(value) is not int or not 1 <= value <= 30:
        raise InvalidInput("hits_per_page must be an integer between 1 and 30.")


def _summary(hit: Any) -> dict[str, Any]:
    if (
        not isinstance(hit, dict)
        or not str(hit.get("objectID", "")).isascii()
        or not str(hit.get("objectID", "")).isdigit()
    ):
        raise UpstreamError("Algolia returned a hit without a valid item ID.")
    for key in ("title", "story_title", "url", "author", "created_at", "comment_text"):
        if hit.get(key) is not None and not isinstance(hit[key], str):
            raise UpstreamError("Algolia returned an invalid hit text field.")
    for key in ("points", "num_comments"):
        if hit.get(key) is not None and type(hit[key]) is not int:
            raise UpstreamError("Algolia returned an invalid hit count field.")
    result = {
        "id": str(hit["objectID"]),
        "title": truncate(hit.get("title") or hit.get("story_title"), 500),
        "url": truncate(hit.get("url"), 2048),
        "author": truncate(hit.get("author"), 100),
        "points": hit.get("points"),
        "comments": hit.get("num_comments"),
        "created_at": hit.get("created_at"),
        "hn_url": f"https://news.ycombinator.com/item?id={hit['objectID']}",
    }
    if hit.get("comment_text") is not None:
        result["text"] = truncate(strip_html(hit["comment_text"]), TEXT_CHARS)
    if hit.get("story_id") is not None:
        if not str(hit["story_id"]).isascii() or not str(hit["story_id"]).isdigit():
            raise UpstreamError("Algolia returned an invalid parent story ID.")
        result["story_hn_url"] = f"https://news.ycombinator.com/item?id={hit['story_id']}"
    return result


def register(tools: ToolRegistry, http: AdapterHttp) -> None:
    async def search(query: str, tags: str, by_date: bool, limit: int) -> dict[str, Any]:
        _limit(limit)
        url = f"{BASE_URL}/{'search_by_date' if by_date else 'search'}"
        params = {
            "query": query,
            "tags": tags,
            "hitsPerPage": limit,
            "attributesToRetrieve": _FIELDS,
            "attributesToHighlight": "[]",
        }
        data = await http.get_json(url, params)
        if (
            not isinstance(data, dict)
            or not isinstance(data.get("hits"), list)
            or any(type(data.get(k)) is not int or data[k] < 0 for k in ("nbHits", "nbPages"))
        ):
            raise UpstreamError(
                "Algolia returned an invalid search response: expected hits and counts."
            )
        hits = [_summary(hit) for hit in data["hits"][:limit]]
        return {
            "source": "Hacker News via Algolia",
            "source_url": f"{url}?{urlencode(params)}",
            "query": query,
            "tags": tags,
            "sort": "date" if by_date else "relevance",
            "total": data["nbHits"],
            "pages": data["nbPages"],
            "returned": len(hits),
            "hits": hits,
        }

    @tools.tool(title="Search Hacker News with Algolia")
    async def hn_algolia_search(
        query: Annotated[
            str,
            Field(
                description="Search text, at most 200 characters; e.g. 'sqlite'. "
                "Empty only with tags."
            ),
        ],
        tags: Annotated[
            str,
            Field(
                description="HN tags, at most 200 characters; e.g. 'story', 'comment,story_42' "
                "or '(story,poll),author_pg'. Commas mean AND; parentheses mean OR. "
                "Empty permits all types."
            ),
        ] = "story",
        sort_by_date: Annotated[
            bool,
            Field(
                strict=True,
                description="True for newest first; False for relevance (default), e.g. True.",
            ),
        ] = False,
        hits_per_page: Limit = 10,
    ) -> dict[str, Any]:
        """Search HN stories or comments across its history, by relevance or newest first.
        Returns the first page only, total matches, authors, dates, points, comment counts
        and source/discussion links. Comment HTML is stripped and text capped at 1500
        characters. Prefer the Firebase hackernews tools to fetch a particular item."""
        query, tags = query.strip(), tags.strip()
        if len(query) > 200 or len(tags) > 200 or (not query and not tags):
            raise InvalidInput(
                "Provide query or tags, each at most 200 characters; e.g. query='sqlite'."
            )
        if tags and not _TAGS.fullmatch(tags):
            raise InvalidInput(
                "Use documented HN tags; e.g. 'story', 'comment,story_42' "
                "or '(story,poll),author_pg'."
            )
        if type(sort_by_date) is not bool:
            raise InvalidInput("sort_by_date must be True or False.")
        return await search(query, tags, sort_by_date, hits_per_page)

    @tools.tool(title="Read Hacker News front page via Algolia")
    async def hn_algolia_front_page(hits_per_page: Limit = 10) -> dict[str, Any]:
        """Return up to 30 current HN front-page stories with authors, points, dates,
        comment counts and discussion/source URLs. Uses Algolia's front_page tag;
        results follow its search ordering, not Hacker News front-page rank."""
        return await search("", "front_page", False, hits_per_page)
