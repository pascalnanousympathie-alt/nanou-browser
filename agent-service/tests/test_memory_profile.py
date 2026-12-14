from memory_profile import MIB, low_memory_mode, default_viewport


def test_small_host_cannot_override_memory_guard():
    assert low_memory_mode({"NANOU_BROWSER_MEMORY_PROFILE":"standard"}, 512*MIB)
    assert not low_memory_mode({}, 2048*MIB)


def test_explicit_and_render_profiles():
    assert low_memory_mode({"RENDER":"true"}, 2048*MIB)
    assert not low_memory_mode({"RENDER":"true", "NANOU_BROWSER_MEMORY_PROFILE":"standard"}, 2048*MIB)
    assert low_memory_mode({"NANOU_BROWSER_MEMORY_PROFILE":"low"}, 2048*MIB)
    assert low_memory_mode({"NANOU_BROWSER_MEMORY_PROFILE":"bad"}, 2048*MIB)
    assert default_viewport(True) == {"width":1024, "height":768}
