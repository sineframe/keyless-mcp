"""Read-only iNaturalist taxon search and lookup tools."""

from typing import Annotated, Any

from pydantic import Field

from keyless_mcp.core import (
    AdapterHttp,
    InvalidInput,
    ToolRegistry,
    UpstreamError,
)

BASE_URL = "https://api.inaturalist.org/v1"
MAX_RESULTS = 20


def _summarize_taxon(taxon: dict[str, Any]) -> dict[str, Any]:
    """Keep useful taxon fields without photos or other large payloads."""
    taxon_id = taxon["id"]
    return {
        "id": taxon_id,
        "name": taxon.get("name"),
        "preferred_common_name": taxon.get("preferred_common_name"),
        "rank": taxon.get("rank"),
        "observations_count": taxon.get("observations_count"),
        "wikipedia_url": taxon.get("wikipedia_url"),
        "matched_term": taxon.get("matched_term"),
        "url": f"https://www.inaturalist.org/taxa/{taxon_id}",
    }


def register(tools: ToolRegistry, http: AdapterHttp) -> None:
    @tools.tool(title="Search iNaturalist taxa")
    async def inaturalist_search_taxa(
        query: Annotated[
            str,
            Field(description="Taxon name, e.g. 'monarch' or 'Danaus plexippus'."),
        ],
        per_page: Annotated[
            int,
            Field(description="Maximum matching taxa, from 1 to 20, e.g. 5. Default 5."),
        ] = 5,
    ) -> dict[str, Any]:
        """Search taxa by name; return IDs, names, ranks, counts and URLs."""
        if not query.strip():
            raise InvalidInput("query must not be empty.")
        if not 1 <= per_page <= MAX_RESULTS:
            raise InvalidInput("per_page must be between 1 and 20.")

        data = await http.get_json(
            f"{BASE_URL}/taxa",
            {"q": query.strip(), "per_page": per_page},
        )
        if not isinstance(data, dict) or not isinstance(data.get("results"), list):
            raise UpstreamError("iNaturalist returned an invalid taxa search response.")

        matches = [_summarize_taxon(t) for t in data["results"]]
        return {
            "query": query.strip(),
            "total_results": data.get("total_results", len(matches)),
            "returned": len(matches),
            "results": matches,
        }

    @tools.tool(title="Get an iNaturalist taxon")
    async def inaturalist_get_taxon(
        taxon_id: Annotated[
            int,
            Field(description="Positive iNaturalist taxon ID, e.g. 48662 for Danaus plexippus."),
        ],
    ) -> dict[str, Any]:
        """Get a taxon by ID; return its names, rank, count and source URL."""
        if taxon_id <= 0:
            raise InvalidInput("taxon_id must be a positive integer.")

        data = await http.get_json(f"{BASE_URL}/taxa/{taxon_id}")
        if not isinstance(data, dict) or not isinstance(data.get("results"), list):
            raise UpstreamError("iNaturalist returned an invalid taxon lookup response.")
        if not data["results"]:
            raise InvalidInput(f"No iNaturalist taxon exists with ID {taxon_id}.")

        return {"taxon": _summarize_taxon(data["results"][0])}
