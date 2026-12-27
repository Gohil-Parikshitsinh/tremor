import 'leaflet/dist/leaflet.css'
import { CircleMarker, MapContainer, Popup, TileLayer } from 'react-leaflet'
import { Link } from 'react-router-dom'
import type { Hotspot, Severity } from '../api/hooks'
import { SeverityBadge } from './Badge'

const TILE_URL =
  (import.meta.env.VITE_MAP_TILE_URL as string | undefined) ??
  'https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png'

const SEVERITY_COLOR: Record<Severity, string> = {
  low: '#475569',
  medium: '#d97706',
  high: '#dc2626',
}

// Gujarat's rough centre, used when there are no hotspots yet (empty map).
const DEFAULT_CENTER: [number, number] = [22.6, 71.6]
const DEFAULT_ZOOM = 7

function markerRadius(itemCount: number): number {
  // sqrt scale so area (not radius) is roughly proportional to item count;
  // clamped so one huge story doesn't swallow the map.
  return Math.min(28, Math.max(6, Math.sqrt(itemCount) * 3))
}

export function HotspotMap({
  hotspots,
  heightClassName = 'h-96',
}: {
  hotspots: Hotspot[]
  heightClassName?: string
}) {
  const center: [number, number] =
    hotspots.length > 0 && hotspots[0] ? [hotspots[0].lat, hotspots[0].lon] : DEFAULT_CENTER

  return (
    <MapContainer
      center={center}
      zoom={hotspots.length > 0 ? 8 : DEFAULT_ZOOM}
      className={`${heightClassName} w-full rounded-lg`}
      aria-label="Map of hotspots across Gujarat"
    >
      <TileLayer
        attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
        url={TILE_URL}
      />
      {hotspots.map((hotspot) => (
        <CircleMarker
          key={hotspot.story_id}
          center={[hotspot.lat, hotspot.lon]}
          radius={markerRadius(hotspot.item_count)}
          pathOptions={{
            color: hotspot.severity ? SEVERITY_COLOR[hotspot.severity] : '#64748b',
            fillColor: hotspot.severity ? SEVERITY_COLOR[hotspot.severity] : '#64748b',
            fillOpacity: 0.55,
          }}
        >
          <Popup>
            <div className="space-y-1">
              <p className="font-medium">{hotspot.title}</p>
              <p className="text-xs text-slate-600">
                {hotspot.district ?? 'Unknown district'} · {hotspot.item_count} items
              </p>
              {hotspot.severity && <SeverityBadge severity={hotspot.severity} />}
              <Link
                to={`/stories/${hotspot.story_id}`}
                className="block text-sm font-medium text-blue-700 underline"
              >
                Open story
              </Link>
            </div>
          </Popup>
        </CircleMarker>
      ))}
    </MapContainer>
  )
}
