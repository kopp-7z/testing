from typing import List, Set, Optional
from dataclasses import dataclass, field
import logging.config
import yaml
from dataclasses_json import dataclass_json, Undefined, DataClassJsonMixin

logger = logging.getLogger(__name__)


# usage example: config = WarehouseConfig.load_config(file_path)


@dataclass_json(undefined=Undefined.EXCLUDE)
@dataclass
class TotePosition(DataClassJsonMixin):
    height: int = 0
    priority: int = 0
    name: str = ""
    code: str = ""
    id: int = 0
    original_id: str = ""
    position: List[float] = field(default_factory=list)
    vis_position: List[float] = field(default_factory=list)
    column_id: int = 0
    rotation: float = 0.0
    stations: List[int] = field(default_factory=list)


@dataclass_json(undefined=Undefined.EXCLUDE)
@dataclass
class StationGroup(DataClassJsonMixin):
    id: str = ""
    type: str = ""
    station_ids: List[int] = field(default_factory=list)


@dataclass_json(undefined=Undefined.EXCLUDE)
@dataclass
class Rack(DataClassJsonMixin):
    id: int = 0
    name: str = ""
    tote_positions: List[TotePosition] = field(default_factory=list)


@dataclass_json(undefined=Undefined.EXCLUDE)
@dataclass
class StorageSector(DataClassJsonMixin):
    name: str = ""
    id: int = 0
    stations: List[int] = field(default_factory=list)
    racks: List[Rack] = field(default_factory=list)


@dataclass_json(undefined=Undefined.EXCLUDE)
@dataclass
class Column(DataClassJsonMixin):
    id: int = 0
    capacity: int = 0
    name: Optional[str] = None
    tote_positions: List[TotePosition] = field(default_factory=list)


@dataclass_json(undefined=Undefined.EXCLUDE)
@dataclass
class Exit(DataClassJsonMixin):
    id: int = 0
    name: Optional[str] = None
    orientation: float = 0.0
    tote_position: Optional[TotePosition] = None
    secondary_tote_positions: List[Optional[TotePosition]] = None


@dataclass_json(undefined=Undefined.EXCLUDE)
@dataclass
class ToteCategory(DataClassJsonMixin):
    id: int = 0
    original_id: str = ""
    type: str = ""
    name: Optional[str] = None
    exits: Optional[List[Exit]] = field(default_factory=list)
    columns: Optional[List[Column]] = field(default_factory=list)

    def get_waypoint_ids(self) -> Set[int]:
        unique_stations = set()
        for column in self.columns:
            for tote_position in column.tote_positions:
                unique_stations.update(tote_position.stations)
        return unique_stations

    def contains_waypoint_id(self, wp_id: int) -> bool:
        waypoint_ids = self.get_waypoint_ids()
        return wp_id in waypoint_ids


@dataclass_json(undefined=Undefined.EXCLUDE)
@dataclass
class Picker(DataClassJsonMixin):
    type: str = ""
    priority: int = 0
    id: str = ""
    original_id: str = ""
    position: List[float] = field(default_factory=list)
    stations: List[int] = field(default_factory=list)
    picking_time: float = 0.0
    backup_only: bool = False


@dataclass_json(undefined=Undefined.EXCLUDE)
@dataclass
class DiverterPort(DataClassJsonMixin):
    wms_port_name: str = ""
    tote_position_id: int = 0


@dataclass_json(undefined=Undefined.EXCLUDE)
@dataclass
class DiverterExit(DataClassJsonMixin):
    wms_exit_name: str = ""
    input_device_exit_id: int = 0
    ports: List[DiverterPort] = field(default_factory=list)


@dataclass_json(undefined=Undefined.EXCLUDE)
@dataclass
class Diverter(DataClassJsonMixin):
    id: int
    original_id: str = ""
    wms_diverter_name: str = ""
    position: List[float] = field(default_factory=list)
    vis_position: List[float] = field(default_factory=list)
    queue_capacity: int = 0
    exits: List[DiverterExit] = field(default_factory=list)
    picking_time: float = 0.0
    backup_only: bool = False


@dataclass_json(undefined=Undefined.EXCLUDE)
@dataclass
class HeightsTotePosition:
    heights: List[int] = field(default_factory=list)
    name: str = ""
    code: str = ""
    id: int = 0
    position: List[float] = field(default_factory=list)
    rotation: float = 0.0
    stations: List[int] = field(default_factory=list)


@dataclass_json(undefined=Undefined.EXCLUDE)
@dataclass
class WarehouseConfig(DataClassJsonMixin):
    station_groups: List[StationGroup] = field(default_factory=list)
    storage_sectors: List[StorageSector] = field(default_factory=list)
    order_tote_inputs: List[ToteCategory] = field(default_factory=list)
    order_tote_outputs: List[ToteCategory] = field(default_factory=list)
    storage_tote_inputs: List[ToteCategory] = field(default_factory=list)
    storage_tote_outputs: List[ToteCategory] = field(default_factory=list)
    pickers: List[Picker] = field(default_factory=list)
    diverters: List[Diverter] = field(default_factory=list)

    @classmethod
    def load_config(cls, file_path):
        logger.info("Parsing warehouse into cfg_dataclasses...")
        with open(file_path, "r") as stream:
            root = yaml.load(stream, Loader=yaml.CLoader)
        config = cls.schema().load(root)
        logger.info("Warehouse successfully parsed.")
        return config
