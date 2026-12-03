import { useMutation, useQuery } from '@tanstack/react-query';
import { apiClient, LONG_TIMEOUT, UPLOAD_CHUNK_MB } from '@/lib/apiClient';

const SMALL_UPLOAD_BYTES = 32 * 1024 * 1024;
const CHUNK_TIMEOUT_MS = 120000;
const MAX_CHUNK_RETRIES = 3;

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

function buildPayload(datasetOrRecords) {
  if (datasetOrRecords && !Array.isArray(datasetOrRecords) && datasetOrRecords.datasetId) {
    return { dataset_id: datasetOrRecords.datasetId };
  }
  const records = Array.isArray(datasetOrRecords) ? datasetOrRecords : datasetOrRecords?.records;
  return { records };
}

async function uploadChunkWithRetry({ uploadId, index, blob, signal, onChunkProgress }) {
  let lastError;
  for (let attempt = 1; attempt <= MAX_CHUNK_RETRIES; attempt++) {
    if (signal?.aborted) throw Object.assign(new Error('Upload cancelled.'), { cancelled: true });
    try {
      return await apiClient
        .put(`/uploads/${uploadId}/chunks/${index}`, blob, {
          headers: { 'Content-Type': 'application/octet-stream' },
          timeout: CHUNK_TIMEOUT_MS,
          signal,
          onUploadProgress: (evt) => onChunkProgress?.(evt.loaded || 0),
        })
        .then((r) => r.data);
    } catch (err) {
      if (err?.cancelled || (err?.status && err.status >= 400 && err.status < 500 && err.status !== 408 && err.status !== 429)) {
        throw err;
      }
      lastError = err;
      if (attempt < MAX_CHUNK_RETRIES) {
        await sleep(500 * Math.pow(2, attempt - 1));
      }
    }
  }
  throw lastError;
}

async function uploadLargeFileChunked(file, { onProgress, signal, onActiveIds }) {
  const chunkSize = UPLOAD_CHUNK_MB * 1024 * 1024;
  const fingerprint = `${file.name}:${file.size}:${file.lastModified}`;
  onProgress?.({ phase: 'init', percent: 0, stage: 'Preparing upload…' });

  const session = await apiClient
    .post(
      '/uploads/init',
      {
        filename: file.name,
        file_size: file.size,
        chunk_size: chunkSize,
        file_fingerprint: fingerprint,
      },
      { signal },
    )
    .then((r) => r.data);

  const { upload_id: uploadId, total_chunks: totalChunks, chunk_size: serverChunkSize } = session;
  onActiveIds?.({ uploadId, datasetId: null });

  const completed = new Set(session.uploaded_chunks || []);
  let completedBytes = 0;
  for (const idx of completed) {
    const start = idx * serverChunkSize;
    completedBytes += Math.min(serverChunkSize, file.size - start);
  }

  for (let idx = 0; idx < totalChunks; idx++) {
    if (completed.has(idx)) continue;
    const start = idx * serverChunkSize;
    const end = Math.min(file.size, start + serverChunkSize);
    const slice = file.slice(start, end);

    await uploadChunkWithRetry({
      uploadId,
      index: idx,
      blob: slice,
      signal,
      onChunkProgress: (loaded) => {
        const current = Math.min(file.size, completedBytes + loaded);
        const pct = Math.min(99, Math.round((current / file.size) * 100));
        onProgress?.({
          phase: 'uploading',
          percent: pct,
          stage: `Uploading (${pct}%)…`,
        });
      },
    });
    completedBytes += end - start;
    const pct = Math.min(100, Math.round((completedBytes / file.size) * 100));
    onProgress?.({
      phase: 'uploading',
      percent: pct,
      stage: `Uploading (${pct}%)…`,
    });
  }

  onProgress?.({ phase: 'processing', percent: 0, stage: 'Starting analysis…' });
  const completeRes = await apiClient
    .post(`/uploads/${uploadId}/complete`, { background: true }, { timeout: LONG_TIMEOUT, signal })
    .then((r) => r.data);

  const datasetId = completeRes.dataset_id;
  onActiveIds?.({ uploadId: null, datasetId });

  while (true) {
    if (signal?.aborted) {
      await apiClient.post(`/datasets/${datasetId}/cancel`).catch(() => {});
      throw Object.assign(new Error('Upload cancelled.'), { cancelled: true });
    }
    const statusRes = await apiClient.get(`/datasets/${datasetId}/status`, { timeout: 30000 }).then((r) => r.data);
    if (statusRes.status === 'ready') {
      return {
        dataset_id: datasetId,
        filename: statusRes.filename,
        validated_records: statusRes.validated_records,
        invalid_records: statusRes.invalid_records,
        date_range: statusRes.date_range,
        column_mapping: statusRes.column_mapping,
        ignored_columns: statusRes.ignored_columns,
        derived: statusRes.derived,
        analytics: statusRes.analytics,
      };
    }
    if (statusRes.status === 'failed' || statusRes.status === 'cancelled') {
      const hasDetails =
        statusRes.invalid_rows?.length || statusRes.missing_columns?.length || statusRes.found_columns?.length;
      const detail = hasDetails
        ? {
            message: statusRes.error_message || 'Processing failed.',
            invalid_rows: statusRes.invalid_rows || [],
            missing_columns: statusRes.missing_columns || [],
            found_columns: statusRes.found_columns || [],
          }
        : statusRes.error_message || 'Processing failed.';
      const msg = typeof detail === 'string' ? detail : detail.message;
      throw Object.assign(new Error(msg), { detail, cancelled: statusRes.status === 'cancelled' });
    }
    onProgress?.({
      phase: 'processing',
      percent: statusRes.progress_pct || 0,
      stage: `${statusRes.progress_stage || 'Processing CSV'} (${statusRes.progress_pct || 0}%)…`,
    });
    await sleep(1000);
  }
}

export const useSampleData = () =>
  useMutation({ mutationFn: () => apiClient.get('/marketing/sample-data').then((r) => r.data) });

export const useUploadDataset = () =>
  useMutation({
    mutationFn: async (arg) => {
      const file = arg instanceof File ? arg : arg.file;
      const { onProgress, signal, onActiveIds } = arg instanceof File ? {} : arg;

      if (file.size <= SMALL_UPLOAD_BYTES) {
        onProgress?.({ phase: 'uploading', percent: 0, stage: 'Uploading & validating…' });
        const form = new FormData();
        form.append('file', file);
        return apiClient
          .post('/marketing/ingest', form, {
            params: { include_records: false },
            timeout: LONG_TIMEOUT,
            signal,
            onUploadProgress: (evt) => {
              if (!evt.total) return;
              const pct = Math.min(99, Math.round((evt.loaded / evt.total) * 100));
              onProgress?.({
                phase: pct >= 99 ? 'processing' : 'uploading',
                percent: pct,
                stage: pct >= 99 ? 'Analysing file…' : `Uploading (${pct}%)…`,
              });
            },
          })
          .then((r) => r.data);
      }

      return uploadLargeFileChunked(file, { onProgress, signal, onActiveIds });
    },
  });

/** Module 1. Re-runs whenever a new dataset version is loaded. */
export const useOpportunities = (datasetOrRecords, version) => {
  const payload = buildPayload(datasetOrRecords);
  const enabled = Boolean(version && (payload.dataset_id || payload.records?.length));
  return useQuery({
    queryKey: ['marketing', 'opportunities', version, payload.dataset_id || null],
    queryFn: () => apiClient.post('/marketing/opportunities', payload, { timeout: LONG_TIMEOUT }).then((r) => r.data),
    enabled,
    staleTime: Infinity,
  });
};

export const useScenario = () =>
  useMutation({
    mutationFn: ({ dataset, records, total_budget, strategy, max_change_pct }) => {
      const source = buildPayload(dataset || records);
      return apiClient
        .post('/marketing/scenario', { ...source, total_budget, strategy, max_change_pct }, { timeout: LONG_TIMEOUT })
        .then((r) => r.data);
    },
  });

/** Module 2. Re-runs whenever a new dataset version is loaded. */
export const useFailures = (datasetOrRecords, version) => {
  const payload = buildPayload(datasetOrRecords);
  const enabled = Boolean(version && (payload.dataset_id || payload.records?.length));
  return useQuery({
    queryKey: ['marketing', 'failures', version, payload.dataset_id || null],
    queryFn: () => apiClient.post('/marketing/failures', payload, { timeout: LONG_TIMEOUT }).then((r) => r.data),
    enabled,
    staleTime: Infinity,
  });
};

/** Summary KPIs & daily series for Dashboard and Insights when a dataset is loaded. */
export const useDatasetSummary = (datasetOrRecords, version) => {
  const payload = buildPayload(datasetOrRecords);
  const hasInlineAnalytics = Boolean(!Array.isArray(datasetOrRecords) && datasetOrRecords?.analytics);
  const enabled = Boolean(version && !hasInlineAnalytics && (payload.dataset_id || payload.records?.length));
  return useQuery({
    queryKey: ['marketing', 'summary', version, payload.dataset_id || null],
    queryFn: () => apiClient.post('/marketing/summary', payload, { timeout: LONG_TIMEOUT }).then((r) => r.data),
    enabled,
    staleTime: Infinity,
  });
};

/** Paginated campaign stats from an uploaded dataset. */
export const useDatasetCampaigns = (datasetId, version, { page = 1, pageSize = 50, search = '' } = {}) =>
  useQuery({
    queryKey: ['datasets', 'campaigns', datasetId, version, page, pageSize, search],
    queryFn: () =>
      apiClient
        .get(`/datasets/${datasetId}/campaigns`, { params: { page, page_size: pageSize, search: search || undefined } })
        .then((r) => r.data),
    enabled: Boolean(datasetId && version),
    staleTime: Infinity,
  });
