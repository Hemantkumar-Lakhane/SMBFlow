/**
 * Profile & Workspace Settings
 * Identity management, organization profile, localization, timezone configuration,
 * system notifications, and data retention preferences.
 */

import React, { useState, useEffect, useCallback, useRef } from 'react'
import { useNavigate } from 'react-router-dom'
import {
  Camera, Check, AlertCircle, Loader2, User, Building2, Globe, Users,
  Mail, ShieldCheck, Bell, Clock, Database, Save, Trash2, Edit3, Compass
} from 'lucide-react'
import { useAuth } from '../../contexts/AuthContext'
import { useTour } from '../../contexts/TourContext'
import { GlowExpandButton } from '../../components/ui'

const INDUSTRIES = [
  { label: 'SaaS / Technology', value: 'saas' },
  { label: 'Healthcare & Life Sciences', value: 'healthcare' },
  { label: 'E-commerce & Retail', value: 'ecommerce' },
  { label: 'Financial Services & FinTech', value: 'finance' },
  { label: 'Education & EdTech', value: 'education' },
  { label: 'Marketing & Creative Agency', value: 'marketing' },
  { label: 'Professional & Legal Services', value: 'services' },
  { label: 'Manufacturing & Logistics', value: 'logistics' },
  { label: 'Real Estate & Construction', value: 'realestate' },
  { label: 'Other', value: 'other' },
]

const COMPANY_SIZES = ['1-10', '11-50', '51-200', '201-500', '500+']
const TIMEZONES = [
  { value: 'Asia/Kolkata', label: 'Asia/Kolkata (IST - Indian Standard Time, UTC+05:30)' },
  { value: 'Asia/Colombo', label: 'Asia/Colombo (SLST, UTC+05:30)' },
  { value: 'Asia/Dhaka', label: 'Asia/Dhaka (BST, UTC+06:00)' },
  { value: 'Asia/Dubai', label: 'Asia/Dubai (GST, UTC+04:00)' },
  { value: 'Asia/Singapore', label: 'Asia/Singapore (SGT, UTC+08:00)' },
  { value: 'Asia/Tokyo', label: 'Asia/Tokyo (JST, UTC+09:00)' },
  { value: 'Europe/London', label: 'Europe/London (GMT/BST)' },
  { value: 'Europe/Paris', label: 'Europe/Paris (CET/CEST)' },
  { value: 'America/New_York', label: 'America/New_York (EST/EDT)' },
  { value: 'America/Los_Angeles', label: 'America/Los_Angeles (PST/PDT)' },
  { value: 'UTC', label: 'UTC (Coordinated Universal Time)' },
]
const RETENTION_OPTS = ['30 days', '60 days', '90 days', '6 months', '1 year', 'Indefinite']

function Toggle({ checked, onChange }) {
  return (
    <button
      type="button"
      onClick={() => onChange(!checked)}
      className={`relative w-10 h-5 rounded-full transition-colors flex-shrink-0 cursor-pointer ${checked ? 'bg-amber-600' : 'bg-stone-300 dark:bg-slate-700'
        }`}
    >
      <div
        className={`absolute top-0.5 w-4 h-4 bg-white rounded-full shadow transition-transform ${checked ? 'translate-x-5' : 'translate-x-0.5'
          }`}
      />
    </button>
  )
}

function SectionCard({ title, subtitle, icon: Icon, children }) {
  return (
    <div className="bg-white dark:bg-[#121826] border border-[#e6dfd5] dark:border-[#233048] rounded-3xl p-6 sm:p-7 shadow-xs space-y-5 transition-colors">
      <div className="flex items-center gap-3 border-b border-[#e6dfd5]/70 dark:border-[#233048] pb-4">
        {Icon && (
          <div className="w-9 h-9 rounded-xl bg-amber-50 dark:bg-amber-950/50 text-amber-700 dark:text-amber-300 flex items-center justify-center border border-amber-200/80 dark:border-amber-800/50">
            <Icon className="w-4 h-4" />
          </div>
        )}
        <div>
          <h2 className="text-base font-bold text-stone-900 dark:text-white tracking-tight">{title}</h2>
          {subtitle && <p className="text-xs text-stone-500 dark:text-slate-400 mt-0.5">{subtitle}</p>}
        </div>
      </div>
      {children}
    </div>
  )
}

export default function GeneralSettings() {
  const { user, api, login, token } = useAuth()
  const { replayTour } = useTour()
  const navigate = useNavigate()
  const fileInputRef = useRef(null)

  const [form, setForm] = useState({
    // User Profile
    fullName: (user?.full_name || '').replace(/SMBFlow/gi, 'Isolate') || '',
    email: user?.email || '',
    avatarUrl: user?.avatar_url || (user?.id ? localStorage.getItem(`avatar_${user.id}`) : null) || localStorage.getItem('smbflow_avatar') || '',

    // Organization Profile
    orgName: '',
    industry: 'saas',
    customIndustry: '',
    website: '',
    companyDescription: '',
    companySize: '11-50',
    timezone: 'Asia/Kolkata',

    // Notifications & System
    emailNotif: true,
    slackNotif: false,
    approvalAlerts: true,
    twoFA: false,
    sessionTimeout: 30,
    runLogsRetention: '90 days',
    evidenceRetention: '1 year',
  })

  useEffect(() => {
    if (user) {
      const av = user.avatar_url || (user.id ? localStorage.getItem(`avatar_${user.id}`) : null) || localStorage.getItem('smbflow_avatar') || ''
      setForm(f => ({
        ...f,
        fullName: (user.full_name || f.fullName || '').replace(/SMBFlow/gi, 'Isolate'),
        email: user.email || f.email,
        avatarUrl: av || f.avatarUrl,
      }))
    }
  }, [user])

  const [isEditingProfile, setIsEditingProfile] = useState(false)
  const [saving, setSaving] = useState(false)
  const [success, setSuccess] = useState('')
  const [error, setError] = useState('')

  const isPlatformAdmin = user?.role === 'platform_admin' || user?.is_platform_admin || user?.email === 'admin@smbflow.com'

  const loadOrg = useCallback(async () => {
    try {
      const org = await api.get('/organizations/me')
      if (org) {
        const isKnownIndustry = INDUSTRIES.some(i => i.value === org.industry)
        setForm(f => {
          const effectiveOrgName = (isPlatformAdmin || org.name === 'Hacker Org')
            ? 'Isolate Platform Operations'
            : (org.name || f.orgName)

          return {
            ...f,
            fullName: (user?.full_name || org.full_name || f.fullName || '').replace(/SMBFlow/gi, 'Isolate'),
            email: user?.email || f.email,
            orgName: effectiveOrgName,
            industry: isKnownIndustry ? org.industry : 'saas',
            customIndustry: isKnownIndustry ? '' : (org.industry || ''),
            website: org.website || f.website,
            companyDescription: org.company_description || f.companyDescription,
            companySize: org.company_size || f.companySize,
            timezone: org.config?.timezone || f.timezone,
            emailNotif: org.config?.notifications?.email ?? f.emailNotif,
            slackNotif: org.config?.notifications?.slack ?? f.slackNotif,
            approvalAlerts: org.config?.notifications?.approvals ?? f.approvalAlerts,
          }
        })
      }
    } catch (err) {
      setError(err.message || 'Failed to load organization settings')
    }
  }, [api, user, isPlatformAdmin])

  useEffect(() => { loadOrg() }, [loadOrg])

  const set = (k, v) => setForm(f => ({ ...f, [k]: v }))

  // Handle Profile Photo Upload with client-side canvas optimization & immediate persistence
  const handleAvatarFileSelect = (e) => {
    const file = e.target.files?.[0]
    if (!file) return

    const reader = new FileReader()
    reader.onload = (event) => {
      const img = new Image()
      img.onload = () => {
        const canvas = document.createElement('canvas')
        const MAX_DIM = 256
        let width = img.width
        let height = img.height

        if (width > height) {
          if (width > MAX_DIM) {
            height = Math.round((height * MAX_DIM) / width)
            width = MAX_DIM
          }
        } else {
          if (height > MAX_DIM) {
            width = Math.round((width * MAX_DIM) / height)
            height = MAX_DIM
          }
        }

        canvas.width = width
        canvas.height = height
        const ctx = canvas.getContext('2d')
        ctx.drawImage(img, 0, 0, width, height)
        const compressedDataUrl = canvas.toDataURL('image/jpeg', 0.85)

        set('avatarUrl', compressedDataUrl)
        if (user?.id) {
          try {
            localStorage.setItem(`avatar_${user.id}`, compressedDataUrl)
            localStorage.setItem('smbflow_avatar', compressedDataUrl)
          } catch (_) { }
        }
        if (user && token) {
          login(token, { ...user, avatar_url: compressedDataUrl })
        }

        // Auto-persist immediately to backend profile
        api.put('/auth/profile', {
          full_name: (form.fullName || user?.full_name || '').trim(),
          avatar_url: compressedDataUrl,
        }).catch(() => { })

        setSuccess('Profile photo updated successfully!')
        setTimeout(() => setSuccess(''), 3000)
      }
      img.onerror = () => {
        setError('Failed to process image file. Please choose a valid JPG/PNG.')
      }
      img.src = event.target.result
    }
    reader.readAsDataURL(file)
  }

  const handleRemoveAvatar = () => {
    set('avatarUrl', '')
    if (user?.id) {
      try {
        localStorage.removeItem(`avatar_${user.id}`)
        localStorage.removeItem('smbflow_avatar')
      } catch (_) { }
    }
    if (user && token) {
      login(token, { ...user, avatar_url: null })
    }
    setSuccess('Profile photo removed.')
    setTimeout(() => setSuccess(''), 3000)
  }

  const handleSaveAll = async () => {
    setSaving(true)
    setError('')
    setSuccess('')

    try {
      const resolvedInd = form.industry === 'other'
        ? (form.customIndustry.trim() || 'other')
        : form.industry

      // 1. Update User Profile in backend
      await api.put('/auth/profile', {
        full_name: form.fullName.trim(),
        avatar_url: form.avatarUrl || null,
      }).catch(() => { })

      // 2. Update Organization Profile in database
      await api.put('/organizations/me/profile', {
        name: form.orgName.trim() || undefined,
        industry: resolvedInd,
        website: form.website.trim() || undefined,
        company_size: form.companySize || undefined,
        company_description: form.companyDescription.trim(),
      })

      // 3. Update runtime config (Timezone, Notifications)
      await api.put('/organizations/me/config', {
        config: {
          timezone: form.timezone,
          notifications: {
            email: form.emailNotif,
            slack: form.slackNotif,
            approvals: form.approvalAlerts,
          },
          retention: {
            run_logs: form.runLogsRetention,
            evidence: form.evidenceRetention,
          }
        },
      })

      // Update AuthContext user session cache if full name or avatar changed
      if (user && token) {
        const updatedUser = {
          ...user,
          full_name: form.fullName.trim(),
          avatar_url: form.avatarUrl || null,
          organization_name: form.orgName.trim() || user.organization_name,
          industry: resolvedInd,
          website: form.website.trim(),
          company_size: form.companySize,
          company_description: form.companyDescription.trim(),
        }
        login(token, updatedUser)
      }

      setIsEditingProfile(false)
      setSuccess('Profile and workspace settings saved successfully!')
      setTimeout(() => setSuccess(''), 4000)
    } catch (err) {
      setError(err.message || 'Failed to save settings')
    } finally {
      setSaving(false)
    }
  }

  // Initials for avatar fallback
  const getInitials = () => {
    const name = form.fullName || user?.email || 'Admin User'
    return name
      .split(' ')
      .map(n => n[0])
      .slice(0, 2)
      .join('')
      .toUpperCase()
  }

  return (
    <div className="p-6 sm:p-8 bg-[#faf8f5] dark:bg-[#0b0f17] bg-dot-pattern min-h-full font-sans antialiased text-stone-800 dark:text-slate-100 max-w-5xl mx-auto space-y-6 transition-colors">

      {/* ── Top Header ─────────────────────────────────────────────────── */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl sm:text-3xl font-extrabold text-stone-900 dark:text-white tracking-tight">
            Profile & Workspace Settings
          </h1>
          <p className="text-xs sm:text-sm text-stone-500 dark:text-slate-400 mt-1">
            Manage your personal identity, company profile, and operational preferences
          </p>
        </div>

        <GlowExpandButton
          onClick={handleSaveAll}
          disabled={saving}
          accentColor="bg-amber-600"
          className="rounded-full px-6 py-2.5 text-xs sm:text-sm font-semibold"
        >
          {saving ? (
            <>
              <Loader2 className="w-4 h-4 animate-spin" />
              <span>Saving changes...</span>
            </>
          ) : (
            <>
              <Save className="w-4 h-4" />
              <span>Save changes</span>
            </>
          )}
        </GlowExpandButton>
      </div>

      {/* ── Status Banners ────────────────────────────────────────────── */}
      {success && (
        <div className="p-4 bg-emerald-50 dark:bg-emerald-950/40 border border-emerald-200 dark:border-emerald-800/50 text-emerald-800 dark:text-emerald-300 rounded-2xl text-xs sm:text-sm flex items-center gap-2.5 shadow-xs">
          <Check className="w-4 h-4 text-emerald-600 dark:text-emerald-400 shrink-0" />
          <span className="font-semibold">{success}</span>
        </div>
      )}

      {error && (
        <div className="p-4 bg-rose-50 dark:bg-rose-950/40 border border-rose-200 dark:border-rose-800/50 text-rose-800 dark:text-rose-300 rounded-2xl text-xs sm:text-sm flex items-center gap-2.5 shadow-xs">
          <AlertCircle className="w-4 h-4 text-rose-600 dark:text-rose-400 shrink-0" />
          <span className="font-semibold">{error}</span>
        </div>
      )}

      <div className="space-y-6">

        {/* ══════════════════════════════════════════════════════════════════
            CARD 1: USER PROFILE & IDENTITY
            ══════════════════════════════════════════════════════════════════ */}
        <SectionCard
          title="Personal Profile & Account"
          subtitle="Manage your avatar, name, and administrative credentials"
          icon={User}
        >
          <div className="flex flex-col sm:flex-row sm:items-center gap-6 pt-2">

            {/* Clickable Profile Photo / Avatar */}
            <div className="relative group">
              <input
                type="file"
                ref={fileInputRef}
                onChange={handleAvatarFileSelect}
                accept="image/*"
                className="hidden"
              />

              <div
                onClick={() => fileInputRef.current?.click()}
                className="w-20 h-20 rounded-2xl border-2 border-[#e6dfd5] dark:border-[#233048] overflow-hidden bg-gradient-to-br from-amber-500 to-amber-700 text-white flex items-center justify-center font-bold text-xl shadow-sm cursor-pointer group-hover:border-amber-500 transition-all relative"
                title="Click to upload/change photo"
              >
                {form.avatarUrl || user?.avatar_url || (user?.id ? localStorage.getItem(`avatar_${user.id}`) : null) || localStorage.getItem('smbflow_avatar') ? (
                  <img
                    src={form.avatarUrl || user?.avatar_url || (user?.id ? localStorage.getItem(`avatar_${user.id}`) : null) || localStorage.getItem('smbflow_avatar')}
                    alt="Avatar"
                    className="w-full h-full object-cover"
                  />
                ) : (
                  <span>{getInitials()}</span>
                )}

                <div className="absolute inset-0 bg-slate-900/40 opacity-0 group-hover:opacity-100 flex flex-col items-center justify-center transition-opacity text-white text-[10px] font-semibold">
                  <Camera className="w-4 h-4 mb-0.5" />
                  <span>Change</span>
                </div>
              </div>
            </div>

            {/* Photo Action Buttons */}
            <div className="space-y-1.5 flex-1">
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => fileInputRef.current?.click()}
                  className="px-3.5 py-1.5 rounded-full bg-[#faf8f5] dark:bg-[#182234] hover:bg-stone-200 dark:hover:bg-[#233048] border border-[#e6dfd5] dark:border-[#233048] text-stone-800 dark:text-slate-200 text-xs font-semibold transition-colors cursor-pointer inline-flex items-center gap-1.5"
                >
                  <Camera className="w-3.5 h-3.5" />
                  <span>Upload Photo</span>
                </button>
                {(form.avatarUrl || user?.avatar_url || (user?.id ? localStorage.getItem(`avatar_${user.id}`) : null) || localStorage.getItem('smbflow_avatar')) && (
                  <button
                    type="button"
                    onClick={handleRemoveAvatar}
                    className="px-3 py-1.5 rounded-full text-rose-600 dark:text-rose-400 hover:bg-rose-50 dark:hover:bg-rose-950/40 text-xs font-semibold transition-colors cursor-pointer inline-flex items-center gap-1"
                  >
                    <Trash2 className="w-3.5 h-3.5" />
                    <span>Remove</span>
                  </button>
                )}
              </div>
              <p className="text-[11px] text-stone-400 dark:text-slate-500">Recommended: Square JPG or PNG, max 3MB.</p>
            </div>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 pt-2">
            <div>
              <label className="block text-xs font-semibold text-stone-700 dark:text-slate-300 mb-1.5">
                Full Name
              </label>
              <input
                type="text"
                value={form.fullName}
                onChange={e => set('fullName', e.target.value)}
                placeholder="Your full name"
                className="w-full border border-[#e6dfd5] dark:border-[#233048] focus:border-amber-500 focus:ring-2 focus:ring-amber-500/20 rounded-xl px-3.5 py-2.5 text-sm text-stone-900 dark:text-white bg-white dark:bg-[#0b0f17] font-medium outline-none transition-all"
              />
            </div>

            <div>
              <label className="block text-xs font-semibold text-stone-700 dark:text-slate-300 mb-1.5">
                Work Email Address
              </label>
              <div className="relative">
                <input
                  type="email"
                  value={form.email}
                  readOnly
                  disabled
                  className="w-full border border-[#e6dfd5] dark:border-[#233048] rounded-xl px-3.5 py-2.5 text-sm text-stone-500 dark:text-slate-400 bg-[#faf8f5] dark:bg-[#0b0f17]/70 font-medium cursor-not-allowed"
                />
                <div className="absolute right-3 top-1/2 -translate-y-1/2 flex items-center gap-1 text-[11px] font-bold text-emerald-600 dark:text-emerald-400 bg-emerald-50 dark:bg-emerald-950/60 px-2 py-0.5 rounded-md border border-emerald-200 dark:border-emerald-800/50">
                  <ShieldCheck className="w-3 h-3" />
                  <span>Verified</span>
                </div>
              </div>
            </div>
          </div>
        </SectionCard>

        {/* ══════════════════════════════════════════════════════════════════
            CARD 2: ORGANIZATION PROFILE
            ══════════════════════════════════════════════════════════════════ */}
        <SectionCard
          title={isPlatformAdmin ? "Workspace & Organization Profile" : "Organization & Company Profile"}
          subtitle={isPlatformAdmin ? "Manage company identity, operational scope, and universal workflow configurations" : "Update company identity, website, and industry categorization"}
          icon={Building2}
        >
          {isPlatformAdmin && (
            <div className="mb-4 p-3 bg-blue-50/80 dark:bg-blue-950/40 border border-blue-200/80 dark:border-blue-800 rounded-xl flex items-center justify-between text-xs">
              <div className="flex items-center gap-2">
                <ShieldCheck className="w-4 h-4 text-blue-600 dark:text-blue-400 shrink-0" />
                <span className="font-semibold text-blue-900 dark:text-blue-200">
                  Primary Workspace Administrator — Configured for all organization workflows.
                </span>
              </div>
              <span className="px-2.5 py-0.5 rounded-full bg-blue-600 text-white text-[10px] font-bold tracking-wide">
                WORKSPACE ADMIN
              </span>
            </div>
          )}

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
            <div>
              <label className="block text-xs font-semibold text-stone-700 dark:text-slate-300 mb-1.5">
                {isPlatformAdmin ? "Administrative Workspace Name" : "Organization / Company Name"}
              </label>
              {isPlatformAdmin ? (
                <div className="relative">
                  <input
                    type="text"
                    value={form.orgName || "Isolate Platform Operations"}
                    readOnly
                    className="w-full border border-blue-200 dark:border-blue-800 rounded-xl px-3.5 py-2.5 text-sm text-blue-900 dark:text-blue-100 bg-blue-50/50 dark:bg-blue-950/20 font-semibold cursor-not-allowed outline-none"
                  />
                  <div className="absolute right-3 top-1/2 -translate-y-1/2 flex items-center gap-1 text-[11px] font-bold text-blue-600 bg-blue-100/70 dark:bg-blue-900/40 px-2 py-0.5 rounded-md border border-blue-200 dark:border-blue-800">
                    <span>Universal Admin</span>
                  </div>
                </div>
              ) : (
                <input
                  type="text"
                  value={form.orgName}
                  onChange={e => set('orgName', e.target.value)}
                  placeholder="e.g. Edupluscampus, Acme Corp"
                  className="w-full border border-[#e6dfd5] dark:border-[#233048] focus:border-amber-500 focus:ring-2 focus:ring-amber-500/20 rounded-xl px-3.5 py-2.5 text-sm text-stone-900 dark:text-white bg-white dark:bg-[#0b0f17] font-medium outline-none transition-all"
                />
              )}
            </div>

            <div>
              <label className="block text-xs font-semibold text-stone-700 dark:text-slate-300 mb-1.5">
                Industry
              </label>
              <div className="relative">
                <select
                  value={form.industry}
                  onChange={e => set('industry', e.target.value)}
                  className="w-full border border-[#e6dfd5] dark:border-[#233048] focus:border-amber-500 focus:ring-2 focus:ring-amber-500/20 rounded-xl px-3.5 py-2.5 text-sm text-stone-900 dark:text-white bg-white dark:bg-[#0b0f17] font-medium appearance-none pr-10 cursor-pointer outline-none"
                >
                  {INDUSTRIES.map(i => (
                    <option key={i.value} value={i.value}>{i.label}</option>
                  ))}
                </select>
                <div className="absolute right-3.5 top-1/2 -translate-y-1/2 pointer-events-none text-stone-500 dark:text-slate-400">▾</div>
              </div>
            </div>
          </div>

          {form.industry === 'other' && (
            <div className="animate-in fade-in slide-in-from-top-1 duration-150">
              <label className="block text-xs font-semibold text-amber-700 dark:text-amber-300 mb-1.5">
                Custom Industry Tag
              </label>
              <input
                type="text"
                value={form.customIndustry}
                onChange={e => set('customIndustry', e.target.value)}
                placeholder="e.g. Clean Energy, Robotics, BioTech..."
                className="w-full border border-amber-300 dark:border-amber-700 focus:border-amber-500 focus:ring-2 focus:ring-amber-500/20 rounded-xl px-3.5 py-2.5 text-sm text-stone-900 dark:text-white bg-amber-50/30 dark:bg-[#0b0f17] font-medium outline-none"
              />
            </div>
          )}

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
            <div>
              <label className="block text-xs font-semibold text-stone-700 dark:text-slate-300 mb-1.5">
                Company Website
              </label>
              <div className="relative">
                <input
                  type="text"
                  value={form.website}
                  onChange={e => set('website', e.target.value)}
                  placeholder="https://example.com"
                  className="w-full border border-[#e6dfd5] dark:border-[#233048] focus:border-amber-500 focus:ring-2 focus:ring-amber-500/20 rounded-xl px-3.5 py-2.5 text-sm text-stone-900 dark:text-white bg-white dark:bg-[#0b0f17] font-medium outline-none transition-all pl-9"
                />
                <Globe className="w-4 h-4 text-stone-400 dark:text-slate-500 absolute left-3 top-1/2 -translate-y-1/2" />
              </div>
            </div>

            <div>
              <label className="block text-xs font-semibold text-stone-700 dark:text-slate-300 mb-1.5">
                Company Size
              </label>
              <div className="relative">
                <select
                  value={form.companySize}
                  onChange={e => set('companySize', e.target.value)}
                  className="w-full border border-[#e6dfd5] dark:border-[#233048] focus:border-amber-500 focus:ring-2 focus:ring-amber-500/20 rounded-xl px-3.5 py-2.5 text-sm text-stone-900 dark:text-white bg-white dark:bg-[#0b0f17] font-medium appearance-none pr-10 cursor-pointer outline-none"
                >
                  {COMPANY_SIZES.map(s => (
                    <option key={s} value={s}>{s} employees</option>
                  ))}
                </select>
                <div className="absolute right-3.5 top-1/2 -translate-y-1/2 pointer-events-none text-stone-500 dark:text-slate-400">▾</div>
              </div>
            </div>
          </div>

          <div>
            <label className="block text-xs font-semibold text-stone-700 dark:text-slate-300 mb-1.5">Company description</label>
            <textarea
              value={form.companyDescription}
              onChange={e => set('companyDescription', e.target.value)}
              maxLength={2000}
              rows={3}
              placeholder="Briefly describe what your organization does, its mission, and the community it serves. Workflows use this to create relevant, on-brand content."
              className="w-full border border-[#e6dfd5] dark:border-[#233048] focus:border-amber-500 focus:ring-2 focus:ring-amber-500/20 rounded-xl px-3.5 py-2.5 text-sm text-stone-900 dark:text-white bg-white dark:bg-[#0b0f17] font-medium outline-none resize-y"
            />
          </div>

          <div>
            <label className="block text-xs font-semibold text-stone-700 dark:text-slate-300 mb-1.5">
              Operating Timezone
            </label>
            <div className="relative max-w-xs">
              <select
                value={form.timezone}
                onChange={e => set('timezone', e.target.value)}
                className="w-full border border-[#e6dfd5] dark:border-[#233048] focus:border-amber-500 focus:ring-2 focus:ring-amber-500/20 rounded-xl px-3.5 py-2.5 text-sm text-stone-900 dark:text-white bg-white dark:bg-[#0b0f17] font-medium appearance-none pr-10 cursor-pointer outline-none"
              >
                {TIMEZONES.map(tz => {
                  const val = typeof tz === 'string' ? tz : tz.value
                  const lbl = typeof tz === 'string' ? tz : tz.label
                  return (
                    <option key={val} value={val}>{lbl}</option>
                  )
                })}
              </select>
              <div className="absolute right-3.5 top-1/2 -translate-y-1/2 pointer-events-none text-stone-500 dark:text-slate-400">▾</div>
            </div>
          </div>
        </SectionCard>

        {/* ══════════════════════════════════════════════════════════════════
            CARD 3: NOTIFICATIONS & AGENT DISPATCHES
            ══════════════════════════════════════════════════════════════════ */}
        <SectionCard
          title="Notification & Escalation Preferences"
          subtitle="Configure how Isolate alerts your team for human reviews and system events"
          icon={Bell}
        >
          <div className="divide-y divide-[#e6dfd5]/60 dark:divide-[#233048]">
            {[
              { key: 'emailNotif', label: 'Email notifications', desc: 'Receive email alerts for approvals and workflow completion events' },
              { key: 'slackNotif', label: 'Slack dispatch alerts', desc: 'Post workflow updates directly to a connected Slack channel' },
              { key: 'approvalAlerts', label: 'Urgent human-in-the-loop approvals', desc: 'Immediately notify administrators when sign-off is requested' },
            ].map(({ key, label, desc }) => (
              <div key={key} className="flex items-center justify-between py-3.5 first:pt-0 last:pb-0 gap-4">
                <div>
                  <p className="text-sm font-semibold text-stone-900 dark:text-white">{label}</p>
                  <p className="text-xs text-stone-500 dark:text-slate-400 mt-0.5">{desc}</p>
                </div>
                <Toggle checked={form[key]} onChange={v => set(key, v)} />
              </div>
            ))}
          </div>
        </SectionCard>

        {/* ══════════════════════════════════════════════════════════════════
            CARD 4: DATA RETENTION & SECURITY
            ══════════════════════════════════════════════════════════════════ */}
        {isPlatformAdmin && <SectionCard
          title="Data Governance & Retention"
          subtitle="Configure multi-tenant audit trail lifespan and evidence retention"
          icon={Database}
        >
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
            <div>
              <label className="block text-xs font-semibold text-stone-700 dark:text-slate-300 mb-1.5">
                Run Logs Retention
              </label>
              <div className="relative">
                <select
                  value={form.runLogsRetention}
                  onChange={e => set('runLogsRetention', e.target.value)}
                  className="w-full border border-[#e6dfd5] dark:border-[#233048] focus:border-amber-500 focus:ring-2 focus:ring-amber-500/20 rounded-xl px-3.5 py-2.5 text-sm text-stone-900 dark:text-white font-medium appearance-none pr-10 bg-white dark:bg-[#0b0f17] cursor-pointer outline-none"
                >
                  {RETENTION_OPTS.map(o => <option key={o} value={o}>{o}</option>)}
                </select>
                <div className="absolute right-3.5 top-1/2 -translate-y-1/2 pointer-events-none text-stone-500 dark:text-slate-400">▾</div>
              </div>
            </div>

            <div>
              <label className="block text-xs font-semibold text-stone-700 dark:text-slate-300 mb-1.5">
                Evidence Artifacts Retention
              </label>
              <div className="relative">
                <select
                  value={form.evidenceRetention}
                  onChange={e => set('evidenceRetention', e.target.value)}
                  className="w-full border border-[#e6dfd5] dark:border-[#233048] focus:border-amber-500 focus:ring-2 focus:ring-amber-500/20 rounded-xl px-3.5 py-2.5 text-sm text-stone-900 dark:text-white font-medium appearance-none pr-10 bg-white dark:bg-[#0b0f17] cursor-pointer outline-none"
                >
                  {RETENTION_OPTS.map(o => <option key={o} value={o}>{o}</option>)}
                </select>
                <div className="absolute right-3.5 top-1/2 -translate-y-1/2 pointer-events-none text-stone-500 dark:text-slate-400">▾</div>
              </div>
            </div>
          </div>
        </SectionCard>}

        {/* ══════════════════════════════════════════════════════════════════
            CARD 5: INTERACTIVE PRODUCT TOUR
            ══════════════════════════════════════════════════════════════════ */}
        <SectionCard
          title="Interactive Product Tour"
          subtitle="Walk through Isolate's key workspace features with a guided spotlight tour"
          icon={Compass}
        >
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
            <p className="text-xs sm:text-sm text-stone-600 dark:text-slate-400">
              Need a quick refresher on the AI Assistant, Action Center, Workflows, or Integrations? Replay the guided walkthrough anytime.
            </p>
            <button
              type="button"
              data-tour="replay-tour-btn"
              onClick={() => {
                replayTour()
                navigate(isPlatformAdmin ? '/admin/copilot' : '/copilot')
              }}
              className="shrink-0 inline-flex items-center justify-center gap-2 px-4 py-2.5 rounded-xl text-sm font-semibold bg-blue-600 hover:bg-blue-700 dark:bg-amber-600 dark:hover:bg-amber-500 text-white shadow-xs transition-colors cursor-pointer"
            >
              <Compass className="w-4 h-4" />
              <span>Replay Product Tour</span>
            </button>
          </div>
        </SectionCard>

      </div>
    </div>
  )
}
