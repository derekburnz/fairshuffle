# Code signing policy

FairShuffle's Windows installer and `FairShuffle.exe` are not code signed yet. We have applied to SignPath Foundation for free open source code signing (decision V1-27). Until a signed release is out, Windows' Smart App Control blocks FairShuffle (see [Windows blocks FairShuffle](how-to-use.md)), and SmartScreen asks before it runs.

Once the application is approved, this page will read:

> Free code signing provided by [SignPath.io](https://about.signpath.io/), certificate by [SignPath Foundation](https://signpath.org/).

## What is signed

Only files built from this repository's own source by GitHub Actions (`.github/workflows/release.yml`), from a version tag on `main`:

- `FairShuffle-Setup.exe` and `FairShuffle-X.Y.Z-setup.exe`, the per-user installer
- `FairShuffle.exe` inside the installer and the portable zip

Third-party files that PyInstaller bundles, such as the Python runtime and Qt libraries, keep their own publishers' signatures or stay unsigned. FairShuffle's certificate is never used for them.

## Team roles

FairShuffle has one maintainer, who holds every role:

| Role | Who |
|------|-----|
| Committers and reviewers | [derekburnz](https://github.com/derekburnz) |
| Approvers | [derekburnz](https://github.com/derekburnz) |

Every change reaches `main` through a reviewed pull request with Windows CI, a secret scan and a security review. Each release is signed only after the approver confirms it in SignPath. Everyone in these roles uses multi-factor authentication on GitHub and SignPath.

## Privacy policy

FairShuffle has no server, analytics or telemetry. It connects to Spotify only to do what the user asks, and to GitHub's public API once a day to look for updates. That request carries no sign-in and nothing about the user, and the user can turn it off in Settings. The details are in the [privacy note](../PRIVACY.md).
