# Administrator guide

Administration is visible to the Administrator role only. Every change below is written to the audit log.

## Users & access

- Create users with a role (`admin`, `analyst`, `reviewer`, `readonly`) and the clients they may access. Non-admin
  users see nothing about clients they are not assigned to (requests for them return "not found").
- Passwords: at least 10 characters with upper case, lower case and a digit; stored as bcrypt hashes.
- Five failed logins lock an account; setting a new password unlocks it. Deactivate leavers rather than deleting
  them, so the audit trail keeps their name.
- The role is read from the database on every request, so a role change or deactivation takes effect immediately,
  even for users already signed in. Sessions expire after `JWT_EXPIRY_MINUTES` (default 480).
- The permission matrix shown on this tab is the one the API enforces.

## Platform & AI settings

| Setting | Effect |
|---|---|
| AI provider (`none` / `anthropic`) | Which provider may be called. Default `none`. |
| AI features enabled | Master switch for AI rephrasing of insights and AI mapping suggestions. |
| Allow sending client portfolio data | Without it, no client figures are sent to the provider, even if AI is enabled. |
| Allow AI mapping suggestions | Sends only report *labels* (no values) to suggest field mappings; suggestions always need human approval. |
| Reasoning effort | Depth/cost trade-off for the model. |
| Document retention (days) | Source documents older than this are deleted from storage by the retention job; database records, outputs and audit trail are kept. |
| Maximum upload size (MB) | Per-file upload limit. |

AI calls also require `ANTHROPIC_API_KEY` on the server; the tab shows whether credentials are present. Financial
calculations never use the model.

## Mapping rules

Rules map a label as printed by a bank (e.g. "Net Contributions/Withdrawals") to a standard field. Resolution order:
**client rule → manager rule → global rule → fuzzy suggestion**. Fuzzy suggestions are never auto-approved.
Rules are versioned: **History** shows each change and who made it; **Deactivate** retires a rule without deleting its
history. Saving a rule re-maps values still pending review. *Unmapped labels awaiting a rule* lists labels from
reports that currently have no mapping. Use the methodology note where a bank's definition differs (e.g. returns
gross of fees) — methodology-sensitive mappings raise a confirmation issue for the analyst.

## Data providers

Five providers are registered. **Approved CSV import** is enabled. S&P Dow Jones Indices, MSCI, Bloomberg and Saudi
Exchange (Tadawul) are registered **disabled**: enable one only when Preferred Square holds the relevant data licence.
To configure: set the credential as a server environment variable (e.g. `MSCI_API_KEY`), then in **Configure** enter the
endpoint configuration (URL template and code map — never a key; the API rejects secret-like fields) and tick
Enabled. Fetched data still goes through the pending → approved (four-eyes) process. See
[external-dependencies.md](external-dependencies.md) for the exact adapter contract.

## Managers

Banks/investment managers with the keywords used to recognise their reports and their stated return methodology,
used to warn when comparing portfolios measured differently.

## Schedules

Monthly, quarterly or annual schedules per client. When due (checked hourly by the `beat` service, or with
**Run due now**), a draft reporting package is created for the period just ended, once per period.

## Audit log

Logins (including failures), uploads, value decisions, overrides, mapping changes, workflow moves, approvals,
downloads, setting changes and user changes, with user, time, client, entity and IP. Filter by action prefix (e.g.
`package.`, `value.`, `auth.`) or entity.

## Processing & monitoring

Queue mode (Celery or inline), Redis reachability, jobs by status, failures in the last 24 hours, average job time,
reports by status and open exceptions by severity; plus the processing history of every job with its error.
Failed extraction can be retried from the review page (**Reprocess**).

## Operations checklist

- Rotate `JWT_SECRET` to force everyone to sign in again. Do **not** rotate `FILE_ENCRYPTION_KEY` without re-encrypting
  stored files (not automated).
- Back up the database and the storage volume together; keep the encryption key separately.
- Retention runs daily via the `beat` service; it can also be run on demand from Platform & AI settings.
