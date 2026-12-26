"""Open Library returns works in search results and editions for ISBNs."""

import re
from typing import Annotated, Any

from pydantic import Field

from keyless_mcp.core import AdapterHttp, InvalidInput, ToolRegistry, truncate

BASE_URL = "https://openlibrary.org"
MAX_LIMIT = 20
SEARCH_FIELDS = "key,title,author_name,first_publish_year,edition_count"


def _description(value: str | dict[str, Any] | None) -> str:
    """A work can have a plain description or a typed text object."""
    if isinstance(value, dict):
        value = value.get("value")
    return truncate(value, 1000)


def register(tools: ToolRegistry, http: AdapterHttp) -> None:
    @tools.tool(title="Search Open Library books")
    async def open_library_search_books(
        query: Annotated[str, Field(description="Title, author or keywords, e.g. 'the hobbit'.")],
        limit: Annotated[int, Field(description="Maximum works, 1 to 20, e.g. 5 (default).")] = 5,
    ) -> dict[str, Any]:
        """Find works by title or author. Returns work keys, titles, authors, first publication
        years and edition counts. Pass a key to open_library_get_work for more detail."""
        query = query.strip()
        if not query:
            raise InvalidInput("query must not be empty.")
        if not 1 <= limit <= MAX_LIMIT:
            raise InvalidInput(f"limit must be between 1 and {MAX_LIMIT}.")
        data = await http.get_json(
            f"{BASE_URL}/search.json", {"q": query, "limit": limit, "fields": SEARCH_FIELDS}
        )
        results = [
            {
                "key": doc["key"],
                "title": truncate(doc.get("title"), 200),
                "authors": [truncate(name, 100) for name in doc.get("author_name", [])[:10]],
                "first_publish_year": doc.get("first_publish_year"),
                "edition_count": doc.get("edition_count"),
                "url": BASE_URL + doc["key"],
            }
            for doc in data["docs"][:limit]
        ]
        return {
            "query": query,
            "total": data["numFound"],
            "returned": len(results),
            "results": results,
        }

    @tools.tool(title="Get an Open Library work")
    async def open_library_get_work(
        work_id: Annotated[
            str, Field(description="Work ID or search key, e.g. OL45804W or /works/OL45804W.")
        ],
    ) -> dict[str, Any]:
        """Get a work's title, description and up to 20 subjects across editions.
        For author names use search. This lookup makes no separate author requests."""
        work_id = work_id.strip().removeprefix("/works/").upper()
        if not re.fullmatch(r"OL[0-9]+W", work_id):
            raise InvalidInput("Use a work ID such as OL45804W or /works/OL45804W.")
        url = f"{BASE_URL}/works/{work_id}"
        data = await http.get_json(f"{url}.json")
        return {
            "key": data["key"],
            "title": truncate(data.get("title"), 200),
            "description": _description(data.get("description")),
            "subjects": [truncate(s, 100) for s in data.get("subjects", [])[:20]],
            "url": url,
        }

    @tools.tool(title="Look up an Open Library edition by ISBN")
    async def open_library_get_book_by_isbn(
        isbn: Annotated[
            str,
            Field(description="ISBN-10 or ISBN-13, e.g. 978-0-14-032872-1. Hyphens optional."),
        ],
    ) -> dict[str, Any]:
        """Find a particular edition by ISBN. Returns title, publishers, publication date
        and page count when available, plus a link to the edition."""
        isbn = isbn.replace("-", "").replace(" ", "").upper()
        if not re.fullmatch(r"[0-9]{9}[0-9X]|97[89][0-9]{10}", isbn):
            raise InvalidInput("Enter an ISBN-10 or ISBN-13 such as 9780140328721.")
        data = await http.get_json(f"{BASE_URL}/isbn/{isbn}.json")
        return {
            "isbn": isbn,
            "title": truncate(data.get("title"), 200),
            "publishers": [truncate(p, 100) for p in data.get("publishers", [])[:10]],
            "publish_date": data.get("publish_date"),
            "number_of_pages": data.get("number_of_pages"),
            "url": BASE_URL + data["key"],
        }
