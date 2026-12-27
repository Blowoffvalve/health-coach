"""Sends the admin's phone a message through ntfy. Anyone who knows the topic can read it, and it passes through the ntfy
server: never put a name, a link or health data in one."""
import urllib.request


class Ntfy:
    def __init__(self, url: str, token: str = "", timeout: float = 10):
        """`url`: the topic's, which is as good as a password; `token`: its access token, if it needs one."""
        self._url, self._token, self._timeout = url, token, timeout

    def send(self, title: str, text: str) -> None:
        """OSError if ntfy doesn't take it; its message may name the topic, so don't log it."""
        headers = {"Title": title, "User-Agent": "coach-server"}
        if self._token:
            headers["Authorization"] = f"Bearer {self._token}"
        request = urllib.request.Request(self._url, data=text.encode(), headers=headers, method="POST")
        with urllib.request.urlopen(request, timeout=self._timeout):
            pass
