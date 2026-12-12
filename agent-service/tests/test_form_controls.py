"""Regression checks for interactive form controls and redacted field metadata."""
import asyncio
import pytest
import server


class FakeLocator:
    def __init__(self, kind="checkbox"):
        self.kind = kind
        self.actions = []
    async def evaluate(self, script):
        if script.strip() == "el => el.tagName.toLowerCase()":
            return "select"
        return {"tag": "input", "type": self.kind, "label": "Accept newsletter"}
    async def select_option(self, **kwargs):
        self.actions.append(("select", kwargs))
    async def check(self, **kwargs):
        self.actions.append(("check", kwargs))
    async def uncheck(self, **kwargs):
        self.actions.append(("uncheck", kwargs))


class FakePage:
    url = "https://example.com/"
    def __init__(self):
        self.locator_obj = FakeLocator()
        self.scroll_amounts = []
        self.mouse = self
        self.waits = []
    def locator(self, query):
        assert query == "input,select,textarea"
        return self
    async def evaluate_all(self, script):
        assert "e.value" not in script
        assert "password" not in script.lower() or "password" not in script.split("map(e => ({")[-1]
        return [{"tag": "input", "type": "text", "name": "public", "label": "Name", "required": False, "disabled": False, "options": []}]
    async def wheel(self, x, y):
        self.scroll_amounts.append((x, y))
    async def wait_for_timeout(self, value):
        self.waits.append(value)
    async def title(self):
        return "Example"
    def is_closed(self):
        return False


def make_pool(kind="checkbox"):
    pool = server.BrowserPool()
    page = FakePage()
    page.locator_obj = FakeLocator(kind)
    session = server.BrowserSession(session_id="test", context=None, page=page)
    pool._sessions["test"] = session
    async def fake_locator(page, target, action):
        assert target == "css:input[name=consent]"
        assert action == "fill"
        return page.locator_obj
    pool._locator = fake_locator
    return pool, page


def test_form_controls_never_returns_field_values():
    pool, _ = make_pool()
    result = asyncio.run(pool.form_controls("test"))
    assert result["controls"][0]["label"] == "Name"
    assert "value" not in result["controls"][0]


def test_select_and_checkbox_are_supported_without_submission():
    pool, page = make_pool()
    assert asyncio.run(pool.select("test", "css:input[name=consent]", "Basic"))["selected"]
    assert page.locator_obj.actions == [("select", {"label": "Basic", "timeout": 8000})]
    assert asyncio.run(pool.check("test", "css:input[name=consent]", True))["checked"] is True
    assert asyncio.run(pool.check("test", "css:input[name=consent]", False))["checked"] is False
    assert [x[0] for x in page.locator_obj.actions] == ["select", "check", "uncheck"]


def test_radio_cannot_uncheck_or_use_non_boolean_values():
    pool, page = make_pool("radio")
    with pytest.raises(ValueError, match="radio"):
        asyncio.run(pool.check("test", "css:input[name=consent]", False))
    with pytest.raises(ValueError, match="boolean"):
        asyncio.run(pool.check("test", "css:input[name=consent]", "false"))
    assert not page.locator_obj.actions


def test_scroll_bounds_and_direction():
    pool, page = make_pool()
    for direction, pixels in [("down", 650), ("up", 120)]:
        result = asyncio.run(pool.scroll("test", direction, pixels))
        assert result["session_id"] == "test"
    assert page.scroll_amounts == [(0, 650), (0, -120)]
    for direction, pixels in [("sideways", 600), ("down", 0), ("down", 3000), ("down", True)]:
        with pytest.raises(ValueError):
            asyncio.run(pool.scroll("test", direction, pixels))


def test_non_select_control_rejected():
    pool, page = make_pool()
    async def fake_evaluate(script):
        return "input"
    page.locator_obj.evaluate = fake_evaluate
    with pytest.raises(ValueError, match="select control"):
        asyncio.run(pool.select("test", "css:input[name=consent]", "Basic"))
