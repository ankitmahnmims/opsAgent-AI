import structlog
from github import Github, GithubException, UnknownObjectException

logger = structlog.get_logger()

PERMISSION_MAP = {
    "read": "pull",
    "write": "push",
    "pull": "pull",
    "push": "push",
}


class GitHubAuthError(Exception):
    pass


class GitHubRepoNotFound(Exception):
    pass


class GitHubUserNotFound(Exception):
    pass


class GitHubClient:
    def __init__(self, token: str, org_name: str):
        if not token:
            raise GitHubAuthError("GITHUB_TOKEN is not set.")
        self._github = Github(token)
        self.org_name = org_name

    def _get_repo(self, repo_name: str):
        try:
            org = self._github.get_organization(self.org_name)
            return org.get_repo(repo_name)
        except UnknownObjectException:
            raise GitHubRepoNotFound(f"Repo '{repo_name}' not found in org '{self.org_name}'")
        except GithubException as e:
            raise GitHubAuthError(f"GitHub API error: {e.data}")

    def add_collaborator(self, repo_name: str, github_username: str, permission: str) -> None:
        github_permission = PERMISSION_MAP.get(permission.lower(), "pull")
        repo = self._get_repo(repo_name)
        try:
            repo.add_to_collaborators(github_username, permission=github_permission)
            logger.info(
                "github_collaborator_added",
                repo=repo_name,
                user=github_username,
                permission=github_permission,
            )
        except UnknownObjectException:
            raise GitHubUserNotFound(f"GitHub user '{github_username}' not found")
        except GithubException as e:
            raise Exception(f"Failed to add collaborator: {e.data}")

    def remove_collaborator(self, repo_name: str, github_username: str) -> None:
        repo = self._get_repo(repo_name)
        try:
            repo.remove_from_collaborators(github_username)
            logger.info("github_collaborator_removed", repo=repo_name, user=github_username)
        except GithubException as e:
            raise Exception(f"Failed to remove collaborator: {e.data}")

    def repo_exists(self, repo_name: str) -> bool:
        try:
            self._get_repo(repo_name)
            return True
        except GitHubRepoNotFound:
            return False

    def user_exists(self, github_username: str) -> bool:
        try:
            self._github.get_user(github_username)
            return True
        except UnknownObjectException:
            return False

    def list_repos(self) -> list[str]:
        try:
            org = self._github.get_organization(self.org_name)
            return [repo.name for repo in org.get_repos()]
        except GithubException as e:
            logger.warning("github_list_repos_failed", error=str(e))
            return []
