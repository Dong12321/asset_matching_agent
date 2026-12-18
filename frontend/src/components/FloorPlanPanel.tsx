import { useState, useEffect, useCallback } from 'react'
import { useFloorPlanStore } from '../stores/floorPlanStore'
import { useChatStore } from '../stores/chatStore'
import { createConversation } from '../api'
import {
  Upload,
  Loader2,
  Home,
  Box,
  Eye,
  ChevronDown,
  ChevronUp,
  AlertCircle,
  CheckCircle2,
  Palette,
  RotateCcw,
  Camera,
} from 'lucide-react'

const LOCAL_DEMO = import.meta.env.VITE_LOCAL_DEMO === '1'

const DESIGN_STYLES = [
  { value: 0, label: '随机风格' },
  { value: 1, label: '中古风' },
  { value: 2, label: '法式' },
  { value: 3, label: '法式中古' },
  { value: 4, label: '奶油风' },
  { value: 5, label: '宋式美学' },
  { value: 6, label: '原木风' },
  { value: 7, label: '意式极简' },
  { value: 8, label: '意式轻奢' },
  { value: 9, label: '现代简约' },
  { value: 10, label: '新中式' },
]

export default function FloorPlanPanel() {
  const currentConversationId = useChatStore((s) => s.currentConversationId)
  const sendMessage = useChatStore((s) => s.sendMessage)

  const {
    phase,
    statusMessage,
    isLoading,
    error,
    floorPlanImgUrl,
    layoutResultImgUrl,
    sceneId,
    rooms,
    selectedRoomId,
    viewports,
    renderResultImgUrl,
    renderRoomName,
    structuralScale,
    uploadImage,
    startLayoutRecognition,
    startBuildScene,
    // ★ 旧 selectRoom 已删 (后端 endpoint 移除), 高亮状态走 store 的 selectedRoomId
    loadStatus,
    reset,
    clearError,
  } = useFloorPlanStore()

  const [isExpanded, setIsExpanded] = useState(true)
  const [showOriginalImage, setShowOriginalImage] = useState(false)
  const [designStyle, setDesignStyle] = useState(0)
  const [hoveredRoomId, setHoveredRoomId] = useState<string | null>(null)
  const [demoMedia, setDemoMedia] = useState<{
    archive_floor_plan: boolean
    acceptance_plans?: { id: string; name: string }[]
  } | null>(null)

  useEffect(() => {
    if (!LOCAL_DEMO) return
    fetch('/api/v1/local-demo/media')
      .then((response) => response.ok ? response.json() : null)
      .then(setDemoMedia)
      .catch(() => setDemoMedia(null))
  }, [])

  // 当会话切换时，加载对应会话的状态
  useEffect(() => {
    if (currentConversationId) {
      // 标记加载中，但不重置所有状态（避免闪烁）
      useFloorPlanStore.setState({
        isLoading: true,
        statusMessage: '加载中...',
        error: null,
      })
      loadStatus(currentConversationId)
    }
  }, [currentConversationId, loadStatus])

  const uploadPlan = useCallback(
    async (file: File) => {
      let convId = currentConversationId
      if (!convId) {
        // 自动创建对话
        try {
          const conv = await createConversation('户型图设计')
          convId = conv.id
          const { conversations } = useChatStore.getState()
          useChatStore.setState({
            conversations: [conv, ...conversations],
            currentConversationId: conv.id,
          })
        } catch (err) {
          console.error('Failed to create conversation:', err)
          return
        }
      }

      await uploadImage(convId, file)
      if (useFloorPlanStore.getState().phase === 'waiting_floor_plan') setShowOriginalImage(true)
    },
    [currentConversationId, uploadImage]
  )

  const handleFileUpload = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0]
    e.target.value = ''
    if (file) void uploadPlan(file)
  }

  const loadDemoPlan = async (choice: string) => {
    useFloorPlanStore.setState({ isLoading: true, error: null })
    try {
      const route = choice === 'archive' ? 'archive-floor-plan.png' : choice === 'demo' ? 'floor-plan.png' : `acceptance-floor-plan/${encodeURIComponent(choice)}`
      const response = await fetch(`/api/v1/local-demo/${route}`)
      if (!response.ok) throw new Error('未连接本地演示后端，请用启动脚本重新启动。')
      const blob = await response.blob()
      await uploadPlan(new File([blob], `户型-${choice}.${blob.type === 'image/jpeg' ? 'jpg' : 'png'}`, { type: blob.type }))
    } catch (error) {
      useFloorPlanStore.setState({
        error: error instanceof Error ? error.message : '无法加载演示户型',
      })
    } finally {
      useFloorPlanStore.setState({ isLoading: false })
    }
  }

  const uploadControls = (
    <>
      <label className="flex h-28 w-full cursor-pointer flex-col items-center justify-center gap-2 rounded-lg border-2 border-dashed border-slate-300 text-sm text-slate-700 transition-colors hover:border-indigo-500 hover:bg-slate-50 focus-within:border-indigo-600">
        <Upload size={20} strokeWidth={1.5} className="text-slate-500" />
        <span>{floorPlanImgUrl ? '重新上传户型图' : '上传户型图'}</span>
        <span className="text-xs text-slate-500">支持 PNG、JPG</span>
        <input type="file" aria-label="上传户型图" accept="image/png,image/jpeg" className="sr-only" disabled={isLoading} onChange={handleFileUpload} />
      </label>
      {LOCAL_DEMO && <>
        <select aria-label="使用示例户型" value="" disabled={isLoading}
          onChange={(event) => void loadDemoPlan(event.target.value)}
          className="mt-3 w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm text-slate-700">
          <option value="" disabled>或使用示例户型</option>
          {demoMedia?.acceptance_plans?.map(plan => <option key={plan.id} value={plan.id}>{plan.name}</option>)}
          {demoMedia?.archive_floor_plan && <option value="archive">资料户型（001469）</option>}
          <option value="demo">内置演示户型</option>
        </select>
        <p className="mt-3 text-xs leading-5 text-slate-600">本地三维预览支持验收原图 P01、P02 和标准五号户型。</p>
      </>}
    </>
  )

  // 处理布局识别
  const handleLayoutRecognition = useCallback(async () => {
    if (!currentConversationId) return
    await startLayoutRecognition(currentConversationId)
    if (useFloorPlanStore.getState().phase === 'layout_done') setShowOriginalImage(false)
  }, [currentConversationId, startLayoutRecognition])

  // 处理场景搭建
  const handleBuildScene = useCallback(async () => {
    if (!currentConversationId) return
    await startBuildScene(currentConversationId, designStyle)
  }, [currentConversationId, startBuildScene, designStyle])

  // 处理房间选择
  const handleRoomSelect = useCallback(
    async (roomId: string) => {
      if (!currentConversationId) return
      if (LOCAL_DEMO && (!sceneId || useChatStore.getState().isStreaming)) return
      // ★ 旧逻辑: await selectRoom(currentConversationId, roomId) (后端 endpoint 已删)
      //   现在只更新本地 UI state (用于高亮), 不再与后端同步
      useFloorPlanStore.setState({ selectedRoomId: roomId })

      // 触发LLM对话，让AI介绍房间并主动询问
      const room = rooms.find((r) => r.id === roomId)
      if (room) {
        const prompt = `我选中了房间"${roomId}"，面积${room.area.toFixed(1)}m²。请介绍一下这个房间可能的用途和装修建议，并主动询问我一些需求，比如：\n1. 这个房间主要用来做什么？（卧室、客厅、书房等）\n2. 喜欢什么风格？\n3. 有什么特殊需求？（收纳、采光、隔音等）`
        await sendMessage(LOCAL_DEMO ? `我选中了房间"${roomId}"，查看当前效果图。` : prompt)
      }
    },
    [currentConversationId, sendMessage, rooms, sceneId]
  )

  // 如果没有当前会话，显示上传入口（允许直接上传户型图）
  if (!currentConversationId) {
    return (
      <div className="w-80 bg-white border-l border-slate-200 flex flex-col">
        <div className="flex items-center gap-2 px-4 py-3 border-b border-slate-200">
          <Home size={18} className="text-indigo-600" />
          <h3 className="font-semibold text-slate-800">户型图处理</h3>
        </div>
        <div className="flex-1 flex items-center justify-center p-6">
          <div className="text-center w-full">
            {uploadControls}
            {LOCAL_DEMO && error && <p role="alert" className="mt-3 text-sm text-red-600">{error}</p>}
          </div>
        </div>
      </div>
    )
  }

  return (
    <div className="w-80 bg-white border-l border-slate-200 flex flex-col">
      {/* 头部 */}
      <div
        className="flex items-center justify-between px-4 py-3 border-b border-slate-200 cursor-pointer hover:bg-slate-50"
        onClick={() => setIsExpanded(!isExpanded)}
      >
        <div className="flex items-center gap-2">
          <Home size={18} className="text-indigo-600" />
          <h3 className="font-semibold text-slate-800">户型图处理</h3>
        </div>
        {isExpanded ? <ChevronUp size={16} /> : <ChevronDown size={16} />}
      </div>

      {isExpanded && (
        <div className="flex-1 overflow-y-auto">
          {/* 状态提示 */}
          <div className="px-4 py-3 border-b border-slate-100">
            <div className="flex items-center gap-2">
              {isLoading && <Loader2 size={16} className="animate-spin text-indigo-600" />}
              {!isLoading && phase === 'layout_done' && <CheckCircle2 size={16} className="text-green-500" />}
              {!isLoading && phase === 'scene_done' && <CheckCircle2 size={16} className="text-green-500" />}
              {!isLoading && phase === 'error' && <AlertCircle size={16} className="text-red-500" />}
              <span className="text-sm text-slate-600">{statusMessage}</span>
            </div>
          </div>

          {/* 错误提示 */}
          {error && (
            <div className="mx-4 mt-3 p-3 bg-red-50 border border-red-200 rounded-lg">
              <div className="flex items-start gap-2">
                <AlertCircle size={16} className="text-red-500 mt-0.5" />
                <div className="flex-1">
                  <p className="text-sm text-red-600">{error}</p>
                  <button
                    onClick={clearError}
                    className="text-xs text-red-500 hover:text-red-700 mt-1"
                  >
                    清除错误
                  </button>
                </div>
              </div>
            </div>
          )}

          {/* 上传户型图 */}
          {(phase === 'idle' || (LOCAL_DEMO && phase === 'error' && !sceneId)) && (
            <div className="p-4">
              {uploadControls}
            </div>
          )}

          {/* 已上传的户型图 */}
          {floorPlanImgUrl && (
            <div className="p-4 border-b border-slate-100">
              <div className="flex items-center justify-between mb-2">
                <span className="text-sm font-medium text-slate-700">原始户型图</span>
                <button
                  onClick={() => setShowOriginalImage(!showOriginalImage)}
                  className="text-xs text-indigo-600 hover:text-indigo-800"
                >
                  {showOriginalImage ? '收起' : '查看原图'}
                </button>
              </div>
              {showOriginalImage && (
                <img
                  src={floorPlanImgUrl}
                  alt="原始户型图"
                  className="w-full max-h-60 rounded-lg border border-slate-200 bg-slate-50 object-contain"
                />
              )}
            </div>
          )}

          {/* 布局识别按钮 */}
          {phase === 'waiting_floor_plan' && (
            <div className="p-4">
              <button
                onClick={handleLayoutRecognition}
                disabled={isLoading}
                className="w-full flex items-center justify-center gap-2 px-4 py-2 bg-indigo-600 text-white rounded-lg hover:bg-indigo-700 disabled:opacity-50 disabled:cursor-not-allowed transition-colors"
              >
                {isLoading ? (
                  <>
                    <Loader2 size={16} className="animate-spin" />
                    识别中...
                  </>
                ) : (
                  <>
                    <Eye size={16} />
                    开始布局识别
                  </>
                )}
              </button>
            </div>
          )}

          {/* 语义图展示 */}
          {layoutResultImgUrl && (
            <div className="p-4 border-b border-slate-100">
              <div className="flex items-center justify-between mb-2">
                <span className="text-sm font-medium text-slate-700">户型语义图</span>
                <span className="text-xs text-slate-500">房间数: {rooms.length}</span>
              </div>
              <div className="relative w-full rounded-lg border border-slate-200 overflow-hidden bg-black">
                <img
                  src={layoutResultImgUrl}
                  alt="户型语义图"
                  className="w-full block"
                />
                {rooms.length > 0 && (
                  <svg
                    className="absolute inset-0 w-full h-full"
                    viewBox={LOCAL_DEMO && layoutResultImgUrl.includes('/layout-preview/') ? '0 0 640 480' : '0 0 800 800'}
                    preserveAspectRatio="none"
                  >
                    {(() => {
                      const localMask = LOCAL_DEMO && layoutResultImgUrl.includes('/layout-preview/')
                      const points = localMask ? rooms.flatMap(room => room.floor_plan || []) : []
                      const xs = points.map(([x]) => x)
                      const ys = points.map(([, y]) => y)
                      const xmin = Math.min(...xs), xmax = Math.max(...xs)
                      const ymin = Math.min(...ys), ymax = Math.max(...ys)
                      const K = localMask && points.length ? Math.min(592/(xmax-xmin), 432/(ymax-ymin)) : structuralScale * 1000
                      const offsetX = localMask && points.length ? 320 - (xmin+xmax)/2*K : 0
                      const offsetY = localMask && points.length ? 240 - (ymin+ymax)/2*K : 0

                      return rooms.map(room => {
                        if (!room.floor_plan || room.floor_plan.length === 0) return null

                        const points = room.floor_plan.map(([x, y]) => {
                          const px = x * K + offsetX
                          const py = y * K + offsetY
                          return `${px.toFixed(2)},${py.toFixed(2)}`
                        }).join(' ')

                        const isHovered = hoveredRoomId === room.id || selectedRoomId === room.id

                        return (
                          <polygon
                            key={room.id}
                            points={points}
                            fill={isHovered ? 'rgba(255, 255, 255, 0.5)' : 'transparent'}
                            stroke={isHovered ? '#ffffff' : 'transparent'}
                            strokeWidth={4}
                            style={{ 
                              filter: isHovered ? 'drop-shadow(0px 0px 8px rgba(0,0,0,0.8))' : 'none' 
                            }}
                            className="transition-colors cursor-pointer"
                            onMouseEnter={() => setHoveredRoomId(room.id)}
                            onMouseLeave={() => setHoveredRoomId(null)}
                            onClick={() => handleRoomSelect(room.id)}
                          >
                            <title>{room.name || room.type || room.id}</title>
                          </polygon>
                        )
                      })
                    })()}
                  </svg>
                )}
              </div>
            </div>
          )}

          {/* 房间列表 */}
          {rooms.length > 0 && (
            <div className="p-4 border-b border-slate-100">
              <h4 className="text-sm font-medium text-slate-700 mb-2">房间列表</h4>
              <div className="space-y-1 max-h-48 overflow-y-auto">
                {rooms.map((room) => (
                  <button
                    key={room.id}
                    onClick={() => handleRoomSelect(room.id)}
                    onMouseEnter={() => setHoveredRoomId(room.id)}
                    onMouseLeave={() => setHoveredRoomId(null)}
                    disabled={LOCAL_DEMO && !sceneId}
                    title={LOCAL_DEMO ? (sceneId ? '查看整间房的当前效果图' : '场景搭建后可查看效果图') : undefined}
                    className={`w-full flex items-center justify-between px-3 py-2 rounded-lg text-left text-sm transition-colors disabled:cursor-not-allowed ${
                      selectedRoomId === room.id || hoveredRoomId === room.id
                        ? 'bg-indigo-100 text-indigo-700 border border-indigo-300'
                        : 'hover:bg-slate-100 text-slate-600'
                    }`}
                  >
                    <span className="truncate">{room.name || room.type || room.id}</span>
                    <span className="text-xs text-slate-400 ml-2">
                      {room.area > 0 ? `${room.area.toFixed(1)}m²` : ''}
                    </span>
                  </button>
                ))}
              </div>
            </div>
          )}

          {/* 场景搭建按钮 */}
          {phase === 'layout_done' && (
            <div className="p-4 space-y-3">
              <div>
                <label className="flex items-center gap-1.5 text-sm font-medium text-slate-700 mb-1.5">
                  <Palette size={14} className="text-indigo-600" />
                  设计风格
                </label>
                <select
                  value={designStyle}
                  onChange={(e) => setDesignStyle(Number(e.target.value))}
                  className="w-full px-3 py-2 border border-slate-300 rounded-lg text-sm text-slate-700 focus:outline-none focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500"
                >
                  {DESIGN_STYLES.filter((s) => !LOCAL_DEMO || [0, 4, 6, 9].includes(s.value)).map((s) => (
                    <option key={s.value} value={s.value}>{s.label}</option>
                  ))}
                </select>
              </div>
              <button
                onClick={handleBuildScene}
                disabled={isLoading}
                className="w-full flex items-center justify-center gap-2 px-4 py-2 bg-indigo-600 text-white rounded-lg hover:bg-indigo-700 disabled:opacity-50 disabled:cursor-not-allowed transition-colors"
              >
                {isLoading ? (
                  <>
                    <Loader2 size={16} className="animate-spin" />
                    搭建中...
                  </>
                ) : (
                  <>
                    <Box size={16} />
                    开始场景搭建
                  </>
                )}
              </button>
            </div>
          )}

          {/* 场景信息 */}
          {sceneId && (
            <div className="p-4 border-b border-slate-100">
              <div className="flex items-center gap-2 mb-2">
                <CheckCircle2 size={16} className="text-green-500" />
                <span className="text-sm font-medium text-slate-700">场景已搭建</span>
              </div>
              <p className="text-xs text-slate-500">Scene ID: {sceneId}</p>
            </div>
          )}

          {/* 机位列表 */}
          {viewports.length > 0 && (
            <div className="p-4 border-b border-slate-100">
              <h4 className="text-sm font-medium text-slate-700 mb-2">可用视角</h4>
              <div className="space-y-1 max-h-48 overflow-y-auto">
                {viewports.map((vp, idx) => (
                  <button
                    key={idx}
                    disabled={!LOCAL_DEMO || !sceneId}
                    onClick={() => handleRoomSelect(vp.room_id)}
                    className="w-full flex items-center justify-between px-3 py-2 rounded-lg text-left text-sm text-slate-600 enabled:hover:bg-slate-100"
                  >
                    <span className="flex items-center gap-2">
                      <Camera size={14} />
                      <span className="truncate">{vp.name || vp.room_id}</span>
                    </span>
                    <span className="text-xs text-slate-500">{LOCAL_DEMO ? '透视' : vp.type}</span>
                  </button>
                ))}
              </div>
              <p className="text-xs text-slate-400 mt-2">
                {LOCAL_DEMO ? '点击上方房间可在对话中查看整间房效果图。' : '在对话框中输入“渲染客厅”等即可渲染对应视角'}
              </p>
            </div>
          )}

          {LOCAL_DEMO && !!demoMedia?.acceptance_plans?.length && (
            <div className="px-4 py-3 text-xs text-slate-600">
              <a href="/api/v1/local-demo/acceptance-render-reference" target="_blank" rel="noreferrer" className="text-indigo-700 hover:underline">查看验收原始成片</a>
              <span className="ml-2">归档参考，非本次生成</span>
            </div>
          )}

          {/* 单次渲染结果（对话中手动渲染的） */}
          {renderResultImgUrl && (
            <div className="p-4 border-b border-slate-100">
              <div className="flex items-center justify-between mb-2">
                <span className="text-sm font-medium text-slate-700">渲染结果</span>
                <span className="text-xs text-slate-500">{renderRoomName}</span>
              </div>
              <img
                src={renderResultImgUrl}
                alt="渲染结果"
                className="w-full rounded-lg border border-slate-200"
              />
            </div>
          )}

          {/* 重置按钮 */}
          {(phase !== 'idle' || floorPlanImgUrl) && (
            <div className="p-4">
              <button
                onClick={() => currentConversationId && reset(currentConversationId)}
                className="w-full flex items-center justify-center gap-2 px-4 py-2 border border-slate-300 text-slate-600 rounded-lg hover:bg-slate-50 transition-colors"
              >
                <RotateCcw size={16} />
                重置会话
              </button>
            </div>
          )}
        </div>
      )}
    </div>
  )
}
