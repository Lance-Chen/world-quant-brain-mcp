import asyncio
import base64
import inspect
import unittest
from unittest.mock import AsyncMock, patch

import forum_functions
import main


class _FakeResponse:
    status = 200


class _SignInPage:
    url = "https://support.worldquantbrain.com/hc/zh-cn/sign-in"

    def set_default_timeout(self, timeout):
        self.timeout = timeout

    def set_default_navigation_timeout(self, timeout):
        self.navigation_timeout = timeout

    async def goto(self, url, wait_until):
        return _FakeResponse()


class _FakeContext:
    async def new_page(self):
        return _SignInPage()


class _FakeBrowser:
    async def close(self):
        return None


class _FakePlaywrightContext:
    async def __aenter__(self):
        return object()

    async def __aexit__(self, exc_type, exc, traceback):
        return False


class _SearchPage:
    def __init__(self, resolved_url):
        self.url = resolved_url
        self.requested_urls = []

    def set_default_timeout(self, timeout):
        self.timeout = timeout

    def set_default_navigation_timeout(self, timeout):
        self.navigation_timeout = timeout

    async def goto(self, url, wait_until):
        self.requested_urls.append(url)
        return _FakeResponse()


class _SearchContext:
    def __init__(self, page):
        self.page = page

    async def new_page(self):
        return self.page


class ForumSsoGuardTests(unittest.IsolatedAsyncioTestCase):
    def test_parses_current_wq_search_markup_and_resolves_post_link(self):
        tracked_target = base64.b64encode(
            b"https://support.worldquantbrain.com/hc/en-us/community/posts/1234567890-agent-workflow"
        ).decode("ascii")
        content = f"""
        <ul class="search-results-list wq-sr-list">
          <li class="wq-sr-item wq-sr-item--community_post">
            <div class="wq-sr-body">
              <h3 class="search-result-title wq-sr-title">
                <a href="/hc/en-us/search/click?data={tracked_target}--signature">Agent workflow</a>
              </h3>
              <p class="wq-sr-meta">
                <span class="wq-sr-author">Researcher</span>
                <span class="wq-sr-date"><time datetime="2026-11-01T00:00:00Z">1 day ago</time></span>
                <span class="wq-sr-stat" title="7 votes">7</span>
                <span class="wq-sr-stat" title="4 comments">4</span>
              </p>
              <p class="search-result-description wq-sr-snippet">A forum workflow post.</p>
              <span class="wq-sr-path"><span class="wq-sr-step">Community</span></span>
            </div>
          </li>
        </ul>
        """

        results = forum_functions._parse_forum_search_page(
            content, "https://support.worldquantbrain.com", "en-us"
        )

        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["title"], "Agent workflow")
        self.assertEqual(
            results[0]["link"],
            "https://support.worldquantbrain.com/hc/en-us/community/posts/1234567890",
        )
        self.assertEqual(results[0]["snippet"], "A forum workflow post.")
        self.assertEqual(results[0]["votes"], 7)
        self.assertEqual(results[0]["comments"], 4)
        self.assertEqual(results[0]["author"], "Researcher")

    async def test_sign_in_redirect_is_an_authentication_failure_not_an_empty_result(self):
        client = forum_functions.ForumClient()
        client._get_browser_context = AsyncMock(return_value=(_FakeBrowser(), _FakeContext()))

        with patch.object(forum_functions, "async_playwright", return_value=_FakePlaywrightContext()):
            result = await client.search_forum_posts("email", "password", "query", max_results=1)

        self.assertFalse(result["success"])
        self.assertEqual(result["total_found"], 0)
        self.assertIn("authentication required", result["error"].lower())

    async def test_english_locale_is_used_for_sso_and_search_url(self):
        client = forum_functions.ForumClient()
        page = _SearchPage("https://support.worldquantbrain.com/hc/en-us/search?query=alpha")
        client._get_browser_context = AsyncMock(return_value=(_FakeBrowser(), _SearchContext(page)))

        async def stop_after_locale_check(*args, **kwargs):
            raise asyncio.TimeoutError()

        page.wait_for_selector = stop_after_locale_check

        with patch.object(forum_functions, "async_playwright", return_value=_FakePlaywrightContext()):
            result = await client.search_forum_posts(
                "email", "password", "alpha", max_results=1, locale="en-us"
            )

        self.assertTrue(page.requested_urls[0].startswith("https://support.worldquantbrain.com/hc/en-us/search"))
        self.assertEqual(result["requested_locale"], "en-us")
        self.assertEqual(result["resolved_locale"], "en-us")

    async def test_locale_mismatch_is_an_explicit_failure(self):
        client = forum_functions.ForumClient()
        page = _SearchPage("https://support.worldquantbrain.com/hc/zh-cn/search?query=alpha")
        client._get_browser_context = AsyncMock(return_value=(_FakeBrowser(), _SearchContext(page)))

        with patch.object(forum_functions, "async_playwright", return_value=_FakePlaywrightContext()):
            result = await client.search_forum_posts(
                "email", "password", "alpha", max_results=1, locale="en-us"
            )

        self.assertFalse(result["success"])
        self.assertEqual(result["requested_locale"], "en-us")
        self.assertEqual(result["resolved_locale"], "zh-cn")
        self.assertIn("locale mismatch", result["error"].lower())

    async def test_browser_context_passes_locale_to_support_sso(self):
        client = forum_functions.ForumClient()
        client._ensure_support_session = AsyncMock(side_effect=RuntimeError("stop after capture"))

        class _NoBrowserPlaywright:
            class _Chromium:
                async def launch(self, **kwargs):
                    raise RuntimeError("browser launch reached")

            chromium = _Chromium()

        with patch("main.brain_client.ensure_authenticated", new=AsyncMock(return_value=None)), \
             patch.object(forum_functions, "get_browser_path", return_value=None):
            with self.assertRaises(RuntimeError):
                await client._get_browser_context(
                    _NoBrowserPlaywright(), "email", "password", locale="en-us", timeout_seconds=1
                )

        client._ensure_support_session.assert_awaited_once_with(
            "email", "password", locale="en-us", timeout_seconds=1
        )

    def test_public_mcp_tool_exposes_locale(self):
        parameter = inspect.signature(main.search_forum_posts).parameters["locale"]
        self.assertEqual(parameter.default, "zh-cn")
        self.assertIn("en-us", str(parameter.annotation))

    async def test_brain_client_passes_locale_to_forum_client(self):
        client = main.BrainApiClient()
        with patch.object(client, "_rate_limit_forum_op", new=AsyncMock(return_value=None)), \
             patch.object(
                 main.forum_client,
                 "search_forum_posts",
                 new=AsyncMock(return_value={"success": True}),
             ) as search:
            await client.search_forum_posts(
                "email", "password", "alpha", max_results=7, locale="en-us"
            )

        search.assert_awaited_once_with(
            "email", "password", "alpha", 7, locale="en-us"
        )


if __name__ == "__main__":
    unittest.main()
