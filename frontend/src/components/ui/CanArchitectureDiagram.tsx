import { Cog, Cpu, Radio, ScanLine, Video } from 'lucide-react'

const STEPS = [
  {
    overline: '1. Source de données',
    label: 'Vidéo dashcam',
    detail: 'Séquence importée',
    icon: Video,
    accent: true,
  },
  {
    overline: '2. Perception',
    label: 'Perception',
    detail: 'YOLOv8 + tracking',
    icon: ScanLine,
    accent: false,
  },
  {
    overline: '3. Réseau',
    label: 'Bus CAN',
    detail: 'DBC (vael_can)',
    icon: Radio,
    accent: false,
  },
  {
    overline: '4. Traitement',
    label: 'ECU',
    detail: 'ADAS · VCU · Dashboard',
    icon: Cpu,
    accent: false,
  },
  {
    overline: '5. Sortie',
    label: 'Actionneur',
    detail: 'Frein · moteur',
    icon: Cog,
    accent: false,
  },
]

export default function CanArchitectureDiagram() {
  return (
    <section className="bg-gray-900 border border-gray-800 rounded-2xl p-5 space-y-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-sm font-semibold text-gray-200">Architecture du système</h2>
          <p className="text-xs text-gray-500 mt-1">
            De la vidéo dashcam jusqu'à l'actionneur, en passant par le bus CAN.
          </p>
        </div>
        <span className="inline-flex items-center gap-1.5 rounded-full border border-cyan-500/30 bg-cyan-500/10 px-2.5 py-1 text-[11px] font-medium text-cyan-300">
          <Video className="h-3 w-3" aria-hidden="true" />
          Vidéo dashcam importée
        </span>
      </div>

      <div className="flex flex-wrap items-stretch gap-2">
        {STEPS.map((step, index) => {
          const Icon = step.icon
          const isLast = index === STEPS.length - 1
          return (
            <div key={step.label} className="flex flex-1 items-center gap-2 min-w-[150px]">
              <div
                className={`flex-1 rounded-xl border p-3 ${
                  step.accent
                    ? 'border-cyan-500/40 bg-cyan-500/10'
                    : 'border-gray-800 bg-gray-950/60'
                }`}
              >
                <div className="flex items-center gap-1.5 text-[10px] uppercase tracking-wider text-gray-500">
                  <Icon
                    className={`h-3 w-3 ${step.accent ? 'text-cyan-300' : 'text-gray-400'}`}
                    aria-hidden="true"
                  />
                  {step.overline}
                </div>
                <p className={`mt-2 text-sm font-semibold ${step.accent ? 'text-cyan-200' : 'text-white'}`}>
                  {step.label}
                </p>
                <p className="text-[11px] text-gray-500 mt-0.5">{step.detail}</p>
              </div>
              {!isLast && (
                <span className="text-gray-600 text-sm" aria-hidden="true">
                  →
                </span>
              )}
            </div>
          )
        })}
      </div>

      <p className="text-xs text-gray-400">
        Vidéo dashcam → Perception → Bus CAN → ECU → Actionneur
      </p>

      <div className="rounded-xl border border-gray-800 bg-gray-950/60 p-4">
        <p className="text-[10px] uppercase tracking-wider text-gray-500">Comment ça marche</p>
        <p className="mt-2 flex items-start gap-2 text-sm text-gray-300">
          <span className="mt-0.5 inline-flex h-5 w-5 flex-shrink-0 items-center justify-center rounded-full bg-cyan-500/15 text-[10px] font-bold text-cyan-300">
            1
          </span>
          <span>Vidéo dashcam → Perception → Bus CAN (DBC) → ECU → Actionneur</span>
        </p>
      </div>
    </section>
  )
}
