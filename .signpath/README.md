# Signing the Windows exe with SignPath

Windows releases are signed through the
[SignPath Foundation](https://signpath.org) open-source programme. See the
[code signing policy](../README.md#code-signing-policy) for what that means
for users. This page is the maintainer's setup checklist.

## How it works

1. Run the **Release** workflow as usual.
2. `build.yml` builds the exe on a GitHub-hosted Windows runner and uploads it
   unzipped as a workflow artifact.
3. The SignPath action submits a signing request and waits for up to two
   hours.
4. Approve the request in SignPath. The action downloads the signed exe,
   checks the signature, smoke-tests it, and the release goes out with it.
   `SHA256SUMS` is computed from the signed file, so the in-app updater
   accepts it.

Signing switches on by itself once the `SIGNPATH_PROJECT_SLUG` repository
variable exists. Until then releases are built and published unsigned.

## One-time setup (after SignPath accepts the project)

In **SignPath** (with two-factor login turned on):

1. Add the predefined trusted build system **GitHub.com** to the organization
   and link it to the EDCS project.
2. Install the **SignPath GitHub App** on `BEASTbaT/edcs`.
3. In the project's default artifact configuration, paste
   [`artifact-configuration.xml`](artifact-configuration.xml).
4. Note the signing policy's slug (for example `release-signing`). Make sure
   you're an approver on it.
5. Create an API token for a user with **submitter** rights on that signing
   policy.

In **GitHub** (Settings > Secrets and variables > Actions):

| Kind | Name | Value |
|---|---|---|
| Secret | `SIGNPATH_API_TOKEN` | the API token from step 5 |
| Variable | `SIGNPATH_ORGANIZATION_ID` | the SignPath organization ID |
| Variable | `SIGNPATH_PROJECT_SLUG` | the project slug, for example `edcs` |
| Variable | `SIGNPATH_SIGNING_POLICY_SLUG` | the signing policy slug |

Keep two-factor login on for GitHub and SignPath. SignPath requires it for
every team member.

## If a signing request is refused

SignPath checks the exe's details against `artifact-configuration.xml`:
product name `EDCS`, original file name `EDCS-windows-x64.exe`, and product
and file version equal to `VERSION` in `version.py`. `make_version_info.py`
writes those details during the build. If SignPath reports a version
mismatch, compare the exe's details with the `version` parameter shown on
the signing request.
