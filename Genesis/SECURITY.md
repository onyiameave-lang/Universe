# Genesis control setup

Genesis case creation, progression, approval, and rollback are disabled unless a
strong operator token is configured. Read-only case inspection remains available.

## Configure the operator token

Generate a random token locally in PowerShell:

```powershell
$genesisToken = python -c "import secrets; print(secrets.token_urlsafe(48))"
```

Put the resulting value in the ignored root `.env` file as
`GENESIS_CONTROL_TOKEN=<generated value>`, then restart the Python API and the
frontend server. Do not commit the token or paste it into chat, logs, or source
control. The Genesis page asks for it only when an operator requests a change.

## Build the isolated review image

Docker Desktop must be running. From the repository root:

```powershell
docker build -t universe-genesis-sandbox:latest -f Genesis/sandbox/Dockerfile Genesis/sandbox
```

The review worker has no network, receives no host secrets, runs as a non-root
user, and mounts candidate files read-only. If Docker or this image is missing,
Genesis reports review as unavailable and will not approve release.

## Acceptance tests

For a candidate to reach a passing review, provide operator-authored tests in
the Genesis form as a JSON object mapping `testing/acceptance_test_*.py` paths
to Python source. These are kept out of the generation prompt and run separately
from candidate-authored unit tests. A passing result is a bounded code review;
it is not a statistical or production canary certification.
