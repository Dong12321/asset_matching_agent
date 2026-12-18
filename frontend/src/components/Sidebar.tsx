import { useChatStore } from '../stores/chatStore'
import { useAuthStore } from '../stores/authStore'
import { useNavigate, useLocation } from 'react-router-dom'
import { MessageSquarePlus, Trash2, MessageCircle, LogOut, Home, Bug } from 'lucide-react'
import ModelConfigPanel from './ModelConfigPanel'

export default function Sidebar() {
  const navigate = useNavigate()
  const location = useLocation()
  const conversations = useChatStore((s) => s.conversations)
  const currentConversationId = useChatStore((s) => s.currentConversationId)
  const selectConversation = useChatStore((s) => s.selectConversation)
  const newConversation = useChatStore((s) => s.newConversation)
  const removeConversation = useChatStore((s) => s.removeConversation)
  const user = useAuthStore((s) => s.user)
  const logout = useAuthStore((s) => s.logout)

  return (
    <div className="w-64 flex-shrink-0 flex flex-col bg-slate-900 text-white">
      <div className="p-4 border-b border-slate-700">
        <div className="flex items-center gap-2">
          <Home size={20} className="text-indigo-400" />
          <h1 className="text-lg font-semibold">家居资产搭配</h1>
        </div>
        <p className="text-xs text-slate-400 mt-1">Asset Matching Agent</p>
      </div>

      <div className="p-3 space-y-2">
        <button
          onClick={newConversation}
          className="w-full flex items-center gap-2 px-3 py-2 rounded-lg bg-indigo-600 hover:bg-indigo-500 transition-colors text-sm font-medium"
        >
          <MessageSquarePlus size={16} />
          新建对话
        </button>
        <button
          onClick={() => navigate('/debug')}
          className={`w-full flex items-center gap-2 px-3 py-2 rounded-lg transition-colors text-sm font-medium ${
            location.pathname === '/debug'
              ? 'bg-amber-600 text-white'
              : 'bg-slate-700 text-slate-300 hover:bg-slate-600'
          }`}
        >
          <Bug size={16} />
          API调试
        </button>
      </div>

      <div className="flex-1 overflow-y-auto scrollbar-thin px-2">
        {conversations.length === 0 && (
          <div className="text-center text-slate-500 text-sm mt-8">暂无对话</div>
        )}
        {conversations.map((conv) => (
          <div
            key={conv.id}
            className={`group flex items-center gap-2 px-3 py-2.5 rounded-lg cursor-pointer mb-0.5 transition-colors ${
              currentConversationId === conv.id
                ? 'bg-slate-700 text-white'
                : 'text-slate-300 hover:bg-slate-800'
            }`}
            onClick={() => selectConversation(conv.id)}
          >
            <MessageCircle size={14} className="flex-shrink-0 opacity-60" />
            <span className="flex-1 truncate text-sm">{conv.title}</span>
            <button
              className="opacity-0 group-hover:opacity-100 p-1 hover:text-red-400 transition-all"
              onClick={(e) => {
                e.stopPropagation()
                removeConversation(conv.id)
              }}
            >
              <Trash2 size={12} />
            </button>
          </div>
        ))}
      </div>

      <ModelConfigPanel />

      <div className="p-3 border-t border-slate-700">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2 min-w-0">
            <div className="w-7 h-7 rounded-full bg-indigo-600 flex items-center justify-center text-xs font-medium flex-shrink-0">
              {user?.username?.charAt(0).toUpperCase() || '?'}
            </div>
            <span className="text-sm text-slate-300 truncate">{user?.username || '未登录'}</span>
          </div>
          <button
            onClick={logout}
            className="p-1.5 text-slate-400 hover:text-red-400 transition-colors"
            title="退出登录"
          >
            <LogOut size={14} />
          </button>
        </div>
      </div>
    </div>
  )
}
