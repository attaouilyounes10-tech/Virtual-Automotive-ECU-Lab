import { motion } from 'framer-motion'
import { Card, CardContent, CardHeader, CardTitle } from './card'

export default function MetricCard({
  title,
  value,
  unit,
  icon: IconComponent,
  status = 'neutral',
  trend,
}: {
  title: string
  value: number | string
  unit: string
  icon: React.ElementType
  status?: 'neutral' | 'warning' | 'error' | 'success'
  trend?: { value: number; isUp: boolean }
}) {
  const statusColors = {
    neutral: 'border-border bg-card/70',
    warning: 'border-amber-500/30 bg-amber-500/5',
    error: 'border-red-500/30 bg-red-500/5',
    success: 'border-emerald-500/30 bg-emerald-500/5',
  }

  const iconColors = {
    neutral: 'text-muted-foreground',
    warning: 'text-amber-400',
    error: 'text-red-400',
    success: 'text-emerald-400',
  }

  return (
    <motion.div
      whileHover={{ y: -3 }}
      transition={{ duration: 0.2 }}
      className="h-full flex flex-col"
    >
      <Card
        className={`h-full rounded-2xl border ${statusColors[status]} shadow-sm backdrop-blur-sm card-hover`}
      >
        <CardHeader className="pb-2 px-4 pt-4">
          <div className="flex items-start justify-between gap-2">
            <CardTitle className="text-[11px] font-semibold text-muted-foreground uppercase tracking-wider line-clamp-1">
              {title}
            </CardTitle>
            <IconComponent className={`h-4 w-4 ${iconColors[status]}`} aria-hidden="true" />
          </div>
        </CardHeader>
        <CardContent className="px-4 pb-4 flex-1 flex flex-col justify-center space-y-1">
          <div className="text-2xl font-bold tracking-tight leading-none text-foreground">
            {typeof value === 'number' ? value.toFixed(1) : value}
          </div>
          <div className="text-xs font-medium text-muted-foreground">{unit || '\u00A0'}</div>
          {trend && (
            <p className={`text-xs font-medium ${trend.isUp ? 'text-emerald-400' : 'text-red-400'}`}>
              {trend.isUp ? '↑' : '↓'} {Math.abs(trend.value).toFixed(1)}%
            </p>
          )}
        </CardContent>
      </Card>
    </motion.div>
  )
}
