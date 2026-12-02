# Security policy

## Supported versions

Security fixes target the latest stable Electricity Pro release. Older releases
are not maintained as separate security branches. Reports about pre-releases or
`main` are also welcome. Use a Home Assistant version supported by the relevant
Electricity Pro release; Home Assistant's own security updates remain separate.

This is a community project maintained on a best-effort basis, without guaranteed
response or fix times.

## Reporting a vulnerability

Use GitHub's [private vulnerability reporting form](https://github.com/guslund-jpg/electricity-pro/security/advisories/new),
also available under **Security → Advisories → Report a vulnerability** in this
repository. Keep suspected vulnerabilities private while they are assessed.
Use [public issues](https://github.com/guslund-jpg/electricity-pro/issues) for
ordinary bugs, questions and feature requests.

Include:

- The Electricity Pro and Home Assistant versions, and the affected feature.
- A minimal, redacted reproduction and the expected security impact.
- For a dependency finding, the package/version and advisory link, identifying
  whether it concerns the running integration or development/CI tools.

Share synthetic examples where possible. Do not attach live Home Assistant
configuration folders, `.storage`, databases, backups, credentials or access
tokens. Remove household-identifying details from logs and screenshots.
