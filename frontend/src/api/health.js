import { useQuery } from '@tanstack/react-query';
import { apiClient } from '@/lib/apiClient';

export const useHealth = () =>
  useQuery({
    queryKey: ['health'],
    queryFn: () => apiClient.get('/health').then((r) => r.data),
    refetchInterval: 30 * 1000,
  });
