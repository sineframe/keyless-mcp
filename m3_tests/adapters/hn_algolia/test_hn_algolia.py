"""Algolia HN search: MCP responses plus bounded input and text regressions."""

import anyio
import pytest
from m3.errors import ModelValidationError

from keyless_mcp.core import InvalidInput, ToolRegistry, UpstreamError
from m3_tests._support.cassettes import recorded
from m3_tests._support.results import result_text

pytestmark = pytest.mark.m3(suite_name="hn_algolia")


def test_catalog(connect):
    with connect("hn_algolia") as client:
        tools = {t.name: t for t in client.list_all_tools() if t.name.startswith("hn_algolia_")}
    assert set(tools) == {"hn_algolia_search", "hn_algolia_front_page"}
    assert list(tools["hn_algolia_search"].input_schema["required"]) == ["query"]


@pytest.mark.parametrize("sort_by_date", [False, True])
def test_search_stories(connect, replaying, sort_by_date):
    with connect("hn_algolia") as client:
        result = client.call_tool(
            "hn_algolia_search",
            {"query": "sqlite", "sort_by_date": sort_by_date, "hits_per_page": 1},
        )
    assert not result.is_error, result_text(result)
    data = result.structured_content
    assert data["returned"] == len(data["hits"]) == 1
    hit = data["hits"][0]
    assert hit["title"]
    if replaying:
        expected = recorded("hn_algolia", data["source_url"])["hits"][0]
        assert hit["id"] == expected["objectID"]
        assert hit["title"] == expected["title"]
        assert hit["author"] == expected["author"]
        assert hit["points"] == expected["points"]
    assert hit["author"] and hit["created_at"] and hit["hn_url"].endswith(hit["id"])
    assert data["sort"] == ("date" if sort_by_date else "relevance")
    assert data["total"] >= 1 and "Algolia" in data["source"]


def test_front_page(connect):
    with connect("hn_algolia") as client:
        result = client.call_tool("hn_algolia_front_page", {"hits_per_page": 1})
    assert not result.is_error, result_text(result)
    data = result.structured_content
    assert data["returned"] == len(data["hits"]) == 1
    assert data["hits"][0]["title"] and data["hits"][0]["hn_url"]
    assert data["total"] >= 1


@pytest.mark.parametrize(
    "args",
    [
        {"query": "", "tags": ""},
        {"query": "x", "hits_per_page": 0},
        {"query": "x", "hits_per_page": 31},
        {"query": "x", "tags": "story&evil=x"},
        {"query": "x", "hits_per_page": True},
        {"query": "x", "hits_per_page": 1.5},
    ],
)
def test_bad_input_through_mcp(connect, args):
    with connect("hn_algolia") as client:
        if type(args.get("hits_per_page", 1)) is not int:
            with pytest.raises(ModelValidationError):
                client.call_tool("hn_algolia_search", args)
            return
        result = client.call_tool("hn_algolia_search", args)
    assert result.is_error


def _tools(payload):
    from keyless_mcp.adapters.hn_algolia.tools import register

    class Http:
        calls = []

        async def get_json(self, url, params):
            self.calls.append((url, params))
            return payload

    class Server:
        def __init__(self):
            self.tools = {}

        def add_tool(self, fn, *, name, **kwargs):
            self.tools[name] = fn

    server, http = Server(), Http()
    register(ToolRegistry(server, "hn_algolia"), http)
    return server.tools, http.calls


def test_comment_html_is_stripped_and_capped_and_story_link_preserved():
    tools, calls = _tools(
        {
            "hits": [
                {
                    "objectID": "42",
                    "story_id": 7,
                    "story_title": "A story",
                    "comment_text": "<p>Hello &amp; <b>world</b></p>" + "x" * 2000,
                    "author": "reader",
                }
            ],
            "nbHits": 9,
            "nbPages": 9,
        }
    )
    result = anyio.run(lambda: tools["hn_algolia_search"]("hello", "comment", True, 1))
    hit = result["hits"][0]
    assert hit["text"].startswith("Hello & world") and len(hit["text"]) == 1500
    assert "<" not in hit["text"] and hit["story_hn_url"].endswith("id=7")
    assert hit["hn_url"].endswith("id=42") and hit["title"] == "A story"
    assert result["total"] == 9 and result["returned"] == 1
    assert calls[0][0].endswith("/search_by_date")
    assert calls[0][1]["attributesToHighlight"] == "[]"


@pytest.mark.parametrize(
    "tags", ["story", "story,author_pg", "(story,poll)", "comment,story_42", ""]
)
def test_supported_tag_filters_and_empty_query_with_tags(tags):
    tools, calls = _tools({"hits": [], "nbHits": 0, "nbPages": 0})
    result = anyio.run(lambda: tools["hn_algolia_search"]("x" if not tags else "", tags))
    assert result["hits"] == [] and len(calls) == 1


@pytest.mark.parametrize("limit", [True, 1.5, 0, 31])
def test_direct_calls_refuse_invalid_limits_without_network(limit):
    tools, calls = _tools({})
    for name in ("hn_algolia_search", "hn_algolia_front_page"):
        with pytest.raises(InvalidInput):
            anyio.run(
                lambda name=name: tools[name](
                    **({"query": "x"} if name.endswith("search") else {}), hits_per_page=limit
                )
            )
    assert calls == []


@pytest.mark.parametrize(
    "payload", [{}, [], {"hits": None}, {"hits": [None], "nbHits": 1, "nbPages": 1}]
)
def test_unusable_upstream_response_is_readable(payload):
    tools, _ = _tools(payload)
    with pytest.raises(UpstreamError):
        anyio.run(lambda: tools["hn_algolia_search"]("x"))


@pytest.mark.live
def test_live_search_and_front_page(connect):
    with connect("hn_algolia", mode="live") as client:
        for name, args in [
            ("hn_algolia_search", {"query": "sqlite", "hits_per_page": 1}),
            ("hn_algolia_front_page", {"hits_per_page": 1}),
        ]:
            result = client.call_tool(name, args)
            assert not result.is_error, result_text(result)
            assert result.structured_content["returned"] == 1


@pytest.mark.parametrize(
    "args",
    [
        {"query": "x" * 201},
        {"query": "", "tags": " "},
        {"query": "x", "tags": "story,"},
        {"query": "x", "tags": "((story,poll))"},
        {"query": "x", "tags": "author_"},
        {"query": "x", "tags": "author_" + "a" * 201},
        {"query": "x", "sort_by_date": "false"},
    ],
)
def test_invalid_filters_fail_before_network(args):
    tools, calls = _tools({})
    with pytest.raises(InvalidInput):
        anyio.run(lambda: tools["hn_algolia_search"](**args))
    assert calls == []


def test_caps_even_if_provider_ignores_requested_limit():
    tools, calls = _tools(
        {
            "hits": [{"objectID": str(i), "title": "x" * 600} for i in range(40)],
            "nbHits": 40,
            "nbPages": 2,
        }
    )
    data = anyio.run(lambda: tools["hn_algolia_front_page"](30))
    assert data["returned"] == len(data["hits"]) == 30
    assert all(len(hit["title"]) == 500 for hit in data["hits"])
    assert calls[0][1]["tags"] == "front_page"


def test_query_and_tag_boundary_and_url_parameters_are_preserved():
    tools, calls = _tools({"hits": [], "nbHits": 0, "nbPages": 0})
    data = anyio.run(lambda: tools["hn_algolia_search"]("&" * 200, "story,author_pg"))
    assert data["query"] == "&" * 200
    assert calls[0][1]["query"] == "&" * 200
    assert "%26" in data["source_url"]


@pytest.mark.parametrize(
    "field,value",
    [
        ("objectID", "²"),
        ("objectID", "٤٢"),
        ("story_id", "٤٢"),
        ("points", {"unexpected": "value"}),
        ("points", True),
        ("num_comments", [1, 2]),
        ("num_comments", False),
    ],
)
def test_invalid_ids_and_counts_are_upstream_errors(field, value):
    hit = {"objectID": "42", field: value}
    tools, _ = _tools({"hits": [hit], "nbHits": 1, "nbPages": 1})
    with pytest.raises(UpstreamError):
        anyio.run(lambda: tools["hn_algolia_search"]("x"))
