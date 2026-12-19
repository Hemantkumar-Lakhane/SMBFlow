# Event-to-Social Campaign Workflow

## Goal

Help an outreach or marketing team find relevant moments in the next few weeks and prepare platform-specific company posts for review. The workflow is on demand. It does not monitor calendars continuously, auto-publish, or claim that a draft has been scheduled on a social network.

## Product behavior

1. Organization settings hold region, industry, target audience, content interests, timezone, and optional company milestones. Google calendars are discovered automatically from the connected account.
2. The user chooses a 7, 15, or 30 day horizon and one or more of LinkedIn, Instagram, X, and YouTube.
3. The workflow considers regional public holidays fetched from a keyless calendar API, a curated set of fixed-date India/global observances, saved one-time or annual company dates, and visible events across calendars available to the connected Google account.
4. Relevance is evaluated against the saved organization context. Irrelevant moments are omitted. For every selected event, the campaign creates one tailored draft per selected platform.
5. Drafts and a visual direction are shown in a review queue. Captions can be edited, copied, approved, or rejected. Approval records are written to the tenant's Action Center records; approval does not publish or schedule externally.
6. Re-running a campaign suppresses drafts for the same event and platform already created in earlier runs. A changed annual date is a new event in its new year.
7. The campaign page displays a pipeline timeline for profile loading, calendar/event sourcing, copy generation, per-post image and video generation, and human review. Media stages reflect persisted job outcomes as they finish.

## Event sources and safeguards

- **Public holidays and observances:** India uses central gazetted/restricted holidays from the India holidays API (which cites RBI and government notifications); other supported ISO country codes use Nager.Date. Curated fixed-date items supplement either source. The workflow does not attempt to calculate sports fixtures.
- **Company milestones:** Use `YYYY-MM-DD` for a one-off date and `MM-DD` for an annual date. The description is supplied by the organization and is only used as context for that milestone.
- **Google Calendar:** Uses the existing organization Google Workspace/Calendar OAuth connection. It discovers calendars on the account's Calendar UI list through `calendarList.list` and reads each calendar within the requested local date window. Public calendars are included after the user subscribes to them in Google Calendar. Event descriptions, attendee lists, organizer details, and explicitly private events are excluded. Calendar failure is shown in pipeline status and does not block holiday/company-date campaigns.
- **Tenant scope:** Settings, run history, and approval records are scoped to the authenticated organization. No organization identifier is accepted from the browser as an authority.
- **Human review:** Draft creation is the only side effect. There is no automatic social posting or scheduling in this workflow.
- **No duplicate drafts:** A stable event/platform fingerprint suppresses the same combination on future runs.

## Implementation map

| Area | Implementation |
| --- | --- |
| Backend workflow endpoints | `GET/PUT /api/v1/workflows/event-social-campaign/settings`, `POST /run`, `GET /runs/{id}`, `POST /runs/{id}/posts/{post_id}/review` |
| Persistent settings | `organizations.profile_config.event_social_campaign` |
| Persistent run/review | `WorkflowInstance` plus one `ApprovalItem` per generated post |
| Calendar discovery and range support | `GoogleWorkspaceConnector.read("calendars")` discovers the account's calendars; `read("events", filters)` supports `time_min`/`time_max` |
| Workflow discovery | Workflow manifest, catalog seed, plan entitlements, global scope seed, and Workflow Library card |
| User experience | `/workflows/event_social_campaign` |

## Run request and result

Run request:

```json
{
  "horizon_days": 7,
  "platforms": ["LinkedIn", "Instagram", "X"]
}
```

The result contains the workflow instance ID, source events, generated posts, and calendar connection/read counts. Each post has an event ID/name/date/source, platform, relevance rationale, caption, hashtags, visual brief, and review status. A no-event window returns `no_relevant_events` without inventing events or posts.

## Deferred follow-on work

- Expand the observance catalog using a maintained, verified regional source, including movable dates and more regions.
- Add optional verified sports-fixture providers. Do not infer start dates from a user's vague phrase such as “cricket starts.”
- Add direct publishing/scheduling only when the specific platform connection has write permissions, with platform-specific validation and explicit final confirmation.
- Add scheduled recurring scans only as a separate opt-in capability; it is outside the initial on-demand workflow.

Image generation and platform-sized FFmpeg video rendering are implemented as per-post background jobs. Their progress and outcomes appear in the campaign pipeline and on each post card.

## Acceptance criteria

- Region, audience, industry, interests, timezone, and company dates persist per organization; calendars are discovered from the connected account.
- 7/15/30 day runs use the organization's local date window and return only matching source events.
- Private calendar events and sensitive calendar fields do not enter model context or response payloads.
- A disconnected or unreadable calendar leaves curated/company event generation available and is clearly reflected in the UI.
- The model can skip weak-fit observances, and its event references must match the supplied candidate IDs.
- Generated captions are platform-specific; there is at most one post for each event/platform per run and no duplicate fingerprint across prior runs.
- Draft edits and approve/reject decisions persist to both the workflow context and its tenant-scoped review item.
- No draft is labeled published or scheduled, and no external social write occurs.
- Workflow appears in the Global marketing workflow catalog and starter plan entitlements.
