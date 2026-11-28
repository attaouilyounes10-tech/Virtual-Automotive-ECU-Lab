import { BrowserRouter as Router, Routes, Route } from 'react-router-dom'
import { MotionConfig } from 'framer-motion'
import Sidebar from './components/ui/Sidebar'
import TopBar from './components/ui/TopBar'
import DataSourceBanner from './components/ui/DataSourceBanner'
import { VideoSourceProvider } from './contexts/VideoSourceContext'
import OverviewPage from './pages/OverviewPage'
import VehicleTelemetryPage from './pages/VehicleTelemetryPage'
import ECUMonitoringPage from './pages/ECUMonitoringPage'
import CANAnalyzerPage from './pages/CANAnalyzerPage'
import DiagnosticsPage from './pages/DiagnosticsPage'
import TestValidationPage from './pages/TestValidationPage'
import './index.css'

export default function App() {
  return (
    <MotionConfig transition={{ duration: 0.3 }}>
      <VideoSourceProvider>
        <Router>
          <div className="flex h-screen bg-background text-foreground overflow-hidden">
            <Sidebar />
            <div className="flex-1 flex flex-col overflow-hidden">
              <TopBar />
              <main className="flex-1 overflow-y-auto p-6 bg-gradient-to-br from-background via-background to-primary/5 space-y-4">
                <DataSourceBanner />
                <Routes>
                  <Route path="/" element={<OverviewPage />} />
                  <Route path="/vehicle" element={<VehicleTelemetryPage />} />
                  <Route path="/ecu" element={<ECUMonitoringPage />} />
                  <Route path="/can" element={<CANAnalyzerPage />} />
                  <Route path="/diagnostics" element={<DiagnosticsPage />} />
                  <Route path="/test-validation" element={<TestValidationPage />} />
                </Routes>
              </main>
            </div>
          </div>
        </Router>
      </VideoSourceProvider>
    </MotionConfig>
  )
}