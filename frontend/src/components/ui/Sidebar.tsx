import { Link, useLocation } from 'react-router-dom'
import { Car, Cpu, Radio, AlertTriangle, FileCheck, Sparkles } from 'lucide-react'
import { clsx } from 'clsx'

const navItems = [
  { path: '/', label: 'Vue d\'ensemble', icon: Car },
  { path: '/ecu', label: 'Monitoring ECU', icon: Cpu },
  { path: '/can', label: 'Bus CAN', icon: Radio },
  { path: '/diagnostics', label: 'Diagnostics', icon: AlertTriangle },
  { path: '/test-validation', label: 'Test & Validation', icon: FileCheck },
]

export default function Sidebar() {
  const location = useLocation()

  return (
    <aside className="w-64 bg-card/60 backdrop-blur-xl border-r border-border flex flex-col">
      <div className="p-6 border-b border-border">
        <div className="flex items-center gap-3">
          <div className="h-10 w-10 rounded-xl bg-gradient-to-br from-primary to-cyan-400 flex items-center justify-center shadow-lg shadow-primary/30">
            <Car className="h-5 w-5 text-white" />
          </div>
          <div>
            <span className="text-lg font-bold text-white tracking-tight">VAEC</span>
            <p className="text-[11px] text-muted-foreground leading-none mt-0.5">Virtual Automotive ECU Lab</p>
          </div>
        </div>
      </div>

      <nav className="flex-1 p-3 space-y-1 overflow-y-auto">
        {navItems.map((item) => {
          const isActive = location.pathname === item.path
          const Icon = item.icon
          return (
            <Link
              key={item.path}
              to={item.path}
              className={clsx(
                'group relative flex items-center gap-3 px-3 py-2.5 rounded-lg transition-all duration-200',
                isActive
                  ? 'bg-primary/15 text-white'
                  : 'text-muted-foreground hover:bg-secondary hover:text-white'
              )}
            >
              {isActive && (
                <span className="absolute left-0 top-1/2 -translate-y-1/2 h-6 w-1 rounded-r-full bg-gradient-to-b from-primary to-cyan-400" aria-hidden="true" />
              )}
              <Icon className={clsx('h-5 w-5 flex-shrink-0 transition-colors', isActive ? 'text-primary' : 'group-hover:text-white')} />
              <span className="text-sm font-medium">{item.label}</span>
            </Link>
          )
        })}
      </nav>

      <div className="p-4 border-t border-border">
        <div className="flex items-center gap-2 text-xs text-muted-foreground">
          <Sparkles className="h-3.5 w-3.5 text-primary" aria-hidden="true" />
          <span>v1.0.0 · Build moderne</span>
        </div>
      </div>
    </aside>
  )
}