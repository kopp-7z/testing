import json
import logging
import os
import sys
from jira import JIRA

logging.basicConfig(level=logging.INFO, format='%(asctime)s [%(levelname)s] %(message)s')
logger = logging.getLogger(__name__)

def main():
    # Load environment variables
    JIRA_URL = os.getenv("JIRA_URL", default="https://brightpick.atlassian.net")
    JIRA_PROJECT = os.getenv("JIRA_PROJECT", default="AMR")
    JIRA_USER = os.getenv("JIRA_USER")
    JIRA_TOKEN = os.getenv("JIRA_TOKEN")
    JIRA_FIELD_ID = os.getenv("JIRA_FIELD_ID", default="customfield_10330")  # "Repo Version Hash" https://brightpick.atlassian.net/rest/api/latest/field/


    # Check if environment variables are set
    if not all([bool(x) for x in (JIRA_URL, JIRA_USER, JIRA_TOKEN, JIRA_FIELD_ID)]):
        print("Error: JIRA_URL, JIRA_USER, JIRA_TOKEN, and JIRA_FIELD_ID environment variables must be set.")
        sys.exit(1)

    # Check if JSON file is provided as an argument
    if len(sys.argv) != 2:
        print("Usage: python3 update_runner_version.py <json_file>")
        sys.exit(1)

    json_file = sys.argv[1]
    logger.info(f"Loading input from file {json_file}")
    # Read the JSON file
    try:
        with open(json_file, 'r') as f:
            runner_versions = json.load(f)
    except Exception as e:
        print(f"Error reading JSON file: {e}")
        sys.exit(1)

    logger.info(f"Going to update {len(runner_versions)} runners ...")

    # Connect to Jira
    logger.info(f"Connecting to JIRA...")
    try:
        jira = JIRA(
            server=JIRA_URL,
            basic_auth=(JIRA_USER, JIRA_TOKEN)
        )
    except Exception as e:
        print(f"Error connecting to Jira: {e}")
        sys.exit(1)

    # Find and update issue
    logger.info(f"Processing runner updates ...")
    for runner in runner_versions:
        if not runner.get("name"):
            logger.error(f"No or empty 'name' found for {runner}")
        if not runner.get("sn"):
            raise ValueError(f"No or empty 'sn' found for {runner}")
        if not runner.get("version_checksum"):
            raise ValueError(f"No or empty 'version_checksum' found for {runner}")
        sn = runner["sn"]
        version_checksum = runner["version_checksum"]
        name = runner.get("name", f"UnknownAMR(SN={sn})")


        matched_issues = [i for i in jira.search_issues(f"project = {JIRA_PROJECT} AND \"device sn[short text]\" ~ \"{sn}\"", maxResults=2)]
        matched_issues_count = len(matched_issues)

        if matched_issues_count == 0:
            raise RuntimeError(f"No matching issues found for runner with SN {sn} ({name})")
        elif matched_issues_count > 1:
            raise RuntimeError(f"More than one matching issues found for runner with SN {sn} ({name})")

        runner_issue = matched_issues[0]

        if runner_issue.get_field(JIRA_FIELD_ID) != version_checksum:
            logger.info(f"Updating 'Repo Version Hash' of runner {name} ({sn}) to {runner['version_checksum']}")
            try:
                runner_issue.update(fields={JIRA_FIELD_ID: version_checksum})
            except Exception as e:
                logger.error(f"Error updating runner {name} ({sn})")
                raise e
        else:
            logger.info(f"Skipping update of {runner_issue.key}. Runner {name} ({sn}) already has version {version_checksum}.")

if __name__ == "__main__":
    main()
