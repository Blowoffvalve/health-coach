"""Files bug reports from the app as GitHub issues. The token lives only on the server (GITHUB_TOKEN): a fine-grained
token with Issues read and write on the one repo, nothing else. The app never sees it."""
import json
import urllib.error
import urllib.request
from dataclasses import dataclass

DEFAULT_REPO = "Blowoffvalve/health-coach"


@dataclass(frozen=True)
class Issue:
    number: int
    url: str


class IssueError(Exception):
    """GitHub didn't take the issue (unreachable, bad token, refused); the message says why, without the token."""


class GitHub:
    def __init__(self, token: str, repo: str = DEFAULT_REPO, base_url: str = "https://api.github.com",
                 timeout: float = 20):
        self.token = token
        self.repo = repo
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def create_issue(self, title: str, body: str, labels: list[str]) -> Issue:
        request = urllib.request.Request(
            f"{self.base_url}/repos/{self.repo}/issues",
            data=json.dumps({"title": title, "body": body, "labels": labels}).encode(),
            method="POST",
            headers={"Authorization": f"Bearer {self.token}", "Accept": "application/vnd.github+json",
                     "X-GitHub-Api-Version": "2022-11-28", "Content-Type": "application/json",
                     "User-Agent": "coach-server"},
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                answer = json.loads(response.read())
        except urllib.error.HTTPError as e:
            try:
                reason = json.loads(e.read()).get("message") or e.reason
            except (ValueError, AttributeError):
                reason = e.reason
            raise IssueError(f"GitHub answered {e.code}: {reason}") from None
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            raise IssueError(f"couldn't reach GitHub: {getattr(e, 'reason', e)}") from None
        except ValueError:
            raise IssueError("GitHub's answer wasn't JSON") from None
        try:
            return Issue(int(answer["number"]), str(answer["html_url"]))
        except (KeyError, TypeError, ValueError):
            raise IssueError("GitHub's answer had no issue number") from None
