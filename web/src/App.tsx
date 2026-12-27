import { Navigate, Route, Routes } from 'react-router-dom'
import { Header } from './components/Header'
import { useAlertsSocket } from './lib/useAlertsSocket'
import { AlertDetail } from './pages/AlertDetail'
import { AlertQueue } from './pages/AlertQueue'
import { MapPage } from './pages/MapPage'
import { Overview } from './pages/Overview'
import { StoryDetail } from './pages/StoryDetail'

function App() {
  const socketStatus = useAlertsSocket()

  return (
    <div className="min-h-screen bg-[var(--color-surface)]">
      <Header socketStatus={socketStatus} />
      <main className="mx-auto max-w-screen-2xl p-4 md:p-6">
        <Routes>
          <Route path="/" element={<Overview />} />
          <Route path="/map" element={<MapPage />} />
          <Route path="/alerts" element={<AlertQueue />} />
          <Route path="/alerts/:alertId" element={<AlertDetail />} />
          <Route path="/stories/:storyId" element={<StoryDetail />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </main>
    </div>
  )
}

export default App
