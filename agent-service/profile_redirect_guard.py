"""Bounded, single-request routing for an approved private profile.

Defense in depth only: a dedicated egress policy is still required before
hosting real profile data. In particular this does not pin DNS resolution.
"""


async def fulfill_without_redirects(route):
    """Never let a restored profile automatically follow an HTTP redirect."""
    response = None
    try:
        # Playwright otherwise follows redirects outside the route callback.
        # No retries: the original request may have a side effect.
        response = await route.fetch(max_redirects=0, max_retries=0, timeout=8000)
        if 300 <= response.status < 400:
            await route.abort("blockedbyclient")
        else:
            await route.fulfill(response=response)
    except Exception:
        # A failed or ambiguous request is not replayed. Never emit its URL,
        # headers, body or a network exception containing private state.
        try:
            await route.abort("failed")
        except Exception:
            pass
    finally:
        if response is not None:
            try:
                await response.dispose()
            except Exception:
                pass
