import logging
import os
import shutil
import tempfile

from git import Repo, exc


def normalize_source_path(path_value: str) -> str:
    normalized = path_value.strip().replace("\\", "/")
    if not normalized:
        return ""
    if not normalized.startswith("/"):
        normalized = "/" + normalized
    return normalized.rstrip("/")


def resolve_deployment_source_root(worktree_root: str, base_path: str, solution: str) -> str:
    normalized = normalize_source_path(base_path)
    candidate_root = f"{worktree_root}{normalized}"
    if _manifest_exists(candidate_root):
        return candidate_root
    raise FileNotFoundError(
        f"Expected manifest file not found at '{candidate_root}/manifest' for solution '{solution}'."
    )


def prepare_deployment_source_worktree(brightpick_deployment: Repo, branch: str) -> str:
    worktree_path = tempfile.mkdtemp(prefix="brightpick-deployment-source-")
    try:
        try:
            brightpick_deployment.remotes.origin.fetch(
                refspec=f"{branch}:refs/remotes/origin/{branch}", depth=1
            )
            brightpick_deployment.git.worktree("add", "--detach", worktree_path, f"origin/{branch}")
        except exc.GitCommandError:
            brightpick_deployment.git.worktree("add", "--detach", worktree_path, branch)
    except Exception:
        shutil.rmtree(worktree_path, ignore_errors=True)
        logging.warning("Failed to prepare deployment source worktree for branch %s", branch)
        raise
    return worktree_path


def _manifest_exists(path_root: str) -> bool:
    return os.path.exists(os.path.join(path_root, "manifest"))
