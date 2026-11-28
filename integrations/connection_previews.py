"""
integrations/connection_previews.py
===================================
Read-only live verification and structured UI preview builders for all
supported integrations (Google Workspace apps, YouTube Studio & Analytics,
GA4, AI providers, messaging, CRM, Stripe, Recall.ai, Serper, REST).

Security guarantees:
- Strictly READ-ONLY operations against connected providers (never mutates user data).
- Extracts plain-text snippets/bodies only; strips HTML tags and script markup.
- Never echoes decrypted API keys, bot tokens, or OAuth tokens into responses.
"""

from __future__ import annotations

import asyncio
import base64
import html
import re
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx


_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")


def _strip_html_text(raw: str, limit: int = 500) -> str:
    if not raw:
        return ""
    cleaned = html.unescape(_TAG_RE.sub(" ", raw))
    cleaned = _WS_RE.sub(" ", cleaned).strip()
    return cleaned[:limit]


def _decode_b64url(data: str) -> str:
    if not data:
        return ""
    try:
        padded = data + "=" * (-len(data) % 4)
        return base64.urlsafe_b64decode(padded.encode("utf-8")).decode("utf-8", errors="replace")
    except Exception:
        return ""


def _extract_gmail_plain_body(payload: dict[str, Any], limit: int = 650) -> str:
    """Recursively extract safe plain-text body preview from Gmail message payload."""
    if not isinstance(payload, dict):
        return ""
    mime = (payload.get("mimeType") or "").lower()
    body_data = (payload.get("body") or {}).get("data") or ""
    if mime == "text/plain" and body_data:
        text = _decode_b64url(body_data).strip()
        if text:
            return re.sub(r"\n{3,}", "\n\n", text)[:limit]

    parts = payload.get("parts") or []
    # Prefer text/plain over text/html across multipart trees
    for part in parts:
        res = _extract_gmail_plain_body(part, limit=limit)
        if res:
            return res

    if mime == "text/html" and body_data:
        return _strip_html_text(_decode_b64url(body_data), limit=limit)
    if body_data:
        return _strip_html_text(_decode_b64url(body_data), limit=limit)
    return ""


def _parse_sender(frm_raw: str) -> tuple[str, str]:
    raw = (frm_raw or "").strip()
    if "<" in raw and ">" in raw:
        name = raw.split("<", 1)[0].strip().strip('"').strip("'")
        email = raw.split("<", 1)[1].split(">", 1)[0].strip()
        return (name or email), email
    return raw or "Unknown Sender", (raw if "@" in raw else "")


def _fmt_bytes(num_bytes: Any) -> str:
    try:
        val = float(num_bytes or 0)
    except (TypeError, ValueError):
        return ""
    if val <= 0:
        return "0 B"
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if val < 1024.0:
            return f"{val:.1f} {unit}" if unit in ("GB", "TB") else f"{int(round(val))} {unit}"
        val /= 1024.0
    return f"{val:.1f} PB"


def _fmt_compact_number(val: Any) -> str:
    try:
        n = int(val or 0)
    except (TypeError, ValueError):
        return "0"
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f}M"
    if n >= 1_000:
        return f"{n / 1_000:.1f}K"
    return f"{n:,}"


def _drive_kind_label(mime_type: str) -> str:
    mt = (mime_type or "").lower()
    mapping = {
        "application/vnd.google-apps.document": "Google Doc",
        "application/vnd.google-apps.spreadsheet": "Google Sheet",
        "application/vnd.google-apps.presentation": "Google Slides",
        "application/vnd.google-apps.form": "Google Form",
        "application/vnd.google-apps.folder": "Folder",
        "application/pdf": "PDF",
    }
    if mt in mapping:
        return mapping[mt]
    if mt.startswith("image/"):
        return "Image"
    if mt.startswith("video/"):
        return "Video"
    return mt.split("/")[-1].replace("google-apps.", "").upper()[:14] or "File"


def _extract_doc_excerpt(doc_json: dict[str, Any], limit: int = 420) -> str:
    chunks: list[str] = []
    for block in (doc_json.get("body") or {}).get("content", []):
        para = block.get("paragraph")
        if not para:
            continue
        for el in para.get("elements", []):
            txt = ((el.get("textRun") or {}).get("content") or "").strip()
            if txt:
                chunks.append(txt)
        if sum(len(c) for c in chunks) >= limit:
            break
    return " ".join(chunks)[:limit].strip()


async def build_gmail_preview(
    client: httpx.AsyncClient,
    headers: dict[str, str],
    profile: dict[str, Any],
    include_preview: bool = True,
) -> dict[str, Any]:
    preview_items: list[str] = []
    preview_rows: list[dict[str, Any]] = []
    emails: list[dict[str, Any]] = []

    if include_preview:
        try:
            msg_list = await client.get(
                "https://gmail.googleapis.com/gmail/v1/users/me/messages",
                params={"maxResults": 10, "q": "in:inbox"},
                headers=headers,
            )
            if msg_list.status_code == 200:
                ids = [m["id"] for m in msg_list.json().get("messages", [])[:10]]
                full_resps = await asyncio.gather(
                    *[
                        client.get(
                            f"https://gmail.googleapis.com/gmail/v1/users/me/messages/{mid}",
                            params={"format": "full"},
                            headers=headers,
                        )
                        for mid in ids
                    ],
                    return_exceptions=True,
                )
                for mr in full_resps:
                    if isinstance(mr, Exception) or mr.status_code != 200:
                        continue
                    mjson = mr.json()
                    payload = mjson.get("payload") or {}
                    hdrs = {h.get("name", ""): h.get("value", "") for h in payload.get("headers", [])}
                    subj = hdrs.get("Subject") or "(No Subject)"
                    frm_raw = hdrs.get("From") or ""
                    from_name, from_email = _parse_sender(frm_raw)
                    to_raw = hdrs.get("To") or ""
                    date_raw = hdrs.get("Date") or ""
                    date_short = " ".join(date_raw.split()[:4]) if date_raw else ""
                    snippet = html.unescape(mjson.get("snippet") or "")
                    body_preview = _extract_gmail_plain_body(payload) or snippet
                    labels = mjson.get("labelIds") or []
                    tid = mjson.get("threadId") or mjson.get("id")
                    url = f"https://mail.google.com/mail/u/0/#inbox/{tid}" if tid else "https://mail.google.com"

                    cat = "primary"
                    if "CATEGORY_PROMOTIONS" in labels:
                        cat = "promotions"
                    elif "CATEGORY_SOCIAL" in labels:
                        cat = "social"
                    elif "CATEGORY_UPDATES" in labels:
                        cat = "updates"

                    preview_items.append(f"{subj} — {from_name}" if from_name else subj)
                    preview_rows.append({
                        "title": subj,
                        "subtitle": from_name,
                        "snippet": snippet,
                        "meta": date_short,
                        "url": url,
                    })
                    emails.append({
                        "id": mjson.get("id"),
                        "subject": subj,
                        "from_name": from_name,
                        "from_email": from_email,
                        "to": to_raw,
                        "date": date_short,
                        "snippet": snippet,
                        "body": body_preview,
                        "unread": "UNREAD" in labels,
                        "starred": "STARRED" in labels,
                        "important": "IMPORTANT" in labels,
                        "category": cat,
                        "url": url,
                    })
        except Exception:
            pass

    return {
        "email": profile.get("emailAddress"),
        "messages_total": profile.get("messagesTotal"),
        "external_url": "https://mail.google.com",
        "external_label": "Open Gmail",
        "preview_items": preview_items,
        "preview_rows": preview_rows,
        "preview": {
            "view_type": "gmail",
            "account": {
                "email": profile.get("emailAddress"),
                "messages_total": profile.get("messagesTotal"),
                "threads_total": profile.get("threadsTotal"),
            },
            "metrics": [
                {"label": "Inbox Snapshot", "value": f"{len(emails)} recent"},
                {"label": "Total Messages", "value": _fmt_compact_number(profile.get("messagesTotal"))},
                {"label": "Threads", "value": _fmt_compact_number(profile.get("threadsTotal"))},
            ],
            "items": emails,
        },
    }


async def build_calendar_preview(
    client: httpx.AsyncClient,
    headers: dict[str, str],
    calendars: list[dict[str, Any]],
    include_preview: bool = True,
) -> dict[str, Any]:
    preview_items: list[str] = []
    preview_rows: list[dict[str, Any]] = []
    events: list[dict[str, Any]] = []
    primary_tz = next((c.get("timeZone") for c in calendars if c.get("primary")), "") or "Local Time"

    if include_preview:
        try:
            now_iso = datetime.now(timezone.utc).isoformat()
            ev_resp = await client.get(
                "https://www.googleapis.com/calendar/v3/calendars/primary/events",
                params={"maxResults": 5, "singleEvents": "true", "orderBy": "startTime", "timeMin": now_iso},
                headers=headers,
            )
            if ev_resp.status_code == 200:
                for ev in ev_resp.json().get("items", [])[:5]:
                    start = ev.get("start", {}).get("dateTime") or ev.get("start", {}).get("date") or ""
                    end = ev.get("end", {}).get("dateTime") or ev.get("end", {}).get("date") or ""
                    title = ev.get("summary") or "(Untitled event)"
                    when = start[:16].replace("T", " ") if start else ""
                    day_num = start[8:10] if len(start) >= 10 else "--"
                    month_label = ""
                    if len(start) >= 7:
                        try:
                            month_label = datetime.strptime(start[:10], "%Y-%m-%d").strftime("%b").upper()
                        except Exception:
                            month_label = ""
                    time_range = "All day"
                    if "T" in start:
                        s_t = start[11:16]
                        e_t = end[11:16] if "T" in end else ""
                        time_range = f"{s_t} – {e_t}" if e_t else s_t

                    meet_link = ev.get("hangoutLink") or ""
                    if not meet_link:
                        for ep in (ev.get("conferenceData") or {}).get("entryPoints", []):
                            if ep.get("entryPointType") == "video":
                                meet_link = ep.get("uri") or ""
                                break

                    preview_items.append(f"{title} ({when})" if when else title)
                    preview_rows.append({
                        "title": title,
                        "subtitle": ev.get("organizer", {}).get("email", "Primary Calendar"),
                        "snippet": ev.get("location") or "",
                        "meta": when,
                        "url": ev.get("htmlLink") or "https://calendar.google.com",
                    })
                    events.append({
                        "id": ev.get("id"),
                        "title": title,
                        "month": month_label,
                        "day": day_num,
                        "time_range": time_range,
                        "location": ev.get("location") or "",
                        "organizer": (ev.get("organizer") or {}).get("displayName") or (ev.get("organizer") or {}).get("email") or "Primary Calendar",
                        "attendees_count": len(ev.get("attendees") or []),
                        "meet_link": meet_link,
                        "url": ev.get("htmlLink") or "https://calendar.google.com",
                    })
        except Exception:
            pass

    return {
        "calendars_count": len(calendars),
        "external_url": "https://calendar.google.com",
        "external_label": "Open Calendar",
        "preview_items": preview_items,
        "preview_rows": preview_rows,
        "preview": {
            "view_type": "calendar",
            "account": {"timezone": primary_tz, "calendars": [c.get("summary") for c in calendars[:5] if c.get("summary")]},
            "metrics": [
                {"label": "Calendars", "value": str(len(calendars))},
                {"label": "Upcoming Shown", "value": str(len(events))},
                {"label": "Timezone", "value": primary_tz},
            ],
            "items": events,
        },
    }


async def build_drive_family_preview(
    client: httpx.AsyncClient,
    headers: dict[str, str],
    tool_name: str,
    about_data: dict[str, Any],
    include_preview: bool = True,
) -> dict[str, Any]:
    u = about_data.get("user") or {}
    quota = about_data.get("storageQuota") or {}
    mime_map = {
        "google_docs": "mimeType='application/vnd.google-apps.document' and trashed=false",
        "google_sheets": "mimeType='application/vnd.google-apps.spreadsheet' and trashed=false",
        "google_slides": "mimeType='application/vnd.google-apps.presentation' and trashed=false",
        "google_forms": "mimeType='application/vnd.google-apps.form' and trashed=false",
        "google_drive": "trashed=false",
    }
    ext_urls = {
        "google_docs": ("https://docs.google.com", "Open Docs"),
        "google_sheets": ("https://sheets.google.com", "Open Sheets"),
        "google_slides": ("https://slides.google.com", "Open Slides"),
        "google_forms": ("https://docs.google.com/forms", "Open Forms"),
        "google_drive": ("https://drive.google.com", "Open Drive"),
    }

    preview_items: list[str] = []
    preview_rows: list[dict[str, Any]] = []
    files: list[dict[str, Any]] = []
    doc_excerpt = ""
    sheet_table: dict[str, Any] | None = None

    if include_preview:
        try:
            f_resp = await client.get(
                "https://www.googleapis.com/drive/v3/files",
                params={
                    "q": mime_map[tool_name],
                    "pageSize": 5,
                    "orderBy": "modifiedTime desc",
                    "fields": "files(id,name,mimeType,size,modifiedTime,webViewLink,owners(displayName))",
                },
                headers=headers,
            )
            if f_resp.status_code == 200:
                raw_files = f_resp.json().get("files", [])[:5]
                for f in raw_files:
                    name = f.get("name") or "Untitled"
                    mod = (f.get("modifiedTime") or "")[:10]
                    kind = _drive_kind_label(f.get("mimeType") or "")
                    owner = ((f.get("owners") or [{}])[0]).get("displayName") or ""
                    url = f.get("webViewLink") or ext_urls[tool_name][0]
                    preview_items.append(name)
                    preview_rows.append({
                        "title": name,
                        "subtitle": kind,
                        "snippet": owner,
                        "meta": mod,
                        "url": url,
                    })
                    files.append({
                        "id": f.get("id"),
                        "name": name,
                        "kind": kind,
                        "size": _fmt_bytes(f.get("size")),
                        "modified": mod,
                        "owner": owner,
                        "url": url,
                    })

                if files:
                    top_id = files[0].get("id")
                    if tool_name == "google_docs" and top_id:
                        try:
                            d_r = await client.get(f"https://docs.googleapis.com/v1/documents/{top_id}", headers=headers)
                            if d_r.status_code == 200:
                                doc_excerpt = _extract_doc_excerpt(d_r.json())
                        except Exception:
                            pass
                    elif tool_name == "google_sheets" and top_id:
                        try:
                            s_meta = await client.get(
                                f"https://sheets.googleapis.com/v4/spreadsheets/{top_id}",
                                params={"fields": "properties.title,sheets.properties(title,gridProperties)"},
                                headers=headers,
                            )
                            if s_meta.status_code == 200:
                                sm = s_meta.json()
                                tabs = [s.get("properties", {}).get("title") for s in sm.get("sheets", []) if s.get("properties", {}).get("title")]
                                first_tab = tabs[0] if tabs else "Sheet1"
                                quoted_tab = f"'{first_tab.replace(chr(39), chr(39)*2)}'"
                                val_r = await client.get(
                                    f"https://sheets.googleapis.com/v4/spreadsheets/{top_id}/values/{quoted_tab}!A1:E6",
                                    headers=headers,
                                )
                                rows_vals = val_r.json().get("values", []) if val_r.status_code == 200 else []
                                sheet_table = {
                                    "title": files[0]["name"],
                                    "tabs": tabs[:6],
                                    "active_tab": first_tab,
                                    "rows": [[str(c)[:60] for c in r[:5]] for r in rows_vals[:6]],
                                }
                        except Exception:
                            pass
                    elif tool_name == "google_slides" and top_id:
                        try:
                            sl_r = await client.get(
                                f"https://presentations.googleapis.com/v1/presentations/{top_id}",
                                params={"fields": "title,slides.objectId"},
                                headers=headers,
                            )
                            if sl_r.status_code == 200:
                                files[0]["meta_badge"] = f"{len(sl_r.json().get('slides', []))} slides"
                        except Exception:
                            pass
                    elif tool_name == "google_forms" and top_id:
                        try:
                            fm_r = await client.get(
                                f"https://forms.googleapis.com/v1/forms/{top_id}",
                                params={"fields": "info,items.itemId"},
                                headers=headers,
                            )
                            if fm_r.status_code == 200:
                                fdata = fm_r.json()
                                files[0]["meta_badge"] = f"{len(fdata.get('items', []))} questions"
                                doc_excerpt = ((fdata.get("info") or {}).get("description") or "")[:300]
                        except Exception:
                            pass
        except Exception:
            pass

    view_type = {
        "google_drive": "drive",
        "google_docs": "docs",
        "google_sheets": "sheets",
        "google_slides": "slides",
        "google_forms": "forms",
    }[tool_name]

    usage = int(quota.get("usage") or 0) if str(quota.get("usage") or "0").isdigit() else 0
    limit_q = int(quota.get("limit") or 0) if str(quota.get("limit") or "0").isdigit() else 0
    pct = round((usage / limit_q) * 100, 1) if limit_q > 0 else None

    metrics = [
        {"label": "Recent Files", "value": str(len(files))},
        {"label": "Owner", "value": (u.get("emailAddress") or "Connected").split("@")[0]},
    ]
    if usage > 0:
        metrics.append({
            "label": "Drive Storage",
            "value": f"{_fmt_bytes(usage)} / {_fmt_bytes(limit_q)}" if limit_q else _fmt_bytes(usage),
        })

    return {
        "email": u.get("emailAddress"),
        "external_url": ext_urls[tool_name][0],
        "external_label": ext_urls[tool_name][1],
        "preview_items": preview_items,
        "preview_rows": preview_rows,
        "preview": {
            "view_type": view_type,
            "account": {
                "email": u.get("emailAddress"),
                "display_name": u.get("displayName"),
                "storage_used": _fmt_bytes(usage) if usage else None,
                "storage_limit": _fmt_bytes(limit_q) if limit_q else None,
                "storage_pct": pct,
            },
            "metrics": metrics,
            "items": files,
            "excerpt": doc_excerpt or None,
            "table": sheet_table,
        },
    }


async def build_youtube_preview(
    client: httpx.AsyncClient,
    headers: dict[str, str],
    channels: list[dict[str, Any]],
    include_preview: bool = True,
) -> dict[str, Any]:
    preview_items: list[str] = []
    preview_rows: list[dict[str, Any]] = []
    channel_info: dict[str, Any] = {}
    videos: list[dict[str, Any]] = []
    analytics_28d: dict[str, Any] = {}

    ch = channels[0] if channels else {}
    ch_id = ch.get("id", "")
    snip = ch.get("snippet") or {}
    stats = ch.get("statistics") or {}
    thumbs = snip.get("thumbnails") or {}
    avatar = (thumbs.get("medium") or thumbs.get("default") or {}).get("url")
    subs = stats.get("subscriberCount") or "0"
    total_views = stats.get("viewCount") or "0"
    vid_count = stats.get("videoCount") or "0"

    if ch:
        title = snip.get("title") or "YouTube Channel"
        channel_info = {
            "id": ch_id,
            "title": title,
            "handle": snip.get("customUrl") or "",
            "avatar": avatar,
            "subscribers": _fmt_compact_number(subs),
            "total_views": _fmt_compact_number(total_views),
            "video_count": _fmt_compact_number(vid_count),
            "url": f"https://www.youtube.com/channel/{ch_id}" if ch_id else "https://studio.youtube.com",
        }

    for item in channels[:3]:
        it_snip = item.get("snippet") or {}
        it_stats = item.get("statistics") or {}
        t = it_snip.get("title") or "YouTube Channel"
        s = it_stats.get("subscriberCount") or "0"
        v = it_stats.get("videoCount") or "0"
        preview_items.append(f"{t} ({s} subscribers)")
        preview_rows.append({
            "title": t,
            "subtitle": f"{_fmt_compact_number(s)} subscribers · {v} videos",
            "snippet": f"{_fmt_compact_number(it_stats.get('viewCount'))} total views",
            "meta": it_snip.get("customUrl") or "Channel",
            "url": f"https://www.youtube.com/channel/{item.get('id', '')}",
        })

    if include_preview and ch:
        # 1. Fetch latest 3 uploaded videos + live per-video statistics
        uploads_pl = ((ch.get("contentDetails") or {}).get("relatedPlaylists") or {}).get("uploads")
        if uploads_pl:
            try:
                pl_r = await client.get(
                    "https://www.googleapis.com/youtube/v3/playlistItems",
                    params={"part": "snippet,contentDetails", "playlistId": uploads_pl, "maxResults": 3},
                    headers=headers,
                )
                if pl_r.status_code == 200:
                    vid_ids = [
                        (p.get("contentDetails") or {}).get("videoId")
                        for p in pl_r.json().get("items", [])[:3]
                        if (p.get("contentDetails") or {}).get("videoId")
                    ]
                    if vid_ids:
                        vr = await client.get(
                            "https://www.googleapis.com/youtube/v3/videos",
                            params={"part": "snippet,statistics", "id": ",".join(vid_ids)},
                            headers=headers,
                        )
                        if vr.status_code == 200:
                            for v in vr.json().get("items", []):
                                vs = v.get("snippet") or {}
                                vst = v.get("statistics") or {}
                                vt = vs.get("thumbnails") or {}
                                videos.append({
                                    "id": v.get("id"),
                                    "title": vs.get("title") or "Untitled Video",
                                    "published": (vs.get("publishedAt") or "")[:10],
                                    "thumbnail": (vt.get("medium") or vt.get("default") or {}).get("url"),
                                    "views": _fmt_compact_number(vst.get("viewCount")),
                                    "likes": _fmt_compact_number(vst.get("likeCount")),
                                    "comments": _fmt_compact_number(vst.get("commentCount")),
                                    "url": f"https://www.youtube.com/watch?v={v.get('id')}",
                                })
            except Exception:
                pass

        # 2. Fetch 28-day YouTube Analytics API time series when authorized
        try:
            end_d = datetime.now(timezone.utc).date()
            start_d = end_d - timedelta(days=28)
            ya_r = await client.get(
                "https://youtubeanalytics.googleapis.com/v2/reports",
                params={
                    "ids": "channel==MINE",
                    "startDate": start_d.isoformat(),
                    "endDate": end_d.isoformat(),
                    "metrics": "views,estimatedMinutesWatched,averageViewDuration,subscribersGained,subscribersLost",
                    "dimensions": "day",
                    "sort": "day",
                },
                headers=headers,
            )
            if ya_r.status_code == 200:
                yrows = ya_r.json().get("rows") or []
                v28 = sum(int(r[1] or 0) for r in yrows)
                mins28 = sum(int(r[2] or 0) for r in yrows)
                avg_dur = int(sum(int(r[3] or 0) for r in yrows) / len(yrows)) if yrows else 0
                net_subs = sum(int(r[4] or 0) - int(r[5] or 0) for r in yrows)
                analytics_28d = {
                    "available": True,
                    "views_28d": _fmt_compact_number(v28),
                    "watch_hours_28d": f"{round(mins28 / 60.0, 1)}h",
                    "avg_view_sec": f"{avg_dur // 60}:{avg_dur % 60:02d}",
                    "net_subs_28d": f"+{net_subs}" if net_subs >= 0 else str(net_subs),
                    "daily": [{"day": str(r[0])[-5:], "views": int(r[1] or 0)} for r in yrows[-14:]],
                }
        except Exception:
            pass

    metrics = [
        {"label": "Subscribers", "value": _fmt_compact_number(subs)},
        {"label": "Total Views", "value": _fmt_compact_number(total_views)},
        {"label": "Videos", "value": _fmt_compact_number(vid_count)},
    ]
    if analytics_28d.get("available"):
        metrics.append({"label": "Views (28d)", "value": analytics_28d["views_28d"]})
        metrics.append({"label": "Watch Time (28d)", "value": analytics_28d["watch_hours_28d"]})
        metrics.append({"label": "Net Subs (28d)", "value": analytics_28d["net_subs_28d"]})

    return {
        "external_url": "https://studio.youtube.com",
        "external_label": "Open YouTube Studio",
        "preview_items": preview_items,
        "preview_rows": preview_rows,
        "preview": {
            "view_type": "youtube",
            "account": channel_info,
            "metrics": metrics,
            "analytics": analytics_28d or {"available": False},
            "items": videos,
        },
    }


async def build_analytics_preview(
    client: httpx.AsyncClient,
    headers: dict[str, str],
    summaries: list[dict[str, Any]],
    include_preview: bool = True,
) -> dict[str, Any]:
    preview_items: list[str] = []
    preview_rows: list[dict[str, Any]] = []
    properties: list[dict[str, Any]] = []
    report_metrics: list[dict[str, str]] = []

    first_prop_resource = None
    for acc in summaries[:5]:
        acc_name = acc.get("displayName") or "GA4 Account"
        props = acc.get("propertySummaries") or []
        preview_items.append(f"{acc_name} ({len(props)} properties)")
        preview_rows.append({
            "title": acc_name,
            "subtitle": ", ".join(p.get("displayName", "") for p in props[:2]) or "GA4",
            "snippet": "",
            "meta": f"{len(props)} props",
            "url": "https://analytics.google.com",
        })
        for p in props[:3]:
            if not first_prop_resource and p.get("property"):
                first_prop_resource = p["property"]
            properties.append({
                "account": acc_name,
                "name": p.get("displayName") or "GA4 Property",
                "property_id": p.get("property") or "",
                "type": p.get("propertyType") or "GA4",
            })

    if include_preview and first_prop_resource:
        try:
            rep = await client.post(
                f"https://analyticsdata.googleapis.com/v1beta/{first_prop_resource}:runReport",
                headers=headers,
                json={
                    "dateRanges": [{"startDate": "7daysAgo", "endDate": "today"}],
                    "metrics": [{"name": "activeUsers"}, {"name": "sessions"}, {"name": "screenPageViews"}],
                },
            )
            if rep.status_code == 200:
                vals = ((rep.json().get("rows") or [{}])[0]).get("metricValues") or []
                if len(vals) >= 3:
                    report_metrics = [
                        {"label": "Active Users (7d)", "value": _fmt_compact_number(vals[0].get("value"))},
                        {"label": "Sessions (7d)", "value": _fmt_compact_number(vals[1].get("value"))},
                        {"label": "Page Views (7d)", "value": _fmt_compact_number(vals[2].get("value"))},
                    ]
        except Exception:
            pass

    if not report_metrics:
        report_metrics = [
            {"label": "GA4 Accounts", "value": str(len(summaries))},
            {"label": "Properties", "value": str(len(properties))},
        ]

    return {
        "external_url": "https://analytics.google.com",
        "external_label": "Open Analytics",
        "preview_items": preview_items,
        "preview_rows": preview_rows,
        "preview": {
            "view_type": "analytics",
            "metrics": report_metrics,
            "items": properties,
        },
    }


async def build_workspace_preview(
    client: httpx.AsyncClient,
    headers: dict[str, str],
    email: str | None,
    matched_apps: list[str],
    all_subtool_labels: list[tuple[str, str]],
    include_preview: bool = True,
) -> dict[str, Any]:
    drive_used = None
    drive_limit = None
    unread_count = None
    upcoming_count = None

    if include_preview:
        async def _safe_get(url: str, params: dict[str, Any] | None = None):
            try:
                return await client.get(url, params=params, headers=headers)
            except Exception:
                return None

        now_iso = datetime.now(timezone.utc).isoformat()
        drive_r, gmail_r, cal_r = await asyncio.gather(
            _safe_get("https://www.googleapis.com/drive/v3/about?fields=storageQuota"),
            _safe_get("https://gmail.googleapis.com/gmail/v1/users/me/messages", {"q": "is:unread in:inbox", "maxResults": 10})
            if "gmail" in matched_apps else asyncio.sleep(0, result=None),
            _safe_get("https://www.googleapis.com/calendar/v3/calendars/primary/events", {"maxResults": 5, "singleEvents": "true", "timeMin": now_iso})
            if "google_calendar" in matched_apps else asyncio.sleep(0, result=None),
        )
        if drive_r and getattr(drive_r, "status_code", 0) == 200:
            sq = drive_r.json().get("storageQuota") or {}
            drive_used = _fmt_bytes(sq.get("usage"))
            drive_limit = _fmt_bytes(sq.get("limit"))
        if gmail_r and getattr(gmail_r, "status_code", 0) == 200:
            unread_count = gmail_r.json().get("resultSizeEstimate")
        if cal_r and getattr(cal_r, "status_code", 0) == 200:
            upcoming_count = len(cal_r.json().get("items") or [])

        subviews: dict[str, Any] = {}
        if "gmail" in matched_apps:
            try:
                prof_r = await _safe_get("https://gmail.googleapis.com/gmail/v1/users/me/profile")
                if prof_r and getattr(prof_r, "status_code", 0) == 200:
                    gp = await build_gmail_preview(client, headers, prof_r.json(), include_preview=True)
                    subviews["gmail"] = gp.get("preview")
            except Exception:
                pass

    matched_set = set(matched_apps)
    apps_matrix = [
        {"tool_name": t_key, "display_name": t_label, "connected": t_key in matched_set}
        for t_key, t_label in all_subtool_labels
    ]
    metrics = [{"label": "Connected Apps", "value": f"{len(matched_apps)} / {len(all_subtool_labels)}"}]
    if unread_count is not None:
        metrics.append({"label": "Inbox Unread", "value": str(unread_count)})
    if upcoming_count is not None:
        metrics.append({"label": "Upcoming Events", "value": str(upcoming_count)})
    if drive_used:
        metrics.append({"label": "Drive Usage", "value": f"{drive_used} / {drive_limit}" if drive_limit else drive_used})

    return {
        "external_url": "https://workspace.google.com",
        "external_label": "Open Google Workspace",
        "preview": {
            "view_type": "workspace",
            "account": {"email": email},
            "metrics": metrics,
            "items": apps_matrix,
            "subviews": subviews,
        },
    }


async def build_meet_preview(
    client: httpx.AsyncClient,
    headers: dict[str, str],
    include_preview: bool = True,
) -> dict[str, Any]:
    preview_items: list[str] = []
    preview_rows: list[dict[str, Any]] = []
    if include_preview:
        try:
            now_iso = datetime.now(timezone.utc).isoformat()
            ev_resp = await client.get(
                "https://www.googleapis.com/calendar/v3/calendars/primary/events",
                params={"maxResults": 10, "singleEvents": "true", "orderBy": "startTime", "timeMin": now_iso},
                headers=headers,
            )
            if ev_resp.status_code == 200:
                for ev in ev_resp.json().get("items", []):
                    meet_link = ev.get("hangoutLink") or ""
                    if not meet_link:
                        for ep in (ev.get("conferenceData") or {}).get("entryPoints", []):
                            if ep.get("entryPointType") == "video":
                                meet_link = ep.get("uri") or ""
                                break
                    if not meet_link:
                        continue
                    title = ev.get("summary") or "Google Meet"
                    start = (ev.get("start") or {}).get("dateTime") or (ev.get("start") or {}).get("date") or ""
                    when = start[:16].replace("T", " ") if start else ""
                    preview_items.append(title)
                    preview_rows.append({
                        "title": title,
                        "subtitle": (ev.get("organizer") or {}).get("email") or "Google Meet",
                        "snippet": meet_link,
                        "meta": when,
                        "url": meet_link,
                    })
                    if len(preview_rows) >= 5:
                        break
        except Exception:
            pass
    return {
        "external_url": "https://meet.google.com",
        "external_label": "Open Meet",
        "preview_items": preview_items,
        "preview_rows": preview_rows,
        "preview": {
            "view_type": "meet",
            "metrics": [
                {"label": "Upcoming Meet Calls", "value": str(len(preview_rows))},
                {"label": "Video Provider", "value": "Google Meet"},
            ],
            "items": preview_rows,
        },
    }


async def build_tasks_preview(
    client: httpx.AsyncClient,
    headers: dict[str, str],
    lists: list[dict[str, Any]],
    include_preview: bool = True,
) -> dict[str, Any]:
    preview_items: list[str] = []
    preview_rows: list[dict[str, Any]] = []
    task_items: list[dict[str, Any]] = []
    if include_preview and lists:
        try:
            t_resp = await client.get(
                f"https://tasks.googleapis.com/tasks/v1/lists/{lists[0]['id']}/tasks",
                params={"maxResults": 6, "showCompleted": "true"},
                headers=headers,
            )
            if t_resp.status_code == 200:
                for t in t_resp.json().get("items", [])[:6]:
                    title = t.get("title") or "(Untitled task)"
                    due = (t.get("due") or "")[:10]
                    completed = t.get("status") == "completed"
                    preview_items.append(title)
                    preview_rows.append({
                        "title": title,
                        "subtitle": lists[0].get("title", "My Tasks"),
                        "snippet": t.get("notes", ""),
                        "meta": due or t.get("status", ""),
                        "url": "https://tasks.google.com",
                    })
                    task_items.append({
                        "title": title,
                        "notes": (t.get("notes") or "")[:120],
                        "due": due,
                        "completed": completed,
                    })
        except Exception:
            pass
    return {
        "external_url": "https://tasks.google.com",
        "external_label": "Open Tasks",
        "preview_items": preview_items,
        "preview_rows": preview_rows,
        "preview": {
            "view_type": "tasks",
            "metrics": [
                {"label": "Task Lists", "value": str(len(lists))},
                {"label": "Tasks Shown", "value": str(len(task_items))},
            ],
            "items": task_items,
        },
    }


async def build_contacts_preview(conns: list[dict[str, Any]]) -> dict[str, Any]:
    preview_items: list[str] = []
    preview_rows: list[dict[str, Any]] = []
    contacts: list[dict[str, Any]] = []
    for p in conns[:5]:
        name = (p.get("names") or [{}])[0].get("displayName") or "Unnamed Contact"
        email = (p.get("emailAddresses") or [{}])[0].get("value") or ""
        phone = (p.get("phoneNumbers") or [{}])[0].get("value") or ""
        org = (p.get("organizations") or [{}])[0].get("name") or ""
        preview_items.append(f"{name} ({email})" if email else name)
        preview_rows.append({
            "title": name,
            "subtitle": email,
            "snippet": org or phone,
            "meta": phone,
            "url": "https://contacts.google.com",
        })
        contacts.append({"name": name, "email": email, "phone": phone, "organization": org})
    return {
        "external_url": "https://contacts.google.com",
        "external_label": "Open Contacts",
        "preview_items": preview_items,
        "preview_rows": preview_rows,
        "preview": {
            "view_type": "contacts",
            "metrics": [
                {"label": "Contacts Loaded", "value": str(len(contacts))},
                {"label": "Directory", "value": "Google Contacts"},
            ],
            "items": contacts,
        },
    }


async def verify_api_key_with_preview(
    tool_name: str,
    creds: dict[str, Any],
    config: dict[str, Any],
    safe_external_url: str | None = None,
) -> tuple[bool, str, dict[str, Any]]:
    """Verify non-Google connectors with safe read-only calls + structured previews."""
    import time

    t = (tool_name or "").lower()
    async with httpx.AsyncClient(timeout=15) as client:
        if t == "gemini":
            key = (creds.get("api_key") or "").strip()
            if not key:
                return False, "Missing Gemini API key", {}
            r = await client.get(f"https://generativelanguage.googleapis.com/v1beta/models?key={key}")
            if r.status_code != 200:
                return False, f"Gemini API rejected key ({r.status_code})", {}
            models = r.json().get("models", [])
            names = [m.get("name", "").replace("models/", "") for m in models[:8] if m.get("name")]
            return True, f"Verified Gemini API ({len(models)} models available)", {
                "models_count": len(models),
                "preview_items": names[:3],
                "preview": {
                    "view_type": "models",
                    "metrics": [{"label": "Provider", "value": "Google Gemini"}, {"label": "Unlocked Models", "value": str(len(models))}],
                    "items": [{"id": n} for n in names],
                },
            }

        if t == "openai":
            key = (creds.get("api_key") or "").strip()
            if not key:
                return False, "Missing OpenAI API key", {}
            r = await client.get("https://api.openai.com/v1/models", headers={"Authorization": f"Bearer {key}"})
            if r.status_code != 200:
                return False, f"OpenAI API rejected key ({r.status_code})", {}
            models = r.json().get("data", [])
            preferred = [m.get("id") for m in models if any(p in (m.get("id") or "") for p in ("gpt-4", "o1", "o3", "gpt-3.5"))][:8]
            if not preferred:
                preferred = [m.get("id") for m in models[:8] if m.get("id")]
            return True, f"Verified OpenAI API ({len(models)} models accessible)", {
                "models_count": len(models),
                "preview": {
                    "view_type": "models",
                    "metrics": [{"label": "Provider", "value": "OpenAI"}, {"label": "Accessible Models", "value": str(len(models))}],
                    "items": [{"id": n} for n in preferred],
                },
            }

        if t == "anthropic":
            key = (creds.get("api_key") or "").strip()
            if not key:
                return False, "Missing Anthropic API key", {}
            r = await client.get(
                "https://api.anthropic.com/v1/models",
                headers={"x-api-key": key, "anthropic-version": "2023-06-01"},
            )
            if r.status_code != 200:
                return False, f"Anthropic API rejected key ({r.status_code})", {}
            models = r.json().get("data", [])
            names = [m.get("id") for m in models[:8] if m.get("id")]
            return True, f"Verified Anthropic API ({len(models)} models accessible)", {
                "models_count": len(models),
                "preview": {
                    "view_type": "models",
                    "metrics": [{"label": "Provider", "value": "Anthropic Claude"}, {"label": "Accessible Models", "value": str(len(models))}],
                    "items": [{"id": n} for n in names],
                },
            }

        if t == "groq":
            key = (creds.get("api_key") or "").strip()
            if not key:
                return False, "Missing Groq API key", {}
            r = await client.get("https://api.groq.com/openai/v1/models", headers={"Authorization": f"Bearer {key}"})
            if r.status_code != 200:
                return False, f"Groq API rejected key ({r.status_code})", {}
            models = r.json().get("data", [])
            names = [m.get("id") for m in models[:8] if m.get("id")]
            return True, f"Verified Groq API ({len(models)} models available)", {
                "models_count": len(models),
                "preview": {
                    "view_type": "models",
                    "metrics": [{"label": "Provider", "value": "Groq LPU"}, {"label": "Available Models", "value": str(len(models))}],
                    "items": [{"id": n} for n in names],
                },
            }

        if t == "telegram":
            token = (creds.get("bot_token") or "").strip()
            if not token:
                return False, "Missing Telegram bot token", {}
            r = await client.get(f"https://api.telegram.org/bot{token}/getMe")
            data = r.json() if r.status_code == 200 else {}
            if r.status_code != 200 or not data.get("ok"):
                return False, f"Telegram rejected bot token ({r.status_code})", {}
            me = data.get("result") or {}
            bot_user = me.get("username") or "bot"
            updates_items = []
            try:
                ur = await client.get(f"https://api.telegram.org/bot{token}/getUpdates", params={"limit": 3})
                if ur.status_code == 200 and ur.json().get("ok"):
                    for u in ur.json().get("result", [])[-3:]:
                        msg = u.get("message") or u.get("edited_message") or {}
                        sender = (msg.get("from") or {}).get("first_name") or "User"
                        text_val = (msg.get("text") or "[Non-text message]")[:100]
                        updates_items.append({"title": sender, "subtitle": text_val, "meta": "Chat"})
            except Exception:
                pass
            return True, f"Verified Telegram bot (@{bot_user})", {
                "username": bot_user,
                "external_url": f"https://t.me/{bot_user}",
                "external_label": "Open Bot",
                "preview": {
                    "view_type": "telegram",
                    "metrics": [
                        {"label": "Bot Handle", "value": f"@{bot_user}"},
                        {"label": "Bot Name", "value": me.get("first_name") or bot_user},
                        {"label": "Recent Updates", "value": str(len(updates_items))},
                    ],
                    "items": updates_items,
                },
            }

        if t == "serper":
            key = (creds.get("api_key") or "").strip()
            if not key:
                return False, "Missing Serper API key", {}
            r = await client.post(
                "https://google.serper.dev/search",
                headers={"X-API-KEY": key, "Content-Type": "application/json"},
                json={"q": "AI workflow automation enterprise", "num": 3},
            )
            if r.status_code != 200:
                return False, f"Serper API rejected key ({r.status_code})", {}
            organic = r.json().get("organic") or []
            items = [
                {"title": o.get("title") or "Result", "subtitle": o.get("snippet") or "", "meta": (o.get("link") or "").split("/")[2] if o.get("link") else ""}
                for o in organic[:3]
            ]
            return True, "Verified Serper Search API", {
                "preview": {
                    "view_type": "serper",
                    "metrics": [{"label": "Engine", "value": "Google Serper"}, {"label": "Sample Results", "value": str(len(items))}],
                    "items": items,
                },
            }

        if t == "recall_ai":
            key = (creds.get("api_key") or "").strip()
            region = (config.get("region") or "us-west-2").strip().lower()
            r = await client.get(f"https://{region}.recall.ai/api/v1/bot/?limit=3", headers={"Authorization": f"Token {key}"})
            if r.status_code != 200:
                return False, f"Recall.ai rejected key ({r.status_code})", {}
            bots = r.json().get("results") or []
            items = []
            for b in bots[:3]:
                st_changes = b.get("status_changes") or []
                latest_st = st_changes[-1].get("code") if st_changes else "scheduled"
                items.append({
                    "title": b.get("meeting_url") or f"Bot {str(b.get('id', ''))[:8]}",
                    "subtitle": (b.get("created_at") or "")[:10],
                    "meta": str(latest_st),
                })
            return True, f"Verified Recall.ai ({region})", {
                "region": region,
                "preview": {
                    "view_type": "recall_ai",
                    "metrics": [{"label": "Region", "value": region}, {"label": "Recent Bots", "value": str(len(items))}],
                    "items": items,
                },
            }

        if t == "slack":
            token = (creds.get("bot_token") or creds.get("token") or "").strip()
            if not token:
                return False, "Missing Slack bot token", {}
            ar = await client.post("https://slack.com/api/auth.test", headers={"Authorization": f"Bearer {token}"})
            adata = ar.json() if ar.status_code == 200 else {}
            if not adata.get("ok"):
                return False, "Slack auth.test failed", {}
            channels = []
            try:
                cr = await client.get(
                    "https://slack.com/api/conversations.list",
                    params={"limit": 5, "types": "public_channel,private_channel"},
                    headers={"Authorization": f"Bearer {token}"},
                )
                if cr.status_code == 200 and cr.json().get("ok"):
                    for ch in cr.json().get("channels", [])[:5]:
                        channels.append({
                            "title": f"#{ch.get('name', 'channel')}",
                            "subtitle": ((ch.get("topic") or {}).get("value") or (ch.get("purpose") or {}).get("value") or "Slack channel")[:80],
                            "meta": f"{ch.get('num_members', 0)} members",
                        })
            except Exception:
                pass
            return True, f"Verified Slack ({adata.get('team', 'Workspace')})", {
                "preview": {
                    "view_type": "slack",
                    "metrics": [
                        {"label": "Workspace", "value": adata.get("team") or "Slack"},
                        {"label": "Bot User", "value": f"@{adata.get('user') or 'bot'}"},
                        {"label": "Channels", "value": str(len(channels))},
                    ],
                    "items": channels,
                },
            }

        if t == "hubspot":
            token = (creds.get("api_key") or creds.get("access_token") or "").strip()
            if not token:
                return False, "Missing HubSpot CRM token", {}
            hdrs = {"Authorization": f"Bearer {token}"}
            c_r, d_r = await asyncio.gather(
                client.get("https://api.hubapi.com/crm/v3/objects/contacts", params={"limit": 3, "properties": "firstname,lastname,email,company"}, headers=hdrs),
                client.get("https://api.hubapi.com/crm/v3/objects/deals", params={"limit": 3, "properties": "dealname,amount,dealstage"}, headers=hdrs),
            )
            if c_r.status_code != 200:
                return False, f"HubSpot API rejected token ({c_r.status_code})", {}
            contacts = []
            for item in c_r.json().get("results", [])[:3]:
                pr = item.get("properties") or {}
                full = f"{pr.get('firstname', '')} {pr.get('lastname', '')}".strip() or pr.get("email") or "Contact"
                contacts.append({"title": full, "subtitle": pr.get("email") or "", "meta": pr.get("company") or "CRM"})
            deals = []
            if d_r.status_code == 200:
                for d in d_r.json().get("results", [])[:3]:
                    pr = d.get("properties") or {}
                    amt = pr.get("amount")
                    deals.append({"title": pr.get("dealname") or "Deal", "subtitle": pr.get("dealstage") or "", "meta": f"${amt}" if amt else "Open"})
            return True, f"Verified HubSpot CRM ({len(contacts)} contact(s), {len(deals)} deal(s))", {
                "preview": {
                    "view_type": "hubspot",
                    "metrics": [{"label": "Contacts Sample", "value": str(len(contacts))}, {"label": "Deals Sample", "value": str(len(deals))}],
                    "items": contacts,
                    "secondary_items": deals,
                },
            }

        if t == "stripe":
            key = (creds.get("secret_key") or creds.get("api_key") or "").strip()
            if not key:
                return False, "Missing Stripe secret key", {}
            auth = (key, "")
            b_r, i_r = await asyncio.gather(
                client.get("https://api.stripe.com/v1/balance", auth=auth),
                client.get("https://api.stripe.com/v1/invoices", params={"limit": 3}, auth=auth),
            )
            if b_r.status_code != 200:
                return False, f"Stripe API rejected secret key ({b_r.status_code})", {}
            bdata = b_r.json()
            avail = (bdata.get("available") or [{}])[0]
            pend = (bdata.get("pending") or [{}])[0]
            cur = (avail.get("currency") or "usd").upper()
            avail_amt = f"{(avail.get('amount', 0) / 100):,.2f} {cur}"
            pend_amt = f"{(pend.get('amount', 0) / 100):,.2f} {cur}"
            invs = []
            if i_r.status_code == 200:
                for inv in i_r.json().get("data", [])[:3]:
                    amt = (inv.get("amount_paid") or inv.get("amount_due") or 0) / 100
                    icur = (inv.get("currency") or cur).upper()
                    invs.append({
                        "title": inv.get("customer_email") or inv.get("number") or inv.get("id"),
                        "subtitle": f"{amt:,.2f} {icur}",
                        "meta": str(inv.get("status") or "open").upper(),
                    })
            return True, f"Verified Stripe ({avail_amt} available)", {
                "external_url": "https://dashboard.stripe.com",
                "external_label": "Open Stripe Dashboard",
                "preview": {
                    "view_type": "stripe",
                    "metrics": [
                        {"label": "Available Balance", "value": avail_amt},
                        {"label": "Pending Balance", "value": pend_amt},
                        {"label": "Recent Invoices", "value": str(len(invs))},
                    ],
                    "items": invs,
                },
            }

        # Custom REST API (SSRF-validated HTTPS GET probe)
        if not safe_external_url:
            return False, "Missing HTTPS URL for REST endpoint", {}
        auth_header = (config.get("auth_header") or "Authorization").strip()
        auth_prefix = (config.get("auth_prefix") or "Bearer").strip()
        api_key = (creds.get("api_key") or "").strip()
        req_headers = {}
        if api_key:
            req_headers[auth_header] = f"{auth_prefix} {api_key}".strip() if auth_prefix else api_key
        t0 = time.monotonic()
        r = await client.get(safe_external_url, headers=req_headers)
        latency_ms = int((time.monotonic() - t0) * 1000)
        if r.status_code >= 400:
            return False, f"REST endpoint returned HTTP {r.status_code}", {}
        return True, f"Verified REST endpoint (HTTP {r.status_code} · {latency_ms}ms)", {
            "preview": {
                "view_type": "rest_api",
                "metrics": [
                    {"label": "HTTP Status", "value": str(r.status_code)},
                    {"label": "Latency", "value": f"{latency_ms} ms"},
                    {"label": "Content-Type", "value": (r.headers.get("content-type") or "unknown").split(";")[0]},
                ],
                "excerpt": r.text[:450],
            },
        }
