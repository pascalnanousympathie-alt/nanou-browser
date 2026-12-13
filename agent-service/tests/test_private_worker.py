import pytest
from private_worker import command, execute, MAX_SOURCE

ID = "sha256:" + "a" * 64
NAME = "nanou-worker-" + "b" * 32


def test_fixed_isolation_and_no_host_mount():
    args = command(ID, NAME)
    assert args[-5:] == [ID, "-I", "-B", "-u", "-"]
    for flag, value in (("--network", "none"), ("--cap-drop", "ALL"),
                        ("--security-opt", "no-new-privileges"),
                        ("--user", "10001:10001"), ("--memory", "128m"),
                        ("--pids-limit", "32"), ("--pull", "never")):
        assert args[args.index(flag)+1] == value
    assert "--read-only" in args and "--rm" not in args
    for dangerous in ("--privileged", "--volume", "-v", "--mount", "--env-file", "-e", "--publish"):
        assert dangerous not in args


@pytest.mark.parametrize("image", ["python:latest", "--privileged", "sha256:short", "", None])
def test_reject_unpinned_image(image):
    with pytest.raises(ValueError):
        command(image, NAME)


def test_reject_bad_name_source_and_time():
    with pytest.raises(ValueError):
        command(ID, "someone-elses-container")
    for source in (b"", b"x" * (MAX_SOURCE+1), b"\0", b"\xff"):
        with pytest.raises((ValueError, UnicodeError)):
            execute(ID, source)
    for timeout in (False, 0, 21):
        with pytest.raises(ValueError):
            execute(ID, b"print(1)", timeout)

def test_cleanup_requires_daemon_confirmation(monkeypatch):
    import private_worker as worker
    from types import SimpleNamespace
    responses = iter([
        SimpleNamespace(returncode=1, stdout=b"", stderr=b"removal in progress"),
        SimpleNamespace(returncode=0, stdout=(NAME+"\\n").encode(), stderr=b""),
        SimpleNamespace(returncode=0, stdout=b"", stderr=b""),
        SimpleNamespace(returncode=0, stdout=b"", stderr=b""),
    ])
    monkeypatch.setattr(worker.subprocess, "run", lambda *args, **kwargs: next(responses))
    assert worker._cleanup(NAME, {})


def test_cleanup_cannot_report_success_on_daemon_error(monkeypatch):
    import private_worker as worker
    from types import SimpleNamespace
    monkeypatch.setattr(worker.subprocess, "run", lambda *args, **kwargs:
        SimpleNamespace(returncode=1, stdout=b"", stderr=b"daemon unavailable"))
    assert not worker._cleanup(NAME, {})
