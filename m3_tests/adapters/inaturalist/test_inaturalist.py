"""Tests for the iNaturalist adapter."""

import pytest

from m3_tests._support.results import result_text

pytestmark = pytest.mark.m3(suite_name="inaturalist")


def test_catalog_lists_both_tools(connect):
    with connect("inaturalist") as client:
        tools = {t.name: t for t in client.list_all_tools() if t.name.startswith("inaturalist_")}
    assert set(tools) == {
        "inaturalist_search_taxa",
        "inaturalist_get_taxon",
    }
    assert list(tools["inaturalist_search_taxa"].input_schema["required"]) == ["query"]
    assert list(tools["inaturalist_get_taxon"].input_schema["required"]) == ["taxon_id"]


def test_search_returns_taxa(connect):
    with connect("inaturalist") as client:
        result = client.call_tool(
            "inaturalist_search_taxa",
            {"query": "Danaus plexippus", "per_page": 5},
        )
    assert result.is_error is False, result_text(result)
    data = result.structured_content
    assert 1 <= data["returned"] <= 5
    assert any(taxon["name"] == "Danaus plexippus" for taxon in data["results"])
    for taxon in data["results"]:
        assert isinstance(taxon["id"], int)
        assert taxon["rank"]
        assert taxon["url"].startswith("https://www.inaturalist.org/taxa/")


def test_get_taxon_returns_monarch(connect):
    with connect("inaturalist") as client:
        result = client.call_tool("inaturalist_get_taxon", {"taxon_id": 48662})
    assert result.is_error is False, result_text(result)
    taxon = result.structured_content["taxon"]
    assert taxon["id"] == 48662
    assert taxon["name"] == "Danaus plexippus"
    assert taxon["rank"] == "species"


def test_search_rejects_empty_query(connect):
    with connect("inaturalist") as client:
        result = client.call_tool("inaturalist_search_taxa", {"query": " "})
    assert result.is_error is True
    assert "must not be empty" in result_text(result)


def test_search_rejects_invalid_page_size(connect):
    with connect("inaturalist") as client:
        result = client.call_tool(
            "inaturalist_search_taxa",
            {"query": "monarch", "per_page": 99},
        )
    assert result.is_error is True


def test_get_taxon_rejects_unknown_id(connect):
    with connect("inaturalist") as client:
        result = client.call_tool("inaturalist_get_taxon", {"taxon_id": 999999999})
    assert result.is_error is True
    assert "No iNaturalist taxon exists" in result_text(result)


@pytest.mark.live
def test_live_smoke(connect):
    with connect("inaturalist", mode="live") as client:
        result = client.call_tool("inaturalist_get_taxon", {"taxon_id": 48662})
    assert result.is_error is False, result_text(result)
