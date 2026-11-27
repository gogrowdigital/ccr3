# CCR3 Academy

Working repo for the CCR3 Academy HighLevel (Sololink) sub-account and website
work, run by gogrow digital.

## How the HighLevel key works

- Claude cloud sessions for this client run in the **"CCR3 Academy HighLevel"**
  cloud environment.
- The sub-account's Private Integration token is stored there as a **network
  secret** on `services.leadconnectorhq.com` (header `Authorization`). It is
  added to requests automatically, so no key is ever needed in this repo.
- The environment's network is limited to `services.leadconnectorhq.com`,
  `files.leadconnectorhq.com` and `ccr3academy.com`.
- For local use outside that environment, copy `.env.example` to `.env` and
  fill it in. `.env` is git-ignored.

Quick read-only check that the key reaches the right sub-account:

```bash
GHL_LOCATION_ID=<location id> scripts/ghl-check.sh
```

## Rules

- **Never commit secrets.** Tokens, `.env` files and credentials stay out of git
  (see `.gitignore`).
- **Never commit client data.** Contact, opportunity and payment exports or
  backups go in `exports/`, which is git-ignored.
- Client names, quotes and numbers are private and internal only.
- Briefs, decisions and deliverables live in the "Claude shared memory" folder
  in Google Drive ("CCR3 Academy – brief"), not in this repo.

## Layout

```
.env.example      config template (no secrets)
scripts/          small helper scripts (read-only unless stated)
exports/          local-only data exports and backups (git-ignored)
```
