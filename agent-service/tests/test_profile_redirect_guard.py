import asyncio
from unittest.mock import AsyncMock

import pytest

from profile_redirect_guard import fulfill_without_redirects


@pytest.mark.parametrize("status", [300, 301, 302, 303, 304, 307, 308, 399])
def test_never_forward_3xx(status):
    route = AsyncMock()
    response = route.fetch.return_value
    response.status = status
    asyncio.run(fulfill_without_redirects(route))
    route.fetch.assert_awaited_once_with(max_redirects=0, max_retries=0, timeout=8000)
    route.abort.assert_awaited_once_with("blockedbyclient")
    route.fulfill.assert_not_awaited()
    route.continue_.assert_not_awaited()
    response.dispose.assert_awaited_once()


@pytest.mark.parametrize("status", [200, 204, 400, 404, 500])
def test_forward_non_redirect_response_once(status):
    route = AsyncMock()
    response = route.fetch.return_value
    response.status = status
    asyncio.run(fulfill_without_redirects(route))
    route.fetch.assert_awaited_once_with(max_redirects=0, max_retries=0, timeout=8000)
    route.fulfill.assert_awaited_once_with(response=response)
    route.abort.assert_not_awaited()
    route.continue_.assert_not_awaited()
    response.dispose.assert_awaited_once()


def test_ambiguous_fetch_not_replayed():
    route = AsyncMock()
    route.fetch.side_effect = TimeoutError("synthetic sensitive detail")
    asyncio.run(fulfill_without_redirects(route))
    route.fetch.assert_awaited_once()
    route.abort.assert_awaited_once_with("failed")
    route.fulfill.assert_not_awaited()
    route.continue_.assert_not_awaited()


def test_failed_fulfill_disposes_response_without_second_fetch():
    route = AsyncMock()
    response = route.fetch.return_value
    response.status = 200
    route.fulfill.side_effect = RuntimeError("synthetic sensitive detail")
    asyncio.run(fulfill_without_redirects(route))
    route.fetch.assert_awaited_once()
    route.fulfill.assert_awaited_once_with(response=response)
    route.abort.assert_awaited_once_with("failed")
    response.dispose.assert_awaited_once()
