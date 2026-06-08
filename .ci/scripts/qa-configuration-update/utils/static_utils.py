from pathlib import Path
from ruamel.yaml import YAML, CommentedMap, CommentedSeq


def stringify_int_keys(obj):
    # Rename int dict keys to their string form recursively. JSON keys are
    # always strings, but YAML lets keys be ints; unifying to strings keeps
    # the JSON-sourced and YAML-sourced halves of dynamic_settings from
    # producing duplicate entries (e.g. `0: 2` next to `'0': 4`).
    if isinstance(obj, CommentedMap):
        for old_key in [k for k in list(obj.keys()) if isinstance(k, int) and not isinstance(k, bool)]:
            new_key = str(old_key)
            if new_key not in obj:
                obj[new_key] = obj[old_key]
            del obj[old_key]
        for key in list(obj.keys()):
            stringify_int_keys(obj[key])
    elif isinstance(obj, dict):
        for old_key in [k for k in list(obj.keys()) if isinstance(k, int) and not isinstance(k, bool)]:
            new_key = str(old_key)
            if new_key not in obj:
                obj[new_key] = obj[old_key]
            del obj[old_key]
        for value in obj.values():
            stringify_int_keys(value)
    elif isinstance(obj, (list, CommentedSeq)):
        for item in obj:
            stringify_int_keys(item)


def concatenate_dicts(dict1: dict, dict2: dict):
    for key, value in dict2.items():
        if key in dict1 and isinstance(dict1[key], dict) and isinstance(value, dict):
            concatenate_dicts(dict1[key], value)
        else:
            dict1[key] = value


def yaml_file_to_object(file_path: str, yaml: YAML) -> CommentedMap:
    path_object = Path(file_path)
    return yaml.load(path_object)


def object_to_yaml_file(obj: dict, file_path: str, yaml: YAML, write_type: str = "w"):
    path_object = Path(file_path)
    with path_object.open(write_type) as output_file:
        yaml.dump(obj, output_file)


def merge_dictionaries(map1: CommentedMap, map2: CommentedMap):
    for key, val2 in map2.items():
        if key not in map1:
            map1[key] = val2
        elif key == "tote_queue_size_to_runner_queue_size_for_auto_adjust":
            map1[key] = val2
        else:
            val1 = map1[key]
            if isinstance(val1, CommentedMap) and isinstance(val2, CommentedMap):
                merge_dictionaries(val1, val2)
            else:
                map1[key] = val2


def merge_dictionaries_drop_dangling(map1: CommentedMap, map2: CommentedMap, allowlist=None):
    # Overlay map2 onto map1. Keys in map2 are kept only if they exist in map1
    # OR if their corresponding key-path is listed in `allowlist`. The allowlist
    # mirrors the nested structure of the data: a key's presence (any value)
    # means "preserve this key at this level"; a nested map under the key
    # filters which children are preserved one level deeper; a null/empty leaf
    # means "preserve the whole subtree under this key without further
    # filtering". Used so dynamic_settings keys upstream chose not to list
    # (e.g. production-only fields) can still be retained explicitly.
    allow_is_map = isinstance(allowlist, (CommentedMap, dict))
    for key in list(map2.keys()):
        val2 = map2[key]
        in_map1 = key in map1
        in_allow = allow_is_map and key in allowlist
        if not in_map1 and not in_allow:
            continue
        if not in_map1:
            map1[key] = val2
            continue
        if key == "tote_queue_size_to_runner_queue_size_for_auto_adjust":
            map1[key] = val2
            continue
        val1 = map1[key]
        if isinstance(val1, CommentedMap) and isinstance(val2, CommentedMap):
            sub_allow = allowlist[key] if in_allow else None
            if in_allow and not isinstance(sub_allow, (CommentedMap, dict)):
                # Leaf marker under an in-allowlist key: preserve the whole
                # deployment subtree as-is (skip further drop-dangling filtering).
                map1[key] = val2
            else:
                merge_dictionaries_drop_dangling(val1, val2, sub_allow)
        else:
            map1[key] = val2
