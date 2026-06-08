import os
import argparse
import logging
import subprocess
import sys

from git import Repo, exc
from pathlib import Path
from ruamel.yaml import YAML
from utils.yaml_representer_utils import set_yaml_representer
from utils.manifest_change_utils import create_array_of_changed_solutions
from utils.global_dataclasses import (
    PathConfiguration,
    BrightpickConfigsPathConfiguration,
    RepositoryPathConfiguration,
    BrightpickConfigs,
    AmrConfigs,
    WebConfigs,
    RunnerConfigsPathConfiguration,
)
from utils.config_update_functions import (
    solution_check,
    copy_non_customizable_solution_files,
    join_fleet_config,
    copy_runner_configs,
    copy_manifest,
)
from utils.git_utils import commit_push, create_pull_request, ensure_github_ssh_remote
from utils.deployment_source_utils import (
    normalize_source_path,
    resolve_deployment_source_root,
    prepare_deployment_source_worktree,
)

COMMIT_NAME = "qa-configuration-update-production-"
BASE_BRANCH = "main"
DEPLOYMENT_BASE_BRANCH = "config-update-production"
GIT_TOKEN = os.getenv("GITHUB_TOKEN", None)
SOLUTION_INDEX = {
    "mbtr01": "legacy",
    "vppg01": "legacy",
    "tfco01": "legacy",
    "tfco02": "nextgen",
    "robe01": "legacy",
    "robe02": "legacy",
    "rovi02": "legacy",
    "snmi01": "legacy",
    "sctn01": "legacy",
    "gpga01": "legacy",
}
DISPATCH_SOLUTIONS = ["robe01", "robe02", "rovi02"]


def _checkout_deployment_branch(brightpick_deployment: Repo) -> bool:
    new_pr = False
    local_branch = next((head for head in brightpick_deployment.heads if head.name == DEPLOYMENT_BASE_BRANCH), None)
    if local_branch:
        logging.info("Local %s branch exists, checking it out.", DEPLOYMENT_BASE_BRANCH)
        local_branch.checkout()
        return new_pr
    try:
        brightpick_deployment.remotes.origin.fetch(
            refspec=f"{DEPLOYMENT_BASE_BRANCH}:refs/remotes/origin/{DEPLOYMENT_BASE_BRANCH}", depth=1
        )
        logging.info("Remote %s branch exists, creating local tracking branch.", DEPLOYMENT_BASE_BRANCH)
        brightpick_deployment.git.checkout("-b", DEPLOYMENT_BASE_BRANCH, f"origin/{DEPLOYMENT_BASE_BRANCH}")
    except exc.GitCommandError:
        brightpick_deployment.git.checkout(BASE_BRANCH)
        logging.info("%s branch does not exist anywhere, creating a new one...", DEPLOYMENT_BASE_BRANCH)
        new_pr = True
        brightpick_deployment.create_head(DEPLOYMENT_BASE_BRANCH)
        brightpick_deployment.git.checkout(DEPLOYMENT_BASE_BRANCH)
    return new_pr


def _repository_paths_setup(args) -> PathConfiguration:
    brightpick_configs = BrightpickConfigs(
        fleet="/brightpick/fleet/config.yaml",
        logic="/brightpick/logic_config.yaml",
        connector="/connector/config.yaml",
        notifications="/brightpick/notifications.yaml",
        sensors="/brightpick/sensors.yaml",
    )
    web_configs = WebConfigs(
        web_config="/mc/config.yaml",
        users="/mc/users_and_roles.yaml",
        settings="/mc/web_settings.yaml",
        fulfillment_default_json="/mc/brightpick_settings.fulfillment.default.json",
        dispatch_default_json="/mc/brightpick_settings.dispatch.default.json",
    )
    amr_configs = AmrConfigs(
        map_yaml="/brightpick/fleet/amr/map.yaml",
        map_pgm="/brightpick/fleet/amr/map.pgm",
        trajectory="/brightpick/fleet/amr/trajectory.yaml",
        station_groups="/brightpick/fleet/station_groups.yaml",
        warehouse="/brightpick/warehouse.yaml",
        web_display="/brightpick/web_display.yaml",
    )
    runner_path_config = RunnerConfigsPathConfiguration(
        brightpick_deployment_prefix="/brightpick/fleet/amr/config",
        brightpick_configurations_prefix="/runner_configs",
        obstacle_detector="/obstacle_detector.yaml",
        robot_model="/robot_model.yaml",
    )
    brightpick_path_config = BrightpickConfigsPathConfiguration(
        brightpick=brightpick_configs,
        amr=amr_configs,
        web=web_configs,
    )
    repo_path_config = RepositoryPathConfiguration(
        brightpick_deployment=args.deployment,
        brightpick_configurations=args.configurations,
        ra_devops=args.devops,
    )
    path_config = PathConfiguration(
        brightpick_configs=brightpick_path_config,
        repositories=repo_path_config,
        runner_configs=runner_path_config,
        brightpick_solutions_folder_postfix="/configurations/virtual/qa/production",
    )
    return path_config


def main():
    parser = argparse.ArgumentParser(
        description="Fetch config changes between brightpick-configurations and brightpick-deployment repositories."
    )
    parser.add_argument(
        "--configurations", type=str, help="path to brightpick-configurations repository", required=False
    )
    parser.add_argument("--deployment", type=str, help="path to brightpick_deployment repository", required=True)
    parser.add_argument("--id", type=str, help="id of current brightpick pull request", required=True)
    parser.add_argument("--devops", type=str, help="path to ra-devops repository", required=True)
    parser.add_argument("--push", action="store_true", help="add arg to create PR with changes", required=False)
    parser.add_argument("--force", action="store_true", help="add arg to force fetch the solution", required=False)
    parser.add_argument("--solution", type=str, help="production tag", required=False, default="all")
    parser.add_argument(
        "--ssh",
        action="store_true",
        help="use SSH remotes and skip GitHub token requirements (manual PR creation)",
        required=False,
    )
    parser.add_argument(
        "--source-deployment",
        action="store_true",
        help="use brightpick-deployment as configuration source instead of brightpick-configurations",
        required=False,
    )
    parser.add_argument(
        "--deployment-source-branch",
        type=str,
        help="branch to read configurations from in brightpick-deployment (required with --source-deployment)",
        required=False,
    )
    parser.add_argument(
        "--deployment-source-path",
        type=str,
        help="path in brightpick-deployment containing the solution folder (must include manifest)",
        required=False,
    )
    args = parser.parse_args()

    if not (args.solution in SOLUTION_INDEX or args.solution == "all"):
        sys.exit(f"Solution argument must one of: {list(SOLUTION_INDEX)} or 'all'")
    if args.source_deployment:
        if not args.deployment_source_branch:
            sys.exit("Argument '--deployment-source-branch' is required when using '--source-deployment'.")
        if not args.deployment_source_path:
            sys.exit("Argument '--deployment-source-path' is required when using '--source-deployment'.")
    elif not args.configurations:
        sys.exit("Argument '--configurations' is required unless using '--source-deployment'.")

    path_configuration = _repository_paths_setup(args)
    brightpick_deployment_repo = Repo(Path(path_configuration.repositories.brightpick_deployment))
    configurations_repo_root = path_configuration.repositories.brightpick_configurations
    brightpick_configurations_repo = None
    if configurations_repo_root:
        brightpick_configurations_repo = Repo(Path(configurations_repo_root))
    if args.ssh:
        ensure_github_ssh_remote(brightpick_deployment_repo)
        if brightpick_configurations_repo is not None:
            ensure_github_ssh_remote(brightpick_configurations_repo)
    new_pr = _checkout_deployment_branch(brightpick_deployment_repo)
    yaml = YAML()
    yamler = set_yaml_representer(yaml)
    array_of_changed_solutions = create_array_of_changed_solutions(
        SOLUTION_INDEX, DISPATCH_SOLUTIONS, path_configuration, args.solution, yamler, args.force
    )
    if args.source_deployment:
        for changed_solution in array_of_changed_solutions:
            changed_solution.brightpick_configurations_tag = args.deployment_source_branch

    if not args.ssh and GIT_TOKEN is None:
        sys.exit("Env variable 'GITHUB_TOKEN' does not exist.")
    elif len(array_of_changed_solutions) > 0:
        logging.info(f"Changed solutions -> {str(array_of_changed_solutions)}")
        source_worktree_path = None
        if args.source_deployment:
            source_worktree_path = prepare_deployment_source_worktree(
                brightpick_deployment_repo, args.deployment_source_branch
            )
            logging.info(
                "Using brightpick-deployment source branch '%s' (path prefix: %s).",
                args.deployment_source_branch,
                normalize_source_path(args.deployment_source_path),
            )
        for changed_solution in array_of_changed_solutions:
            source_ref = changed_solution.brightpick_configurations_tag
            logging.info(f"Changes to {source_ref[:6]}")
            current_deployment_solution = (
                path_configuration.repositories.brightpick_deployment
                + path_configuration.brightpick_solutions_folder_postfix
                + changed_solution.solution
            )

            if args.source_deployment:
                source_root = resolve_deployment_source_root(
                    source_worktree_path, args.deployment_source_path, changed_solution.solution
                )
                path_configuration.repositories.brightpick_configurations = source_root
            else:
                path_configuration.repositories.brightpick_configurations = configurations_repo_root
                if brightpick_configurations_repo is None:
                    sys.exit("Configuration repository is not available; provide '--configurations'.")
                brightpick_configurations_repo.git.reset(hard=True)
                brightpick_configurations_repo.remotes.origin.fetch(
                    refspec=f"refs/tags/{changed_solution.brightpick_configurations_tag}:refs/tags/{changed_solution.brightpick_configurations_tag}",
                    depth=1,
                )
                brightpick_configurations_repo.git.checkout(changed_solution.brightpick_configurations_tag)

            solution_check(
                path_configuration,
                yamler,
                current_deployment_solution,
                changed_solution.solution,
            )
            copy_non_customizable_solution_files(
                path_configuration,
                yamler,
                current_deployment_solution,
                changed_solution.solution,
                changed_solution.is_dispatch,
            )
            join_fleet_config(
                path_configuration,
                yamler,
                current_deployment_solution,
                changed_solution.solution,
                changed_solution.is_dispatch,
            )
            copy_runner_configs(
                path_configuration,
                current_deployment_solution,
                use_deployment_source=args.source_deployment,
            )
            copy_manifest(path_configuration, yamler, current_deployment_solution)

            changed_file_names = brightpick_deployment_repo.git.diff("--name-only").split()
            for cfg in changed_file_names:
                logging.info("..." + cfg + " changes")
            if len(changed_file_names) > 0:
                brightpick_deployment_repo.git.add("--all")
                commit_push(
                    brightpick_deployment_repo,
                    source_ref,
                    args.push,
                    COMMIT_NAME,
                    DEPLOYMENT_BASE_BRANCH,
                )
                if args.push and new_pr:
                    if args.ssh:
                        logging.info(
                            "config-update-production branch pushed via SSH; create the PR manually in GitHub."
                        )
                    else:
                        create_pull_request(GIT_TOKEN, DEPLOYMENT_BASE_BRANCH, args.id, BASE_BRANCH)
                    new_pr = False
                    logging.info("New config-update-production PR was created")
            else:
                logging.info("Changes were ignored or NO changes at all.")

        # pre-commit
        try:
            subprocess.run(
                ["pre-commit", "run", "--all-files"],
                cwd=path_configuration.repositories.brightpick_deployment,
                check=True,
            )
        except Exception:
            brightpick_deployment_repo.git.add("--all")
            commit_push(
                brightpick_deployment_repo,
                "",
                args.push,
                "pre-commit",
                DEPLOYMENT_BASE_BRANCH,
            )

    else:
        logging.info("No changes to production solutions.")


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
        handlers=[logging.StreamHandler(sys.stdout)],
    )
    main()
