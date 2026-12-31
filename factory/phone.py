"""Messages to the owner's phone through ntfy, and the answers from their buttons.

Whoever knows the topic can read the messages and press the buttons. So its name is long and random, a message holds only what
is on GitHub already and which version of the app the phone runs, and a button can only answer a check of a build, never merge
anything. Answers come back on a second topic, named after the first.
"""
import json
import re
import urllib.request


class Phone:
    def __init__(self, file):
        self.url = file.read_text().strip() if file.exists() else None

    @property
    def answers_url(self):
        return self.url + "-answers"

    def send(self, title, text, link=None, check=None, quiet=False):
        """OSError or ValueError if it can't be sent. The error may name the topic, so it isn't for a log."""
        if not self.url:
            return
        server, topic = self.url.rsplit("/", 1)
        message = {"topic": topic, "title": title[:200], "message": text[:3500], "priority": 2 if quiet else 3}
        if link:
            message["click"] = link
        if check is not None:
            message["actions"] = [{"action": "http", "label": label, "url": self.answers_url, "method": "POST",
                                   "body": f"{word} {check}", "clear": True}
                                  for label, word in (("All work", "works"), ("Something's wrong", "wrong"))]
        self._open(urllib.request.Request(server, data=json.dumps(message).encode(), method="POST")).close()

    def pressed(self, since):
        """The buttons pressed after the message `since`, oldest first, and the last message's id."""
        if not self.url:
            return [], since
        found = []
        with self._open(urllib.request.Request(f"{self.answers_url}/json?poll=1&since={since or 'all'}")) as answer:
            for line in answer:
                message = json.loads(line)
                if message.get("event") != "message":
                    continue
                since = message["id"]
                if press := re.fullmatch(r"(works|wrong) (\d{1,9})", message.get("message", "").strip()):
                    found.append((press[1], int(press[2])))
        return found, since

    def _open(self, request):
        request.add_header("User-Agent", "coach-factory")
        return urllib.request.urlopen(request, timeout=20)
