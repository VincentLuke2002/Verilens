# Security and responsible use

VeriLens is under ongoing development. It is a local prototype, not a hardened public service.

- Never commit `.env`, credentials, tunnel logs, user uploads, database dumps, private annotations, or trained artifacts containing private information.
- Copy `.env.example` to `.env` and supply your own database passwords and optional provider keys. Keep keys server-side.
- Restrict API keys by API, quota, and server identity where the provider permits it. Rotate any key that was ever shared or committed; deleting a file does not revoke a credential.
- Before pushing, inspect `git diff --cached --name-only` and run `py -3 tests/check_publication.py`.
- The application has no authentication or per-user access control. Model Lab can change annotations and export datasets. Do not expose it through an unrestricted public tunnel.
- Public deployment requires HTTPS, authentication, authorization, rate limiting, upload limits, backups, a durable retrieval queue, monitoring, and a security review.
- Bind MySQL to localhost or a private network. Do not publish the database port to the internet.
- URL/robots/model checks reduce risk; they are not a guarantee of safe extraction or accurate evidence.

Report suspected vulnerabilities privately to the repository owner. Do not post secrets, personal content, or exploit details in public issues.
