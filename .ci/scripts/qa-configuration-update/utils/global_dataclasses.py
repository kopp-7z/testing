from dataclasses import dataclass


@dataclass
class WebConfigs:
    web_config: str
    users: str
    settings: str
    fulfillment_default_json: str
    dispatch_default_json: str


@dataclass
class AmrConfigs:
    map_yaml: str
    map_pgm: str
    trajectory: str
    station_groups: str
    warehouse: str
    web_display: str


@dataclass
class BrightpickConfigs:
    fleet: str
    logic: str
    connector: str
    notifications: str
    sensors: str


@dataclass
class BrightpickConfigsPathConfiguration:
    brightpick: BrightpickConfigs
    amr: AmrConfigs
    web: WebConfigs


@dataclass
class RunnerConfigsPathConfiguration:
    brightpick_deployment_prefix: str
    brightpick_configurations_prefix: str
    obstacle_detector: str
    robot_model: str


@dataclass
class RepositoryPathConfiguration:
    brightpick_deployment: str
    brightpick_configurations: str
    ra_devops: str


@dataclass
class PathConfiguration:
    brightpick_configs: BrightpickConfigsPathConfiguration
    repositories: RepositoryPathConfiguration
    runner_configs: RunnerConfigsPathConfiguration
    brightpick_solutions_folder_postfix: str


@dataclass
class SolutionParams:
    brightpick_configurations_tag: str
    solution: str
    is_dispatch: bool
