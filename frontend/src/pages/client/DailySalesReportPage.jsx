import React, { useEffect, useMemo, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import {
  AlertTriangle, ArrowLeft, BarChart3, CheckCircle2, Database,
  FileText, Loader2, Mail, Play, RefreshCw, Send, Sheet,
} from 'lucide-react'
import { useAuth } from '../../contexts/AuthContext'

const SOURCE_NAMES = {
  google_sheets: 'Google Sheets',
  google_workspace: 'Google Sheets',
  sheet: 'Google Sheets',
  postgres: 'PostgreSQL',
  hubspot: 'HubSpot',
  stripe: 'Stripe',
  gmail: 'Gmail',
  slack: 'Slack',
}

export default function DailySalesReportPage() {
  const navigate = useNavigate()
  const { api, user } = useAuth()
  const [connections, setConnections] = useState([])
  const [loading, setLoading] = useState(true)
  const [running, setRunning] = useState(false)
  const [error, setError] = useState('')
  const [runResult, setRunResult] = useState(null)
  const [recipient, setRecipient] = useState(user?.email || '')
  const [selectedSource, setSelectedSource] = useState('')

  const sourceConnections = useMemo(
    () => connections.filter((c) => ['google_sheets', 'google_workspace', 'sheet', 'postgres', 'hubspot', 'stripe'].includes(c.tool_name)),
    [connections],
  )
  const connectedSources = useMemo(
    () => sourceConnections.filter((c) => c.status === 'connected'),
    [sourceConnections],
  )

  async function loadConnections() {
    setLoading(true)
    setError('')
    try {
      const data = await api.get('/connections')
      const items = Array.isArray(data) ? data : []
      setConnections(items)
      const first = items.find((c) => ['google_sheets', 'google_workspace', 'sheet', 'postgres', 'hubspot', 'stripe'].includes(c.tool_name) && c.status === 'connected')
      if (first) setSelectedSource(first.tool_name)
    } catch (err) {
      setError(err?.response?.data?.detail?.message || err?.message || 'Unable to load connected tools')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    loadConnections()
  }, [])

  async function runReport() {
    setRunning(true)
    setError('')
    setRunResult(null)

    if (!selectedSource) {
      setError('Connect Google Sheets, PostgreSQL, HubSpot, or Stripe before running a real sales report.')
      setRunning(false)
      return
    }

    try {
      const result = await api.post('/workflows/trigger', {
        workflow_name: 'daily_sales_report',
        tenant_id: user?.organization_id || user?.tenant_id || undefined,
        trigger_signal: {
          source: 'manual_ui',
          sales_source: selectedSource,
          notification_email: recipient,
          limit: 30,
        },
      })
      setRunResult(result)
    } catch (err) {
      setError(err?.response?.data?.detail?.message || err?.response?.data?.detail || err?.message || 'Failed to start the sales report')
    } finally {
      setRunning(false)
    }
  }

  function sourceIcon(name) {
    if (name === 'stripe') return <BarChart3 className="w-5 h-5" />
    if (name === 'postgres') return <Database className="w-5 h-5" />
    if (name === 'hubspot') return <BarChart3 className="w-5 h-5" />
    if (name === 'slack') return <Slack className="w-5 h-5" />
    return <Sheet className="w-5 h-5" />
  }

  return (
    <div className="min-h-full bg-slate-50 dark:bg-[#0b0f17] p-6">
      <div className="max-w-6xl mx-auto">
        <button onClick={() => navigate('/workflow-library')} className="flex items-center gap-2 text-sm text-slate-500 hover:text-slate-900 mb-5">
          <ArrowLeft className="w-4 h-4" /> Back to Workflow Library
        </button>

        <div className="flex items-start justify-between gap-4 mb-6">
          <div>
            <div className="flex items-center gap-3">
              <div className="w-11 h-11 rounded-xl bg-emerald-100 text-emerald-700 flex items-center justify-center">
                <BarChart3 className="w-6 h-6" />
              </div>
              <div>
                <h1 className="text-2xl font-bold text-slate-900 dark:text-white">Daily Sales Report</h1>
                <p className="text-sm text-slate-500">Run using a connected business data source</p>
              </div>
            </div>
          </div>
          <button onClick={loadConnections} className="flex items-center gap-2 px-3 py-2 border border-slate-200 rounded-lg text-sm bg-white">
            <RefreshCw className="w-4 h-4" /> Refresh
          </button>
        </div>

        {error && (
          <div className="mb-5 flex items-start gap-3 p-4 rounded-xl border border-red-200 bg-red-50 text-red-800">
            <AlertTriangle className="w-5 h-5 shrink-0 mt-0.5" />
            <div>
              <p className="font-semibold text-sm">{typeof error === 'string' ? error : 'Unable to run report'}</p>
              <button onClick={() => navigate('/integrations')} className="mt-2 text-xs font-semibold underline">Open Connections</button>
            </div>
          </div>
        )}

        <div className="grid grid-cols-1 lg:grid-cols-3 gap-5">
          <div className="lg:col-span-2 space-y-5">
            <section className="bg-white dark:bg-[#121826] border border-slate-200 dark:border-[#233048] rounded-2xl p-5">
              <div className="flex items-center justify-between mb-4">
                <div>
                  <h2 className="font-semibold text-slate-900 dark:text-white">1. Choose sales source</h2>
                  <p className="text-xs text-slate-500 mt-1">The report is not allowed to run until one source is connected.</p>
                </div>
                {loading && <Loader2 className="w-5 h-5 animate-spin text-slate-400" />}
              </div>

              {sourceConnections.length === 0 && !loading ? (
                <div className="p-4 rounded-xl border border-dashed border-slate-300 text-sm text-slate-600">
                  No sales integrations are connected yet.
                  <button onClick={() => navigate('/integrations')} className="ml-2 text-blue-600 font-semibold">Connect one</button>
                </div>
              ) : (
                <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                  {sourceConnections.map((connection) => {
                    const connected = connection.status === 'connected'
                    const name = SOURCE_NAMES[connection.tool_name] || connection.display_name || connection.tool_name
                    return (
                      <button
                        key={connection.id || connection.tool_name}
                        type="button"
                        disabled={!connected}
                        onClick={() => setSelectedSource(connection.tool_name)}
                        className={`text-left p-4 rounded-xl border transition ${
                          selectedSource === connection.tool_name
                            ? 'border-emerald-500 bg-emerald-50'
                            : connected
                              ? 'border-slate-200 bg-white hover:border-slate-300'
                              : 'border-slate-200 bg-slate-50 opacity-60 cursor-not-allowed'
                        }`}
                      >
                        <div className="flex items-center justify-between">
                          <div className="flex items-center gap-3">
                            <div className="w-9 h-9 rounded-lg bg-slate-100 flex items-center justify-center">{sourceIcon(connection.tool_name)}</div>
                            <div>
                              <p className="font-semibold text-sm text-slate-900">{name}</p>
                              <p className="text-xs text-slate-500">{connected ? 'Connected' : 'Not connected'}</p>
                            </div>
                          </div>
                          {selectedSource === connection.tool_name && connected && <CheckCircle2 className="w-5 h-5 text-emerald-600" />}
                        </div>
                      </button>
                    )
                  })}
                </div>
              )}
            </section>

            <section className="bg-white dark:bg-[#121826] border border-slate-200 dark:border-[#233048] rounded-2xl p-5">
              <h2 className="font-semibold text-slate-900 dark:text-white mb-4">2. Notification</h2>
              <label className="block text-xs font-semibold text-slate-700 mb-1">Email recipient</label>
              <div className="flex gap-2">
                <div className="relative flex-1">
                  <Mail className="w-4 h-4 absolute left-3 top-3 text-slate-400" />
                  <input
                    value={recipient}
                    onChange={(e) => setRecipient(e.target.value)}
                    type="email"
                    className="w-full pl-9 pr-3 py-2.5 border border-slate-200 rounded-lg text-sm"
                    placeholder="manager@company.com"
                  />
                </div>
                <button
                  onClick={runReport}
                  disabled={running || connectedSources.length === 0}
                  className="px-4 py-2.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 disabled:opacity-50 text-white font-semibold text-sm flex items-center gap-2"
                >
                  {running ? <Loader2 className="w-4 h-4 animate-spin" /> : <Play className="w-4 h-4" />}
                  Run Report
                </button>
              </div>
              <p className="text-xs text-slate-500 mt-2">The report waits for approval before any external email or Slack notification is sent.</p>
            </section>
          </div>

          <aside className="space-y-5">
            <section className="bg-white dark:bg-[#121826] border border-slate-200 dark:border-[#233048] rounded-2xl p-5">
              <h2 className="font-semibold text-slate-900 dark:text-white mb-3">Report flow</h2>
              {['Collect data', 'Calculate KPIs', 'Draft report', 'Verify', 'Approve', 'Notify'].map((step, index) => (
                <div key={step} className="flex items-center gap-3 py-2">
                  <div className="w-7 h-7 rounded-full bg-slate-100 text-slate-600 text-xs font-bold flex items-center justify-center">{index + 1}</div>
                  <p className="text-sm text-slate-700 dark:text-slate-300">{step}</p>
                </div>
              ))}
            </section>

            {runResult && (
              <section className="bg-emerald-50 border border-emerald-200 rounded-2xl p-5">
                <div className="flex items-center gap-2 text-emerald-800 font-semibold">
                  <CheckCircle2 className="w-5 h-5" /> Report queued
                </div>
                <p className="text-xs text-emerald-700 mt-2">Run ID: {runResult.run_id}</p>
                <button
                  onClick={() => navigate(`/workflows/run/${runResult.run_id}`)}
                  className="mt-4 w-full px-3 py-2 rounded-lg bg-emerald-700 text-white text-sm font-semibold"
                >
                  View Live Output
                </button>
              </section>
            )}
          </aside>
        </div>
      </div>
    </div>
  )
}
