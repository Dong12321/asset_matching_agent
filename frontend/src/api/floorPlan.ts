import { authFetch, authHeaders } from './index'

const API_BASE = '/api/v1'

// ===== 户型图会话状态 =====

export interface FloorPlanStatus {
  status: string
  message: string
  can_proceed: boolean
  floor_plan_img_url?: string
  layout_result_img_url?: string
  scene_id?: string
  // ★ 旧 selected_room_id 已删, 由 active_focus 接管
  active_focus?: Record<string, string[]>
  reference_image_understanding?: Record<string, unknown>
}

export async function getFloorPlanStatus(conversationId: string): Promise<FloorPlanStatus> {
  const res = await authFetch(`${API_BASE}/floor-plan/sessions/${conversationId}/status`, {
    headers: authHeaders(),
  })
  if (!res.ok) throw new Error(`Failed to get floor plan status: ${res.status}`)
  return res.json()
}

// ===== 上传户型图 =====

export async function uploadFloorPlan(
  conversationId: string,
  file: File,
): Promise<{ success: boolean; floor_plan_img_url: string; message: string }> {
  const formData = new FormData()
  formData.append('file', file)

  const res = await authFetch(`${API_BASE}/floor-plan/sessions/${conversationId}/upload-floor-plan`, {
    method: 'POST',
    headers: authHeaders(),
    body: formData,
  })
  if (!res.ok) throw new Error((await res.json().catch(() => ({}))).detail || `户型图上传失败（${res.status}）`)
  return res.json()
}

// ===== 布局识别 =====

export async function startLayoutRecognition(
  conversationId: string,
  floorPlanImgUrl: string,
): Promise<{ success: boolean; task_id: string; message: string }> {
  const res = await authFetch(`${API_BASE}/floor-plan/sessions/${conversationId}/layout-recognition`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...authHeaders() },
    body: JSON.stringify({ floor_plan_img_url: floorPlanImgUrl }),
  })
  if (!res.ok) throw new Error((await res.json().catch(() => ({}))).detail || `无法开始布局识别（${res.status}）`)
  return res.json()
}

export async function pollLayoutRecognition(
  conversationId: string,
  taskId: string,
): Promise<{ success: boolean; layout_id: string; result_img_url: string; message: string }> {
  const res = await authFetch(`${API_BASE}/floor-plan/sessions/${conversationId}/layout-recognition/poll`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...authHeaders() },
    body: JSON.stringify({ task_id: taskId }),
  })
  if (!res.ok) throw new Error(`Failed to poll layout recognition: ${res.status}`)
  return res.json()
}

// ===== 场景搭建 =====

export async function startBuildScene(
  conversationId: string,
  layoutId: string,
  designStyle: number = 0,
): Promise<{ success: boolean; task_id: string; message: string }> {
  const res = await authFetch(`${API_BASE}/floor-plan/sessions/${conversationId}/build-scene`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...authHeaders() },
    body: JSON.stringify({ layout_id: layoutId, design_style: designStyle }),
  })
  if (!res.ok) throw new Error(`Failed to start build scene: ${res.status}`)
  return res.json()
}

export async function pollBuildScene(
  conversationId: string,
  taskId: string,
): Promise<{ success: boolean; scene_id: string; scene_version: number; viewports: ViewportInfo[]; asset_count: number; message: string }> {
  const res = await authFetch(`${API_BASE}/floor-plan/sessions/${conversationId}/build-scene/poll`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...authHeaders() },
    body: JSON.stringify({ task_id: taskId }),
  })
  if (!res.ok) throw new Error(`Failed to poll build scene: ${res.status}`)
  return res.json()
}

// ===== 房间操作 =====

export interface RoomInfo {
  id: string
  type: string
  name?: string
  area: number
  floor_plan: number[][]
}

export async function getRooms(conversationId: string): Promise<{ success: boolean; rooms: RoomInfo[]; count: number; scale?: number; camera?: any; plate_box?: any }> {
  const res = await authFetch(`${API_BASE}/floor-plan/sessions/${conversationId}/rooms`, {
    headers: authHeaders(),
  })
  if (!res.ok) throw new Error(`Failed to get rooms: ${res.status}`)
  return res.json()
}

// ★ 旧 selectRoom API 已删 (selected_room_id 字段下线, 房间由 Stage 1 自动解析 + active_focus 维护)

// ===== 资产操作 =====

export interface AssetInfo {
  asset_id: string
  asset_url: string
  location: number[]
  rotation: number[]
  scale: number[]
  hidden_bev: boolean
}

export async function getAssets(conversationId: string): Promise<{ success: boolean; assets: AssetInfo[]; count: number }> {
  const res = await authFetch(`${API_BASE}/floor-plan/sessions/${conversationId}/assets`, {
    headers: authHeaders(),
  })
  if (!res.ok) throw new Error(`Failed to get assets: ${res.status}`)
  return res.json()
}

// ===== 结构化数据 =====

export async function getStructuralInfo(conversationId: string): Promise<{ success: boolean; data: any }> {
  const res = await authFetch(`${API_BASE}/floor-plan/sessions/${conversationId}/structural-info`, {
    headers: authHeaders(),
  })
  if (!res.ok) throw new Error(`Failed to get structural info: ${res.status}`)
  return res.json()
}

// ===== 视角渲染 =====

export interface ViewportInfo {
  name: string
  room_id: string
  type: string
  camera: {
    position: number[]
    look_at: number[]
    fov: number
    near: number
    aspect_ratio: number
  }
  preset_viewport?: { preset_settings: string }
  preset_panoramic_viewport?: { preset_settings: string }
  bev_viewport?: { preset_settings: string }
  cutaway_viewport?: { preset_settings: string }
}

export async function getViewports(conversationId: string): Promise<{ success: boolean; viewports: ViewportInfo[]; count: number }> {
  const res = await authFetch(`${API_BASE}/floor-plan/sessions/${conversationId}/viewports`, {
    headers: authHeaders(),
  })
  if (!res.ok) throw new Error(`Failed to get viewports: ${res.status}`)
  return res.json()
}

export async function startRenderViewport(
  conversationId: string,
  viewport: ViewportInfo,
): Promise<{ success: boolean; task_id: string; message: string }> {
  const res = await authFetch(`${API_BASE}/floor-plan/sessions/${conversationId}/render-viewport`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...authHeaders() },
    body: JSON.stringify({ viewport }),
  })
  if (!res.ok) throw new Error(`Failed to start render viewport: ${res.status}`)
  return res.json()
}

export async function pollRenderViewport(
  conversationId: string,
  taskId: string,
): Promise<{ success: boolean; task_status: number; result_img_url?: string; room_name?: string; visible_assets?: any[]; message: string }> {
  const res = await authFetch(`${API_BASE}/floor-plan/sessions/${conversationId}/render-viewport/poll`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...authHeaders() },
    body: JSON.stringify({ task_id: taskId }),
  })
  if (!res.ok) throw new Error(`Failed to poll render viewport: ${res.status}`)
  return res.json()
}

// ===== 批量渲染 =====

export interface BatchRenderResult {
  room_id: string
  viewport_name: string
  image_url: string
  success: boolean
  error?: string
}

export async function batchRenderViewports(
  conversationId: string,
): Promise<{ success: boolean; renders: BatchRenderResult[]; message: string }> {
  const res = await authFetch(`${API_BASE}/floor-plan/sessions/${conversationId}/batch-render`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...authHeaders() },
  })
  if (!res.ok) throw new Error(`Failed to batch render viewports: ${res.status}`)
  return res.json()
}

// ===== 重置会话 =====

export async function resetFloorPlanSession(conversationId: string): Promise<{ success: boolean; message: string }> {
  const res = await authFetch(`${API_BASE}/floor-plan/sessions/${conversationId}/reset`, {
    method: 'POST',
    headers: authHeaders(),
  })
  if (!res.ok) throw new Error(`Failed to reset floor plan session: ${res.status}`)
  return res.json()
}
