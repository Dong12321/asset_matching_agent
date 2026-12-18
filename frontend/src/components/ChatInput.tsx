import { useState, useRef, useEffect, useCallback } from 'react'
import { useChatStore } from '../stores/chatStore'
import { Send, Square, ImagePlus, X } from 'lucide-react'
import Lightbox from './Lightbox'

export interface PendingImage {
  id: string
  file: File
  preview: string  // object URL for preview
}

export default function ChatInput() {
  const [input, setInput] = useState('')
  const [pendingImages, setPendingImages] = useState<PendingImage[]>([])
  const [imageError, setImageError] = useState('')
  const [lightboxSrc, setLightboxSrc] = useState<string | null>(null)
  const isStreaming = useChatStore((s) => s.isStreaming)
  const sendMessage = useChatStore((s) => s.sendMessage)
  const stopStreaming = useChatStore((s) => s.stopStreaming)
  const textareaRef = useRef<HTMLTextAreaElement>(null)
  const fileInputRef = useRef<HTMLInputElement>(null)

  useEffect(() => {
    if (textareaRef.current) {
      textareaRef.current.style.height = 'auto'
      textareaRef.current.style.height = Math.min(textareaRef.current.scrollHeight, 120) + 'px'
    }
  }, [input])

  // 清理 object URLs
  useEffect(() => {
    return () => {
      pendingImages.forEach((img) => URL.revokeObjectURL(img.preview))
    }
  }, [pendingImages])

  const handleSubmit = () => {
    const query = input.trim()
    if ((!query && pendingImages.length === 0) || isStreaming) return
    setInput('')
    const images = [...pendingImages]
    setPendingImages([])
    sendMessage(query, images)
  }

  const handleKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault()
      handleSubmit()
    }
  }

  const handleImageUpload = () => {
    fileInputRef.current?.click()
  }

  const handleFileChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const files = e.target.files
    if (!files) return
    const newImages: PendingImage[] = []
    const remainingSlots = Math.max(0, 3 - pendingImages.length)
    let rejected = false
    for (let i = 0; i < files.length && newImages.length < remainingSlots; i++) {
      const file = files[i]
      if (!['image/png', 'image/jpeg', 'image/webp'].includes(file.type) || file.size > 20 * 1024 * 1024) {
        rejected = true
        continue
      }
      newImages.push({
        id: `${Date.now()}_${i}`,
        file,
        preview: URL.createObjectURL(file),
      })
    }
    if (files.length > remainingSlots || rejected) {
      setImageError('最多上传 3 张参考图；单张不超过 20MB，仅支持 PNG/JPG/WEBP。')
    } else {
      setImageError('')
    }
    setPendingImages((prev) => [...prev, ...newImages])
    e.target.value = ''
  }

  const removeImage = (id: string) => {
    setPendingImages((prev) => {
      const img = prev.find((i) => i.id === id)
      if (img) URL.revokeObjectURL(img.preview)
      return prev.filter((i) => i.id !== id)
    })
  }

  const canSend = (input.trim() || pendingImages.length > 0) && !isStreaming

  return (
    <div className="border-t border-slate-200 bg-white px-4 py-3">
      <div className="max-w-3xl mx-auto">
        {/* 图片预览区 */}
        {pendingImages.length > 0 && (
          <div className="flex gap-2 mb-2 flex-wrap">
            {pendingImages.map((img) => (
              <div key={img.id} className="relative group">
                <img
                  src={img.preview}
                  alt={img.file.name}
                  className="w-16 h-16 object-cover rounded-lg border border-slate-200 cursor-pointer hover:opacity-80 transition-opacity"
                  onClick={() => setLightboxSrc(img.preview)}
                />
                <button
                  onClick={() => removeImage(img.id)}
                  className="absolute -top-1.5 -right-1.5 w-5 h-5 rounded-full bg-slate-800 text-white flex items-center justify-center opacity-0 group-hover:opacity-100 transition-opacity hover:bg-red-500"
                >
                  <X size={12} />
                </button>
                <div className="absolute bottom-0 left-0 right-0 bg-black/50 text-white text-[9px] px-1 py-0.5 rounded-b-lg truncate opacity-0 group-hover:opacity-100 transition-opacity">
                  {img.file.name}
                </div>
              </div>
            ))}
          </div>
        )}
        {imageError && <div className="mb-2 text-xs text-amber-600">{imageError}</div>}

        {/* 输入区 */}
        <div className="flex items-end gap-2">
          <input
            ref={fileInputRef}
            type="file"
            accept="image/*"
            multiple
            className="hidden"
            onChange={handleFileChange}
          />
          <button
            onClick={handleImageUpload}
            disabled={isStreaming}
            className="flex-shrink-0 w-10 h-10 rounded-xl border border-slate-300 hover:border-indigo-400 text-slate-400 hover:text-indigo-500 flex items-center justify-center transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
            title="上传图片"
          >
            <ImagePlus size={16} />
          </button>
          <div className="flex-1 relative">
            <textarea
              ref={textareaRef}
              value={input}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={handleKeyDown}
              placeholder={pendingImages.length > 0 ? '添加描述（可选）...' : '输入您的需求，如：客厅要温暖柔软一点...'}
              rows={1}
              className="w-full resize-none rounded-xl border border-slate-300 px-4 py-2.5 pr-10 text-sm focus:outline-none focus:border-indigo-400 focus:ring-1 focus:ring-indigo-400 transition-colors"
              disabled={isStreaming}
            />
          </div>
          {isStreaming ? (
            <button
              onClick={stopStreaming}
              className="flex-shrink-0 w-10 h-10 rounded-xl bg-red-500 hover:bg-red-600 text-white flex items-center justify-center transition-colors"
              title="暂停对话"
            >
              <Square size={16} />
            </button>
          ) : (
            <button
              onClick={handleSubmit}
              disabled={!canSend}
              className="flex-shrink-0 w-10 h-10 rounded-xl bg-indigo-600 hover:bg-indigo-500 disabled:bg-slate-300 text-white flex items-center justify-center transition-colors"
            >
              <Send size={16} />
            </button>
          )}
        </div>
      </div>

      {/* Lightbox */}
      {lightboxSrc && (
        <Lightbox src={lightboxSrc} onClose={() => setLightboxSrc(null)} />
      )}
    </div>
  )
}
