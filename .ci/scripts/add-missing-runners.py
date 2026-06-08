#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.10"
# dependencies = [
#   "pyyaml",
# ]
# ///
"""
Add missing runners to Prometheus target definitions or nextgen runners.yaml.

Legacy: for each *.yaml file under k8s/definitions/<site>.brightpick.ai/prometheus/runner-targets/,
        appends entries for runners present in inventory but missing from the file.
        Port is extracted from the first existing entry in each file.

Nextgen: adds missing runners to argocd/clusters/prod/<site>.brightpick.ai/runners.yaml.
         IP address is taken from ansible_host in the Ansible inventory.

Usage:
    python add-missing-runners.py legacy <site>
    python add-missing-runners.py nextgen <site>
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


def load_inventory_runners_with_ip(hosts_file: Path) -> dict[str, str]:
    data = yaml.safe_load(hosts_file.read_text())
    hosts = (
        data["all"]["children"]["runners"]["children"]["all_runners_definitions"]["hosts"]
    )
    return {name.lower(): attrs["ansible_host"] for name, attrs in hosts.items()}


def extract_port(target_file: Path) -> str:
    data = yaml.safe_load(target_file.read_text())
    first_target = data[0]["targets"][0]
    return first_target.split(":")[-1]


def load_legacy_instances(target_file: Path) -> set[str]:
    data = yaml.safe_load(target_file.read_text())
    return {entry["labels"]["instance"] for entry in data}


def load_nextgen_instances(runners_file: Path) -> set[str]:
    data = yaml.safe_load(runners_file.read_text())
    return {entry["name"] for entry in data["runners"]}


def add_legacy_runners(target_file: Path, missing: set[str], site: str, dry_run: bool) -> None:
    port = extract_port(target_file)
    lines = []
    for name in sorted(missing):
        lines.append(f"- targets:")
        lines.append(f"    - '{name}.runner.{site}.brightpick.ai:{port}'")
        lines.append(f"  labels:")
        lines.append(f"    instance: {name}")
    if dry_run:
        print(f"  would append to {target_file.name}:\n" + "\n".join(f"    {l}" for l in lines))
    else:
        content = target_file.read_text().rstrip("\n")
        target_file.write_text(content + "\n" + "\n".join(lines) + "\n")


def add_nextgen_runners(runners_file: Path, missing: set[str], runners_with_ip: dict[str, str], dry_run: bool) -> None:
    # preserve ytt comment headers at the top of the file
    raw = runners_file.read_text()
    header_lines = [line for line in raw.splitlines() if line.startswith("#")]
    header = "\n".join(header_lines) + "\n" if header_lines else ""

    data = yaml.safe_load(raw)
    existing_names = {entry["name"] for entry in data["runners"]}

    new_entries = [{"name": name, "ip_address": runners_with_ip[name]} for name in sorted(missing) if name not in existing_names]

    if dry_run:
        print(f"  would append to runners.yaml:")
        for entry in new_entries:
            print(f"    - name: {entry['name']}")
            print(f"      ip_address: {entry['ip_address']}")
        return

    for entry in new_entries:
        data["runners"].append(entry)

    runners_file.write_text(
        header + yaml.dump(data, default_flow_style=False, allow_unicode=True)
    )


def run_legacy(repo_root: Path, site: str, dry_run: bool = False) -> None:
    hosts_file = repo_root / "ansible" / "inventory" / f"{site}.brightpick.ai" / "hosts.yml"
    targets_dir = repo_root / "k8s" / "definitions" / f"{site}.brightpick.ai" / "prometheus" / "runner-targets"

    if not hosts_file.exists():
        print(f"ERROR: inventory not found: {hosts_file}")
        sys.exit(1)
    if not targets_dir.exists():
        print(f"ERROR: runner-targets directory not found: {targets_dir}")
        sys.exit(1)

    inventory = load_inventory_runners(hosts_file)

    for target_file in sorted(targets_dir.glob("*.yaml")):
        existing = load_legacy_instances(target_file)
        missing = inventory - existing
        if missing:
            print(f"{target_file.name}: missing {sorted(missing)}")
            add_legacy_runners(target_file, missing, site, dry_run)
            if not dry_run:
                print(f"  added {len(missing)} runner(s)")
        else:
            print(f"OK: {target_file.name} already complete")


def run_nextgen(repo_root: Path, site: str, dry_run: bool = False) -> None:
    hosts_file = repo_root / "ansible" / "inventory" / f"{site}.brightpick.ai" / "hosts.yml"
    runners_file = repo_root / "argocd" / "clusters" / "prod" / f"{site}.brightpick.ai" / "runners.yaml"

    if not hosts_file.exists():
        print(f"ERROR: inventory not found: {hosts_file}")
        sys.exit(1)
    if not runners_file.exists():
        print(f"ERROR: runners.yaml not found: {runners_file}")
        sys.exit(1)

    runners_with_ip = load_inventory_runners_with_ip(hosts_file)
    inventory = set(runners_with_ip.keys())
    existing = load_nextgen_instances(runners_file)
    missing = inventory - existing

    if missing:
        print(f"runners.yaml: missing {sorted(missing)}")
        add_nextgen_runners(runners_file, missing, runners_with_ip, dry_run)
        if not dry_run:
            print(f"  added {len(missing)} runner(s)")
    else:
        print(f"OK: runners.yaml already complete")


def main() -> None:
    args = sys.argv[1:]
    dry_run = "--dry-run" in args
    args = [a for a in args if a != "--dry-run"]

    if len(args) != 2:
        print(f"Usage: {sys.argv[0]} <legacy|nextgen> <site> [--dry-run]")
        print(f"  site: cluster name without domain, e.g. vppg01, tfco02")
        sys.exit(1)

    mode, site = args[0], args[1]
    repo_root = Path(__file__).parent.parent.parent

    if dry_run:
        print("DRY RUN — no files will be modified\n")

    if mode == "legacy":
        run_legacy(repo_root, site, dry_run)
    elif mode == "nextgen":
        run_nextgen(repo_root, site, dry_run)
    else:
        print(f"ERROR: unknown mode '{mode}', must be 'legacy' or 'nextgen'")
        sys.exit(1)


if __name__ == "__main__":
    main()
