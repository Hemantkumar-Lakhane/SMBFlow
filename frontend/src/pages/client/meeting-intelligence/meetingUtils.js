// frontend/src/pages/client/meeting-intelligence/meetingUtils.js
// Presentation & formatting helpers for the Meeting Intelligence workspace.

export function formatMeetingDate(dateStr) {
  if (!dateStr) return 'Recent'
  try {
    const d = new Date(dateStr)
    if (isNaN(d.getTime())) return String(dateStr)
    return d.toLocaleDateString('en-US', {
      month: 'short',
      day: 'numeric',
      year: 'numeric',
    })
  } catch {
    return String(dateStr)
  }
}

export function formatTimeShort(dateStr) {
  if (!dateStr) return ''
  try {
    const d = new Date(dateStr)
    if (isNaN(d.getTime())) return ''
    return d.toLocaleTimeString('en-US', {
      hour: 'numeric',
      minute: '2-digit',
    })
  } catch {
    return ''
  }
}

export function formatFileSize(bytes) {
  if (!bytes || bytes === 0) return '0 B'
  const k = 1024
  const sizes = ['B', 'KB', 'MB', 'GB']
  const i = Math.floor(Math.log(bytes) / Math.log(k))
  return `${parseFloat((bytes / Math.pow(k, i)).toFixed(1))} ${sizes[i]}`
}

export function getSourceLabel(run) {
  const mode = run?.conversationData?.input_mode || run?.sourceProvenance?.mode || ''
  const meetUrl = run?.conversationData?.meet_url || run?.sourceProvenance?.meet_url
  const hasRecording = Boolean(run?.conversationData?.recording?.stored_path || run?.conversationData?.recording?.filename)

  if (mode === 'google_meet' || meetUrl) return 'Google Meet'
  if (mode === 'audio_upload' || (hasRecording && run?.conversationData?.recording?.type !== 'transcript_notes')) {
    return 'Audio recording'
  }
  return 'Transcript'
}

export function getDraftStatusMeta(status) {
  switch (status) {
    case 'sent':
      return {
        label: 'Email sent',
        tone: 'emerald',
      }
    case 'approved':
      return {
        label: 'Approved',
        tone: 'emerald',
      }
    case 'connection_required':
      return {
        label: 'Gmail connection needed',
        tone: 'amber',
      }
    case 'snoozed':
      return {
        label: 'Snoozed',
        tone: 'slate',
      }
    case 'discarded':
      return {
        label: 'Discarded',
        tone: 'slate',
      }
    case 'awaiting_review':
    default:
      return {
        label: 'Follow-up ready',
        tone: 'blue',
      }
  }
}

export function getRunStatusMeta(run) {
  if (!run) return { label: 'Pending', tone: 'slate' }
  if (run.status === 'failed') return { label: 'Needs attention', tone: 'rose' }
  if (run.followupDraft) return getDraftStatusMeta(run.followupDraft.status)
  if (run.status === 'processed' || run.extraction || run.actions) {
    return { label: 'Analyzed', tone: 'emerald' }
  }
  return { label: 'In progress', tone: 'blue' }
}

export const SAMPLE_MEETINGS = [
  {
    id: 'sales_pricing',
    title: 'B2B Pricing & SOW Call',
    desc: 'Pricing terms, compliance addendum, Friday deadline',
    convTitle: 'Q4 Enterprise SOW & Pricing Negotiation',
    contactName: 'Sarah Jenkins',
    text: `[00:00] Hemantkumar (SMBFlow): Welcome Sarah. Thanks for jumping on today to finalize our Q4 enterprise rollout plan and pricing terms.
[00:15] Sarah (Client Lead): Absolutely Hemantkumar. We reviewed the tier-2 proposal internally. The features align well, but we need final sign-off on the 15% annual volume discount and data residency guarantees.
[00:35] Hemantkumar: Understood. I commit to sending the revised SOW with the 15% discount and SOC2 compliance addendum by this Friday at 5:00 PM.
[00:52] Sarah: Perfect. Once I receive that Friday, I will have our legal team review and sign off before next Tuesday. Also, let us schedule a 30-minute kick-off sync for next Thursday.
[01:10] Hemantkumar: Agreed. I will block next Thursday at 2:00 PM on both our calendars. Looking forward to partnering!`,
  },
  {
    id: 'tech_sync',
    title: 'Product & Architecture Review',
    desc: 'Latency targets, cluster upgrade, security checklist',
    convTitle: 'Sprint Architecture & Redis Migration',
    contactName: 'Elena Rostova, Marcus Chen, Sophia Williams',
    text: `[00:00] Elena (Product Lead): Welcome team. Today we are reviewing the Q4 release roadmap, API latency SLA targets, and client deliverables.
[00:05] Marcus (Engineering): The distributed caching layer has reduced p99 latency to 18ms. However, we need approval on the Redis cluster upgrade before Friday.
[00:15] Sophia (Operations): Budget approval for Redis is confirmed. I will sign off in the finance portal by 3:00 PM today.
[00:22] Elena: Action item for Marcus: finalize the security migration checklist. Sophia: update the billing escalation schedule.`,
  },
  {
    id: 'onboarding_discovery',
    title: 'Client Discovery & Onboarding',
    desc: 'Multi-branch rollout, pain points, sandbox access',
    convTitle: 'Client Discovery & Implementation Roadmap',
    contactName: 'Rahul Sharma',
    text: `[00:00] Michael (VP Partnerships): Hi Rahul, great connecting with you today. We are excited to map out your multi-branch workflow automation.
[00:20] Rahul (Ops Director): Our main bottleneck is tracking commitments across 4 regional branches. We lose track of client follow-ups.
[00:45] Michael: SMBFlow automatically captures your meetings, syncs attendees to Central Memory, and drafts follow-up emails for your approval.
[01:05] Rahul: That addresses our exact pain point. Please send over the sandbox API credentials by tomorrow afternoon.
[01:20] Jim: I will generate the API sandbox keys and email them to you before 2:00 PM tomorrow.`,
  },
]
