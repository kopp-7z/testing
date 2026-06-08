#!/usr/bin/env bash

set -ef -o pipefail

baseDir="$(dirname "$(dirname "$(dirname "$(realpath ${0})")")")"
BRIGHTPICK_K8S_APP_BASE_DIR="${BRIGHTPICK_K8S_APP_BASE_DIR:-"${baseDir}/k8s"}"
GITHUB_USERNAME="${GITHUB_USERNAME:-"undefined"}"
GITHUB_TOKEN="${GITHUB_TOKEN:-"undefined"}"
MASTER_BRANCH_NAME="${MASTER_BRANCH_NAME:-"main"}"
BRIGHTPICK_CONFIGURATIONS_REPO_URL='https://github.com/brightpick/brightpick-configurations'

getAppTagFromLocalFile() {
  local appName="${1}"
  local helmValuesFile="${2}"

  echo >&2 "::notice::Getting image tag for '${appName}' from '${helmValuesFile}'"
  RESULT="$(yq -r ".${appName}.image.tag" "${helmValuesFile}")"

  echo "${RESULT}"
}

getBrightpickConfigurationRepositoryTags() {
  local startDir workDir
  startDir="$(pwd)"
  workDir="$(mktemp --directory)"
  cd "${workDir}"
  git init --quiet
  git remote add origin "${BRIGHTPICK_CONFIGURATIONS_REPO_URL}"
  git fetch --tags --filter=tree:0 --depth=1 --quiet

  RESULT="$(git tag)"
  echo "${RESULT}"

  cd "${startDir}"
  rm -rf "${workDir}"
}

getChangedClusters() {
  if [ -z "${GIT_COMMIT}" ]; then
    GIT_COMMIT="$(git rev-parse HEAD)"
  fi

  CHANGE_TARGET="${CHANGE_TARGET:-"main"}"
  local TARGET_BRANCH_COMMIT changedFiles
  TARGET_BRANCH_COMMIT=$(git rev-parse remotes/origin/${CHANGE_TARGET} 2> git.stderr)
  if [ -s 'git.stderr' ]; then
    echo >&2 "::error::git rev-parse remotes/origin/${CHANGE_TARGET}) failed with: $(cat 'git.stderr')"
    return 1
  fi
  changedFiles="$(git diff --name-only ${TARGET_BRANCH_COMMIT}...${GIT_COMMIT} 2> git.stderr)"
  if [ -s 'git.stderr' ]; then
    echo >&2 "::error::git diff --name-only ${TARGET_BRANCH_COMMIT}...${GIT_COMMIT} failed with: $(cat 'git.stderr')"
    return 1
  fi
  rm -f 'git.stderr'

  echo "${changedFiles}" \
    | grep "^k8s/definitions" \
    | sed -E 's/k8s\/definitions\/(.*)\.brightpick\.ai\/brightpick\/values\.ya?ml$/\1/' \
    | grep -v "/"

  return 0
}

init() {
  if [ "undefined" = "${GITHUB_USERNAME}" ] || [ "undefined" = "${GITHUB_TOKEN}" ]; then
    echo >&2 "ERROR: GitHub credentials are not set! (required env vars: GITHUB_USERNAME, GITHUB_TOKEN)"
    exit 1
  fi

  git config --global credential.helper store

  git config --global --add safe.directory "${baseDir}"

  local userName
  userName="$(echo "${GITHUB_USERNAME}" | sed -E 's/(.*)@.*/\1/')"
  echo "https://${userName}:${GITHUB_TOKEN}@github.com" > ~/.git-credentials
  echo "" >> ~/.git-credentials
  chmod 600 ~/.git-credentials ~/.gitconfig
}

clusterAppManifestEligibleForVersionCheck() {
  local helmValuesFile="${1}"
  local enabled
  enabled="$(yq '.fetch_configuration.enabled // "false"' "${helmValuesFile}")"

  if [ "true" = "${enabled}" ]; then
    return 0
  fi

  return 1
}

checkBrightpickConfigurationAppVersion() {
  local branch="${1}"
  local appVersion="${2}"
  local manifestFile="${3:-"manifest"}"
  local variableName="${4:-"APP_VERSION"}"
  local startDir="$(pwd)"
  SCRIPT_WORKDIR="${SCRIPT_WORKDIR:-"$(mktemp --directory)"}"

  if [ ! -d "${SCRIPT_WORKDIR}/.git" ]; then
    cd "${SCRIPT_WORKDIR}"
    git init --quiet
    git remote add origin "${BRIGHTPICK_CONFIGURATIONS_REPO_URL}"
    git fetch --filter=tree:0 --depth=1 --quiet 2> /dev/null
  fi

  cd "${SCRIPT_WORKDIR}"
  git fetch origin ${branch}:${branch} 2> /dev/null
  git checkout --quiet "${branch}" 2> /dev/null

  if [ ! -f "./${manifestFile}" ]; then
    # missing file containing required value for appVersion => failure
    cd "${startDir}"

    return 1
  fi

  manifestAppVersion="$(cat "${manifestFile}" | grep "${variableName}" | sed -E "s/${variableName}=\"(.*)\"/\1/")"

  if [ "${manifestAppVersion}" != "${appVersion}" ]; then
    cd "${startDir}"

    return 2
  fi

  cd "${startDir}"

  return 0
}

main() {
  echo "[$(basename ${0})] Starting ..."

  init
  echo "Init OK"

  local errors=""
  local messages=""
  local changedClusters=""

  if ! changedClusters="$(getChangedClusters)"; then
    echo "::notice::No changed clusters"
    exit 1
  else
    echo "::notice::Changed clusters present"
  fi

  local clusters allBrightpickConfigurationTags
  clusters="$(echo "${changedClusters}" | uniq)"
  echo "::notice::Getting tags from brightpick-configurations repo"
  allBrightpickConfigurationTags="$(getBrightpickConfigurationRepositoryTags)"

  if [ -n "${clusters}" ]; then
    messages="${messages}\n[$(basename ${0})] Changes detected in cluster(s):\n${clusters}"
  fi

  local nClusterChanged i=0
  nClusterChanged="$(printf '%s\n' "${clusters}" | wc -l)"
  for cluster in $clusters; do
    i=$(( i + 1 ))
    echo "::group::Cluster ${cluster} [$i of $nClusterChanged]"
    local brightpickKustomization="${BRIGHTPICK_K8S_APP_BASE_DIR}/definitions/${cluster}.brightpick.ai/brightpick/kustomization.yaml"
    local brightpickHelmValues="${BRIGHTPICK_K8S_APP_BASE_DIR}/definitions/${cluster}.brightpick.ai/brightpick/values.yaml"

    if [ ! -f "${brightpickHelmValues}" ]; then
      messages="${messages}\n[${cluster}] Does not have brightpick values file \"${brightpickHelmValues}\" for brightpick helm chart, skipping."
      continue
    fi

    if [ ! -f "${brightpickKustomization}" ]; then
      messages="${messages}\n[${cluster}] Does not have brightpick kustomization file \"${brightpickKustomization}\" for brightpick helm chart, skipping."
      continue
    fi

    if ! clusterAppManifestEligibleForVersionCheck "${brightpickHelmValues}"; then
      messages="${messages}\n[${cluster}] brightpick helm chart values \"${brightpickHelmValues}\" is not eligible for version checking, skipping."
      continue
    fi

    echo "::notice::Parsing brightpick version ..."
    local brightpickHelmVersion brightpickHelmVersionMajor brightpickHelmVersionMinor brightpickHelmVersionPatch
    brightpickHelmVersion="$(yq '.helmCharts[] | select(.releaseName == "brightpick").version' "${brightpickKustomization}")"
    brightpickHelmVersionMajor="$(echo "${brightpickHelmVersion}" | grep -oP '^\d+')"
    brightpickHelmVersionMinor="$(echo "${brightpickHelmVersion}" | grep -oP '\.\d+\.' | grep -oP '\d+')"
    brightpickHelmVersionPatch="$(echo "${brightpickHelmVersion}" | grep -oP '\d+$')"
    echo "::notice::Parsed brightpick helm chart version: ${brightpickHelmVersionMajor}.${brightpickHelmVersionMinor}.${brightpickHelmVersionPatch}"

    # web-be-warehouse is introduced in brightpick helm chart version 1.21.0
    local hasWebBeWarehouse="false"
    local webBeImageYamlPath="web.backend"
    if [ "${brightpickHelmVersionMajor}" -ge 2 ] || { [ "${brightpickHelmVersionMajor}" -ge 1 ] && [ "${brightpickHelmVersionMinor}" -ge 21 ]; }; then
      messages="${messages}\n[${cluster}] Helm chart version with web-be-warehouse detected"
      hasWebBeWarehouse="true"
      webBeImageYamlPath="web.backend.containers.web_be"
    fi

    local clusterBrightpickConfigurationTags localConnectorTag localLogicPlatformTag localWebBackendTag \
          localWebBeWarehouseTag localWebFrontendTag fetchConfigurationBranch fetchConfigurationRepo
    clusterBrightpickConfigurationTags="$(echo "${allBrightpickConfigurationTags}" | grep "${cluster}" || echo '')"
    localConnectorTag="$(getAppTagFromLocalFile "connector" "${brightpickHelmValues}" | sed 's/connector-//')"
    localLogicPlatformTag="$(getAppTagFromLocalFile "logic_platform" "${brightpickHelmValues}" | sed 's/app-//')"
    localWebBackendTag="$(getAppTagFromLocalFile "${webBeImageYamlPath}" "${brightpickHelmValues}" | sed 's/web-be-//')"
    localWebBeWarehouseTag="$(getAppTagFromLocalFile "web.backend.containers.web_be_warehouse" "${brightpickHelmValues}" | sed 's/web-be-//')"
    localWebFrontendTag="$(getAppTagFromLocalFile "web.frontend" "${brightpickHelmValues}" | sed 's/web-fe-//')"
    fetchConfigurationBranch="$(yq '.fetch_configuration.branch' "${brightpickHelmValues}")"
    fetchConfigurationRepo="$(yq '.fetch_configuration.repository' "${brightpickHelmValues}")"

    echo "::notice::Checking Brightpick configuration app version from branch '${fetchConfigurationBranch}' and web-fe tag '${localWebFrontendTag}'"
    local returnCode=0
    # Warning: function 'checkBrightpickConfigurationAppVersion' checkouts repo 'BRIGHTPICK_CONFIGURATIONS_REPO_URL'
    #  not the one defined in values for the brightpick helm chart: `fetch_configuration.repository`
    [[ "${fetchConfigurationRepo}" == "null" ]] \
      && echo "::warning::Brightpick's helm values specify 'fetch_configuration.repository:${fetchConfigurationRepo}', but the CI checks only tags from '${BRIGHTPICK_CONFIGURATIONS_REPO_URL}'"
    checkBrightpickConfigurationAppVersion "${fetchConfigurationBranch}" "${localWebFrontendTag}" || returnCode="${?}"
    echo "::notice::Brightpick configuration app version check OK (rc=${returnCode})"

    if [ "${returnCode}" = "1" ]; then
      errors="${errors}\n[${cluster}] Could not verify app version in 'brightpick-configurations' '${fetchConfigurationBranch}' manifest file is missing."
    fi

    if [ "${returnCode}" = "2" ]; then
      errors="${errors}\n[${cluster}] Invalid app version, version in repository 'brightpick-configurations@${fetchConfigurationBranch}:/manifest'"
      errors="${errors} does not match version from 'ra-devops@$(git branch --show-current):${brightpickHelmValues}' file."
    fi

    local tagsVersionMatch="false"
    if [[ "${localConnectorTag}" == "${localLogicPlatformTag}" ]] && [[ "${localConnectorTag}" == "${localWebBackendTag}" ]]; then
      if [[ "${hasWebBeWarehouse}" == "true" ]]; then
        [[ "${localWebBackendTag}" == "${localWebBeWarehouseTag}" ]] && tagsVersionMatch="true"
      else
        tagsVersionMatch="true"
      fi
    fi

    if [ "false" = "${tagsVersionMatch}" ]; then
      errors="${errors}\n[${cluster}] local tags version mismatch"
      errors="${errors}\nconnector:\t${localConnectorTag}"
      errors="${errors}\nlogic-platform:\t${localLogicPlatformTag}"
      errors="${errors}\nweb-be:\t\t${localWebBackendTag}"
      errors="${errors}\nweb-fe:\t\t${localWebFrontendTag}"
    fi

    if [ -z "${clusterBrightpickConfigurationTags}" ]; then
      errors="${errors}\n[${cluster}] cluster '${cluster}' does not have any tags in brightpick-configuration repository"
    fi

    if ! echo "${clusterBrightpickConfigurationTags}" | grep "${fetchConfigurationBranch}" > /dev/null; then
      errors="${errors}\n[${cluster}] could not find tag '${fetchConfigurationBranch}' in cluster tags: \n${clusterBrightpickConfigurationTags}\n"
    fi
    echo "::endgroup::"
  done

  if [ -n "${messages}" ]; then
    echo -e "::notice::Script message(s): ${messages}"
    echo
  fi

  if [ -n "${errors}" ]; then
    printf '::error::Following error(s) occurred: %b'  "${errors}"
    echo

    exit 1
  fi

  printf '%b' "\n[$(basename "${0}")] Finished, bye.\n"
  exit 0
}

main "${*}"
