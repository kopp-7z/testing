#!/usr/bin/env bash
# Render every argocd cluster from a baseline (git ref or directory) and
# compare against a candidate (default: working tree). Used both locally
# (`mise run ytt-diff`) and by .github/workflows/argocd-diff.yaml.
set -euo pipefail

BASE_REF=""
BASE_DIR=""
CAND_DIR=""
CLUSTERS_FILTER=""
QUIET=0
DYFF_COLOR=auto
[[ -t 1 ]] && DYFF_COLOR=on
CHANGED_FILES=()

usage() {
  cat <<EOF
Usage: $(basename "$0") [options] [changed-file ...]

Diff ytt-rendered argocd clusters between a baseline and a candidate root.

Baseline (pick one; default: --base HEAD):
  -b, --base <ref>       Baseline git ref; rendered from a temporary worktree
      --base-dir <path>  Use an existing checkout as baseline root

Candidate (default: current git repo root):
      --candidate-dir <path>  Use <path> as the candidate root

Scope (default: all clusters under candidate; choose one):
  -c, --clusters <list>  Comma-separated env/cluster filter, e.g.
                         dev/team01.brightpick.ai,prod/tfco02.brightpick.ai
  <changed-file>...      Positional changed-file paths derive clusters:
                           argocd/base/**             -> all clusters
                           argocd/clusters/<env>/_env -> all clusters in <env>
                           argocd/clusters/<env>/<c>  -> that cluster

Output:
  -q, --quiet            Per-cluster verdict only, omit full dyff
  -h, --help             Show this help

Exit codes: 0 no diff, 1 diffs (or new/removed clusters), 2 render failed
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    -b|--base|--base-ref) BASE_REF="$2"; shift 2 ;;
    --base-dir) BASE_DIR="$2"; shift 2 ;;
    --candidate-dir) CAND_DIR="$2"; shift 2 ;;
    -c|--clusters) CLUSTERS_FILTER="$2"; shift 2 ;;
    -q|--quiet) QUIET=1; shift ;;
    -h|--help) usage; exit 0 ;;
    --) shift; while [[ $# -gt 0 ]]; do CHANGED_FILES+=("$1"); shift; done ;;
    -*) echo "Unknown flag: $1" >&2; usage >&2; exit 2 ;;
    *) CHANGED_FILES+=("$1"); shift ;;
  esac
done

if [[ -n "$BASE_REF" && -n "$BASE_DIR" ]]; then
  echo "Error: --base and --base-dir are mutually exclusive" >&2
  exit 2
fi
if [[ -z "$BASE_REF" && -z "$BASE_DIR" ]]; then
  BASE_REF=HEAD
fi
if [[ -n "$CLUSTERS_FILTER" && ${#CHANGED_FILES[@]} -gt 0 ]]; then
  echo "Error: --clusters and positional changed-files are mutually exclusive" >&2
  exit 2
fi

if [[ -z "$CAND_DIR" ]]; then
  CAND_DIR=$(git rev-parse --show-toplevel)
fi
CAND_DIR=$(cd "$CAND_DIR" && pwd)

tmp=$(mktemp -d)
WORKTREE_PATH=""
cleanup() {
  rm -rf "$tmp"
  if [[ -n "$WORKTREE_PATH" ]]; then
    git -C "$CAND_DIR" worktree remove --force "$WORKTREE_PATH" >/dev/null 2>&1 || true
  fi
}
trap cleanup EXIT

if [[ -n "$BASE_REF" ]]; then
  WORKTREE_PATH="$tmp/base-worktree"
  git -C "$CAND_DIR" worktree add --detach "$WORKTREE_PATH" "$BASE_REF" >/dev/null 2>&1
  BASE_DIR="$WORKTREE_PATH"
fi
BASE_DIR=$(cd "$BASE_DIR" && pwd)

declare -A cluster_set=()
add_all_clusters() {
  while IFS= read -r -d '' d; do
    local env cluster
    env=$(basename "$(dirname "$d")")
    cluster=$(basename "$d")
    cluster_set["${env}/${cluster}"]=1
  done < <(find "$CAND_DIR/argocd/clusters" -mindepth 2 -maxdepth 2 -not -name '_env' -type d -print0)
}

if [[ -n "$CLUSTERS_FILTER" ]]; then
  IFS=',' read -r -a clist <<< "$CLUSTERS_FILTER"
  for c in "${clist[@]}"; do cluster_set["$c"]=1; done
elif [[ ${#CHANGED_FILES[@]} -gt 0 ]]; then
  render_all=0
  for f in "${CHANGED_FILES[@]}"; do
    if [[ "$f" =~ ^argocd/base/ ]]; then render_all=1; break; fi
  done
  if [[ $render_all -eq 1 ]]; then
    add_all_clusters
  else
    for f in "${CHANGED_FILES[@]}"; do
      [[ "$f" =~ ^argocd/clusters/ ]] || continue
      IFS='/' read -r _ _ env subdir _ <<< "$f"
      if [[ "$subdir" == "_env" ]]; then
        while IFS= read -r -d '' d; do
          cluster_set["${env}/$(basename "$d")"]=1
        done < <(find "$CAND_DIR/argocd/clusters/${env}" -mindepth 1 -maxdepth 1 -not -name '_env' -type d -print0)
      elif [[ -n "$subdir" ]]; then
        cluster_set["${env}/${subdir}"]=1
      fi
    done
  fi
else
  add_all_clusters
fi

if [[ ${#cluster_set[@]} -eq 0 ]]; then
  echo "No clusters to diff."
  exit 0
fi

render() {
  local root="$1" env="$2" cluster="$3"
  ( cd "$root" && ytt -f argocd/base/ -f "argocd/clusters/${env}/_env/" -f "argocd/clusters/${env}/${cluster}/" )
}

exit_code=0
for key in $(printf '%s\n' "${!cluster_set[@]}" | sort -u); do
  env="${key%%/*}"
  cluster="${key##*/}"

  if [[ ! -d "$CAND_DIR/argocd/clusters/${env}/${cluster}" ]]; then
    echo "${env}/${cluster}: removed"
    [[ $exit_code -eq 0 ]] && exit_code=1
    continue
  fi
  if [[ ! -d "$BASE_DIR/argocd/clusters/${env}/${cluster}" ]]; then
    echo "${env}/${cluster}: new"
    [[ $exit_code -eq 0 ]] && exit_code=1
    continue
  fi

  base_out="$tmp/base-${env}-${cluster}.yaml"
  cand_out="$tmp/cand-${env}-${cluster}.yaml"
  err="$tmp/err"

  if ! render "$BASE_DIR" "$env" "$cluster" > "$base_out" 2>"$err"; then
    echo "${env}/${cluster}: FAILED to render baseline"
    sed 's/^/  /' "$err" >&2
    exit_code=2
    continue
  fi
  if ! render "$CAND_DIR" "$env" "$cluster" > "$cand_out" 2>"$err"; then
    echo "${env}/${cluster}: FAILED to render candidate"
    sed 's/^/  /' "$err" >&2
    exit_code=2
    continue
  fi

  if cmp -s "$base_out" "$cand_out"; then
    echo "${env}/${cluster}: no changes"
  else
    [[ $exit_code -eq 0 ]] && exit_code=1
    echo "${env}/${cluster}: changed"
    if [[ $QUIET -eq 0 ]]; then
      dyff between --color "$DYFF_COLOR" "$base_out" "$cand_out" | sed 's/^/  /'
      echo
    fi
  fi
done

exit $exit_code

