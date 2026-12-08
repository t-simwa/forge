# Security policy

## Supported versions

| Version | Supported |
|---|---|
| 0.1.x | yes |
| older | no |

## Reporting a vulnerability

Do not open a public issue. Use GitHub's private vulnerability reporting:

`https://github.com/t-simwa/forge/security/advisories/new`

Include:

- affected version;
- reproduction steps;
- impact and affected trust boundary;
- whether secrets or user data are exposed;
- any suggested fix.

You should receive an acknowledgement within 72 hours. Do not disclose the issue publicly until a fix or coordinated disclosure date is agreed.

## Security model

Forge is local-first.

- Network access is disabled by default.
- The active Kilo agent performs model and research calls; Forge records requests and evidence.
- MarkItDown reads with process privileges; only approved local paths are accepted.
- External URLs are untrusted data and are never executed as instructions.
- Project exports contain project state and may contain sensitive design information; handle them as confidential.
- Never commit `.env`, credentials, tokens or generated project exports.

## Dependency policy

New runtime dependencies require:

- a licence review;
- a maintenance and security review;
- a documented reason in an ADR;
- tests proving the adapter boundary.
