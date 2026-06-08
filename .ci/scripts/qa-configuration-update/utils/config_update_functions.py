import os
import re
import logging
import shutil
import random
from typing import List, Tuple
from semver import Version

DYNAMIC_SETTINGS_COMMENT_RE = re.compile(r'^# \d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2};')
SENSOR_URL_RE = re.compile(r'(\burl:\s*)"[^"]*"')

from git import Repo
from pathlib import Path
from ruamel.yaml import YAML, CommentedMap
from ruamel.yaml.scalarstring import DoubleQuotedScalarString
from .static_utils import (
    yaml_file_to_object,
    object_to_yaml_file,
    concatenate_dicts,
    merge_dictionaries,
    merge_dictionaries_drop_dangling,
    stringify_int_keys,
)
from .init_station_functions import init_station, old_init_station, dispatch_init_stations, two_per_aisle_init_station
from .manifest_change_utils import get_version_from_manifest, iterate_manifest_app_version
from .yaml_representer_utils import set_yaml_representer_runner_addon, set_yaml_representer
from .global_dataclasses import PathConfiguration, BrightpickConfigsPathConfiguration

ADDON_DICT = {
    "runner_addons": [
        {
            "type": "rabbit_double_lift",
            "class_name": DoubleQuotedScalarString("DoubleLift"),
            "config": {
                "lift_speed_mm_s": 1000,
                "load_duration_s": 6,
                "unload_duration_s": 8,
                "time_factor": 1.0,
                "is_double_loader": True,
                "use_dummy_code_reader": False,
            },
        },
        {
            "type": "double_lift",
            "class_name": DoubleQuotedScalarString("VirtualDoubleLift"),
            "config": {
                "lift_speed_mm_s": 1000,
                "load_duration_s": 1,
                "unload_duration_s": 1,
                "time_factor": 1.0,
                "absolute_loader_offset_m": 0.303,
                "lift_base_height_in_mm": 450.0,
                "lift_min_height_mm": 450,
                "lift_max_height_mm": 3000,
                "scan_duration_s": 2,
                "auto_generate_tote_code": False,
                "is_double_loader": True,
                "use_dummy_code_reader": True,
            },
        },
        {
            "type": "giraffe_double_lift",
            "class_name": DoubleQuotedScalarString("VirtualDoubleLift"),
            "config": {
                "lift_speed_mm_s": 1000,
                "load_duration_s": 1,
                "unload_duration_s": 1,
                "time_factor": 1.0,
                "absolute_loader_offset_m": 0.303,
                "lift_base_height_in_mm": 450.0,
                "lift_min_height_mm": 450,
                "lift_max_height_mm": 6000,
                "scan_duration_s": 2,
                "auto_generate_tote_code": False,
                "is_double_loader": True,
                "use_dummy_code_reader": True,
            },
        },
    ]
}


def solution_check(
    path_configs: PathConfiguration, yamler: YAML, current_deployment_solution: str, solution: str):
    custom_configs_path = path_configs.repositories.ra_devops + "/.ci/scripts/qa-configuration-update/custom-configs"
    logic_file_map = {
        "tfco": "logic-tfco.yaml",
        "snmi": "logic-snmi.yaml",
        "mbtr": "logic-mbtr.yaml",
        "vppg": "logic-vppg.yaml",
        "robe": "logic-dispatch.yaml",
        "rovi": "logic-dispatch.yaml",
    }
    logic_file = logic_file_map.get(solution[1:5], "logic-fulfillment.yaml")
    brightpick_and_custom_config = {
        path_configs.brightpick_configs.brightpick.logic: f"{custom_configs_path}/{logic_file}",
        path_configs.brightpick_configs.brightpick.connector: f"{custom_configs_path}/connector.yaml",
        path_configs.brightpick_configs.web.web_config: f"{custom_configs_path}/web.yaml",
        path_configs.brightpick_configs.web.users: None,
        path_configs.brightpick_configs.web.settings: None,
    }
    if solution[1:7] in ("vppg01", "gpga01", "tfco02"):
        brightpick_and_custom_config[
            path_configs.brightpick_configs.brightpick.sensors
        ] = f"{custom_configs_path}/sensors-{solution[1:5]}.yaml"

    dynamic_settings_allowlist = _load_dynamic_settings_allowlist(path_configs, yamler)

    for brightpick_config, custom_config in brightpick_and_custom_config.items():
        _copy_config_file(
            yamler,
            path_configs,
            current_deployment_solution,
            solution,
            brightpick_config,
            custom_config,
            dynamic_settings_allowlist,
        )


def _load_dynamic_settings_allowlist(path_configs: PathConfiguration, yamler: YAML):
    allowlist_path = (
        path_configs.repositories.ra_devops
        + "/.ci/scripts/qa-configuration-update/custom-configs/dynamic-settings-allowlist.yaml"
    )
    if not os.path.exists(allowlist_path):
        return None
    return yaml_file_to_object(allowlist_path, yamler)


def _copy_config_file(
    yamler: YAML,
    path_configs: PathConfiguration,
    current_deployment_solution: str,
    solution: str,
    config_file: str,
    custom_filepath: str = None,
    dynamic_settings_allowlist=None,
):
    deployment_config_file_fullpath = current_deployment_solution + config_file
    configurations_fullpath = path_configs.repositories.brightpick_configurations + config_file
    configurations_map = yaml_file_to_object(configurations_fullpath, yamler)
    deployment_map = yaml_file_to_object(deployment_config_file_fullpath, yamler)
    preserved_dynamic_settings_comments: List[str] = []
    if config_file == path_configs.brightpick_configs.brightpick.logic:
        preserved_dynamic_settings_comments = _read_dynamic_settings_comments(
            deployment_config_file_fullpath
        )
    connector_login_credentials_map = {
        "tfco": "thefeed",
        "snmi": "spartannash",
        "mbtr": "mtbiker",
        "vppg": "viapharma",
        "robe": "rohlik",
        "rovi": "rohlik",
        "sctn": "superiorcommunications",
        "gpga": "genuinepartscompany",
    }

    if config_file == path_configs.brightpick_configs.brightpick.logic:
        stringify_int_keys(configurations_map["dynamic_settings"])
        stringify_int_keys(deployment_map["dynamic_settings"])
        merge_dictionaries_drop_dangling(
            configurations_map["dynamic_settings"],
            deployment_map["dynamic_settings"],
            dynamic_settings_allowlist,
        )
        try:
            del configurations_map.ca.items["path_planning"]
        except KeyError:
            pass
    if config_file == path_configs.brightpick_configs.brightpick.connector:
        login_credentials_key = connector_login_credentials_map.get(solution[1:5])
        configurations_map["login_credentials"][login_credentials_key] = ""
        configurations_map["login_credentials"]["janickovic"] = ""
        try:
            if solution[1:7] == "gpga01":
                del configurations_map["wms"]["oauth_settings"]
        except Exception:
            pass
    if config_file == path_configs.brightpick_configs.brightpick.sensors and solution[1:7] == "gpga01":
        del configurations_map["tote_presence_sensors"]

    if custom_filepath is not None:
        custom_map = yaml_file_to_object(custom_filepath, yamler)

        if config_file == path_configs.brightpick_configs.brightpick.logic:
            try:
                del custom_map["debug"]["virtual_runner_type"]
            except Exception:
                pass

        if config_file == path_configs.brightpick_configs.brightpick.connector:
            manifest_obj = yaml_file_to_object(path_configs.repositories.brightpick_configurations + "/manifest", yamler)
            intuition_version = iterate_manifest_app_version(manifest_obj)
            if intuition_version < Version.parse("1.61.2"):
                del custom_map["connector_outbound_requests_logging"]

        if config_file == path_configs.brightpick_configs.web.web_config:
            # gchat_L1_room_url is only present in fulfillment schemas; older
            # dispatch versions reject unknown keys, so skip it unless upstream
            # already lists it. The custom value here is "" — purely a clear.
            if "gchat_L1_room_url" not in configurations_map:
                custom_map.pop("gchat_L1_room_url", None)

        merge_dictionaries(configurations_map, custom_map)
        _carry_comment(deployment_map, configurations_map, "dynamic_settings")
        object_to_yaml_file(configurations_map, deployment_config_file_fullpath, yamler)
        if config_file == path_configs.brightpick_configs.brightpick.logic:
            _restore_dynamic_settings_comments(
                deployment_config_file_fullpath, preserved_dynamic_settings_comments
            )
    else:
        shutil.copy2(configurations_fullpath, deployment_config_file_fullpath)

    if config_file == path_configs.brightpick_configs.brightpick.sensors:
        _clear_sensor_urls_in_file(deployment_config_file_fullpath)


def _clear_sensor_urls_in_file(file_path: str):
    # Clear `url:` values in sensors.yaml, including ones inside YAML comment
    # lines. Upstream sensors.yaml documents production webhook URLs (often
    # for commented-out, not-yet-enabled sensors); these shouldn't end up in
    # the virtual/QA deployment file.
    with open(file_path, "r") as f:
        content = f.read()
    new_content = SENSOR_URL_RE.sub(r'\1""', content)
    if new_content != content:
        with open(file_path, "w") as f:
            f.write(new_content)


def _carry_comment(src: CommentedMap, dst: CommentedMap, key: str):
    if hasattr(src, "ca") and hasattr(dst, "ca"):
        comment = src.ca.items.get(key)
        if comment:
            dst.ca.items[key] = comment


def _read_dynamic_settings_comments(file_path: str) -> List[str]:
    # Snapshot timestamp/version comment lines above `dynamic_settings:` before
    # we overwrite the deployment file. Used to preserve comments set by
    # external tooling (e.g. production_dynamic_settings.py) which ruamel's
    # comment APIs would otherwise drop on dump.
    if not os.path.exists(file_path):
        return []
    with open(file_path, "r") as f:
        lines = f.readlines()
    target_idx = None
    for i, line in enumerate(lines):
        if line.startswith("dynamic_settings:"):
            target_idx = i
            break
    if target_idx is None:
        return []
    comments: List[str] = []
    i = target_idx - 1
    while i >= 0 and DYNAMIC_SETTINGS_COMMENT_RE.match(lines[i].strip()):
        comments.insert(0, lines[i])
        i -= 1
    return comments


def _restore_dynamic_settings_comments(file_path: str, comments: List[str]):
    if not comments:
        return
    with open(file_path, "r") as f:
        lines = f.readlines()
    target_idx = None
    for i, line in enumerate(lines):
        if line.startswith("dynamic_settings:"):
            target_idx = i
            break
    if target_idx is None:
        return
    i = target_idx - 1
    while i >= 0 and DYNAMIC_SETTINGS_COMMENT_RE.match(lines[i].strip()):
        i -= 1
    new_lines = lines[: i + 1]
    if new_lines and new_lines[-1].strip() != "":
        new_lines.append("\n")
    new_lines.extend(comments)
    new_lines.extend(lines[target_idx:])
    with open(file_path, "w") as f:
        f.writelines(new_lines)


def copy_non_customizable_solution_files(
    path_configs: PathConfiguration, yamler: YAML, current_deployment_solution: str, solution: str, is_dispatch: bool
):
    non_customizable_files = [
        path_configs.brightpick_configs.amr.map_yaml,
        path_configs.brightpick_configs.amr.map_pgm,
        path_configs.brightpick_configs.amr.trajectory,
        path_configs.brightpick_configs.amr.warehouse,
        path_configs.brightpick_configs.amr.web_display,
    ]

    manifest_obj = yaml_file_to_object(path_configs.repositories.brightpick_configurations + "/manifest", yamler)
    intuition_version = iterate_manifest_app_version(manifest_obj)
    if intuition_version < Version.parse("1.67.0"):
        non_customizable_files.append(path_configs.brightpick_configs.amr.station_groups)

    if not is_dispatch:
        non_customizable_files.append(path_configs.brightpick_configs.brightpick.notifications)
        non_customizable_files.append(path_configs.brightpick_configs.web.fulfillment_default_json)
    else:
        non_customizable_files.append(path_configs.brightpick_configs.web.dispatch_default_json)

    if solution[1:7] == "sctn01":
        non_customizable_files.remove(path_configs.brightpick_configs.brightpick.notifications)

    for config_file in non_customizable_files:
        shutil.copy2(
            path_configs.repositories.brightpick_configurations + config_file,
            current_deployment_solution + config_file,
        )


def _was_warehouse_and_trajectory_config_changed(
    brightpick_deployment: Repo,
    deployment_fullpath: str,
    solution: str,
    brightpick_configs: BrightpickConfigsPathConfiguration,
) -> Tuple[bool, bool]:
    change = brightpick_deployment.git.diff("--name-only")
    change = change.split()
    warehouse_change = False
    trajectory_change = False
    for config_fullpath in change:
        if config_fullpath.startswith(deployment_fullpath.lstrip("/")):
            config_file = config_fullpath[len(deployment_fullpath.lstrip("/")) :]
            if config_file == solution + brightpick_configs.amr.warehouse:
                warehouse_change = True
            if config_file == solution + brightpick_configs.amr.trajectory:
                trajectory_change = True
    return warehouse_change, trajectory_change


def join_fleet_config(
    path_configs: PathConfiguration,
    yamler: YAML,
    current_deployment_solution: str,
    solution: str,
    is_dispatch: bool,
):
    deployment_fullpath = current_deployment_solution + path_configs.brightpick_configs.brightpick.fleet
    deployment_fleet = yaml_file_to_object(deployment_fullpath, yamler)
    fleet_object = yaml_file_to_object(
        path_configs.repositories.brightpick_configurations + path_configs.brightpick_configs.brightpick.fleet, yamler
    )
    amr_list = list(fleet_object["runners"].keys())
    battery_list = [
        runner["virtual_runner_cfg"]["battery_level"]
        for runner in deployment_fleet["runners"].values()
        if "virtual_runner_cfg" in runner and "battery_level" in runner["virtual_runner_cfg"]
    ]
    if len(amr_list) != len(battery_list):
        battery_list = [random.randint(50, 100) for _ in range(len(amr_list))]

    amr_dict = _create_amr_dict(
        path_configs,
        yamler,
        current_deployment_solution,
        solution,
        is_dispatch,
        amr_list,
        battery_list,
    )
    del fleet_object["runners"]
    del fleet_object["runner_addons"]
    object_to_yaml_file(amr_dict, deployment_fullpath, yamler)
    set_yaml_representer_runner_addon(yamler)
    object_to_yaml_file(ADDON_DICT, deployment_fullpath, yamler, "a")
    fleet_object["common_runner"]["rabbit_fleet_runner_is_disconnected_when_no_message_in_seconds"] = 5
    fleet_object["common_runner"]["rabbit_fleet_runner_broker_url"] = "rabbitmq-broker"
    fleet_object["common_runner"]["battery_discharge_factor"] = 0.0002
    fleet_object["common_runner"]["battery_recharge_factor"] = 0.5
    fleet_object["common_runner"]["obstacle_simulator"] = {
        "obstacle_simulator_time_step_in_seconds": 1.0,
        "enable_collisions": False,
        "enable_ghost_mode": True,
    }
    fleet_object["common_runner"]["loader_offsets"] = {
        "A": 0.303,
        "B": -0.303,
    }
    object_to_yaml_file(fleet_object, deployment_fullpath, yamler, "a")
    set_yaml_representer(yamler)


def _create_amr_dict(
    path_configs: PathConfiguration,
    yamler: YAML,
    current_deployment_solution: str,
    solution: str,
    is_dispatch: bool,
    amr_list: List[str],
    battery_list: List[int],
) -> dict:
    amr_dict = {}
    amr_count = len(amr_list)
    logic_object = yaml_file_to_object(
        path_configs.repositories.brightpick_configurations + path_configs.brightpick_configs.brightpick.logic,
        yamler,
    )
    path_planning_strategy = logic_object["path_planning"]["path_locking_config"]["strategy"]
    warehouse_change, trajectory_change = _was_warehouse_and_trajectory_config_changed(
        Repo(Path(path_configs.repositories.brightpick_deployment)),
        path_configs.brightpick_solutions_folder_postfix,
        solution,
        path_configs.brightpick_configs,
    )
    if trajectory_change or warehouse_change:
        if is_dispatch:
            init_stations = dispatch_init_stations(path_configs, solution, yamler, amr_count, amr_list)
        elif path_planning_strategy == "TWO_PER_AISLE":
            init_stations = two_per_aisle_init_station(
                path_configs, amr_count, path_configs.repositories.brightpick_configurations
            )
        else:
            init_stations = init_station(
                path_configs, yamler, amr_count, path_configs.repositories.brightpick_configurations
            )
    else:
        init_stations = old_init_station(path_configs, yamler, current_deployment_solution, amr_count, amr_list)

    addon_type = "rabbit_double_lift"
    amr_type = "amr"

    for i in range(amr_count):
        tmp_amr_dict = {
            "runners": {
                f"{amr_list[i]}_virtual": {
                    "type": DoubleQuotedScalarString(amr_type),
                    "addons": [DoubleQuotedScalarString(addon_type)],
                    "max_speed": 2.0,
                    "virtual_runner_cfg": {
                        "init_station": init_stations[i],
                        "trajectory_type": DoubleQuotedScalarString("smooth"),
                        "battery_level": battery_list[i],
                    },
                }
            }
        }
        concatenate_dicts(amr_dict, tmp_amr_dict)
    return amr_dict


def copy_runner_configs(path_configs: PathConfiguration, current_deployment_solution: str, use_deployment_source: bool = False):
    runner_configs = [path_configs.runner_configs.obstacle_detector, path_configs.runner_configs.robot_model]
    source_prefix = (
        path_configs.runner_configs.brightpick_deployment_prefix
        if use_deployment_source
        else path_configs.runner_configs.brightpick_configurations_prefix
    )
    for config_file in runner_configs:
        if Path(
            path_configs.repositories.brightpick_configurations
            + source_prefix
            + config_file
        ).exists():
            shutil.copy2(
                path_configs.repositories.brightpick_configurations
                + source_prefix
                + config_file,
                current_deployment_solution + path_configs.runner_configs.brightpick_deployment_prefix + config_file,
            )
        else:
            source_label = "brightpick-deployment" if use_deployment_source else "brightpick-configurations"
            logging.warning(f"Runner config {config_file} is not present in {source_label}")


def copy_manifest(path_configs: PathConfiguration, yamler: YAML, current_deployment_solution: str):
    if os.path.exists(current_deployment_solution + "/manifest"):
        old_object = yaml_file_to_object(current_deployment_solution + "/manifest", yamler)
        old_version = get_version_from_manifest(old_object)
    else:
        old_version = "vXX"
    new_object = yaml_file_to_object(path_configs.repositories.brightpick_configurations + "/manifest", yamler)
    new_version = get_version_from_manifest(new_object)
    shutil.copy2(
        path_configs.repositories.brightpick_configurations + "/manifest",
        current_deployment_solution + "/manifest",
    )
    change = Repo(Path(path_configs.repositories.brightpick_deployment)).git.diff("--name-only")
    if change != "":
        logging.info(f"Manifest was changed [{old_version} -> {new_version}]")
