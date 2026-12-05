# Security Policy

## Supported versions

Data Monster is pre-1.0. Security fixes are applied to the latest release on `main`.

## Reporting a vulnerability

Please **do not** open a public issue for security problems.

Use GitHub’s private vulnerability reporting:

1. Go to the repository’s **Security** tab.
2. Choose **Report a vulnerability**.
3. Include affected versions, reproduction steps, and impact.

You can expect an acknowledgement within a few days. Please give us reasonable time to investigate and release a fix before public disclosure.

## Scope

Especially relevant areas:

- Credential handling and encryption
- SQL injection or unsafe query execution
- Prompt injection through database content
- PII leakage to LLM providers
- Container escape or privilege escalation
- Supply-chain issues in dependencies or images

## Safe defaults

- The target database is accessed with a read-only role.
- Raw data is not sent to LLMs by default; only schema metadata and masked samples.
- Generated SQL is parsed and validated before execution.
- Secrets belong in environment variables or a secret manager, never in the repository.
