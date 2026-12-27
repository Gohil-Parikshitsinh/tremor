import { useQuery } from '@tanstack/react-query'
import { apiClient } from '../api/client'

function useHealth() {
  return useQuery({
    queryKey: ['health'],
    queryFn: async () => {
      const { data, error } = await apiClient.GET('/health')
      if (error) throw new Error('health check failed')
      return data
    },
  })
}

function useAlerts() {
  return useQuery({
    queryKey: ['alerts'],
    queryFn: async () => {
      const { data, error } = await apiClient.GET('/v1/alerts', {
        params: { query: { limit: 20, offset: 0 } },
      })
      if (error) throw new Error('failed to load alerts')
      return data
    },
  })
}

function HealthBadge() {
  const { data, isPending, isError } = useHealth()

  if (isPending) {
    return <span className="text-gray-500">checking API…</span>
  }
  if (isError) {
    return <span className="font-medium text-red-600">API unreachable</span>
  }
  return <span className="font-medium text-green-600">API: {data?.status}</span>
}

function SeverityBadge({ severity }: { severity: string }) {
  const colors: Record<string, string> = {
    low: 'bg-gray-100 text-gray-700',
    medium: 'bg-yellow-100 text-yellow-800',
    high: 'bg-red-100 text-red-700',
  }
  const classes = colors[severity] ?? colors['low']
  return (
    <span className={`rounded px-2 py-0.5 text-xs font-semibold uppercase ${classes}`}>
      {severity}
    </span>
  )
}

export function Dashboard() {
  const { data, isPending, isError, error } = useAlerts()

  return (
    <main className="mx-auto max-w-3xl p-6">
      <header className="mb-6 flex items-center justify-between">
        <h1 className="text-2xl font-semibold text-gray-900">Tremor</h1>
        <HealthBadge />
      </header>

      <h2 className="mb-3 text-lg font-medium text-gray-800">Alerts</h2>

      {isPending && <p className="text-gray-500">Loading alerts…</p>}
      {isError && <p className="text-red-600">Could not load alerts: {error.message}</p>}

      {data && data.items.length === 0 && (
        <p className="text-gray-500">No alerts yet. Run `make seed` to load fixture data.</p>
      )}

      <ul className="space-y-3">
        {data?.items.map((alert) => (
          <li key={alert.id} className="rounded border border-gray-200 p-4 shadow-sm">
            <div className="mb-1 flex items-center justify-between gap-2">
              <span className="font-medium capitalize text-gray-900">{alert.category}</span>
              <SeverityBadge severity={alert.severity} />
            </div>
            <p className="text-sm text-gray-600">
              risk score {alert.risk_score.toFixed(2)} · status {alert.status}
            </p>
          </li>
        ))}
      </ul>
    </main>
  )
}
