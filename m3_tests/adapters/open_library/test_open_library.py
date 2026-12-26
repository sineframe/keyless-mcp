"""Open Library examples from https://openlibrary.org/dev/docs/api/books and issue #35."""

import pytest

from keyless_mcp.adapters.open_library.tools import _description
from m3_tests._support.results import result_text

pytestmark = pytest.mark.m3(suite_name="open_library")

SEARCH = "open_library_search_books"
WORK = "open_library_get_work"
EDITION = "open_library_get_book_by_isbn"


def test_open_library_catalog(connect) -> None:
    with connect("open_library") as client:
        tools = {t.name: t for t in client.list_all_tools() if t.name.startswith("open_library_")}
    assert set(tools) == {SEARCH, WORK, EDITION}
    for name, arg in [(SEARCH, "query"), (WORK, "work_id"), (EDITION, "isbn")]:
        assert list(tools[name].input_schema["required"]) == [arg]
    assert tools[SEARCH].input_schema["properties"]["limit"]["default"] == 5


def test_search_finds_the_hobbit(connect) -> None:
    with connect("open_library") as client:
        result = client.call_tool(SEARCH, {"query": "  the hobbit ", "limit": 2})
    assert not result.is_error, result_text(result)
    data = result.structured_content
    assert data["query"] == "the hobbit"
    assert data["total"] >= data["returned"] == len(data["results"]) == 2
    book = next(b for b in data["results"] if b["first_publish_year"] == 1937)
    assert "hobbit" in book["title"].lower().replace(".", "")
    assert book["key"].startswith("/works/")
    assert "Tolkien" in " ".join(book["authors"])
    assert book["edition_count"] > 1
    assert book["url"] == "https://openlibrary.org" + book["key"]


def test_work_accepts_a_search_key(connect) -> None:
    with connect("open_library") as client:
        result = client.call_tool(WORK, {"work_id": "/works/OL45804W"})
    assert not result.is_error, result_text(result)
    work = result.structured_content
    assert work["title"].lower().replace(".", "") == "fantastic mr fox"
    assert work["url"] == "https://openlibrary.org/works/OL45804W"
    assert 0 < len(work["subjects"]) <= 20
    assert 0 < len(work["description"]) <= 1000


def test_description_formats() -> None:
    assert _description(None) == ""
    assert _description("A book") == _description({"value": "A book"}) == "A book"
    assert len(_description("a" * 1500)) == 1000


def test_isbn_finds_the_edition_from_the_books_api_example(connect) -> None:
    with connect("open_library") as client:
        result = client.call_tool(EDITION, {"isbn": "978-0-14 032872-1"})
    assert not result.is_error, result_text(result)
    book = result.structured_content
    assert book["isbn"] == "9780140328721"
    assert book["url"] == "https://openlibrary.org/books/OL7353617M"
    assert book["title"].lower().replace(".", "") == "fantastic mr fox"
    assert book["publishers"] and book["publish_date"]
    assert book["number_of_pages"] > 0


@pytest.mark.parametrize(
    ("tool", "args", "message"),
    [
        (SEARCH, {"query": " "}, "empty"),
        (SEARCH, {"query": "fiction", "limit": 21}, "between 1 and 20"),
        (WORK, {"work_id": "OL7353617M"}, "work ID"),
        (EDITION, {"isbn": "0123X56789"}, "ISBN-10"),
    ],
)
def test_invalid_input(connect, tool, args, message) -> None:
    with connect("open_library") as client:
        result = client.call_tool(tool, args)
    assert result.is_error
    assert message in result_text(result)


def test_missing_work(connect) -> None:
    with connect("open_library") as client:
        result = client.call_tool(WORK, {"work_id": "OL0W"})
    assert result.is_error
    assert "404" in result_text(result)


@pytest.mark.live
def test_live_isbn_10(connect) -> None:
    with connect("open_library", mode="live") as client:
        result = client.call_tool(EDITION, {"isbn": "0-14-032872-6"})
    assert not result.is_error, result_text(result)
    assert "fantastic mr fox" in result.structured_content["title"].lower().replace(".", "")
