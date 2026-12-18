import { useEffect } from 'react'
import { useModelStore } from '../stores/modelStore'
import { Settings2, ChevronDown, ChevronUp, Cpu, Thermometer, Hash } from 'lucide-react'

export default function ModelConfigPanel() {
  const current = useModelStore((s) => s.current)
  const isLoaded = useModelStore((s) => s.isLoaded)
  const loadModels = useModelStore((s) => s.loadModels)
  const isExpanded = useModelStore((s) => s.isExpanded)
  const setTemperature = useModelStore((s) => s.setTemperature)
  const setMaxTokens = useModelStore((s) => s.setMaxTokens)
  const toggleExpanded = useModelStore((s) => s.toggleExpanded)
  const readOnly = current.read_only || import.meta.env.VITE_LOCAL_DEMO === '1'

  useEffect(() => { void loadModels() }, [loadModels])

  return (
    <div className="border-t border-slate-700">
      <button
        onClick={() => { if (!isExpanded) void loadModels(); toggleExpanded() }}
        className="w-full flex items-center justify-between px-4 py-3 text-sm text-slate-300 hover:text-white hover:bg-slate-800 transition-colors"
      >
        <div className="flex items-center gap-2">
          <Settings2 size={14} />
          <span>模型配置</span>
        </div>
        <div className="flex items-center gap-2">
          <span className="text-xs text-indigo-400 font-medium">{!isLoaded ? '未获取配置' : current.configured === false ? '规则模式' : current.model}</span>
          {isExpanded ? <ChevronUp size={14} /> : <ChevronDown size={14} />}
        </div>
      </button>

      {isExpanded && (
        <div className="px-4 pb-4 space-y-4">
          <div>
            <label className="flex items-center gap-1.5 text-xs text-slate-400 mb-2">
              <Cpu size={12} />
              当前模型
            </label>
            <div className="px-3 py-2 rounded-lg bg-slate-800 text-xs text-slate-300">
              <div className="font-medium">{isLoaded ? current.model : '未获取后端模型配置'}</div>
              <div className="opacity-70 mt-0.5">{current.configured === false ? '未配置 API 密钥，仅支持本地文字规则' : '后端模型配置，支持文本和参考图'}</div>
              {isLoaded && current.base_url && (
                <div className="mt-2 space-y-1 leading-relaxed text-slate-300">
                  <div>{current.provider} · {current.configured ? '密钥已配置' : '未配置密钥'}</div>
                  <div className="break-all">{current.base_url}</div>
                  {readOnly && <div className="text-slate-400">与后端当前配置同步；修改后端配置并重启生效。</div>}
                </div>
              )}
            </div>
          </div>

          {!readOnly && <>
          <div>
            <label className="flex items-center gap-1.5 text-xs text-slate-400 mb-2">
              <Thermometer size={12} />
              Temperature: {current.temperature.toFixed(1)}
            </label>
            <input
              type="range"
              min="0"
              max="2"
              step="0.1"
              value={current.temperature}
              onChange={(e) => setTemperature(parseFloat(e.target.value))}
              className="w-full h-1.5 bg-slate-700 rounded-lg appearance-none cursor-pointer accent-indigo-500"
            />
            <div className="flex justify-between text-[10px] text-slate-500 mt-1">
              <span>精确</span>
              <span>创意</span>
            </div>
          </div>

          <div>
            <label className="flex items-center gap-1.5 text-xs text-slate-400 mb-2">
              <Hash size={12} />
              Max Tokens: {current.max_tokens}
            </label>
            <input
              type="range"
              min="256"
              max="8192"
              step="256"
              value={current.max_tokens}
              onChange={(e) => setMaxTokens(parseInt(e.target.value))}
              className="w-full h-1.5 bg-slate-700 rounded-lg appearance-none cursor-pointer accent-indigo-500"
            />
            <div className="flex justify-between text-[10px] text-slate-500 mt-1">
              <span>256</span>
              <span>8192</span>
            </div>
          </div>
          </>}
        </div>
      )}
    </div>
  )
}
