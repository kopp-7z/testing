#!/usr/bin/env python3
"""
Pre-commit hook: regenerate the "Detailed table of sync-waves" section
in argocd/base/_ytt_lib/apps/README.md from sync-waves.yaml.

All mappings are derived dynamically from the template files — no hardcoded
file map needed. Adding a new app only requires an entry in sync-waves.yaml.
"""

import glob
import os
import re
import sys

import yaml

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
APPS_DIR = os.path.join(REPO_ROOT, "argocd", "base", "_ytt_lib", "apps")
SYNC_WAVES_FILE = os.path.join(APPS_DIR, "sync-waves.yaml")
README_FILE = os.path.join(APPS_DIR, "README.md")

# Files that are not app templates
EXCLUDED_FILES = {"_helpers.lib.yaml", "defaults.yaml", "values-schema.yaml", "sync-waves.yaml"}

# Regex: variable assignment like  `values = data.values.X.Y`  or  `cfg = data.values.X.Y`
RE_VAR_ASSIGN = re.compile(r"#@\s*(\w+)\s*=\s*data\.values\.([\w.]+)")
# Regex: direct data.values reference in sync-wave annotation
RE_DIRECT_REF = re.compile(r"data\.values\.([\w.]+)\.((?:\w+_)?sync_wave)")
# Regex: variable-based sync-wave reference like `values.sync_wave` or `cfg.extensions_sync_wave`
RE_VAR_REF = re.compile(r"#@\s*(\w+)\.((?:\w+_)?sync_wave)")


def load_sync_waves():
    """Parse sync-waves.yaml (strip ytt directives) and return nested dict."""
    with open(SYNC_WAVES_FILE) as f:
        lines = [line for line in f if not line.lstrip().startswith("#@")]
    data = yaml.safe_load("\n".join(lines))
    return data or {}


def lookup_wave(sync_data, path, field):
    """Look up a sync wave value by dotted path and field name."""
    node = sync_data
    for part in path.split("."):
        if not isinstance(node, dict) or part not in node:
            return None
        node = node[part]
    if isinstance(node, dict) and field in node:
        return str(node[field])
    if isinstance(node, str) and field == "sync_wave":
        return node
    return None


def scan_templates():
    """Scan app template files and extract (rel_path, app_name, data_path, field)."""
    results = []
    patterns = [
        os.path.join(APPS_DIR, "**", "*.yaml"),
        os.path.join(APPS_DIR, "**", "*.yml"),
    ]
    for pattern in patterns:
        for filepath in glob.glob(pattern, recursive=True):
            rel = os.path.relpath(filepath, APPS_DIR)

            # Skip non-template files
            if os.path.basename(filepath) in EXCLUDED_FILES:
                continue
            if os.path.basename(filepath) == "README.md":
                continue
            # Skip files inside nested _ytt_lib dirs (value libraries, not templates)
            if "/_ytt_lib/" in rel or rel.startswith("_ytt_lib/"):
                continue

            with open(filepath) as f:
                content = f.read()

            # Must have a sync-wave annotation
            if "sync_wave" not in content:
                continue

            # Build map of variable names → data paths
            var_paths = {}
            for m in RE_VAR_ASSIGN.finditer(content):
                var_name, data_path = m.group(1), m.group(2)
                var_paths[var_name] = data_path

            # Find sync-wave references — could be multiple per file
            # (e.g., awx.yml has sync_wave, awx-objects.yml has objects_sync_wave)
            found = set()

            # Check for direct data.values.X.Y.sync_wave references
            for m in RE_DIRECT_REF.finditer(content):
                data_path, field = m.group(1), m.group(2)
                found.add((data_path, field))

            # Check for variable-based references like values.sync_wave
            for m in RE_VAR_REF.finditer(content):
                var_name, field = m.group(1), m.group(2)
                if var_name in var_paths:
                    found.add((var_paths[var_name], field))

            app_name = os.path.splitext(os.path.basename(filepath))[0]

            for data_path, field in found:
                results.append((rel, app_name, data_path, field))

    return results


def generate_table(sync_data, templates):
    """Generate the markdown table sorted by (wave, file)."""
    rows = []
    for rel_path, app_name, data_path, field in templates:
        wave = lookup_wave(sync_data, data_path, field)
        if wave is None:
            print(
                f"Warning: no sync wave for {rel_path} "
                f"(path={data_path}, field={field})",
                file=sys.stderr,
            )
            continue
        wave_int = int(wave)
        rows.append((wave_int, rel_path, app_name, wave))

    rows.sort(key=lambda r: (r[0], r[1]))

    if not rows:
        print("Error: no rows generated", file=sys.stderr)
        sys.exit(1)

    # Column widths
    file_col_w = max(len(f"[{r[1]}](./{r[1]})") for r in rows)
    app_col_w = max(len(r[2]) for r in rows)
    wave_col_w = max(len(r[3]) for r in rows)
    file_col_w = max(file_col_w, len("File"))
    app_col_w = max(app_col_w, len("Application"))
    wave_col_w = max(wave_col_w, len("Sync-wave"))

    lines = []
    lines.append(f"| {'File':<{file_col_w}} | {'Application':<{app_col_w}} | {'Sync-wave':<{wave_col_w}} |")
    lines.append(f"| {'-' * file_col_w} | {'-' * app_col_w} | {'-' * wave_col_w} |")

    for _, file_path, app_name, wave in rows:
        link = f"[{file_path}](./{file_path})"
        lines.append(f"| {link:<{file_col_w}} | {app_name:<{app_col_w}} | {wave:<{wave_col_w}} |")

    return "\n".join(lines)


def update_readme(table_text):
    """Replace the detailed sync-waves table in README.md."""
    with open(README_FILE) as f:
        content = f.read()

    marker = "### Detailed table of sync-waves:"
    idx = content.find(marker)
    if idx == -1:
        print("Error: could not find '### Detailed table of sync-waves:' in README.md", file=sys.stderr)
        sys.exit(1)

    new_content = content[: idx + len(marker)] + "\n" + table_text + "\n"

    if new_content == content:
        return False

    with open(README_FILE, "w") as f:
        f.write(new_content)
    return True


def run_tests():
    """Simple self-tests for the helper functions. Run with --test."""
    failures = []

    def check(name, got, expected):
        if got != expected:
            failures.append(f"  FAIL {name}: got {got!r}, expected {expected!r}")
        else:
            print(f"  ok   {name}")

    # lookup_wave — happy path
    data = {"infra_core": {"reflector": {"sync_wave": "10"}}, "brightpick": {"sync_wave": "102"}}
    check("lookup nested sync_wave", lookup_wave(data, "infra_core.reflector", "sync_wave"), "10")
    check("lookup top-level string value", lookup_wave(data, "brightpick", "sync_wave"), "102")

    # lookup_wave — compound field (objects_sync_wave)
    data2 = {"tools": {"awx": {"sync_wave": "110", "objects_sync_wave": "111"}}}
    check("lookup objects_sync_wave", lookup_wave(data2, "tools.awx", "objects_sync_wave"), "111")

    # lookup_wave — missing key returns None
    check("lookup missing path", lookup_wave(data, "tools.missing", "sync_wave"), None)
    check("lookup missing field", lookup_wave(data, "infra_core.reflector", "objects_sync_wave"), None)

    # RE_VAR_ASSIGN
    line = "#@ values = data.values.infra_core.reflector"
    m = RE_VAR_ASSIGN.search(line)
    check("RE_VAR_ASSIGN var name", m and m.group(1), "values")
    check("RE_VAR_ASSIGN path", m and m.group(2), "infra_core.reflector")

    # RE_DIRECT_REF
    line2 = "argocd.argoproj.io/sync-wave: #@ data.values.infra_core.dex_config.sync_wave"
    m2 = RE_DIRECT_REF.search(line2)
    check("RE_DIRECT_REF path", m2 and m2.group(1), "infra_core.dex_config")
    check("RE_DIRECT_REF field", m2 and m2.group(2), "sync_wave")

    # RE_VAR_REF
    line3 = "argocd.argoproj.io/sync-wave: #@ values.objects_sync_wave"
    m3 = RE_VAR_REF.search(line3)
    check("RE_VAR_REF var name", m3 and m3.group(1), "values")
    check("RE_VAR_REF field", m3 and m3.group(2), "objects_sync_wave")

    # generate_table — ordering and negative wave
    td = {"storage_ceph": {"rook_ceph_operator": {"sync_wave": "-3"}}, "infra": {"a": {"sync_wave": "10"}, "b": {"sync_wave": "10"}}}
    tpl = [
        ("infra/b.yaml", "b", "infra.b", "sync_wave"),
        ("storage-ceph/op-rook-ceph.yaml", "op-rook-ceph", "storage_ceph.rook_ceph_operator", "sync_wave"),
        ("infra/a.yaml", "a", "infra.a", "sync_wave"),
    ]
    table = generate_table(td, tpl)
    lines = table.splitlines()
    # First data row (after header + separator) should be op-rook-ceph (-3)
    check("generate_table first row is lowest wave", "op-rook-ceph" in lines[2], True)
    # Within same wave, alphabetical by path: infra/a before infra/b
    check("generate_table alpha order within same wave", lines.index(next(line for line in lines if "infra/a" in line)) < lines.index(next(line for line in lines if "infra/b" in line)), True)

    if failures:
        print("\nFailures:")
        for f in failures:
            print(f)
        sys.exit(1)
    else:
        print(f"\nAll {len(lines) - 2 + 9} assertions passed.")  # rows checked + unit checks


def main():
    if "--run-tests" in sys.argv:
        run_tests()
        return

    sync_data = load_sync_waves()
    if not sync_data:
        print("Error: sync-waves.yaml is empty", file=sys.stderr)
        sys.exit(1)

    templates = scan_templates()
    if not templates:
        print("Error: no template files found", file=sys.stderr)
        sys.exit(1)

    table = generate_table(sync_data, templates)
    changed = update_readme(table)

    if changed:
        print(f"Pre-commit hook modified {README_FILE}, please stage the changes and commit again.")
        # Pre-commit expects exit 1 when files are modified so it can re-check
        sys.exit(1)


if __name__ == "__main__":
    main()
