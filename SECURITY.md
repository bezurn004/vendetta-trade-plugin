# Security

EVO runs on your own PC. The plugin talks only to `127.0.0.1`, and the Docker containers publish their ports on `127.0.0.1` only, so nothing is reachable from other machines. Please keep it that way in any change.

## Reporting a problem

If you find a security problem, please do not open a public issue. Use GitHub's **Report a vulnerability** button on the repository's Security tab, which sends a private report to the maintainer.

## What is checked automatically

- **CodeQL** scans the Python code and the workflow files on every pull request and weekly.
- **Dependabot** opens pull requests for dependency updates and security fixes.
- No passwords or keys are kept in the repository: `.env` is ignored, and `.env.example` holds safe defaults only.
