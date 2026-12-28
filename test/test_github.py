from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from click.testing import CliRunner
import pytest
from pytest_mock import MockerFixture
from requests import Response
import yaml

from tinuous.__main__ import main
from tinuous.base import APIClient
from tinuous.github import GitHubActions


@pytest.mark.parametrize("include_prereleases", [None, False, True])
def test_fetch_release_assets(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    mocker: MockerFixture,
    include_prereleases: bool | None,
) -> None:
    monkeypatch.chdir(tmp_path)
    github: dict[str, Any] = {"paths": {"releases": "releases/{release_tag}/"}}
    if include_prereleases is not None:
        github["include-prereleases"] = include_prereleases
    Path("tinuous.yaml").write_text(
        yaml.safe_dump(
            {
                "repo": "owner/project",
                "since": "2026-01-01T00:00:00Z",
                "until": "2026-02-01T00:00:00Z",
                "ci": {"github": github},
            }
        )
    )

    def release(
        tag: str,
        *,
        prerelease: bool = False,
        draft: bool = False,
        published_at: str | None = "2026-01-15T00:00:00Z",
    ) -> dict[str, Any]:
        return {
            "tag_name": tag,
            "draft": draft,
            "prerelease": prerelease,
            "created_at": "2026-01-01T00:00:00Z",
            "published_at": published_at,
            "assets": [
                {
                    "name": "asset.txt",
                    "browser_download_url": f"https://example.invalid/{tag}/asset.txt",
                }
            ],
        }

    releases = [
        release("stable"),
        release("preview", prerelease=True),
        release("draft", draft=True, prerelease=True, published_at=None),
        release("old", prerelease=True, published_at="2025-12-31T00:00:00Z"),
        release("future", prerelease=True, published_at="2026-02-02T00:00:00Z"),
    ]
    expected = {"stable"}
    if include_prereleases:
        expected.add("preview")

    def get(path: str, **_kwargs: Any) -> Response:
        if path == "/repos/owner/project/releases":
            payload: Any = releases
        else:
            assert path in {
                f"/repos/owner/project/git/refs/tags/{tag}" for tag in expected
            }
            payload = {"object": {"type": "commit", "sha": "a" * 40}}
        response = Response()
        response.status_code = 200
        response._content = json.dumps(payload).encode("utf-8")
        return response

    def download(url: str, target: Path, **_kwargs: Any) -> None:
        target.write_text(url)

    mocker.patch.object(
        GitHubActions, "get_auth_tokens", return_value={"github": "fake-token"}
    )
    mocker.patch.object(APIClient, "get", side_effect=get)
    mocker.patch.object(APIClient, "download", side_effect=download)

    result = CliRunner().invoke(main, ["fetch"])
    assert result.exit_code == 0, result.output or repr(result.exception)
    assert {p.parent.name for p in Path("releases").glob("*/asset.txt")} == expected
    for tag in expected:
        assert (Path("releases") / tag / "asset.txt").read_text() == (
            f"https://example.invalid/{tag}/asset.txt"
        )
