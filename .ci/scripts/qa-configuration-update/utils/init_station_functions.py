import random

from typing import List
from ruamel.yaml import YAML
from .static_utils import yaml_file_to_object
from .warehouse_parser import WarehouseConfig
from .global_dataclasses import PathConfiguration


def init_station(path_configs: PathConfiguration, yamler: YAML, count: int, configurations_folder: str) -> List[int]:
    trajectory_filepath = configurations_folder + path_configs.brightpick_configs.amr.trajectory
    trajectory_object = yaml_file_to_object(trajectory_filepath, yamler)
    data = trajectory_object["name"]["data"]
    valid_stations = []
    for i in data:
        if i[0] == "W":
            valid_stations.append(int(i[1:]))
    stations = random.sample(valid_stations, count)
    return stations


def old_init_station(
    path_configs: PathConfiguration, yamler: YAML, current_deployment_solution: str, count: int, amr_list: List[str]
) -> List[int]:
    fleet_filepath = current_deployment_solution + path_configs.brightpick_configs.brightpick.fleet
    fleet_object = yaml_file_to_object(fleet_filepath, yamler)
    valid_stations = []
    stations = []
    trajectory_filepath = (
        path_configs.repositories.brightpick_configurations + path_configs.brightpick_configs.amr.trajectory
    )
    trajectory_object = yaml_file_to_object(trajectory_filepath, yamler)
    data = trajectory_object["name"]["data"]
    for i in data:
        if i[0] == "W":
            valid_stations.append(int(i[1:]))
    for i in range(count):
        try:
            stations.append(fleet_object["runners"][f"{amr_list[i]}_virtual"]["virtual_runner_cfg"]["init_station"])
        except KeyError:
            stations.append(random.choice(valid_stations))
    return stations


def two_per_aisle_init_station(path_configs: PathConfiguration, count: int, configurations_folder: str) -> List[int]:
    warehouse_filepath = configurations_folder + path_configs.brightpick_configs.amr.warehouse
    warehouse = WarehouseConfig.load_config(warehouse_filepath)

    two_per_aisle_ids = []
    for station_group in warehouse.station_groups:
        if station_group.type == "AISLE" and len(station_group.station_ids) >= 2:
            chosen_ids = random.sample(station_group.station_ids, 1)
            two_per_aisle_ids.extend(chosen_ids)
    num_of_runners_spawned_on_mnt = count - len(two_per_aisle_ids)
    if num_of_runners_spawned_on_mnt > 0:
        counter = 0
        for station_group in warehouse.station_groups:
            if station_group.type == "MAINTENANCE":
                two_per_aisle_ids.extend(station_group.station_ids)
                counter += 1
            if counter >= num_of_runners_spawned_on_mnt:
                break
    stations = random.sample(two_per_aisle_ids, count)
    return stations


def dispatch_init_stations(
    path_configs: PathConfiguration, solution: str, yamler: YAML, count: int, amr_list: list
) -> List[int]:
    trajectory_filepath = (
        path_configs.repositories.brightpick_configurations + path_configs.brightpick_configs.amr.trajectory
    )
    trajectory_object = yaml_file_to_object(trajectory_filepath, yamler)
    logic_object = yaml_file_to_object(
        path_configs.repositories.brightpick_deployment
        + path_configs.brightpick_solutions_folder_postfix
        + solution
        + path_configs.brightpick_configs.brightpick.logic,
        yamler,
    )
    warehouse_filepath = (
        path_configs.repositories.brightpick_configurations + path_configs.brightpick_configs.amr.warehouse
    )
    warehouse_object = yaml_file_to_object(warehouse_filepath, yamler)
    data = trajectory_object["name"]["data"]
    station_groups = warehouse_object["station_groups"]
    runners_designation = logic_object["dynamic_settings"]["runner_job_provider_settings"]["runners_designation"]
    stations = [0] * count
    station_ids = []
    valid_stations = []
    used_zones = []
    for i in data:
        if i[0] == "W":
            valid_stations.append(int(i[1:]))

    amr_zones_dict = {}
    for i in range(count):
        try:
            amr_zones_dict[amr_list[i]] = {
                "id": i,
                "station_groups": runners_designation[amr_list[i]]["station_groups"],
            }
        except KeyError:
            amr_zones_dict[amr_list[i]] = {"id": i, "station_groups": ["OutputRacks"]}
    amr_zones_dict = dict(sorted(amr_zones_dict.items(), key=lambda item: len(item[1]["station_groups"])))

    for amr in amr_zones_dict:
        available_zones = [zone for zone in amr_zones_dict[amr]["station_groups"] if zone not in used_zones]
        if available_zones:
            selected_zone = random.choice(available_zones)
        else:
            if len(amr_zones_dict[amr]["station_groups"]) == 0:
                stations[amr_zones_dict[amr]["id"]] = random.choice(valid_stations)
                continue
            else:
                selected_zone = random.choice(amr_zones_dict[amr]["station_groups"])
        for group in station_groups:
            if group["id"] == selected_zone:
                station_ids = group["station_ids"]
                break
        stations[amr_zones_dict[amr]["id"]] = random.choice(station_ids)
        if selected_zone != "OutputRacks":
            used_zones.append(selected_zone)
    return stations
