import Sidebar from '../components/Sidebar'
import ChatArea from '../components/ChatArea'
import FloorPlanPanel from '../components/FloorPlanPanel'

export default function ChatPage() {
  return (
    <div className="flex h-screen w-screen overflow-hidden">
      <Sidebar />
      <ChatArea />
      <FloorPlanPanel />
    </div>
  )
}
