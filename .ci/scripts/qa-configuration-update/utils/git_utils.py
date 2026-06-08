import json
import logging
import requests

from dataclasses import dataclass
from typing import Optional, Tuple
from urllib.parse import urlparse

from git import Repo, exc


@dataclass
class GitData:
    owner_name: str = "photoneo"
    repo_name: str = "brightpick-deployment"
    pr_title: str = "QA configuration update production "
    pr_description: str = ""


def commit_push(deployment_repo: Repo, tag: str, push: bool, commit_name: str, deployment_branch: str):
    deployment_repo.git.commit("-m", commit_name + tag)
    if push:
        deployment_repo.git.push("--set-upstream", "origin", deployment_branch)

def _extract_owner_repo(remote_url: str) -> Optional[Tuple[str, str]]:
    remote_url = (remote_url or "").strip()
    if not remote_url:
        return None

    if remote_url.startswith("git@"):
        # git@github.com:owner/repo.git
        path = remote_url.split(":", 1)[-1]
    elif remote_url.startswith("http://") or remote_url.startswith("https://"):
        parsed = urlparse(remote_url)
        path = parsed.path.lstrip("/")
    elif "github.com" in remote_url:
        # handles github.com/owner/repo.git
        path = remote_url.split("github.com", 1)[-1].lstrip("/:")
    else:
        return None

    if path.endswith(".git"):
        path = path[:-4]
    parts = [segment for segment in path.split("/") if segment]
    if len(parts) < 2:
        return None
    return parts[-2], parts[-1]


def ensure_github_ssh_remote(repo: Repo, remote_name: str = "origin") -> None:
    try:
        remote = getattr(repo.remotes, remote_name)
    except AttributeError:
        logging.debug("Remote %s not found for repo %s", remote_name, repo.working_tree_dir)
        return

    remote_urls = list(remote.urls)
    if not remote_urls:
        logging.debug("Remote %s has no URLs configured", remote_name)
        return

    owner_repo = _extract_owner_repo(remote_urls[0])
    if owner_repo is None:
        logging.debug("Remote %s URL %s is not a GitHub URL", remote_name, remote_urls[0])
        return

    owner, repository = owner_repo
    ssh_url = f"git@github.com:{owner}/{repository}.git"

    if remote_urls[0] == ssh_url:
        return

    try:
        repo.git.remote("set-url", remote_name, ssh_url)
        repo.git.remote("set-url", "--push", remote_name, ssh_url)
        logging.info(
            "Updated %s remote for %s to use SSH URL %s",
            remote_name,
            repo.working_tree_dir,
            ssh_url,
        )
    except exc.GitCommandError as error:
        logging.warning(
            "Unable to update remote %s for repo %s to SSH: %s",
            remote_name,
            repo.working_tree_dir,
            error,
        )


def create_pull_request(git_token: str, deployment_base_branch: str, workflow_id: str, base_branch: str):
    git_data = GitData()
    url = f"https://api.github.com/repos/{git_data.owner_name}/{git_data.repo_name}/pulls"
    headers = {"Authorization": f"token {git_token}", "Content-Type": "application/json"}
    payload = {
        "title": git_data.pr_title + workflow_id,
        "body": git_data.pr_description,
        "head": deployment_base_branch,
        "base": base_branch,
    }
    response = requests.post(url, headers=headers, data=json.dumps(payload))
    if not response.ok:
        logging.error("Pull Request Failed: %s", response.text)
        return

    try:
        pr_number = response.json().get("number")
    except ValueError:
        logging.error("Unexpected response when creating PR: %s", response.text)
        return
    if pr_number is None:
        logging.error("GitHub response missing PR number, cannot add label.")
        return

    _add_label_to_pr(git_data.owner_name, git_data.repo_name, pr_number, git_token)


def _add_label_to_pr(owner_name: str, repo_name: str, pr_number: int, git_token: str):
    url = f"https://api.github.com/repos/{owner_name}/{repo_name}/issues/{pr_number}/labels"
    headers = {"Authorization": f"token {git_token}", "Content-Type": "application/json"}
    labels = {"labels": ["QA Configuration Update Production"]}
    response = requests.post(url, headers=headers, data=json.dumps(labels))

    if not response.ok:
        logging.warning("Label was not added to PR %s: %s", pr_number, response.text)
