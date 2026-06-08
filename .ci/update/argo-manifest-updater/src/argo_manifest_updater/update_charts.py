#!/usr/bin/env python3

import functools
import itertools
import json
import logging.config
import argparse
import logging
import os
import re
import subprocess
import yaml
import pathlib
from packaging.version import parse
from urllib.parse import urlparse

logging.basicConfig(level=logging.WARNING)


def update_helm():
    subprocess.run(["helm", "repo", "update"],).check_returncode()


@functools.cache
def get_current_chart_version(chart: str, repository: str):
    output = subprocess.run(["helm", "repo", "list", "--output", "json"], capture_output=True, text=True)
    output.check_returncode()

    if not repository in (i["url"] for i in json.loads(output.stdout)):
        try:
            helm_repo_add = subprocess.run(["helm", "repo", "add", f"{urlparse(repository).netloc}", repository])
            helm_repo_add.check_returncode()
        except Exception as e:
            logging.fatal(f"Failed to update helm repo: {e}")
            raise e

    charts = subprocess.run(["helm", "search", "repo", f"{chart}", "--output", "json"], capture_output=True, text=True)
    charts.check_returncode()

    return str([item["version"] for item in json.loads(charts.stdout) if item["name"] == f"{urlparse(repository).netloc}/{chart}"][0])


def str_presenter(dumper, data):
    """configures yaml for dumping multiline strings
    Ref: https://stackoverflow.com/questions/8640959/how-can-i-control-what-scalar-form-pyyaml-uses-for-my-data"""
    if data.count('\n') > 0:  # check for multiline string
        return dumper.represent_scalar('tag:yaml.org,2002:str', data, style='|')
    return dumper.represent_scalar('tag:yaml.org,2002:str', data)


yaml.add_representer(str, str_presenter)


def get_args():
    arguments = argparse.ArgumentParser()

    arguments.add_argument(
        '-r',
        '--resources-path',
        required=True,
        nargs='+',
        type=pathlib.Path,
        dest='resources_path',
        help='Path to where the ArgoCD resources are localized'
    )

    arguments.add_argument(
        '-i',
        '--ignore',
        required=False,
        type=str,
        default="^$",
        dest='ignore_pattern',
        help='Regular expression pattern of files and directories to ignore'
    )

    return arguments.parse_args()


def is_argocd_app_manifest(data: dict):
    return data["apiVersion"].startswith("argoproj.io/") and data["kind"] == "Application"


def is_kustomize_manifest(data: dict):
    return data["kind"] == "Kustomization"


def looks_like_yaml(file: str):
    return file.endswith(".yaml") or file.endswith(".yml")


def main():
    args = get_args()

    update_helm()

    ignore_pattern = re.compile(args.ignore_pattern)

    for root, _, files in itertools.chain(*[os.walk(x) for x in args.resources_path]):
        for file in (f for f in files if looks_like_yaml(f) and not ignore_pattern.match(f)):
            file_path = os.path.join(root, file)

            logging.debug(f"Processing file: {file_path}")

            changed = dict()
            try:
                with open(file_path, "r") as f:
                    data = yaml.safe_load(f)

                    if is_argocd_app_manifest(data):
                        try:
                            version = get_current_chart_version(data["spec"]["source"]["chart"], data["spec"]["source"]["repoURL"])

                            if parse(data["spec"]["source"]["targetRevision"]) < parse(version):
                                data["spec"]["source"]["targetRevision"] = version
                                changed[file_path] = data
                        except Exception as e:
                            logging.debug(f"Encountered non-supported format: {e}")

                    if is_kustomize_manifest(data):
                        if "helmCharts" in data:
                            for i in range(len(data["helmCharts"])):
                                try:
                                    # logging.error(f'here {data["helmCharts"][i]["name"]}')
                                    version = get_current_chart_version(data["helmCharts"][i]["name"], data["helmCharts"][i]["repo"])

                                    if parse(data["helmCharts"][i]["version"]) < parse(version):
                                        data["helmCharts"][i]["version"] = version
                                        changed[file_path] = data
                                except Exception as e:
                                    logging.debug(f"Encountered non-supported format: {e}")

                for file, content in changed.items():
                    with open(file_path, "w") as f:
                        yaml.dump(content, f)
            except Exception as e:
                logging.debug(f"Ingoring a failure to process a file {file_path}: {str(e)}")

    exit(0)


if '__main__' == __name__:
    main()
