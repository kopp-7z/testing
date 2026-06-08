# What
This is a suggestion for writing a well-described PR. Use only those sections that are applicable to your change.

Very simple changes such as bumping Brightpick `fetch_configuration` version may omit the description - provided that the PR title is descriptive enough.

- Include Jira task number in the PR title (e.g. `[RDO-1234]`)
- Please describe the change(s) in sufficient detail (what it does). Try giving additional context for the change (what problem does it solve?)
- Link any other PRs that need to be completed before this one can be merged

:warning: Optional section: List special considerations for deployment (e.g. "Secret XX must be created", "Causes BP Logic restart", "Requires k8s node restart")


# Testing
Optional section

- Describe steps to deploy this change for testing or staging
- Define test cases and acceptance criteria


# Todo
Optional section

- [ ] If this is a work in progress, list changes that still need to be implemented before merging. Consider creating the PR as a Draft
- [ ] List any operations that need to be performed manually (e.g. "Bump role version", "Run host setup", "Update Vault", "Run DNS playbook")
