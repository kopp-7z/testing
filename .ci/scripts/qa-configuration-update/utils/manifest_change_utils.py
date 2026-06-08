import logging
from typing import Dict, List, Optional
from ruamel.yaml import YAML
from semver import Version

from .static_utils import yaml_file_to_object
from .global_dataclasses import SolutionParams, PathConfiguration

SITE_KIND_LEGACY = "legacy"
SITE_KIND_NEXTGEN = "nextgen"


def create_array_of_changed_solutions(
    solution_index: Dict[str, str],
    dispatch_solutions: List[str],
    path_configs: PathConfiguration,
    desired_solution: str,
    yamler: YAML,
    force_fetch: bool,
) -> List[SolutionParams]:
    array_of_changed_solutions = []
    for solution_idx, site_kind in solution_index.items():
        solution = f"/{solution_idx}_virtual_production"
        is_dispatch = solution_idx in dispatch_solutions
        current_deployment_solution_fullpath = (
            path_configs.repositories.brightpick_deployment
            + path_configs.brightpick_solutions_folder_postfix
            + solution
        )
        if desired_solution == solution_idx or desired_solution == "all":
            logging.info(f"Checked manifest changes for {solution_idx}")
            configuration_branch = was_manifest_version_increased(
                yamler,
                path_configs.repositories.ra_devops,
                current_deployment_solution_fullpath,
                solution_idx,
                site_kind,
                force_fetch,
            )
            if configuration_branch is not None:
                changed_solution = SolutionParams(
                    brightpick_configurations_tag=configuration_branch,
                    solution=solution,
                    is_dispatch=is_dispatch,
                )
                array_of_changed_solutions.append(changed_solution)
            if desired_solution == solution_idx:
                break
    return array_of_changed_solutions


def was_manifest_version_increased(
    yamler: YAML,
    ra_devops_path: str,
    current_deployment_solution_fullpath: str,
    solution: str,
    site_kind: str,
    force_fetch: bool,
) -> Optional[str]:
    branch = _resolve_configuration_branch(yamler, ra_devops_path, solution, site_kind)
    devops_version = ""
    for i, ch in enumerate(branch):
        if ch == "-":
            devops_version = branch[i + 1 :]

    manifest_object = yaml_file_to_object(current_deployment_solution_fullpath + "/manifest", yamler)
    deployment_version = get_version_from_manifest(manifest_object)

    if (devops_version != deployment_version) or force_fetch:
        return branch


def _resolve_configuration_branch(yamler: YAML, ra_devops_path: str, solution: str, site_kind: str) -> str:
    if site_kind == SITE_KIND_LEGACY:
        # Legacy sites: k8s/definitions/<site>.brightpick.ai/brightpick/values.yaml
        # has fetch_configuration.branch at the top level.
        path = f"{ra_devops_path}/k8s/definitions/{solution}.brightpick.ai/brightpick/values.yaml"
        return yaml_file_to_object(path, yamler)["fetch_configuration"]["branch"]
    if site_kind == SITE_KIND_NEXTGEN:
        # Next-gen sites: argocd/clusters/prod/<site>.brightpick.ai/brightpick.yaml
        # nests it under the "brightpick" namespace's intuition.helm_values.
        path = f"{ra_devops_path}/argocd/clusters/prod/{solution}.brightpick.ai/brightpick.yaml"
        obj = yaml_file_to_object(path, yamler)
        for ns in obj["brightpick"]["namespaces"]:
            if ns.get("name") == "brightpick":
                return ns["intuition"]["helm_values"]["fetch_configuration"]["branch"]
        raise KeyError(f"No 'brightpick' namespace in {path}")
    raise ValueError(f"Unknown site kind {site_kind!r} for {solution}")


def get_version_from_manifest(obj) -> str:
    version = ""
    for i, c in enumerate(obj):
        if c == "v":
            version = obj[i]
            i += 1
            while obj[i] != '"':
                version += obj[i]
                i += 1
                try:
                    obj[i]
                except IndexError:
                    break
    return version


def iterate_manifest_app_version(obj) -> Version:
    version = ""
    for i, c in enumerate(obj):
        if c == '"':
            i += 1
            version = obj[i]
            i += 1
            while obj[i] != '"':
                version += obj[i]
                i += 1
                try:
                    obj[i]
                except IndexError:
                    break
            break
    parts = version.split(".")
    if len(parts) >= 4:
        base_version = ".".join(parts[:3])
        return Version.parse(base_version)
    else:
        return Version.parse(version)
