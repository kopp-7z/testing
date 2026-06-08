from ruamel.yaml import YAML
from ruamel.yaml.scalarfloat import ScalarFloat


class StableFloatRepresenter:
    # ruamel's ScalarFloat round-trips lose 1 ulp near the float64 precision
    # boundary (e.g. 9.223372036854776e+18 -> 9.223372036854775e+18 -> ...),
    # so re-runs of Fetcher kept drifting the
    # automatic_max_collect_jobs_per_sku_linear_coefficients sentinel value.
    # Re-emit via Python's repr(float(...)) which is the shortest stable form.
    def __call__(self, repr1, data):
        return repr1.represent_scalar("tag:yaml.org,2002:float", repr(float(data)))


class NullRepresenter:
    def __call__(self, repr1, data):
        ret_val = repr1.represent_scalar("tag:yaml.org,2002:null", "null")
        return ret_val


class SeqRepresenter:
    def __call__(self, repr1, data):
        ret_val = repr1.represent_sequence("tag:yaml.org,2002:seq", data, flow_style=True)
        return ret_val


class NoRepresenter:
    def __call__(self, repr1, data):
        ret_val = repr1.represent_sequence("tag:yaml.org,2002:seq", data, flow_style=False)
        return ret_val


def set_yaml_representer(yaml: YAML) -> YAML:
    yaml.representer.add_representer(type(None), NullRepresenter())
    yaml.representer.add_representer(list, SeqRepresenter())
    yaml.representer.add_representer(ScalarFloat, StableFloatRepresenter())
    yaml.boolean_representation = ["false", "true"]
    yaml.indent(mapping=2, sequence=4, offset=2)
    yaml.preserve_quotes = True
    yaml.explicit_start = False
    yaml.width = 250
    return yaml


def set_yaml_representer_runner_addon(yaml: YAML) -> YAML:
    yaml.representer.add_representer(list, NoRepresenter())
    yaml.explicit_start = False
    return yaml
