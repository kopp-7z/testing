#!/usr/bin/env bash
# Renders ytt for each affected cluster directory.
# Usage:
#   pre-commit: called with staged file paths as args
#   CI: called with no args to render all clusters
set -euo pipefail

declare -A clusters_to_check

# Any change under argocd/base/ affects every cluster; collapse to CI mode.
if [[ $# -gt 0 ]]; then
  for f in "$@"; do
    if [[ "$f" =~ ^argocd/base/ ]]; then
      set --
      break
    fi
  done
fi

if [[ $# -gt 0 ]]; then
  # pre-commit mode: derive clusters from changed file paths
  for f in "$@"; do
    if [[ "$f" =~ ^argocd/clusters/([^/]+)/_env/ ]]; then
      # _env change: re-render all clusters in that env
      env="${BASH_REMATCH[1]}"
      while IFS= read -r -d '' cluster_dir; do
        clusters_to_check["${env}/$(basename "$cluster_dir")"]=1
      done < <(find "argocd/clusters/${env}" -mindepth 1 -maxdepth 1 -not -name '_env' -type d -print0)
    elif [[ "$f" =~ ^argocd/clusters/([^/]+)/([^_][^/]+)/ ]]; then
      clusters_to_check["${BASH_REMATCH[1]}/${BASH_REMATCH[2]}"]=1
    fi
  done
else
  # CI mode: render all clusters
  while IFS= read -r -d '' cluster_dir; do
    env=$(basename "$(dirname "$cluster_dir")")
    cluster=$(basename "$cluster_dir")
    clusters_to_check["${env}/${cluster}"]=1
  done < <(find argocd/clusters -mindepth 2 -maxdepth 2 -not -name '_env' -type d -print0)
fi

if [[ ${#clusters_to_check[@]} -eq 0 ]]; then
  exit 0
fi

# SC2016: single quotes intentional — expressions expand in the inner bash -c, not here
# shellcheck disable=SC2016
printf '%s\n' "${!clusters_to_check[@]}" |
  xargs -P 0 -I {} bash -c '
    env="${1%%/*}"
    cluster="${1##*/}"
    if output=$(ytt -f argocd/base/ -f "argocd/clusters/${env}/_env/" -f "argocd/clusters/${env}/${cluster}/" 2>&1 >/dev/null); then
      echo "ytt render OK: argocd/clusters/${env}/${cluster}"
    else
      printf "ytt render FAILED: argocd/clusters/%s/%s\n%s\n" "$env" "$cluster" "$output" >&2
      exit 1
    fi
  ' _ {}
