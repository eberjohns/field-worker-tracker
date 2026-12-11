# Safety
- Only ever connect to the local docker-compose database. Never use staging or production credentials.
- The client's server is changed only by the deploy pipeline (GitHub Actions, then `infra/deploy/deploy.sh`): never SSH to it or run commands there. A one-time exception for its first setup ended on 11 Dec 2026.
- Ask before: deleting files, running a migration downward, installing a new dependency, or running any command that calls the network.
- Never log tokens, passwords or full location trails in plain application logs.
- Never commit secrets, `.env` files, or client data files (employee names, salaries). Use fictional seed data.
- The mobile contract (`docs/mobile/sync-contract.md`) is shared with another team. Do not rename or remove a published field without a version bump, a changelog entry and my approval.
