#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.10"
# dependencies = [
#   "pyyaml",
# ]
# ///
"""
Validate that runner target definitions match the inventory source of truth.

Legacy clusters: checks all *.yaml files under
  k8s/definitions/<site>.brightpick.ai/prometheus/runner-targets/
  against all_runners_definitions.hosts in the Ansible inventory.

Nextgen clusters: checks
  argocd/clusters/prod/<site>.brightpick.ai/runners.yaml
  against all_runners_definitions.hosts in the Ansible inventory.

Usage:
    python check-runner-targets.py legacy <site>
    python check-runner-targets.py nextgen <site>
"""

import sys
import yaml
from pathlib import Path


def load_inventory_runners(hosts_file: Path) -> set[str]:
    data = yaml.safe_load(hosts_file.read_text())
    hosts = (
        data["all"]["children"]["runners"]["children"]["all_runners_definitions"]["hosts"]
    )
    return {name.lower() for name in hosts}


def load_legacy_targets(target_file: Path) -> set[str]:
    data = yaml.safe_load(target_file.read_text())
    return {entry["labels"]["instance"] for entry in data}


def load_nextgen_targets(runners_file: Path) -> set[str]:
    data = yaml.safe_load(runners_file.read_text())
    return {entry["name"] for entry in data["runners"]}


def check(inventory: set[str], targets: set[str], label: str) -> list[str]:
    errors = []
    missing = inventory - targets
    extra = targets - inventory
    if missing:
        errors.append(f"{label}: in inventory but missing from targets: {sorted(missing)}")
    if extra:
        errors.append(f"{label}: in targets but not in inventory: {sorted(extra)}")
    return errors


def run_legacy(repo_root: Path, site: str) -> list[str]:
    hosts_file = repo_root / "ansible" / "inventory" / f"{site}.brightpick.ai" / "hosts.yml"
    targets_dir = repo_root / "k8s" / "definitions" / f"{site}.brightpick.ai" / "prometheus" / "runner-targets"

    if not hosts_file.exists():
        return [f"inventory not found: {hosts_file}"]
    if not targets_dir.exists():
        return [f"runner-targets directory not found: {targets_dir}"]

    inventory = load_inventory_runners(hosts_file)
    errors = []
    for target_file in sorted(targets_dir.glob("*.yaml")):
        targets = load_legacy_targets(target_file)
        errors += check(inventory, targets, target_file.name)
    return errors


def run_nextgen(repo_root: Path, site: str) -> list[str]:
    hosts_file = repo_root / "ansible" / "inventory" / f"{site}.brightpick.ai" / "hosts.yml"
    runners_file = repo_root / "argocd" / "clusters" / "prod" / f"{site}.brightpick.ai" / "runners.yaml"

    if not hosts_file.exists():
        return [f"inventory not found: {hosts_file}"]
    if not runners_file.exists():
        return [f"runners.yaml not found: {runners_file}"]

    inventory = load_inventory_runners(hosts_file)
    targets = load_nextgen_targets(runners_file)
    return check(inventory, targets, "runners.yaml")


def main() -> None:
    if len(sys.argv) != 3:
        print(f"Usage: {sys.argv[0]} <legacy|nextgen> <site>")
        print(f"  site: cluster name without domain, e.g. vppg01, tfco02")
        sys.exit(1)

    mode, site = sys.argv[1], sys.argv[2]
    repo_root = Path(__file__).parent.parent.parent

    if mode == "legacy":
        errors = run_legacy(repo_root, site)
    elif mode == "nextgen":
        errors = run_nextgen(repo_root, site)
    else:
        print(f"ERROR: unknown mode '{mode}', must be 'legacy' or 'nextgen'")
        sys.exit(1)

    if errors:
        for e in errors:
            print(f"ERROR: {e}")
        sys.exit(1)

    print(f"OK: runner targets match inventory for {site} ({mode})")


if __name__ == "__main__":
    main()
