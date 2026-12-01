from __future__ import annotations

from typing import Any

from requests import Response, Session

from copier_update.github import GitHubAppClient, Installation, Repository


class FakeResponse(Response):
    def __init__(self, status_code: int, data: Any) -> None:
        super().__init__()
        self.status_code = status_code
        self.data = data
        self._content = str(data).encode()

    def json(self, **kwargs: Any) -> Any:
        return self.data


class FakeSession(Session):
    def __init__(self, *responses: FakeResponse) -> None:
        super().__init__()
        self.responses = list(responses)
        self.requests: list[tuple[str, str | bytes, dict[str, Any]]] = []

    def request(self, method: str, url: str | bytes, *args: Any, **kwargs: Any) -> FakeResponse:
        self.requests.append((method, url, kwargs))
        return self.responses.pop(0)


def test_lists_installations_with_app_authentication(monkeypatch):
    session = FakeSession(
        FakeResponse(
            200,
            [
                {"id": 12, "account": {"login": "example", "type": "Organization"}},
                {"id": 34, "account": {"login": "octocat", "type": "User"}},
            ],
        )
    )
    monkeypatch.setattr("copier_update.github.jwt.encode", lambda *args, **kwargs: "app-jwt")
    client = GitHubAppClient("123", "private-key", session=session)

    assert client.installations() == [
        Installation(id=12, account_login="example", account_type="Organization"),
        Installation(id=34, account_login="octocat", account_type="User"),
    ]
    _, url, kwargs = session.requests[0]
    assert url == "https://api.github.com/app/installations"
    assert kwargs["headers"]["Authorization"] == "Bearer app-jwt"
    assert kwargs["params"] == {"page": 1, "per_page": 100}


def test_lists_installation_repositories():
    session = FakeSession(
        FakeResponse(
            200,
            {
                "repositories": [
                    {"id": 1, "full_name": "owner/active", "default_branch": "trunk", "private": True},
                    {"id": 2, "full_name": "owner/archived", "default_branch": "main", "fork": True, "archived": True},
                    {"id": 3, "full_name": "owner/no-pulls", "default_branch": "main", "has_pull_requests": False},
                ]
            },
        )
    )
    client = GitHubAppClient("123", "private-key", session=session)

    assert client.repositories("installation-token") == [
        Repository(id=1, full_name="owner/active", default_branch="trunk", private=True),
        Repository(id=2, full_name="owner/archived", default_branch="main", fork=True, archived=True),
        Repository(id=3, full_name="owner/no-pulls", default_branch="main", pull_requests_enabled=False),
    ]
    assert session.requests[0][2]["headers"]["Authorization"] == "Bearer installation-token"


def test_finds_yaml_answers_file_after_yml_is_missing():
    repository = Repository(id=1, full_name="owner/repository", default_branch="main")
    session = FakeSession(FakeResponse(404, {"message": "Not Found"}), FakeResponse(200, {"path": ".copier-answers.yml"}))
    client = GitHubAppClient("123", "private-key", session=session)

    assert client.copier_answers_file(repository, "token") == ".copier-answers.yml"


def test_detects_open_update_pull_request():
    repository = Repository(id=1, full_name="owner/repository", default_branch="main")
    session = FakeSession(
        FakeResponse(
            200,
            [
                {"head": {"ref": "feature", "repo": {"full_name": "owner/repository"}}},
                {"head": {"ref": "copier-update-2026-08-01", "repo": {"full_name": "owner/repository"}}},
            ],
        )
    )
    client = GitHubAppClient("123", "private-key", session=session)

    assert client.has_open_update(repository, "token", "copier-update")


def test_marks_invalid_update_pull_request():
    repository = Repository(id=1, full_name="owner/repository", default_branch="main")
    session = FakeSession(FakeResponse(201, {"html_url": "https://github.com/owner/repository/pull/1"}))
    client = GitHubAppClient("123", "private-key", session=session)

    url = client.create_pull_request(repository, "token", "copier-update", "Update from Copier", invalid=True)

    assert url == "https://github.com/owner/repository/pull/1"
    assert "Copier left unresolved conflict markers" in session.requests[0][2]["json"]["body"]
