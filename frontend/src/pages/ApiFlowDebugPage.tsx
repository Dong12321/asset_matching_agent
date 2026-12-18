import { useState, useRef } from 'react'
import { useNavigate } from 'react-router-dom'
import {
  Upload,
  Play,
  ChevronRight,
  ChevronDown,
  Loader2,
  CheckCircle,
  XCircle,
  ArrowLeft,
  Image,
  Eye,
  RefreshCw,
  Hash,
} from 'lucide-react'
import { authFetch, authHeaders } from '../api/index'

const API_BASE = '/api/v1'

interface StepResult {
  step: number
  title: string
  request: any
  response: any
  error?: string
  timestamp: string
  duration?: number
}

export default function ApiFlowDebugPage() {
  const navigate = useNavigate()
  const [results, setResults] = useState<StepResult[]>([])
  const [loading, setLoading] = useState<number | null>(null)
  const [selectedFile, setSelectedFile] = useState<File | null>(null)
  const [previewUrl, setPreviewUrl] = useState<string | null>(null)
  const [expandedSteps, setExpandedSteps] = useState<Set<number>>(new Set())
  const fileInputRef = useRef<HTMLInputElement>(null)

  // 会话ID（必填）
  const [conversationId, setConversationId] = useState('')

  // 流程状态
  const [floorPlanImgUrl, setFloorPlanImgUrl] = useState('')
  const [layoutTaskId, setLayoutTaskId] = useState('')
  const [layoutId, setLayoutId] = useState('')
  const [layoutResultImgUrl, setLayoutResultImgUrl] = useState('')
  const [sceneTaskId, setSceneTaskId] = useState('')
  const [sceneId, setSceneId] = useState('')
  const [sceneVersion, setSceneVersion] = useState(0)
  const [viewports, setViewports] = useState<any[]>([])
  const [renderTaskId, setRenderTaskId] = useState('')
  const [renderResultUrl, setRenderResultUrl] = useState('')
  const [designStyle, setDesignStyle] = useState(0)

  const addResult = (step: number, title: string, request: any, response: any, error?: string, duration?: number) => {
    setResults((prev) => [
      {
        step,
        title,
        request,
        response,
        error,
        timestamp: new Date().toLocaleTimeString(),
        duration,
      },
      ...prev,
    ])
    setExpandedSteps((prev) => new Set(prev).add(step))
  }

  const toggleStep = (step: number) => {
    setExpandedSteps((prev) => {
      const next = new Set(prev)
      if (next.has(step)) next.delete(step)
      else next.add(step)
      return next
    })
  }

  // 步骤1: 上传户型图
  const handleUpload = async () => {
    if (!selectedFile || !conversationId.trim()) return
    setLoading(1)
    const startTime = Date.now()

    try {
      const formData = new FormData()
      formData.append('file', selectedFile)

      const res = await authFetch(`${API_BASE}/floor-plan/sessions/${conversationId}/upload-floor-plan`, {
        method: 'POST',
        headers: authHeaders(),
        body: formData,
      })

      const data = await res.json()
      const duration = Date.now() - startTime

      if (res.ok && data.success) {
        setFloorPlanImgUrl(data.floor_plan_img_url)
        addResult(1, '上传户型图', { conversation_id: conversationId, file: selectedFile.name }, data, undefined, duration)
      } else {
        addResult(1, '上传户型图', { conversation_id: conversationId, file: selectedFile.name }, data, data.message || `HTTP ${res.status}`, duration)
      }
    } catch (e: any) {
      addResult(1, '上传户型图', { conversation_id: conversationId, file: selectedFile.name }, null, e.message)
    }
    setLoading(null)
  }

  // 步骤2: 提交布局识别
  const handleStartLayoutRecognition = async () => {
    if (!floorPlanImgUrl || !conversationId.trim()) return
    setLoading(2)
    const startTime = Date.now()

    try {
      const body = {
        floor_plan_img_url: floorPlanImgUrl,
        area: 120,
      }

      const res = await authFetch(`${API_BASE}/floor-plan/sessions/${conversationId}/layout-recognition`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', ...authHeaders() },
        body: JSON.stringify(body),
      })

      const data = await res.json()
      const duration = Date.now() - startTime

      if (res.ok && data.success) {
        setLayoutTaskId(data.task_id)
        addResult(2, '提交布局识别', { conversation_id: conversationId, ...body }, data, undefined, duration)
      } else {
        addResult(2, '提交布局识别', { conversation_id: conversationId, ...body }, data, data.message || `HTTP ${res.status}`, duration)
      }
    } catch (e: any) {
      addResult(2, '提交布局识别', { conversation_id: conversationId, floor_plan_img_url: floorPlanImgUrl }, null, e.message)
    }
    setLoading(null)
  }

  // 步骤3: 轮询布局识别（后端已内置轮询，只需调用一次）
  const handlePollLayoutRecognition = async () => {
    if (!layoutTaskId || !conversationId.trim()) return
    setLoading(3)
    const startTime = Date.now()

    try {
      const body = { task_id: layoutTaskId }

      const res = await authFetch(`${API_BASE}/floor-plan/sessions/${conversationId}/layout-recognition/poll`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', ...authHeaders() },
        body: JSON.stringify(body),
      })

      const data = await res.json()
      const duration = Date.now() - startTime

      if (res.ok && data.success) {
        setLayoutId(data.layout_id || '')
        setLayoutResultImgUrl(data.result_img_url || '')
        addResult(3, '轮询布局识别', { conversation_id: conversationId, task_id: layoutTaskId }, data, undefined, duration)
      } else {
        addResult(3, '轮询布局识别', { conversation_id: conversationId, task_id: layoutTaskId }, data, data.message || `HTTP ${res.status}`, duration)
      }
    } catch (e: any) {
      addResult(3, '轮询布局识别', { conversation_id: conversationId, task_id: layoutTaskId }, null, e.message)
    }
    setLoading(null)
  }

  // 步骤4: 提交搭建场景
  const handleStartBuildScene = async () => {
    if (!layoutId || !conversationId.trim()) return
    setLoading(4)
    const startTime = Date.now()

    try {
      const body = {
        layout_id: layoutId,
        design_style: designStyle,
      }

      const res = await authFetch(`${API_BASE}/floor-plan/sessions/${conversationId}/build-scene`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', ...authHeaders() },
        body: JSON.stringify(body),
      })

      const data = await res.json()
      const duration = Date.now() - startTime

      if (res.ok && data.success) {
        setSceneTaskId(data.task_id)
        setSceneId(data.scene_id || '')
        setSceneVersion(data.scene_version || 0)
        addResult(4, '提交搭建场景', { conversation_id: conversationId, ...body }, data, undefined, duration)
      } else {
        addResult(4, '提交搭建场景', { conversation_id: conversationId, ...body }, data, data.message || `HTTP ${res.status}`, duration)
      }
    } catch (e: any) {
      addResult(4, '提交搭建场景', { conversation_id: conversationId, layout_id: layoutId }, null, e.message)
    }
    setLoading(null)
  }

  // 步骤5: 轮询搭建场景（后端已内置轮询，只需调用一次）
  const handlePollBuildScene = async () => {
    if (!sceneTaskId || !conversationId.trim()) return
    setLoading(5)
    const startTime = Date.now()

    try {
      const body = { task_id: sceneTaskId }

      const res = await authFetch(`${API_BASE}/floor-plan/sessions/${conversationId}/build-scene/poll`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', ...authHeaders() },
        body: JSON.stringify(body),
      })

      const data = await res.json()
      const duration = Date.now() - startTime

      if (res.ok && data.success) {
        setSceneId(data.scene_id || '')
        setViewports(data.viewports || [])
        addResult(5, '轮询搭建场景', { conversation_id: conversationId, task_id: sceneTaskId }, data, undefined, duration)
      } else {
        addResult(5, '轮询搭建场景', { conversation_id: conversationId, task_id: sceneTaskId }, data, data.message || `HTTP ${res.status}`, duration)
      }
    } catch (e: any) {
      addResult(5, '轮询搭建场景', { conversation_id: conversationId, task_id: sceneTaskId }, null, e.message)
    }
    setLoading(null)
  }

  // 步骤6: 提交视角渲染
  const handleStartRender = async (viewportIndex: number) => {
    if (!sceneId || !viewports[viewportIndex] || !conversationId.trim()) return
    setLoading(6)
    const startTime = Date.now()

    const viewport = viewports[viewportIndex]

    try {
      const body = {
        viewport,
      }

      const res = await authFetch(`${API_BASE}/floor-plan/sessions/${conversationId}/render-viewport`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', ...authHeaders() },
        body: JSON.stringify(body),
      })

      const data = await res.json()
      const duration = Date.now() - startTime

      if (res.ok && data.success) {
        setRenderTaskId(data.task_id)
        addResult(6, `提交渲染 - ${viewport.name || viewport.room_id}`, { conversation_id: conversationId, ...body }, data, undefined, duration)
      } else {
        addResult(6, `提交渲染 - ${viewport.name || viewport.room_id}`, { conversation_id: conversationId, ...body }, data, data.message || `HTTP ${res.status}`, duration)
      }
    } catch (e: any) {
      addResult(6, `提交渲染 - ${viewport.name || viewport.room_id}`, { conversation_id: conversationId, viewport }, null, e.message)
    }
    setLoading(null)
  }

  // 步骤7: 轮询渲染结果（阻塞式，后端自动循环直到完成）
  const handlePollRender = async () => {
    if (!renderTaskId || !conversationId.trim()) return
    setLoading(7)
    const startTime = Date.now()

    try {
      const body = { task_id: renderTaskId }

      const res = await authFetch(`${API_BASE}/floor-plan/sessions/${conversationId}/render-viewport/poll`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', ...authHeaders() },
        body: JSON.stringify(body),
      })

      const data = await res.json()
      const duration = Date.now() - startTime

      if (res.ok && data.success) {
        setRenderResultUrl(data.result_img_url || '')
        addResult(7, '轮询渲染结果', { conversation_id: conversationId, task_id: renderTaskId }, data, undefined, duration)
      } else {
        addResult(7, '轮询渲染结果', { conversation_id: conversationId, task_id: renderTaskId }, data, data.message || `HTTP ${res.status}`, duration)
      }
    } catch (e: any) {
      addResult(7, '轮询渲染结果', { conversation_id: conversationId, task_id: renderTaskId }, null, e.message)
    }
    setLoading(null)
  }

  const handleFileChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0]
    if (file) {
      setSelectedFile(file)
      setPreviewUrl(URL.createObjectURL(file))
    }
  }

  const clearAll = () => {
    setResults([])
    setFloorPlanImgUrl('')
    setLayoutTaskId('')
    setLayoutId('')
    setLayoutResultImgUrl('')
    setSceneTaskId('')
    setSceneId('')
    setSceneVersion(0)
    setViewports([])
    setRenderTaskId('')
    setRenderResultUrl('')
    setSelectedFile(null)
    setPreviewUrl(null)
    setExpandedSteps(new Set())
  }

  return (
    <div className="min-h-screen bg-gray-50">
      {/* Header */}
      <div className="bg-white border-b border-gray-200 px-6 py-4">
        <div className="flex items-center justify-between max-w-7xl mx-auto">
          <div className="flex items-center gap-4">
            <button
              onClick={() => navigate('/')}
              className="flex items-center gap-2 text-gray-600 hover:text-gray-900"
            >
              <ArrowLeft className="h-5 w-5" />
              返回聊天
            </button>
            <h1 className="text-xl font-bold text-gray-900">API 全流程调试</h1>
          </div>
          <button
            onClick={clearAll}
            className="flex items-center gap-2 text-sm text-red-600 hover:text-red-700"
          >
            <RefreshCw className="h-4 w-4" />
            重置所有
          </button>
        </div>
      </div>

      <div className="max-w-7xl mx-auto p-6 grid grid-cols-1 lg:grid-cols-3 gap-6">
        {/* Left Panel: Controls */}
        <div className="lg:col-span-1 space-y-4">
          {/* Conversation ID Input */}
          <div className="bg-white rounded-lg border border-gray-200 p-4">
            <div className="flex items-center gap-2 mb-3">
              <Hash className="h-5 w-5 text-amber-600" />
              <h3 className="font-semibold text-gray-800">会话 ID</h3>
            </div>
            <input
              type="text"
              value={conversationId}
              onChange={(e) => setConversationId(e.target.value)}
              placeholder="输入 conversation_id"
              className="w-full px-3 py-2 border border-gray-300 rounded text-sm focus:outline-none focus:ring-2 focus:ring-amber-500"
            />
            <p className="text-xs text-gray-500 mt-1">所有接口都需要此参数</p>
          </div>

          {/* Step 1: Upload */}
          <div className="bg-white rounded-lg border border-gray-200 p-4">
            <div className="flex items-center gap-2 mb-3">
              <span className="flex items-center justify-center w-6 h-6 rounded-full bg-blue-100 text-blue-600 text-xs font-bold">1</span>
              <h3 className="font-semibold text-gray-800">上传户型图</h3>
            </div>

            <input
              ref={fileInputRef}
              type="file"
              accept="image/*"
              onChange={handleFileChange}
              className="hidden"
            />

            {!selectedFile ? (
              <button
                onClick={() => fileInputRef.current?.click()}
                className="w-full border-2 border-dashed border-gray-300 rounded-lg p-6 text-center hover:border-blue-400 hover:bg-blue-50 transition-colors"
              >
                <Upload className="h-8 w-8 mx-auto text-gray-400 mb-2" />
                <p className="text-sm text-gray-500">点击选择户型图</p>
              </button>
            ) : (
              <div className="space-y-2">
                {previewUrl && (
                  <img src={previewUrl} alt="预览" className="w-full h-32 object-contain rounded border" />
                )}
                <p className="text-xs text-gray-500 truncate">{selectedFile.name}</p>
                <button
                  onClick={handleUpload}
                  disabled={loading === 1 || !conversationId.trim()}
                  className="w-full flex items-center justify-center gap-2 bg-blue-600 text-white py-2 rounded hover:bg-blue-700 disabled:opacity-50"
                >
                  {loading === 1 ? <Loader2 className="h-4 w-4 animate-spin" /> : <Play className="h-4 w-4" />}
                  上传并执行
                </button>
              </div>
            )}

            {floorPlanImgUrl && (
              <div className="mt-2 p-2 bg-green-50 rounded text-xs text-green-700 break-all">
                ✅ 已上传: {floorPlanImgUrl}
              </div>
            )}
          </div>

          {/* Step 2: Layout Recognition */}
          <div className="bg-white rounded-lg border border-gray-200 p-4">
            <div className="flex items-center gap-2 mb-3">
              <span className="flex items-center justify-center w-6 h-6 rounded-full bg-blue-100 text-blue-600 text-xs font-bold">2</span>
              <h3 className="font-semibold text-gray-800">布局识别</h3>
            </div>

            <button
              onClick={handleStartLayoutRecognition}
              disabled={!floorPlanImgUrl || !conversationId.trim() || loading === 2}
              className="w-full flex items-center justify-center gap-2 bg-gray-800 text-white py-2 rounded hover:bg-gray-900 disabled:opacity-50 disabled:cursor-not-allowed"
            >
              {loading === 2 ? <Loader2 className="h-4 w-4 animate-spin" /> : <Play className="h-4 w-4" />}
              提交布局识别
            </button>

            {layoutTaskId && (
              <div className="mt-2 space-y-2">
                <div className="p-2 bg-green-50 rounded text-xs text-green-700">
                  ✅ Task ID: {layoutTaskId}
                </div>
                <button
                  onClick={handlePollLayoutRecognition}
                  disabled={loading === 3}
                  className="w-full flex items-center justify-center gap-2 bg-blue-600 text-white py-2 rounded hover:bg-blue-700 disabled:opacity-50"
                >
                  {loading === 3 ? <Loader2 className="h-4 w-4 animate-spin" /> : <Play className="h-4 w-4" />}
                  轮询结果
                </button>
              </div>
            )}

            {layoutResultImgUrl && (
              <div className="mt-2">
                <p className="text-xs text-gray-500 mb-1">语义图:</p>
                <img src={layoutResultImgUrl} alt="语义图" className="w-full h-24 object-contain rounded border" />
              </div>
            )}
          </div>

          {/* Step 3: Build Scene */}
          <div className="bg-white rounded-lg border border-gray-200 p-4">
            <div className="flex items-center gap-2 mb-3">
              <span className="flex items-center justify-center w-6 h-6 rounded-full bg-blue-100 text-blue-600 text-xs font-bold">3</span>
              <h3 className="font-semibold text-gray-800">搭建场景</h3>
            </div>

            <div className="mb-3">
              <label className="block text-xs text-gray-500 mb-1">设计风格</label>
              <select
                value={designStyle}
                onChange={(e) => setDesignStyle(Number(e.target.value))}
                className="w-full border border-gray-300 rounded px-2 py-1.5 text-sm"
              >
                <option value={0}>随机风格</option>
                <option value={1}>中古风</option>
                <option value={2}>法式</option>
                <option value={3}>法式中古</option>
                <option value={4}>奶油</option>
                <option value={5}>宋式美学</option>
                <option value={6}>原木</option>
                <option value={7}>意式极简</option>
                <option value={8}>意式轻奢</option>
                <option value={9}>现代简约</option>
                <option value={10}>新中式</option>
              </select>
            </div>

            <button
              onClick={handleStartBuildScene}
              disabled={!layoutId || !conversationId.trim() || loading === 4}
              className="w-full flex items-center justify-center gap-2 bg-gray-800 text-white py-2 rounded hover:bg-gray-900 disabled:opacity-50 disabled:cursor-not-allowed"
            >
              {loading === 4 ? <Loader2 className="h-4 w-4 animate-spin" /> : <Play className="h-4 w-4" />}
              提交搭建场景
            </button>

            {sceneTaskId && (
              <div className="mt-2 space-y-2">
                <div className="p-2 bg-green-50 rounded text-xs text-green-700">
                  ✅ Task ID: {sceneTaskId}
                </div>
                <button
                  onClick={handlePollBuildScene}
                  disabled={loading === 5}
                  className="w-full flex items-center justify-center gap-2 bg-blue-600 text-white py-2 rounded hover:bg-blue-700 disabled:opacity-50"
                >
                  {loading === 5 ? <Loader2 className="h-4 w-4 animate-spin" /> : <Play className="h-4 w-4" />}
                  轮询结果
                </button>
              </div>
            )}
          </div>

          {/* Step 4: Render */}
          {viewports.length > 0 && (
            <div className="bg-white rounded-lg border border-gray-200 p-4">
              <div className="flex items-center gap-2 mb-3">
                <span className="flex items-center justify-center w-6 h-6 rounded-full bg-blue-100 text-blue-600 text-xs font-bold">4</span>
                <h3 className="font-semibold text-gray-800">视角渲染</h3>
                <span className="text-xs text-gray-500">({viewports.length} 个机位)</span>
              </div>

              <div className="space-y-2 max-h-48 overflow-y-auto">
                {viewports.map((vp, idx) => (
                  <button
                    key={idx}
                    onClick={() => handleStartRender(idx)}
                    disabled={loading === 6 || !conversationId.trim()}
                    className="w-full flex items-center justify-between p-2 rounded border border-gray-200 hover:border-blue-400 hover:bg-blue-50 disabled:opacity-50 text-left"
                  >
                    <div className="flex items-center gap-2">
                      <Eye className="h-4 w-4 text-gray-400" />
                      <div>
                        <p className="text-sm font-medium text-gray-800">{vp.name || vp.room_id}</p>
                        <p className="text-xs text-gray-500">{vp.type} {vp.room_id ? `· ${vp.room_id}` : ''}</p>
                      </div>
                    </div>
                    {loading === 6 ? (
                      <Loader2 className="h-4 w-4 animate-spin text-blue-600" />
                    ) : (
                      <Play className="h-4 w-4 text-gray-400" />
                    )}
                  </button>
                ))}
              </div>

              {renderTaskId && (
                <div className="mt-3 space-y-2">
                  <div className="p-2 bg-green-50 rounded text-xs text-green-700">
                    Task ID: {renderTaskId}
                  </div>
                  <button
                    onClick={handlePollRender}
                    disabled={loading === 7}
                    className="w-full flex items-center justify-center gap-2 bg-blue-600 text-white py-2 rounded hover:bg-blue-700 disabled:opacity-50"
                  >
                    {loading === 7 ? <Loader2 className="h-4 w-4 animate-spin" /> : <Play className="h-4 w-4" />}
                    轮询渲染结果
                  </button>
                  <p className="text-xs text-gray-500">阻塞式轮询，后端自动等待直到渲染完成</p>
                </div>
              )}
            </div>
          )}

          {/* Render Result */}
          {renderResultUrl && (
            <div className="bg-white rounded-lg border border-gray-200 p-4">
              <h3 className="font-semibold text-gray-800 mb-2">渲染结果</h3>
              <img src={renderResultUrl} alt="渲染结果" className="w-full rounded border" />
              <a
                href={renderResultUrl}
                target="_blank"
                rel="noopener noreferrer"
                className="mt-2 text-xs text-blue-600 hover:underline block"
              >
                查看原图
              </a>
            </div>
          )}
        </div>

        {/* Right Panel: Results */}
        <div className="lg:col-span-2">
          <div className="bg-white rounded-lg border border-gray-200 min-h-[calc(100vh-140px)]">
            <div className="px-4 py-3 border-b border-gray-200 bg-gray-50 rounded-t-lg">
              <h3 className="font-semibold text-gray-800">执行记录 ({results.length})</h3>
            </div>

            <div className="p-4 space-y-3">
              {results.length === 0 && (
                <div className="text-center text-gray-400 py-12">
                  <Image className="h-12 w-12 mx-auto mb-3 opacity-50" />
                  <p>在左侧执行步骤，完整的请求和响应将显示在这里</p>
                </div>
              )}

              {results.map((result) => (
                <div
                  key={`${result.step}-${result.timestamp}`}
                  className="rounded border border-gray-200 overflow-hidden"
                >
                  <button
                    onClick={() => toggleStep(result.step)}
                    className="w-full flex items-center justify-between px-4 py-3 bg-gray-50 hover:bg-gray-100 transition-colors"
                  >
                    <div className="flex items-center gap-3">
                      {result.error ? (
                        <XCircle className="h-5 w-5 text-red-500" />
                      ) : (
                        <CheckCircle className="h-5 w-5 text-green-500" />
                      )}
                      <div className="text-left">
                        <p className="font-medium text-gray-800">{result.title}</p>
                        <p className="text-xs text-gray-500">
                          {result.timestamp}
                          {result.duration && ` · ${(result.duration / 1000).toFixed(1)}s`}
                        </p>
                      </div>
                    </div>
                    {expandedSteps.has(result.step) ? (
                      <ChevronDown className="h-5 w-5 text-gray-400" />
                    ) : (
                      <ChevronRight className="h-5 w-5 text-gray-400" />
                    )}
                  </button>

                  {expandedSteps.has(result.step) && (
                    <div className="p-4 space-y-3">
                      <div>
                        <div className="text-xs font-semibold text-gray-500 mb-1 uppercase tracking-wide">Request</div>
                        <pre className="text-xs font-mono bg-gray-50 p-3 rounded overflow-x-auto border border-gray-100">
                          {JSON.stringify(result.request, null, 2)}
                        </pre>
                      </div>

                      {result.error ? (
                        <div>
                          <div className="text-xs font-semibold text-red-500 mb-1 uppercase tracking-wide">Error</div>
                          <pre className="text-xs font-mono bg-red-50 text-red-700 p-3 rounded overflow-x-auto border border-red-100">
                            {result.error}
                          </pre>
                        </div>
                      ) : (
                        <div>
                          <div className="text-xs font-semibold text-green-500 mb-1 uppercase tracking-wide">Response</div>
                          <pre className="text-xs font-mono bg-gray-50 p-3 rounded overflow-x-auto max-h-96 overflow-y-auto border border-gray-100">
                            {JSON.stringify(result.response, null, 2)}
                          </pre>
                        </div>
                      )}
                    </div>
                  )}
                </div>
              ))}
            </div>
          </div>
        </div>
      </div>
    </div>
  )
}
