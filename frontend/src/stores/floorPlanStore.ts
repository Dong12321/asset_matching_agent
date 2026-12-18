import { create } from 'zustand'
import {
  FloorPlanStatus,
  RoomInfo,
  AssetInfo,
  ViewportInfo,
  BatchRenderResult,
  getFloorPlanStatus,
  uploadFloorPlan,
  startLayoutRecognition,
  pollLayoutRecognition,
  startBuildScene,
  pollBuildScene,
  getRooms,
  getAssets,
  getStructuralInfo,
  getViewports,
  startRenderViewport,
  pollRenderViewport,
  batchRenderViewports,
  resetFloorPlanSession,
} from '../api/floorPlan'

const LOCAL_DEMO = import.meta.env.VITE_LOCAL_DEMO === '1'

export type FloorPlanPhase =
  | 'idle'
  | 'waiting_floor_plan'
  | 'layout_recognizing'
  | 'layout_done'
  | 'building_scene'
  | 'scene_done'
  | 'rendering'
  | 'render_done'
  | 'error'

interface FloorPlanState {
  // 状态
  phase: FloorPlanPhase
  statusMessage: string
  canProceed: boolean
  isLoading: boolean
  error: string | null

  // 户型图数据
  floorPlanImgUrl: string | null
  layoutId: string | null
  layoutResultImgUrl: string | null

  // 场景数据
  sceneId: string | null
  sceneVersion: number
  rooms: RoomInfo[]
  assets: AssetInfo[]
  // 本地 UI state: 鼠标 hover/click 高亮, 不再与后端同步 (后端已无 selected_room_id)
  selectedRoomId: string | null
  // 后端 Stage 1 维护的 focus 状态: {room_id: [cat, ...]}
  activeFocus: Record<string, string[]>

  // 渲染数据
  viewports: ViewportInfo[]
  renderResultImgUrl: string | null
  renderRoomName: string | null
  batchRenderResults: BatchRenderResult[]
  
  // 渲染所需的物理缩放比例
  structuralScale: number

  // 当前任务
  currentTaskId: string | null
  taskType: string | null

  // Actions
  loadStatus: (conversationId: string) => Promise<void>
  uploadImage: (conversationId: string, file: File) => Promise<void>
  startLayoutRecognition: (conversationId: string) => Promise<void>
  startBuildScene: (conversationId: string, designStyle?: number) => Promise<void>
  loadRooms: (conversationId: string) => Promise<void>
  loadAssets: (conversationId: string) => Promise<void>
  loadViewports: (conversationId: string) => Promise<void>
  renderViewport: (conversationId: string, viewport: ViewportInfo) => Promise<void>
  batchRender: (conversationId: string) => Promise<void>
  reset: (conversationId: string) => Promise<void>
  clearError: () => void
}

export const useFloorPlanStore = create<FloorPlanState>((set, get) => ({
  // 初始状态
  phase: 'idle',
  statusMessage: '请上传户型图以开始',
  canProceed: false,
  isLoading: false,
  error: null,

  floorPlanImgUrl: null,
  layoutId: null,
  layoutResultImgUrl: null,

  sceneId: null,
  sceneVersion: 1,
  rooms: [],
  assets: [],
  selectedRoomId: null,
  activeFocus: {},

  viewports: [],
  renderResultImgUrl: null,
  renderRoomName: null,
  batchRenderResults: [],
  structuralScale: 0.033628, // 默认比例

  currentTaskId: null,
  taskType: null,

  // 加载状态
  loadStatus: async (conversationId: string) => {
    try {
      const status = await getFloorPlanStatus(conversationId)
      const isIdle = status.status === 'idle' || status.status === 'waiting_floor_plan'
      if (isIdle) {
        // 新会话或未上传户型图，重置所有相关状态
        set({
          phase: status.status as FloorPlanPhase,
          statusMessage: status.message,
          canProceed: status.can_proceed,
          floorPlanImgUrl: status.floor_plan_img_url || null,
          layoutResultImgUrl: status.layout_result_img_url || null,
          layoutId: null,
          sceneId: null,
          sceneVersion: 1,
          rooms: [],
          assets: [],
          selectedRoomId: null,
          viewports: [],
          renderResultImgUrl: null,
          renderRoomName: null,
          currentTaskId: null,
          taskType: null,
          error: null,
          isLoading: false,
        })
      } else {
        // 有进度的会话：根据后端状态恢复
        set({
          phase: status.status as FloorPlanPhase,
          statusMessage: status.message,
          canProceed: status.can_proceed,
          floorPlanImgUrl: status.floor_plan_img_url || null,
          layoutResultImgUrl: status.layout_result_img_url || null,
          sceneId: status.scene_id || null,
          // ★ 旧 selectedRoomId 不再从 status 读 (后端字段已删), 改读 activeFocus
          activeFocus: status.active_focus || {},
          // 清空可能过期的列表数据，后续异步加载
          rooms: [],
          viewports: [],
          renderResultImgUrl: null,
          renderRoomName: null,
          error: null,
          isLoading: false,
        })
      }
    } catch (e: any) {
      set({ error: e.message, isLoading: false })
    }

    // 加载完成后，根据阶段自动加载关联数据
    const state = get()
    if (state.phase === 'layout_done' || state.phase === 'scene_done' || state.phase === 'render_done') {
      get().loadRooms(conversationId)
    }
    if (state.phase === 'scene_done' || state.phase === 'render_done') {
      get().loadViewports(conversationId)
    }
  },

  // 上传户型图
  uploadImage: async (conversationId: string, file: File) => {
    set({ isLoading: true, error: null })
    try {
      const result = await uploadFloorPlan(conversationId, file)
      set({
        floorPlanImgUrl: result.floor_plan_img_url,
        phase: 'waiting_floor_plan',
        statusMessage: '已收到户型图，等待处理',
        canProceed: true,
        isLoading: false,
      })
    } catch (e: any) {
      set({ error: e.message, isLoading: false })
    }
  },

  // 开始布局识别
  startLayoutRecognition: async (conversationId: string) => {
    const { floorPlanImgUrl } = get()
    if (!floorPlanImgUrl) {
      set({ error: '请先上传户型图' })
      return
    }

    set({ isLoading: true, error: null, phase: 'layout_recognizing', statusMessage: '正在识别户型图布局...' })

    // 通知对话中显示进度
    const chatStore = (await import('./chatStore')).useChatStore.getState()
    chatStore.addSystemMessage('🏠 开始识别户型图布局，请稍候...')

    try {
      // 提交任务
      const submitResult = await startLayoutRecognition(conversationId, floorPlanImgUrl)
      set({ currentTaskId: submitResult.task_id, taskType: 'layout_recognition' })

      // 轮询查询
      const pollResult = await pollLayoutRecognition(conversationId, submitResult.task_id)

      set({
        layoutId: pollResult.layout_id,
        layoutResultImgUrl: pollResult.result_img_url,
        phase: 'layout_done',
        statusMessage: '户型图识别完成，请确认或选择房间',
        canProceed: true,
        isLoading: false,
        currentTaskId: null,
        taskType: null,
      })

      // 通知对话中显示完成
      chatStore.addSystemMessage('✅ 户型图布局识别完成！您可以在右侧查看语义图，点击房间可以查看详情。')

      // 加载房间列表
      await get().loadRooms(conversationId)
    } catch (e: any) {
      set({
        error: e.message,
        phase: 'error',
        statusMessage: `处理出错: ${e.message}`,
        isLoading: false,
        currentTaskId: null,
        taskType: null,
      })
    }
  },

  // 开始场景搭建
  startBuildScene: async (conversationId: string, designStyle: number = 0) => {
    const { layoutId } = get()
    if (!layoutId) {
      set({ error: '请先完成布局识别' })
      return
    }

    const sceneName = LOCAL_DEMO ? '场景' : '3D场景'
    set({ isLoading: true, error: null, phase: 'building_scene', statusMessage: `正在搭建${sceneName}...` })

    // 通知对话中显示进度
    const chatStore = (await import('./chatStore')).useChatStore.getState()
    chatStore.addSystemMessage(`🎨 开始搭建${sceneName}，请稍候...`)

    try {
      // 提交任务
      const submitResult = await startBuildScene(conversationId, layoutId, designStyle)
      set({ currentTaskId: submitResult.task_id, taskType: 'build_scene' })

      // 轮询查询
      const pollResult = await pollBuildScene(conversationId, submitResult.task_id)

      // 从 viewports 中提取房间列表
      const roomMap = new Map<string, RoomInfo>()
      if (pollResult.viewports) {
        for (const vp of pollResult.viewports) {
          if (vp.room_id && !roomMap.has(vp.room_id)) {
            roomMap.set(vp.room_id, {
              id: vp.room_id,
              type: vp.room_id.split('_')[0] || vp.room_id,
              area: 0,
              floor_plan: [],
            })
          }
        }
      }
      const rooms = Array.from(roomMap.values())

      set({
        sceneId: pollResult.scene_id,
        sceneVersion: pollResult.scene_version,
        viewports: pollResult.viewports || [],
        rooms: rooms,
        phase: 'scene_done',
        statusMessage: '场景搭建完成，可以进行资产替换',
        canProceed: true,
        isLoading: false,
        currentTaskId: null,
        taskType: null,
      })

      // 通知对话中显示完成
      chatStore.addSystemMessage(`✅ ${sceneName}搭建完成！正在生成初版效果图...`)

      // 加载房间列表（从 structural_info 获取完整数据含面积）
      await get().loadRooms(conversationId)
      // 加载资产列表
      await get().loadAssets(conversationId)

      // 场景搭建完成后，自动批量渲染客厅/餐厅/卧室
      await get().batchRender(conversationId)
    } catch (e: any) {
      set({
        error: e.message,
        phase: 'error',
        statusMessage: `处理出错: ${e.message}`,
        isLoading: false,
        currentTaskId: null,
        taskType: null,
      })
    }
  },

  // 选择房间 (★ 旧 selectRoom 已删, 这里只清空本地 UI state)
  // FloorPlanPanel 不再调 API, 直接 set({ selectedRoomId }) 即可

  // 加载房间列表
  loadRooms: async (conversationId: string) => {
    // 优先从 structural_info 获取（含完整面积数据及 SVG 渲染所需的坐标尺度信息）
    try {
        const structuralResult = await getStructuralInfo(conversationId)
        if (structuralResult.data && structuralResult.data.rooms && structuralResult.data.rooms.length > 0) {
          const rooms = structuralResult.data.rooms.map((room: any) => ({
            id: room._id || room.id || '',
            type: room.room_type || '',
            area: room.area || 0,
            floor_plan: room.floor_plan || [],
          }))
          
          let scale = 0.033628
          
          try {
            // 解析后端的真实结构化数据以获取精确的全局缩放
            let infoData: any = null
            if (structuralResult.data?.structural_info) {
              infoData = typeof structuralResult.data.structural_info === 'string' 
                ? JSON.parse(structuralResult.data.structural_info) 
                : structuralResult.data.structural_info
            }
            
            if (infoData && infoData.scale) {
              scale = infoData.scale
            }
          } catch (e) {
            console.error('Failed to parse structural_info for scale:', e)
          }

          set({ rooms, structuralScale: scale })
          return
        }
      } catch (e: any) {
        console.error('Failed to load rooms from structural info:', e)
      }

    // 否则从 rooms 接口获取
    try {
      const result = await getRooms(conversationId)
      if (result.rooms && result.rooms.length > 0) {
        const updates: Partial<FloorPlanState> = { rooms: result.rooms }
        if (result.scale) {
          updates.structuralScale = result.scale
        }
        set(updates)
        return
      }
    } catch (e: any) {
      console.error('Failed to load rooms from API:', e)
    }

    // 最后尝试从 viewports 提取
    const state = get()
    if (state.viewports && state.viewports.length > 0) {
      const roomMap = new Map<string, RoomInfo>()
      for (const vp of state.viewports) {
        if (vp.room_id && !roomMap.has(vp.room_id)) {
          roomMap.set(vp.room_id, {
            id: vp.room_id,
            type: vp.room_id.split('_')[0] || vp.room_id,
            area: 0,
            floor_plan: [],
          })
        }
      }
      const rooms = Array.from(roomMap.values())
      if (rooms.length > 0) {
        set({ rooms })
      }
    }
  },

  // 加载资产列表
  loadAssets: async (conversationId: string) => {
    try {
      const result = await getAssets(conversationId)
      set({ assets: result.assets })
    } catch (e: any) {
      console.error('Failed to load assets:', e)
    }
  },

  // 加载机位列表
  loadViewports: async (conversationId: string) => {
    try {
      const result = await getViewports(conversationId)
      set({ viewports: result.viewports })
    } catch (e: any) {
      console.error('Failed to load viewports:', e)
    }
  },

  // 渲染指定机位
  renderViewport: async (conversationId: string, viewport: ViewportInfo) => {
    set({ isLoading: true, error: null, phase: 'rendering', statusMessage: `正在渲染 ${viewport.name}...` })

    const chatStore = (await import('./chatStore')).useChatStore.getState()
    chatStore.addSystemMessage(`🎨 开始渲染视角「${viewport.name}」，请稍候...`)

    try {
      const submitResult = await startRenderViewport(conversationId, viewport)
      set({ currentTaskId: submitResult.task_id, taskType: 'viewport_render' })

      const pollResult = await pollRenderViewport(conversationId, submitResult.task_id)

      if (pollResult.success) {
        set({
          renderResultImgUrl: pollResult.result_img_url || null,
          renderRoomName: pollResult.room_name || null,
          phase: 'render_done',
          statusMessage: `渲染完成: ${pollResult.room_name || viewport.name}`,
          canProceed: true,
          isLoading: false,
          currentTaskId: null,
          taskType: null,
        })

        chatStore.addSystemMessage(`✅ 视角「${viewport.name}」渲染完成！`)
      } else {
        set({
          error: pollResult.message || '渲染未完成',
          phase: 'error',
          statusMessage: `渲染未完成: ${pollResult.message}`,
          isLoading: false,
          currentTaskId: null,
          taskType: null,
        })

        chatStore.addSystemMessage(`⚠️ 渲染未完成: ${pollResult.message}`)
      }
    } catch (e: any) {
      set({
        error: e.message,
        phase: 'error',
        statusMessage: `渲染出错: ${e.message}`,
        isLoading: false,
        currentTaskId: null,
        taskType: null,
      })
    }
  },

  // 批量渲染（场景搭建后自动调用）
  batchRender: async (conversationId: string) => {
    set({ isLoading: true, error: null, phase: 'rendering', statusMessage: '正在渲染初版效果图...' })

    const chatStore = (await import('./chatStore')).useChatStore.getState()
    chatStore.addSystemMessage('🎨 正在并发渲染客厅、餐厅、卧室视角，请稍候...')

    try {
      const result = await batchRenderViewports(conversationId)

      const successRenders = result.renders.filter((r) => r.success && r.image_url)
      const failCount = result.renders.length - successRenders.length

      set({
        batchRenderResults: result.renders,
        phase: 'render_done',
        statusMessage: `初版渲染完成 (${successRenders.length}/${result.renders.length})`,
        canProceed: true,
        isLoading: false,
        currentTaskId: null,
        taskType: null,
      })

      // 后端已将渲染结果持久化为助手消息，重新加载消息列表以显示
      if (successRenders.length > 0) {
        try {
          const { useChatStore } = await import('./chatStore')
          const { getMessages } = await import('../api')
          const chatState = useChatStore.getState()
          if (chatState.currentConversationId) {
            const msgs = await getMessages(chatState.currentConversationId)
            useChatStore.setState({ messages: msgs })
          }
        } catch {}
      } else {
        chatStore.addSystemMessage('⚠️ 初版渲染未成功，您可以在对话中手动请求渲染。')
      }
    } catch (e: any) {
      set({
        error: e.message,
        phase: 'scene_done',
        statusMessage: '批量渲染失败，场景已就绪',
        canProceed: true,
        isLoading: false,
        currentTaskId: null,
        taskType: null,
        batchRenderResults: [],
      })
      chatStore.addSystemMessage('⚠️ 批量渲染失败，您可以在对话中手动请求渲染。')
    }
  },

  // 重置会话
  reset: async (conversationId: string) => {
    try {
      await resetFloorPlanSession(conversationId)
      set({
        phase: 'idle',
        statusMessage: '请上传户型图以开始',
        canProceed: false,
        floorPlanImgUrl: null,
        layoutId: null,
        layoutResultImgUrl: null,
        sceneId: null,
        sceneVersion: 1,
        rooms: [],
        assets: [],
        selectedRoomId: null,
        activeFocus: {},
        viewports: [],
        renderResultImgUrl: null,
        renderRoomName: null,
        batchRenderResults: [],
        currentTaskId: null,
        taskType: null,
        error: null,
      })
    } catch (e: any) {
      set({ error: e.message })
    }
  },

  // 清除错误
  clearError: () => set({ error: null }),
}))
