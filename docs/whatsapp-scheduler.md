# InsightDesk WhatsApp Scheduler

The admin control lives in the main InsightDesk header. Each queue entry represents a single approved set of local reports for one account and one group. The server stores only the account, group display name, filenames, a key hash, time, operator and progress. No lead records, WhatsApp session data or file contents are uploaded by this feature.

## Preparing another account

On the paired Windows sender, use a private folder outside the checkout and choose a new manifest filename for every set. Verify the account ID and exact name, the WhatsApp group name and JID, and the intended files. Run the following from the checkout with the project's Railway service environment (DATABASE_URL and RAILWAY_PUBLIC_DOMAIN).

    python scripts/wa_register.py <private-manifest.json> "<account name>" --account <id> --group "<group name>" --jid "<group JID>" --files <image.png> <report.xlsx>

Run scripts/wa_watch.ps1 -Manifest <private-manifest.json> on that PC. After the first local check, an admin can select the approved set in InsightDesk, choose a one-time IST date within 30 days and schedule or cancel it. Prepare and schedule within one day of registration. This worker checks once a minute for 32 days. Keep the sender signed in, awake and connected. Remove the matching InsightDesk Watch task after completion. The worker never selects files by wildcard or accepts a new destination from the server.

## Fixed delivery and recovery

An existing fixed Windows trigger can be registered using the same command without the optional arguments. Its manifest already pins a Unix time, account, group, JID, key, paths and hashes. Do not install a watcher for it. The server only displays its state. To cancel a fixed delivery, disable its Windows task on the sender PC.

The sender uses the local WhatsApp bridge. After a five-minute grace period a missed run expires. A local journal prevents duplicate sends. Review the group and log before taking action on a partial or ambiguous send. Never delete a journal to retry. An acknowledgement means bridge acceptance, not recipient confirmation. If status sync fails after sending, running the same manifest again only syncs the journal.
