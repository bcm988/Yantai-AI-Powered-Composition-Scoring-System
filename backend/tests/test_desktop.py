import pytest

from desktop import DesktopBridge


class WindowStub:
    def __init__(self, url):
        self.url = url

    def get_current_url(self):
        return self.url


@pytest.mark.parametrize("url", ["https://example.invalid", "http://127.0.0.1:8001", "http://127.0.0.1:8000/external"])
def test_desktop_session_rejects_other_origins(url):
    bridge = DesktopBridge("http://127.0.0.1:8000", "test-session")
    bridge._window = WindowStub(url)
    with pytest.raises(PermissionError):
        bridge.get_session()


def test_desktop_session_accepts_own_window():
    bridge = DesktopBridge("http://127.0.0.1:8000", "test-session")
    bridge._window = WindowStub("http://127.0.0.1:8000/")
    assert bridge.get_session() == {"token": "test-session"}


@pytest.mark.parametrize("path", ["/settings", "/exams/../../secrets.json", "https://example.invalid/export.xlsx"])
def test_desktop_export_rejects_unapproved_paths(path):
    bridge = DesktopBridge("http://127.0.0.1:8000", "test-session")
    bridge._window = WindowStub("http://127.0.0.1:8000/")
    assert "error" in bridge.download(path, "result.xlsx")
