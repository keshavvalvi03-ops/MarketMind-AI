import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { apiClient } from '@/lib/apiClient';

export const campaignKeys = {
  all: ['campaigns'],
  detail: (id) => ['campaigns', id],
};

export const useCampaigns = ({ enabled = true } = {}) =>
  useQuery({
    queryKey: campaignKeys.all,
    queryFn: () => apiClient.get('/campaigns').then((r) => r.data),
    enabled,
  });

export const useCreateCampaign = () => {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (payload) => apiClient.post('/campaigns', payload).then((r) => r.data),
    onSuccess: () => qc.invalidateQueries({ queryKey: campaignKeys.all }),
  });
};
