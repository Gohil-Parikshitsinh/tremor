import { useQuery } from '@tanstack/react-query'
import { apiClient } from '../../api/client'

export function useProgress(labeller: string, sample: string) {
  return useQuery({
    queryKey: ['label-progress', labeller, sample],
    queryFn: async () => {
      const { data, error } = await apiClient.GET('/v1/labels/progress', {
        params: { query: { labeller: labeller || undefined, sample: sample || undefined } },
      })
      if (error || !data) throw new Error('failed to load progress')
      return data
    },
    enabled: Boolean(labeller),
  })
}
