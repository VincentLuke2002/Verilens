import unittest
import os
from unittest.mock import AsyncMock, patch

import httpx

from main import (
    EvidenceItem,
    public_web_query,
    public_web_max_pages,
    qualifying_api_corroborators,
    search_public_web,
)
from model_runtime import EvidencePrediction


def corroborator() -> EvidenceItem:
    return EvidenceItem(
        provider="Wikidata",
        source_type="Structured data",
        title="Philippine Statistics Authority inflation record",
        url="https://www.wikidata.org/wiki/Q123",
        publisher="Wikidata contributors",
        snippet="Official inflation record reports a five percent rate in the Philippines.",
        caveat="Inspect referenced statements.",
        source_quality=70,
        relevance_score=82,
    )


class PublicWebGateTests(unittest.TestCase):
    def test_query_does_not_forward_search_operators(self) -> None:
        query = public_web_query('inflation site:private.test OR "secret" reached 5 percent', None)
        self.assertNotIn(":", query)
        self.assertNotIn('"', query)

    def test_only_qualified_api_items_unlock_crawling(self) -> None:
        claim = "Philippine inflation reached five percent."
        self.assertEqual(len(qualifying_api_corroborators([corroborator()], claim, None)), 1)
        weak = corroborator().model_copy(update={"relevance_score": 20})
        self.assertEqual(qualifying_api_corroborators([weak], claim, None), [])

    def test_page_limit_is_bounded_and_invalid_values_are_safe(self) -> None:
        with patch.dict(os.environ, {"PUBLIC_WEB_MAX_PAGES": "99"}):
            self.assertEqual(public_web_max_pages(), 3)
        with patch.dict(os.environ, {"PUBLIC_WEB_MAX_PAGES": "invalid"}):
            self.assertEqual(public_web_max_pages(), 2)


class PublicWebRetrievalTests(unittest.IsolatedAsyncioTestCase):
    async def test_scraped_page_requires_model_and_api_corroboration(self) -> None:
        claim = "Philippine inflation reached five percent."

        def handler(request: httpx.Request) -> httpx.Response:
            self.assertEqual(request.url.host, "api.gdeltproject.org")
            return httpx.Response(200, json={"articles": [{
                "url": "https://news.example.org/inflation-report",
                "title": "Philippine inflation reaches five percent",
                "seendate": "20261018T120000Z",
            }]})

        class Bundle:
            evidence_model = {"decision_threshold": 0.6}

            @staticmethod
            def evidence_relevance(*args, **kwargs):
                return EvidencePrediction(relevance=0.91, model_version="test-model")

        html = """
        <html><head><meta property="og:title" content="Philippine inflation reaches five percent"></head>
        <body><article><p>The Philippine Statistics Authority reported that inflation reached five
        percent in the measured period. The report includes the official table, reporting period,
        comparison baseline, and methodology used to calculate the national rate.</p></article></body></html>
        """
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            with patch("main.get_model_bundle", return_value=Bundle()), patch(
                "main.robots_allows_public_page", AsyncMock(return_value=True)
            ), patch(
                "main.fetch_public_article",
                AsyncMock(return_value=(html, "https://news.example.org/inflation-report", "text/html")),
            ):
                items, warnings = await search_public_web(client, claim, None, [corroborator()])

        self.assertEqual(warnings, [])
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0].source_type, "Public web article")
        self.assertEqual(items[0].relationship, "context")
        self.assertEqual(items[0].source_quality, 45)
        self.assertEqual(items[0].relevance_model_version, "test-model")
        self.assertEqual(items[0].corroborated_by, ["Wikidata"])
        self.assertIn("independent API corroboration", items[0].verification_gate)

    async def test_missing_model_keeps_web_discovery_locked(self) -> None:
        class Bundle:
            evidence_model = None

        with patch("main.get_model_bundle", return_value=Bundle()):
            items, warnings = await search_public_web(None, "A sufficiently long factual claim.", None, [corroborator()])
        self.assertEqual(items, [])
        self.assertIn("no validation-gated evidence model", warnings[0])


if __name__ == "__main__":
    unittest.main()
