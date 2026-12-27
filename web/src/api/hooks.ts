import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { apiClient } from './client'
import type { components } from './schema'

export type Alert = components['schemas']['Alert']
export type AlertListItem = components['schemas']['AlertListItem']
export type Story = components['schemas']['Story']
export type StoryItemOut = components['schemas']['StoryItemOut']
export type Signal = components['schemas']['Signal']
export type Hotspot = components['schemas']['Hotspot']
export type OverviewResponse = components['schemas']['OverviewResponse']
export type AlertStatus = components['schemas']['Alert']['status']
export type Severity = components['schemas']['Alert']['severity']
export type AlertCategory = components['schemas']['Alert']['category']

export const queryKeys = {
  overview: ['overview'] as const,
  hotspots: ['hotspots'] as const,
  alertQueue: (filters: AlertQueueFilters) => ['alerts', 'queue', filters] as const,
  alert: (id: string) => ['alerts', id] as const,
  story: (id: string) => ['stories', id] as const,
  storyItems: (id: string) => ['stories', id, 'items'] as const,
  storySignals: (id: string) => ['stories', id, 'signals'] as const,
}

export interface AlertQueueFilters {
  status?: AlertStatus
  severity?: Severity
  category?: AlertCategory
  district?: string
  limit?: number
  offset?: number
}

export function useOverview() {
  return useQuery({
    queryKey: queryKeys.overview,
    queryFn: async () => {
      const { data, error } = await apiClient.GET('/v1/overview')
      if (error) throw new Error('failed to load overview')
      return data
    },
  })
}

export function useHotspots() {
  return useQuery({
    queryKey: queryKeys.hotspots,
    queryFn: async () => {
      const { data, error } = await apiClient.GET('/v1/map/hotspots')
      if (error) throw new Error('failed to load hotspots')
      return data
    },
  })
}

export function useAlertQueue(filters: AlertQueueFilters) {
  return useQuery({
    queryKey: queryKeys.alertQueue(filters),
    queryFn: async () => {
      const { data, error } = await apiClient.GET('/v1/alerts/queue', {
        params: { query: filters },
      })
      if (error) throw new Error('failed to load the alert queue')
      return data
    },
    placeholderData: (previous) => previous,
  })
}

export function useAlert(alertId: string | undefined) {
  return useQuery({
    queryKey: queryKeys.alert(alertId ?? ''),
    enabled: Boolean(alertId),
    queryFn: async () => {
      const { data, error } = await apiClient.GET('/v1/alerts/{alert_id}', {
        params: { path: { alert_id: alertId as string } },
      })
      if (error) throw new Error('failed to load the alert')
      return data
    },
  })
}

export function useStory(storyId: string | undefined) {
  return useQuery({
    queryKey: queryKeys.story(storyId ?? ''),
    enabled: Boolean(storyId),
    queryFn: async () => {
      const { data, error } = await apiClient.GET('/v1/stories/{story_id}', {
        params: { path: { story_id: storyId as string } },
      })
      if (error) throw new Error('failed to load the story')
      return data
    },
  })
}

export function useStoryItems(storyId: string | undefined) {
  return useQuery({
    queryKey: queryKeys.storyItems(storyId ?? ''),
    enabled: Boolean(storyId),
    queryFn: async () => {
      const { data, error } = await apiClient.GET('/v1/stories/{story_id}/items', {
        params: { path: { story_id: storyId as string }, query: { limit: 100, offset: 0 } },
      })
      if (error) throw new Error('failed to load the story items')
      return data
    },
  })
}

/** Alerts linked to a story. `/v1/alerts` has no `story_id` filter (only
 * status/severity/category), so this fetches a generous page and filters
 * client-side — acceptable at this dataset's size; if the alert volume grows
 * this should become a server-side filter instead. */
export function useStoryAlerts(storyId: string | undefined) {
  return useQuery({
    queryKey: ['stories', storyId ?? '', 'alerts'],
    enabled: Boolean(storyId),
    queryFn: async () => {
      const { data, error } = await apiClient.GET('/v1/alerts', {
        params: { query: { limit: 200, offset: 0 } },
      })
      if (error) throw new Error('failed to load alerts for this story')
      return data.items.filter((alert) => alert.story_id === storyId)
    },
  })
}

export function useStorySignals(storyId: string | undefined) {
  return useQuery({
    queryKey: queryKeys.storySignals(storyId ?? ''),
    enabled: Boolean(storyId),
    queryFn: async () => {
      const { data, error } = await apiClient.GET('/v1/stories/{story_id}/signals', {
        params: { path: { story_id: storyId as string } },
      })
      if (error) throw new Error('failed to load the story signals')
      return data
    },
  })
}

export interface ReviewAlertInput {
  alertId: string
  action: 'approve' | 'dismiss'
  reviewedBy: string
  note?: string
}

export function useReviewAlert() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async ({ alertId, action, reviewedBy, note }: ReviewAlertInput) => {
      const { data, error, response } = await apiClient.POST('/v1/alerts/{alert_id}/review', {
        params: { path: { alert_id: alertId } },
        body: { action, reviewed_by: reviewedBy, note: note || null },
      })
      if (error) {
        if (response.status === 409) {
          throw new Error('This alert has already been reviewed by someone else.')
        }
        throw new Error('failed to submit the review')
      }
      return data
    },
    onSuccess: (_data, variables) => {
      void queryClient.invalidateQueries({ queryKey: ['alerts'] })
      void queryClient.invalidateQueries({ queryKey: queryKeys.alert(variables.alertId) })
      void queryClient.invalidateQueries({ queryKey: queryKeys.overview })
    },
  })
}
