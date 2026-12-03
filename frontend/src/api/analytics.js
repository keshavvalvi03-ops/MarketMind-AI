import { useMutation } from '@tanstack/react-query';
import { apiClient } from '@/lib/apiClient';

export const useForecast = () =>
  useMutation({
    mutationFn: ({ series, horizon = 7 }) =>
      apiClient.post('/analytics/forecast', { series, horizon }).then((r) => r.data),
  });
