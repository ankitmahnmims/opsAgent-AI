import asyncio

import structlog

from app.integrations.github_client import GitHubClient

logger = structlog.get_logger()


class GitHubTool:
    """Async wrapper around GitHubClient for use in workflows."""

    def __init__(self, client: GitHubClient):
        self.client = client

    async def add_collaborator(
        self, repo_name: str, github_username: str, permission: str
    ) -> None:
        await asyncio.to_thread(
            self.client.add_collaborator,
            repo_name=repo_name,
            github_username=github_username,
            permission=permission,
        )

    async def remove_collaborator(self, repo_name: str, github_username: str) -> None:
        await asyncio.to_thread(
            self.client.remove_collaborator,
            repo_name=repo_name,
            github_username=github_username,
        )

    async def repo_exists(self, repo_name: str) -> bool:
        return await asyncio.to_thread(self.client.repo_exists, repo_name)

    async def user_exists(self, github_username: str) -> bool:
        return await asyncio.to_thread(self.client.user_exists, github_username)

    async def list_repos(self) -> list[str]:
        return await asyncio.to_thread(self.client.list_repos)
