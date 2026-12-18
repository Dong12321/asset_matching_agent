import { useChatStore } from '../stores/chatStore'
import { Search } from 'lucide-react'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'

const TOOL_LABELS: Record<string, string> = {
  knowledge_search: '正在检索知识库...',
  vector_search: '正在向量检索...',
  asset_matching: '正在匹配资产...',
  calculate: '正在计算...',
}

export default function StreamingIndicator() {
  const streamingSteps = useChatStore((s) => s.streamingSteps)
  const streamingContent = useChatStore((s) => s.streamingContent)

  const lastToolCall = [...streamingSteps]
    .reverse()
    .find((s) => s.type === 'tool_call')

  return (
    <div className="flex gap-3">
      <div className="flex-shrink-0 w-8 h-8 rounded-lg bg-emerald-100 flex items-center justify-center">
        <div className="flex gap-0.5">
          <span className="typing-dot w-1.5 h-1.5 rounded-full bg-emerald-500" />
          <span className="typing-dot w-1.5 h-1.5 rounded-full bg-emerald-500" />
          <span className="typing-dot w-1.5 h-1.5 rounded-full bg-emerald-500" />
        </div>
      </div>
      <div className="flex-1">
        {lastToolCall && lastToolCall.tool_name && (
          <div className="flex items-center gap-2 text-xs text-slate-500 mb-2">
            <Search size={12} className="text-indigo-400" />
            {TOOL_LABELS[lastToolCall.tool_name] || `正在调用 ${lastToolCall.tool_name}...`}
            {lastToolCall.tool_name === 'vector_search' && lastToolCall.tool_args && (
              <span className="text-slate-400">
                "{(lastToolCall.tool_args as Record<string, unknown>).query as string}"
              </span>
            )}
          </div>
        )}
        {streamingContent && (
          <div className="inline-block rounded-2xl rounded-tl-sm px-4 py-2.5 text-sm leading-relaxed bg-white border border-slate-200 text-slate-800 shadow-sm">
            <div className="prose prose-sm prose-slate max-w-none prose-headings:my-1 prose-headings:font-semibold prose-p:my-1 prose-ul:my-1 prose-ol:my-1 prose-li:my-0.5 prose-strong:text-slate-800 prose-code:text-indigo-600 prose-code:bg-indigo-50 prose-code:px-1 prose-code:rounded prose-table:text-xs prose-th:bg-slate-100 prose-th:px-2 prose-th:py-1 prose-td:px-2 prose-td:py-1 prose-table:border prose-th:border prose-td:border prose-border-slate-200">
              <ReactMarkdown remarkPlugins={[remarkGfm]}>
                {streamingContent}
              </ReactMarkdown>
            </div>
          </div>
        )}
      </div>
    </div>
  )
}
