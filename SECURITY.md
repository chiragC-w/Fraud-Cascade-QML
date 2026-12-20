# Fraud-Cascade-QML security policy

## Reporting a vulnerability

Keep vulnerability details private. If **Report a vulnerability** is available on
the [Security tab](https://github.com/chiragC-w/Fraud-Cascade-QML/security),
use it to send a private report to the maintainers.

If the button is unavailable, open a blank GitHub issue titled **Private security
contact requested** and ask @chiragC-w to enable private reporting or arrange a
private channel. Include no technical details, affected versions, personal
contact information or attachments in that public request.

Once a private channel is established, include the following information.

- Affected tag or commit, deployment mode and relevant configuration with secrets removed.
- Expected behavior, observed behavior and potential impact.
- Minimal reproduction steps using synthetic inputs in an isolated environment you control.
- Redacted errors or request IDs that help locate the event.

Keep credentials, live transaction data, database copies, model binaries and raw
logs out of reports. If a secret was exposed, follow the
[incident response procedure](docs/ops.md#incident-response) immediately.

## Scope and disclosure

Report issues affecting the current release or `main`, including the portal,
scoring services, legacy console, deployment tooling and artifact verification.
For older versions, include the affected revision even if you cannot reproduce
the issue on the latest release. There is no guaranteed backport schedule.

Please coordinate publication with the maintainers so they can assess the impact,
prepare a fix and notify affected operators. Use the public bug template for
ordinary defects that contain no security-sensitive information.
