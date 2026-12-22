import React from 'react'
import {
  AlertCircle,
  CheckCircle2,
  Clock,
  Image as ImageIcon,
  RefreshCw,
} from 'lucide-react'
import WorkflowStepTimeline from './WorkflowStepTimeline'

export default function WorkflowLiveExecutionPanel({
  pipelineNodes,
  selectedNodeId,
  onSelectNode,
  activePrompt,
  isProductLaunch,
  liveVisuals,
  progress,
}) {
  const readyVisualCount = liveVisuals.filter((visual) => visual.generated_asset_url).length

  return (
    <div className="bg-white dark:bg-[#121826] border-2 border-emerald-500/50 dark:border-emerald-500/40 rounded-2xl p-5 shadow-xl shadow-emerald-500/10 relative overflow-hidden">
      <div className="absolute top-0 left-0 right-0 h-1.5 bg-slate-100 dark:bg-[#182234]">
        <div
          className="h-full bg-gradient-to-r from-blue-500 via-emerald-500 to-emerald-400 transition-all duration-500 ease-out"
          style={{ width: `${progress}%` }}
        />
      </div>

      <div className="flex items-center justify-between pb-3.5 mb-3.5 border-b border-slate-100 dark:border-[#1a2336] pt-1">
        <div className="flex items-center gap-3">
          <div className="w-9 h-9 rounded-xl bg-emerald-50 dark:bg-emerald-950/60 border border-emerald-300 dark:border-emerald-800 flex items-center justify-center">
            <RefreshCw className="w-4 h-4 animate-spin text-emerald-500" />
          </div>
          <div>
            <h3 className="text-sm md:text-base font-bold text-stone-900 dark:text-white">Workflow Progress</h3>
            <p className="text-xs text-stone-500 dark:text-slate-400">
              Running each step across your connected apps and assistants.
            </p>
          </div>
        </div>
        <span className="text-xs font-mono font-bold text-emerald-600 dark:text-emerald-400 bg-emerald-50 dark:bg-emerald-950/50 px-2.5 py-1 rounded-lg border border-emerald-200 dark:border-emerald-800">
          {progress}% Complete
        </span>
      </div>

      <div className="mb-3.5 bg-slate-50/60 dark:bg-[#0b0f17]/40 p-2 rounded-xl border border-slate-100 dark:border-[#1a2336]">
        <WorkflowStepTimeline
          steps={pipelineNodes}
          selectedStepId={selectedNodeId}
          onSelectStep={onSelectNode}
        />
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-[minmax(0,1.55fr)_minmax(280px,0.75fr)] gap-3">
        {isProductLaunch && (
          <div className="p-4 rounded-xl bg-slate-50 dark:bg-[#0b0f17] border border-slate-200 dark:border-[#233048]">
            <div className="flex items-center justify-between mb-3">
              <h4 className="text-sm font-bold text-slate-900 dark:text-white">Campaign Visuals</h4>
              <span className="text-[10px] font-mono text-slate-500">
                {readyVisualCount}/{liveVisuals.length} ready
              </span>
            </div>
            {liveVisuals.length > 0 ? (
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                {liveVisuals.map((visual, index) => (
                  <div key={visual.visual_id || visual.id || index} className="rounded-xl border border-slate-200 dark:border-[#233048] bg-white dark:bg-[#121826] overflow-hidden">
                    <div className="aspect-video bg-slate-100 dark:bg-[#182234] flex items-center justify-center overflow-hidden">
                      {visual.generated_asset_url ? (
                        <img
                          src={visual.generated_asset_url}
                          alt={visual.role || visual.visual_role || 'Campaign visual'}
                          className="w-full h-full object-cover"
                        />
                      ) : (
                        <div className="text-center">
                          <ImageIcon className="w-5 h-5 mx-auto text-slate-300 mb-1" />
                          <span className="text-[10px] text-slate-400">
                            {visual.status === 'generating' ? 'Rendering...' : visual.status === 'failed' ? 'Retry available' : 'Queued'}
                          </span>
                        </div>
                      )}
                    </div>
                    <div className="p-2.5">
                      <p className="text-[11px] font-bold text-slate-800 dark:text-slate-200 truncate">
                        {visual.role || visual.visual_role || `Visual ${index + 1}`}
                      </p>
                      <p className="text-[10px] text-slate-400 mt-0.5">
                        {visual.status === 'ready' ? 'Ready' : visual.status === 'failed' ? 'Generation failed' : visual.status === 'generating' ? 'Generating...' : 'Waiting'}
                      </p>
                    </div>
                  </div>
                ))}
              </div>
            ) : (
              <div className="h-32 rounded-xl border border-dashed border-slate-200 dark:border-[#233048] flex items-center justify-center text-xs text-slate-400">
                Visual cards appear when rendering starts
              </div>
            )}
          </div>
        )}

        <div className="p-4 rounded-xl bg-slate-50 dark:bg-[#0b0f17] border border-slate-200 dark:border-[#233048]">
          <div className="flex items-center justify-between mb-3">
            <h4 className="text-sm font-bold text-slate-900 dark:text-white">Activity Stream</h4>
            <span className="text-[10px] text-emerald-600 font-mono flex items-center gap-1.5">
              <span className="w-1.5 h-1.5 rounded-full bg-emerald-500 animate-pulse" /> Live
            </span>
          </div>
          <div className="space-y-2.5 max-h-[420px] overflow-y-auto pr-1">
            {pipelineNodes.map((node, index) => (
              <div key={node.id || index} className="flex gap-2.5">
                <div className="w-4 pt-0.5 flex flex-col items-center">
                  {node.status === 'completed' ? (
                    <CheckCircle2 className="w-4 h-4 text-emerald-500" />
                  ) : node.status === 'running' ? (
                    <RefreshCw className="w-4 h-4 text-blue-500 animate-spin" />
                  ) : node.status === 'error' ? (
                    <AlertCircle className="w-4 h-4 text-red-500" />
                  ) : (
                    <Clock className="w-4 h-4 text-slate-300" />
                  )}
                  {index < pipelineNodes.length - 1 && (
                    <span className="w-px flex-1 bg-slate-200 dark:bg-[#233048] mt-1" />
                  )}
                </div>
                <div className="min-w-0 pb-1">
                  <p className="text-[11px] font-bold text-slate-800 dark:text-slate-200">
                    {node.title || node.name || `Step ${index + 1}`}
                  </p>
                  <p className="text-[10px] text-slate-500 mt-0.5">
                    {node.status === 'running'
                      ? 'Running now'
                      : node.status === 'completed'
                        ? 'Completed successfully'
                        : node.status === 'error'
                          ? 'Execution error'
                          : 'Queued'}
                  </p>
                </div>
              </div>
            ))}
            {activePrompt?.content && (
              <div className="pt-2 border-t border-slate-200 dark:border-[#233048] text-[10px] text-slate-500 line-clamp-3">
                {activePrompt.content.replace(/[*#]/g, '')}
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  )
}
