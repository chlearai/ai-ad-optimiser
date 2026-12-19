# WA Scheduler for DSU

**Design for owner review · 19 December 2026**

**Selected direction** — Premium Enterprise dashboard + Modern AI Workspace

Shekhar should be able to close his laptop, see which DSU reports went out, and step in only for decisions that need his authority. At 9 AM, a missing call recording in one report must never delay a verified report for the other group.

## The experience

Replace the Sakha card on the Operations Command Center with WA Scheduler. Remove the shortcut from InsightDesk. Keep Sakha itself and the underlying reporting services intact.

**Overview** opens first. The navy sidebar, teal primary actions and light workspace come from design B. Show the active client, connection health, the next two deliveries, file counts, approval queue, recent activity and reply volume. Show the time zone. Use words and icons alongside status colours. Keep Pause all visible on both screens.

**AI Assistant** opens as a full workspace from Ask AI or the sidebar. It uses design C’s indigo accents, conversation, voice input, suggested commands, private briefing and schedule. Keep the same navigation, owner and client. A decision made in either workspace is visible in both. Returning to Overview must preserve conversation context. On narrow screens, move navigation into a menu and stack the agenda below the conversation.

**Review evidence** shows the affected group, file, reason, supporting facts and what is missing. Only the owner can approve, keep on hold, reject or request correction. The pending report stays private. Approval of an explicitly unverified finding must preserve that label. Never substitute approval for missing source data, recipient verification or a valid attachment. A changed file, destination or underlying finding invalidates the approval.

Other tools cover Smart Inbox, Report Studio, Scheduler, Automations, Tasks, Clients & Groups, Analytics, Memory, Connections, Activity Log and Settings. The preview illustrates their relationship to the two main workspaces using sample data. It does not connect accounts or activate any automation.

**First release** — Support DSU, one sender, the two named groups, both report workflows and a private owner workspace. Include inbox takeover, the four command formats below, report previews, schedules, permission checks, reminders to the owner, approval tasks, activity history, reply counts and connection controls. Limit configuration to the DSU workflows. Additional clients, a second sender, custom workflow builders and expanded analytics can follow separately.

## What goes out

| Destination | Ordered attachments | Handling of replies |
|---|---|---|
| CHLEAR-DSU-Reports | Daily Performance image for each reporting day, Cumulative Performance image, Applications image | Autopilot for approved routine requests from authorised individuals |
| DSU \| CHLEAR - Official Group | Daily Lead Exceptions infographic, Unattempted Above 24 Hours Excel, Disposition Review Excel, Junk Analysis Excel | Monitor and draft. No automatic conversational replies |

The two scheduled deliveries have separate permissions from chat replies. Each bundle is tied to one verified group identifier, account, sender, reporting period and template version. Confirm identities on setup. A display name alone cannot establish a destination. Changes to audience or group identity require owner review before further sensitive delivery.

**Performance** uses DSU Course Performance and Applications in InsightDesk. Preserve existing table order, headers, formatting, campus totals, Indian currency and column selection. Use reported values and existing channel attribution and tax rules. Reconcile before rounding. Distinguish missing data from zero. No extra commentary. Compare image exports against the owner’s originals before enabling delivery.

**Lead Exceptions** uses InsightDesk Lead Intelligence, LeadSquared events and approved call evidence. Use unique paid Google and Meta leads created from season start through yesterday IST. Season start is currently 2 December 2026. Include the latest available activity at the morning evidence check. Reuse prior verified assessments only for unchanged evidence. Reassess new or changed cases.

1. Include leads older than 24 hours with no recorded outbound attempt. Split at 48 hours and above 72 hours using the existing DSU logic.
2. Compare actual call outcomes, timing and recorded dispositions. Distinguish confirmed discrepancies from those requiring clarification. Exclude disproved flags.
3. Review leads marked Junk against call recordings, transcripts and activity. Distinguish supported, partly supported and unverified reasons. Do not infer lack of interest from silence or missing audio.
4. Preserve the existing infographic, its percentages, overlap note, workbook schemas and date-based filenames. Reconcile counts to workbook rows and identify overlaps without double counting within a list. No enhanced comparison table, group reminders or contact with lead owners.

The DSU-specific checks and templates currently include separate laptop scripts. Port the processing to the hosted environment with licensed, authorised access to evidence and source data. Reuse the rules in dsu_exceptions.cjs, dsu_verdicts.py and dsu_escalation.py as reference fixtures. Never depend on yesterday’s local files or copy live student data into test fixtures.

## When it runs

All times use Asia/Kolkata. Monday through Saturday, excluding Karnataka public holidays with DSU-specific exceptions. Show the holiday source and date of last review. The owner can override a date, pause, resume, skip a run or request a one-off preview.

| Time | Automated work |
|---|---|
| 6:30 AM | Confirm source freshness and sender availability |
| 7:00 AM | Review lead and call evidence |
| 8:00 AM | Prepare both bundles independently |
| 8:30 AM | Validate counts, date coverage, attachment integrity and destinations. Alert the owner privately to exceptions |
| 8:55 AM | Recheck readiness and owner decisions |
| 9:00 AM | Dispatch each cleared bundle in order |
| 9:10 AM | Check acknowledgements. Escalate failures or uncertain delivery privately |

After a Sunday or holiday, include a separate daily table for each uncovered date in chronological order. A normal Monday has Saturday, Sunday, one cumulative image through Sunday, and one Applications image. Generate one current Lead Exceptions set. Do not resend a previous exception pack automatically. Treat a failed or held delivery separately from a planned holiday.

**Proposed recovery rule** — Before 9 AM, approval clears the reviewed version for its normal slot. After the slot, ask the owner to choose Send now or Skip when approving. Never release an old report automatically. When a new reporting day begins, retire any stale unsent version and flag uncovered dates for review. A global pause stops all outbound messages, including automatic replies, before the next submission. Continue preparation and show alerts in the dashboard, with email if needed. Resume has no automatic backlog replay.

## Proposed launch rules for approval

| Situation | What the scheduler does |
|---|---|
| An individual call has no recording or its meaning is unclear | Hold Lead Exceptions for Shekhar. Allow him to wait for evidence, request correction, reject, or approve that exact version with the reason visibly unverified. Keep the performance delivery independent. |
| An import is incomplete, source coverage cannot be established, totals conflict, or the recipient or file is unverified | Block the affected delivery until the issue is fixed and validation succeeds. An approval cannot bypass this check. |
| Source readiness | Require successful reads and a completed import covering every included date through yesterday IST. Require a successful same-day LeadSquared refresh less than two hours old at final validation and complete profiles and activity histories for the cohort. Accept zero only when a complete query confirms it. |
| Data changes after a review | Revalidate immediately before submission. Any change to the evidence that affects a finding, file content, period, audience or sending account cancels the prior approval. A refresh timestamp alone does not cancel it. |
| A sender reports a temporary failure | Retry only a confirmed rejection before 9:05 AM IST, or within five minutes of an owner-initiated immediate send. For partial delivery or an unknown acknowledgement, stop, reconcile each file by 9:10 AM for scheduled runs and alert Shekhar. Only an explicit owner action can send confirmed missing files after reconciliation. Never resend an accepted file. |
| A group asks about changing performance | Return verified figures and like-for-like comparisons automatically within the permitted scope. Privately draft explanations of changes of 20% or more in leads, cost per lead or cost per application, or changes from a zero baseline. Use absolute numbers when a percentage is undefined. Unsupported explanations always require review. This rule leaves the scheduled attachments unchanged. |

## Conversations and permissions

Shekhar is the sole owner. Start with only DSU active. Other clients, personal chats and unknown senders are excluded. Support individual permissions per verified contact, client, group, action and report. Default deny. No conversation participant gets command rights based on group membership. Limit intake to approved chats before AI processing or storage. Do not import unrelated history.

Accept authorised text, voice notes, forwarded content and dashboard commands. Verify the actor, context and intended group. Treat forwarded material as reference data. Require explicit owner instructions to act on it. The private command channel must distinguish owner input from the system’s own outbound messages. Use the authenticated dashboard if the connection cannot reliably establish that distinction.

Routine requests may return approved DSU reports, custom periods, course comparisons and verified metrics in the originating authorised group. Respect context, natural tone and recipient language. Take over manually to suspend AI replies in that conversation. No unsolicited follow-ups to other people. Complaints, explanations of material performance changes, deadlines and new recipients require private approval. Block cross-client information and ad hoc personal, budget or invoice disclosures. Scope the three student-level workbooks strictly to the approved scheduled bundle. Keep campaign edits, financial commitments and external task assignments out of automatic execution.

**Memory defaults** — Keep owner-approved rules until changed, conversation history for 90 days and completed tasks, audit and delivery metadata for one year. Provide inspect, correct and delete controls. Minimise lead details. Process audio and generated files transiently, protect them in transit and at rest, and purge temporary copies after resolution. Keep only redacted audit details and evidence references. These controls cover the scheduler’s copies. Delivered WhatsApp files remain under recipients’ control.

## Approaches considered

| Approach | Trade-off |
|---|---|
| Laptop only | Preserves local delivery, but fails when the laptop sleeps |
| Cloud API only | Simpler hosting, but support for the current number and existing groups is unverified |
| Selected cloud-first hybrid | Hosted processing plus an independent always-on sender. Preserves the laptop-off goal and allows another number later. Requires a compatible connection and additional operational controls |

The calendar-first design A made files easy to inspect. B places the pending decision beside the unaffected delivery. C handles natural-language requests well. The combined selection uses B for monitoring and C for direct work.

## Reliability and release boundaries

Use a durable schedule and per-attachment delivery ledger. Prevent duplicate claims across retries, reconnects and restarts. Separate prepared, held, submitted, acknowledged, delivered, failed and uncertain states. Only display delivery when supported by receipts. Retry only a confirmed failure before the delivery window closes. Hold a partial or uncertain send for reconciliation and never replay accepted files. Log source time, rule version, approval, recipient identifier, action and outcome without recording secrets.

**Feasibility gate** — The existing Windows sender uses an unofficial linked-device bridge. Do not move an account session or assume automatic group access. Confirm a supported, policy-compatible connection for the current number, both existing groups, attachments, reliable sender identity and private alerts. Verify protection of student data and sign off on hosting and processing costs before connecting production. If unavailable, keep the relevant capability disabled, present a private preview and ask the owner before changing delivery method. No fallback to an unapproved group or number.

**Rollout** — Validate with synthetic fixtures, then compare dry runs with approved DSU reports. Confirm receiving groups, sender, personal-data scope, calendar, private notification route and the first covered date. Retire overlapping legacy send triggers only at approved cutover. Test laptop-off operation, disconnects, duplicate callbacks, missed slots, holidays, permission revocation, manual takeover and the emergency stop. Require explicit go-live approval before enabling real sending. The implementation team chooses the internal job runner, persistence layout and UI components within these constraints.
