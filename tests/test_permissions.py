"""Yes / no / always, including the git-commit exception."""

from plexcode.permissions import PermissionManager, PermissionRequest


def _request(category: str, allow_always: bool = True) -> PermissionRequest:
    return PermissionRequest(
        category=category,
        tool=category,
        summary=category,
        preview="preview",
        allow_always=allow_always,
    )


def test_yes_no_and_always_session() -> None:
    answers = iter(["no", "yes", "always", "no"])
    manager = PermissionManager(ask=lambda request: next(answers))
    assert manager.approve(_request("write")) is False
    assert manager.approve(_request("write")) is True
    assert manager.approve(_request("shell")) is True
    assert "shell" in manager.always
    assert manager.needs_prompt("shell") is False
    assert manager.approve(_request("shell")) is True
    assert manager.needs_prompt("write") is True


def test_git_commit_always_does_not_stick() -> None:
    answers = iter(["always", "no"])
    seen = []

    def ask(request):
        seen.append(request.category)
        return next(answers)

    manager = PermissionManager(ask=ask)
    assert manager.approve(_request("git_commit", allow_always=False)) is True
    assert "git_commit" not in manager.always
    assert manager.approve(_request("git_commit", allow_always=False)) is False
    assert seen == ["git_commit", "git_commit"]


def test_auto_yes_skips_prompts() -> None:
    manager = PermissionManager(ask=lambda request: "no", auto_yes=True)
    assert manager.needs_prompt("write") is False
    assert manager.approve(_request("git_commit", allow_always=False)) is True


def test_blank_answer_denies() -> None:
    manager = PermissionManager(ask=lambda request: "  ")
    assert manager.approve(_request("write")) is False
