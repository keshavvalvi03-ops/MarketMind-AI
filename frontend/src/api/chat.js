import { useMutation, useQuery } from '@tanstack/react-query';
import { apiClient, LONG_TIMEOUT } from '@/lib/apiClient';

export const useChatStatus = () =>
  useQuery({ queryKey: ['chat', 'status'], queryFn: () => apiClient.get('/chat/status').then((r) => r.data), staleTime: Infinity });

/** Module 3: ask a question about the loaded dataset (via dataset_id or inline records). */
export const useAsk = () =>
  useMutation({
    mutationFn: ({ question, dataset, records, context, history, currency_symbol }) => {
      const source = dataset?.datasetId ? { dataset_id: dataset.datasetId } : { records: records || dataset?.records };
      return apiClient
        .post('/chat', { question, ...source, context, history, currency_symbol }, { timeout: LONG_TIMEOUT })
        .then((r) => r.data);
    },
  });
