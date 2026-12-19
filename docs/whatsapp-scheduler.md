# WA Scheduler

The Operations Command Center opens the DSU Overview at `/wa-scheduler`. Ask AI opens the private assistant. Only the configured active administrator can read or change DSU data. Other administrators retain the existing PC queue. The DSU scheduler does not cancel or pause previously registered Windows jobs.

## DSU commissioning

1. Start with a staging database. Startup adds six `wa_dsu_` tables via SQLAlchemy. Use persistent PostgreSQL for hosting. Run the existing scheduler in the application process and install Pillow and DejaVu fonts as in the Dockerfile. Keep the service awake, including at night.
2. Set `WA_DSU_OWNER_ID` to Shekhar’s verified numeric app user ID. Set a unique secret `WA_DSU_KEY` from Fernet.generate_key() in the environment. Back up that key separately. Loss of the key makes temporary files and history unreadable. Do not copy an account session into the service.
3. Keep `WA_DSU_LIVE` unset. Confirm account 1 is DSU. Verify authorisation for the existing InsightDesk, LeadSquared and ads connections before adding working days. A reviewed calendar enables automatic **private preparation**. Set the first send date and last reviewed date, cite the Karnataka calendar and enter public holidays and DSU closures. The first run starts with the preceding day. Further workdays collect skipped daily tables, never past failures. Check the date range at renewal.
4. Review the private activity log, run both reports and compare all exported files with DSU originals. File content is encrypted until acceptance, rejection, skip or day rollover. Inbox content is encrypted for up to 90 days. Aggregate delivery records and the redacted audit log are retained for a year. Only owners can download the current version. Files already delivered or downloaded are outside this retention policy.
5. Confirm the provider supports the existing groups, attachments, inbound scope, idempotency, group membership checks and owner alerts. Obtain privacy and hosting approval. Verify an isolated test delivery with synthetic data, disconnects, timeouts, restart, pause and the PC switched off. Retire overlapping legacy Windows tasks at cutover. Only after separate go-live approval set `WA_DSU_PRIVACY=approved` and `WA_DSU_LIVE=approved`. Unset either to disable new submissions. Pause all affects hosted DSU reports and replies, including when the laptop is off. A request already in flight cannot be recalled.

## Sender contract

The hosted worker is a client for a dedicated authenticated HTTPS adapter. A provider or adapter must implement the following interface. The repo does not include a provisioned sender for the current number. No API keys belong in the UI. Set `WA_DSU_GATEWAY` to its HTTPS base URL without query parameters, `WA_DSU_GATEWAY_TOKEN` to its bearer secret and `WA_DSU_SENDER_ID` to the verified sending identity. Set `WA_DSU_PERFORMANCE_ID` and `WA_DSU_EXCEPTIONS_ID` to distinct stable group IDs. Pin the approved membership fingerprints in `WA_DSU_PERFORMANCE_AUDIENCE` and `WA_DSU_EXCEPTIONS_AUDIENCE`. Require verification on the gateway at submission time even after a successful preflight. A changed identity or audience requires a new approval and new pins.

All calls are JSON POSTs with sender, group, name and audience. The gateway must never route by display name. The response must have HTTP status 200.

| Path | Request additions | Required result |
|---|---|---|
| /verify | None | Echo all four bindings and verified equal to true only on exact match |
| /submit | key, nameOfFile, base64 content | Echo key and status accepted or rejected-transient. Deduplicate by key across retries and restarts. Never accept two versions under one key. |
| /receipts | keys | Return accepted, delivered, rejected or uncertain per key. Only use delivered on a real receipt. Only use rejected if the key definitively did not send. |
| /inbox | actors, since as Unix seconds | messages with key, actor, sender, group, incoming, ts, type and text. Filter at source to authorised group events only. Use type text, voice for reviewed transcripts or forward for reference material. |
| /reply | key of the incoming message, text | Echo key and status accepted. Deduplicate by group and key. |

An uncertain response or partially accepted batch stops automatic retries. Reconcile the keyed submissions with the provider before authorising recovery. Never clear a journal or replay a whole bundle. There is no automatic late catch-up. After 9 AM refresh the files and review Send now or Skip. Recheck pending decisions privately in the dashboard. The service does not infer delivery from acceptance.

## Private assistant

An optional `WA_DSU_ALERT_OWNER` enables a private nudge for each urgent report state after 8:30 AM. The gateway must verify the owner and sender IDs with /verify-owner and echo both with verified set to true. Its /owner-alert endpoint must revalidate the private destination, deduplicate the key and accept only the generic task text. This alert never includes student details. Unconfigured alert routing leaves decisions in the dashboard.

The scheduled LeadSquared import must complete that morning within two hours of validation. A second direct read reconciles unique paid IDs and attributes. At submission the worker checks evidence and membership again. A first attempt can begin only in the 9:00 minute. Later attempts need a confirmed temporary rejection or a new owner release.

Review recordings in the authorised source. Record a verified decision with its call time and audio offset to reuse it for unchanged evidence only. A changed history requires a new decision. Approving an unverified report does not create a reusable verdict. No audio is imported automatically.

Set `WA_DSU_CONTACTS` to JSON with keys performance and exceptions mapping to arrays of approved contact IDs. Empty by default. The reports group can receive verified schedule and metric answers. The Official Group always requires an edited owner reply. Messages from other contacts are excluded. Forwarding is reference only. An owner can take over a conversation or pause all hosted sending.

The assistant handles verified requests locally. Try “What’s scheduled?”, “Yesterday’s CPL”, “Check approvals” or “Compare BCA leads 2026-12-16 vs 2026-12-15”. A material change of at least 20% requires private review before commentary. To allow external intent classification of unmatched private questions only, set `WA_DSU_AI_MODEL` to an approved Gemini model with the app’s existing credentials. Model output has no authority to send or change settings. Browser dictation is optional and may use the browser vendor’s recognition service.

## Existing PC queue

Each legacy queue entry represents a single approved set of local reports for one account and one group. The server stores only the account, group display name, filenames, a key hash, time, operator and progress for this queue.

## Preparing another account

On the paired Windows sender, use a private folder outside the checkout and choose a new manifest filename for every set. Verify the account ID and exact name, the WhatsApp group name and JID, and the intended files. Run the following from the checkout with the project's Railway service environment (DATABASE_URL and RAILWAY_PUBLIC_DOMAIN).

    python scripts/wa_register.py <private-manifest.json> "<account name>" --account <id> --group "<group name>" --jid "<group JID>" --files <image.png> <report.xlsx>

Run scripts/wa_watch.ps1 -Manifest <private-manifest.json> on that PC. After the first local check, an admin can select the approved set in WA Scheduler, choose a one-time IST date within 30 days and schedule or cancel it. Prepare and schedule within one day of registration. This worker checks once a minute for 32 days. Keep the sender signed in, awake and connected. Remove the matching InsightDesk Watch task after completion. The worker never selects files by wildcard or accepts a new destination from the server.

## Fixed delivery and recovery

An existing fixed Windows trigger can be registered using the same command without the optional arguments. Its manifest already pins a Unix time, account, group, JID, key, paths and hashes. Do not install a watcher for it. The server only displays its state. To cancel a fixed delivery, disable its Windows task on the sender PC.

The sender uses the local WhatsApp bridge. After a five-minute grace period a missed run expires. A local journal prevents duplicate sends. Review the group and log before taking action on a partial or ambiguous send. Never delete a journal to retry. An acknowledgement means bridge acceptance, not recipient confirmation. If status sync fails after sending, running the same manifest again only syncs the journal.
