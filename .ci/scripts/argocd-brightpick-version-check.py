#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.10"
# dependencies = [
#   "pyyaml",
# ]
# ///
"""
Validate brightpick versions for next-gen (argocd-managed) clusters.

For each next-gen cluster affected by the current PR, render effective data
values with `ytt --data-values-inspect`, then for every namespace with
`brightpick.namespaces[*].intuition.helm_values.fetch_configuration.enabled`
that targets the brightpick-configurations repo, assert that:

  - `intuition.version` matches `APP_VERSION` in
    `brightpick-configurations@<branch>:manifest`
  - `<branch>` exists verbatim as a tag in brightpick-configurations
    among the tags whose name contains the cluster code
    (catches typos like bumping `tfco02-v4` -> `tfco02-v40` before
    the corresponding tag is cut)

Namespaces whose `fetch_configuration.repository` points elsewhere
(e.g. brightpick-deployment) are skipped with a notice — this CI only
enforces consistency for the brightpick-configurations repo.

Scope: only changes under `argocd/clusters/<env>/<cluster>.brightpick.ai/**`
trigger validation of that specific cluster. `_env/` overlays are not
fanned out because brightpick-configurations-backed clusters always pin
`intuition.version` and `fetch_configuration` at the cluster layer.

Environment:
  GITHUB_USERNAME, GITHUB_TOKEN  Required. Used to clone brightpick-configurations.
  CHANGED_FILES_JSON             JSON array of changed file paths (e.g. emitted
                                 by dorny/paths-filter with list-files: json).
                                 Required.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
ARGOCD_DIR = REPO_ROOT / "argocd"
CLUSTERS_DIR = ARGOCD_DIR / "clusters"
BASE_DIR = ARGOCD_DIR / "base"
BRIGHTPICK_CONFIGURATIONS_REPO_URL = "https://github.com/brightpick/brightpick-configurations"
BRIGHTPICK_CONFIGURATIONS_REPO_NAME = "brightpick-configurations"

CLUSTER_PATH_RE = re.compile(r"^argocd/clusters/(?P<env>[^/]+)/(?P<cluster>[^/]+)\.brightpick\.ai/")
APP_VERSION_RE = re.compile(
    r"""^APP_VERSION=["']?(?P<v>[^"'\s]+)["']?\s*$""", re.MULTILINE
)


def gh_log(level: str, msg: str) -> None:
    print(f"::{level}::{msg}", flush=True)


def run(cmd: list[str], *, cwd: Path | None = None, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, cwd=cwd, check=check, capture_output=True, text=True)


def init_git_credentials() -> None:
    user = os.environ.get("GITHUB_USERNAME", "undefined")
    token = os.environ.get("GITHUB_TOKEN", "undefined")
    if user == "undefined" or token == "undefined":
        sys.exit("ERROR: GITHUB_USERNAME and GITHUB_TOKEN must be set")
    user = user.split("@", 1)[0]
    creds = Path.home() / ".git-credentials"
    creds.write_text(f"https://{user}:{token}@github.com\n")
    creds.chmod(0o600)
    run(["git", "config", "--global", "credential.helper", "store"])


def changed_files() -> list[str]:
    raw = os.environ.get("CHANGED_FILES_JSON")
    if not raw:
        sys.exit("ERROR: CHANGED_FILES_JSON env var is required (JSON array of paths)")
    try:
        files = json.loads(raw)
    except json.JSONDecodeError as exc:
        sys.exit(f"ERROR: CHANGED_FILES_JSON is not valid JSON: {exc}")
    if not isinstance(files, list):
        sys.exit("ERROR: CHANGED_FILES_JSON must be a JSON array")
    return [str(f) for f in files]


def affected_clusters(files: list[str]) -> set[tuple[str, str]]:
    affected: set[tuple[str, str]] = set()
    for f in files:
        if m := CLUSTER_PATH_RE.match(f):
            affected.add((m["env"], m["cluster"]))
    return affected


def inspect_values(env: str, cluster: str) -> dict:
    cluster_dir = CLUSTERS_DIR / env / f"{cluster}.brightpick.ai"
    env_dir = CLUSTERS_DIR / env / "_env"
    result = run([
        "ytt",
        "-f", str(BASE_DIR),
        "-f", str(env_dir),
        "-f", str(cluster_dir),
        "--data-values-inspect",
    ])
    return yaml.safe_load(result.stdout) or {}


@dataclass(frozen=True)
class Target:
    env: str
    cluster: str
    namespace: str
    intuition_version: str
    branch: str


def effective_intuition(values: dict, namespace: dict) -> dict:
    """Mirror argocd's resolve_intuition: per-NS values win over cluster-wide.

    Cluster-wide `brightpick.intuition` propagates into every namespace; the
    per-NS `brightpick.namespaces[*].intuition` block can override any field.
    """
    cluster_intuition = (values.get("brightpick") or {}).get("intuition") or {}
    namespace_intuition = namespace.get("intuition") or {}

    namespace_enabled = namespace_intuition.get("enabled")
    if namespace_enabled is not None:
        enabled = bool(namespace_enabled)
    else:
        enabled = bool(cluster_intuition.get("enabled"))

    version = namespace_intuition.get("version") or cluster_intuition.get("version")

    cluster_fetch_configuration = (
        (cluster_intuition.get("helm_values") or {}).get("fetch_configuration") or {}
    )
    namespace_fetch_configuration = (
        (namespace_intuition.get("helm_values") or {}).get("fetch_configuration") or {}
    )
    fetch_configuration = {**cluster_fetch_configuration, **namespace_fetch_configuration}

    return {
        "enabled": enabled,
        "version": version,
        "fetch_configuration": fetch_configuration,
    }


def iter_targets(values: dict, env: str, cluster: str) -> Iterator[Target]:
    namespaces = (values.get("brightpick") or {}).get("namespaces") or []
    for namespace in namespaces:
        name = namespace.get("name")
        intuition = effective_intuition(values, namespace)
        if not intuition["enabled"]:
            continue
        fetch_configuration = intuition["fetch_configuration"]
        if not fetch_configuration.get("enabled"):
            continue
        repository = str(fetch_configuration.get("repository") or "")
        if BRIGHTPICK_CONFIGURATIONS_REPO_NAME not in repository:
            gh_log(
                "notice",
                f"[{cluster}/{name}] fetch_configuration.repository="
                f"'{repository or '<unset>'}' is not brightpick-configurations; "
                f"skipping (this CI only enforces brightpick-configurations consistency)",
            )
            continue
        version = intuition["version"]
        branch = fetch_configuration.get("branch")
        if not version or not branch:
            gh_log(
                "warning",
                f"[{cluster}/{name}] missing intuition.version or "
                f"fetch_configuration.branch; skipping",
            )
            continue
        yield Target(
            env=env,
            cluster=cluster,
            namespace=name,
            intuition_version=str(version),
            branch=str(branch),
        )


class ConfigurationsRepo:
    """Lazy shallow clone of brightpick-configurations; reused across targets."""

    def __init__(self) -> None:
        self._workdir: Path | None = None
        self._tags: list[str] | None = None

    @property
    def workdir(self) -> Path:
        if self._workdir is None:
            self._workdir = Path(tempfile.mkdtemp(prefix="brightpick-configurations-"))
            run(["git", "init", "--quiet"], cwd=self._workdir)
            run(
                ["git", "remote", "add", "origin", BRIGHTPICK_CONFIGURATIONS_REPO_URL],
                cwd=self._workdir,
            )
            run(["git", "fetch", "--filter=tree:0", "--depth=1", "--quiet"], cwd=self._workdir)
        return self._workdir

    @property
    def tags(self) -> list[str]:
        if self._tags is None:
            run(
                ["git", "fetch", "--tags", "--filter=tree:0", "--depth=1", "--quiet"],
                cwd=self.workdir,
            )
            self._tags = run(["git", "tag"], cwd=self.workdir).stdout.splitlines()
        return self._tags

    def cluster_tags(self, cluster: str) -> list[str]:
        return [t for t in self.tags if cluster in t]

    def manifest_app_version(self, branch: str) -> str | None:
        # `branch` here is whatever `fetch_configuration.branch` points to on
        # the remote — a branch name, a tag name, or a commit-ish. We don't
        # know which, so we fetch then read from FETCH_HEAD (set by every
        # successful fetch regardless of ref kind). Reading from
        # `origin/<branch>` would only work if it's a branch.
        try:
            run(["git", "fetch", "origin", branch, "--quiet"], cwd=self.workdir)
        except subprocess.CalledProcessError as exc:
            gh_log("error", f"could not fetch '{branch}': {exc.stderr.strip()}")
            return None
        try:
            result = run(["git", "show", "FETCH_HEAD:manifest"], cwd=self.workdir)
        except subprocess.CalledProcessError:
            return None  # ref exists but no `manifest` file in its tree
        m = APP_VERSION_RE.search(result.stdout)
        return m["v"] if m else None


def main() -> int:
    init_git_credentials()

    files = changed_files()
    clusters = affected_clusters(files)
    if not clusters:
        gh_log("notice", "No argocd cluster changes detected; nothing to validate")
        return 0

    gh_log(
        "notice",
        f"Validating {len(clusters)} cluster(s): "
        + ", ".join(f"{e}/{c}" for e, c in sorted(clusters)),
    )

    configurations = ConfigurationsRepo()
    errors: list[str] = []

    for env, cluster in sorted(clusters):
        print(f"::group::{env}/{cluster}", flush=True)
        try:
            values = inspect_values(env, cluster)
        except subprocess.CalledProcessError as exc:
            errors.append(f"[{env}/{cluster}] ytt render failed: {exc.stderr.strip()}")
            print("::endgroup::", flush=True)
            continue

        any_target = False
        for target in iter_targets(values, env, cluster):
            any_target = True
            gh_log(
                "notice",
                f"[{cluster}/{target.namespace}] intuition.version={target.intuition_version} "
                f"branch={target.branch}",
            )

            cluster_tags = configurations.cluster_tags(target.cluster)
            if not cluster_tags:
                errors.append(
                    f"[{cluster}/{target.namespace}] no tags in brightpick-configurations "
                    f"contain '{target.cluster}'"
                )
            elif target.branch not in cluster_tags:
                errors.append(
                    f"[{cluster}/{target.namespace}] branch '{target.branch}' has no matching "
                    f"tag in brightpick-configurations; cluster tags: {cluster_tags}"
                )

            manifest_version = configurations.manifest_app_version(target.branch)
            if manifest_version is None:
                errors.append(
                    f"[{cluster}/{target.namespace}] could not read APP_VERSION from "
                    f"brightpick-configurations@{target.branch}:manifest"
                )
                continue
            if manifest_version != target.intuition_version:
                errors.append(
                    f"[{cluster}/{target.namespace}] version mismatch: "
                    f"intuition.version={target.intuition_version} but "
                    f"brightpick-configurations@{target.branch}:manifest "
                    f"APP_VERSION={manifest_version}"
                )
        if not any_target:
            gh_log(
                "notice",
                f"[{cluster}] no brightpick-configurations-backed namespaces to validate",
            )
        print("::endgroup::", flush=True)

    if errors:
        gh_log("error", "Validation failed:")
        for e in errors:
            print(f"  - {e}", flush=True)
        return 1

    gh_log("notice", "All next-gen brightpick versions valid")
    return 0


if __name__ == "__main__":
    sys.exit(main())
