import { useWebSocket } from '../../hooks/useWebSocket'
import { Cpu, Wifi, WifiOff, RefreshCw } from 'lucide-react'

export default function TopBar() {
  const { isConnected, isStale, reconnect, lastMessageAt } = useWebSocket(() => {})

  return (
    <header className="flex items-center justify-between px-6 py-3 border-b border-border bg-background/60 backdrop-blur-xl">
      <div className="flex items-center gap-3">
        <div className="h-9 w-9 rounded-xl bg-gradient-to-br from-primary to-cyan-400 flex items-center justify-center shadow-md shadow-primary/25">
          <Cpu className="h-5 w-5 text-white" aria-hidden="true" />
        </div>
        <div>
          <span className="text-sm font-bold text-white leading-none tracking-tight">VAEC</span>
          <p className="text-xs text-muted-foreground leading-none mt-0.5">Virtual Automotive ECU Lab</p>
        </div>
      </div>

      <div className="flex items-center gap-3">
        <span className="text-xs text-muted-foreground tabular-nums hidden sm:block">
          {lastMessageAt
            ? `Dernier message ${new Date(lastMessageAt).toLocaleTimeString('fr-FR')}`
            : 'Aucun message reçu'}
        </span>
        <div
          className={`flex items-center gap-1.5 px-3 py-1.5 rounded-full text-xs font-medium border transition-colors ${
            isStale
              ? 'bg-amber-500/10 border-amber-500/30 text-amber-400'
              : isConnected
              ? 'bg-emerald-500/10 border-emerald-500/30 text-emerald-400'
              : 'bg-red-500/10 border-red-500/30 text-red-400'
          }`}
          role="status"
          aria-live="polite"
        >
          {isStale ? (
            <WifiOff className="h-3.5 w-3.5" aria-hidden="true" />
          ) : isConnected ? (
            <Wifi className="h-3.5 w-3.5" aria-hidden="true" />
          ) : (
            <WifiOff className="h-3.5 w-3.5" aria-hidden="true" />
          )}
          <span>{isStale ? 'Flux gelé' : isConnected ? 'Live' : 'Hors ligne'}</span>
        </div>
        {isStale && (
          <button
            onClick={reconnect}
            className="flex items-center gap-1.5 px-3 py-1.5 rounded-full text-xs font-medium border border-border bg-secondary text-gray-200 hover:text-white hover:border-primary/40 transition-colors"
          >
            <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
            Reconnecter
          </button>
        )}
      </div>
    </header>
  )
}