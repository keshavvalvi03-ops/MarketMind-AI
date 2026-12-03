import { useRef, useState } from 'react';
import { useSampleData, useUploadDataset } from '@/api/marketing';
import { useDataset } from '@/context/DatasetContext';
import { shortDate } from '@/lib/format';
import { apiClient, MAX_UPLOAD_MB } from '@/lib/apiClient';

const COLUMNS = 'date, campaign, spend, impressions, clicks, conversions, revenue';

function formatLimit(mb) {
  return mb >= 1024 && mb % 1024 === 0 ? `${mb / 1024} GB` : `${mb.toLocaleString()} MB`;
}

function UploadErrors({ error }) {
  const rows = error?.detail?.invalid_rows;
  const found = error?.detail?.found_columns;
  return (
    <div role="alert" className="mt-4 rounded-md border border-ember-500/40 bg-ember-100 px-4 py-3 text-sm text-ember-600">
      <p className="font-medium">{error.message}</p>
      {found?.length > 0 && (
        <p className="mt-2 text-xs">
          Found columns: {found.slice(0, 15).join(', ')}
          {found.length > 15 ? ` (+${found.length - 15} more)` : ''}
        </p>
      )}
      {rows?.length > 0 && (
        <ul className="mt-2 space-y-1">
          {rows.slice(0, 5).map((r) => (
            <li key={r.row}>
              Row {r.row}: {r.errors.map((e) => `${(e.loc || []).join('.') || 'row'} ${e.msg}`).join('; ')}
            </li>
          ))}
          {rows.length > 5 && <li>and {rows.length - 5} more rows.</li>}
        </ul>
      )}
    </div>
  );
}

/** Lets the user load data once; every analysis page reads it from DatasetContext. */
export default function DatasetPanel() {
  const { dataset, rowCount, hasData, dateRange, setDataset, clearDataset } = useDataset();
  const sample = useSampleData();
  const upload = useUploadDataset();
  const fileInput = useRef(null);
  const abortRef = useRef(null);
  const activeIdsRef = useRef({ uploadId: null, datasetId: null });
  const [sizeError, setSizeError] = useState(null);
  const [progress, setProgress] = useState(null);

  const busy = sample.isPending || upload.isPending;
  const visibleUploadError = upload.error && !upload.error.cancelled ? upload.error : null;
  const error = sizeError || visibleUploadError || sample.error;

  const loadSample = () => {
    upload.reset();
    setSizeError(null);
    setProgress(null);
    sample.mutate(undefined, {
      onSuccess: (d) => setDataset({ records: d.records, filename: d.filename, source: 'sample', rowCount: d.records.length }),
    });
  };

  const cancelUpload = () => {
    abortRef.current?.abort();
    const { uploadId, datasetId } = activeIdsRef.current;
    if (uploadId) apiClient.delete(`/uploads/${uploadId}`).catch(() => {});
    if (datasetId) apiClient.post(`/datasets/${datasetId}/cancel`).catch(() => {});
    setProgress(null);
  };

  const onFile = (e) => {
    const file = e.target.files?.[0];
    e.target.value = '';
    if (!file) return;
    sample.reset();
    upload.reset();
    // Clear previous dataset immediately so stale sample results are never shown alongside a new/failed upload.
    clearDataset();
    if (file.size > MAX_UPLOAD_MB * 1024 * 1024) {
      setSizeError(
        new Error(
          `${file.name} is ${(file.size / 1024 / 1024).toFixed(1)} MB. The maximum upload size is ${formatLimit(MAX_UPLOAD_MB)}.`,
        ),
      );
      return;
    }
    setSizeError(null);
    setProgress({ phase: 'uploading', percent: 0, stage: 'Starting upload…' });
    const controller = new AbortController();
    abortRef.current = controller;
    activeIdsRef.current = { uploadId: null, datasetId: null };

    upload.mutate(
      {
        file,
        signal: controller.signal,
        onProgress: setProgress,
        onActiveIds: (ids) => {
          activeIdsRef.current = ids;
        },
      },
      {
        onSuccess: (d) => {
          setProgress(null);
          setDataset({
            datasetId: d.dataset_id,
            records: d.records || null,
            filename: d.filename,
            source: 'upload',
            rowCount: d.validated_records,
            dateRange: d.date_range,
            analytics: d.analytics,
            columnMapping: d.column_mapping,
            ignoredColumns: d.ignored_columns,
            derived: d.derived,
          });
        },
        onError: () => {
          setProgress(null);
        },
      },
    );
  };

  const picker = (
    <input ref={fileInput} type="file" accept=".csv,.json,application/json,text/csv" className="sr-only" onChange={onFile} />
  );

  const uploadLabel = upload.isPending ? progress?.stage || 'Checking file…' : null;

  if (!hasData) {
    return (
      <section className="panel">
        {picker}
        <h2 className="font-semibold">Load your campaign data</h2>
        <p className="mt-1 max-w-prose text-sm text-ink-soft">
          Upload a CSV or JSON export with one row per campaign per day. Required columns: {COLUMNS}. Add a{' '}
          <code className="rounded bg-surface px-1">budget</code> column (total budget for the period) to find unspent budget. Common column names from Meta Ads, Google Ads and Kaggle exports (e.g. “Amount Spent”, “Campaign Name”, “Purchases”) are recognised automatically and extra columns are ignored. Maximum file size: {formatLimit(MAX_UPLOAD_MB)}.
        </p>
        <div className="mt-4 flex flex-wrap gap-3">
          <button className="btn-primary" onClick={() => fileInput.current?.click()} disabled={busy}>
            {uploadLabel || 'Upload CSV or JSON'}
          </button>
          <button className="btn-secondary" onClick={loadSample} disabled={busy}>
            {sample.isPending ? 'Loading…' : 'Try with sample data'}
          </button>
          {upload.isPending && (
            <button className="btn-ghost" onClick={cancelUpload}>
              Cancel
            </button>
          )}
        </div>
        {error && <UploadErrors error={error} />}
      </section>
    );
  }

  return (
    <section className="flex flex-wrap items-center justify-between gap-3 rounded-panel border border-surface-line bg-surface-raised px-4 py-3">
      {picker}
      <p className="text-sm text-ink-soft">
        <span className="font-medium text-ink">{dataset.filename}</span>
        {dataset.source === 'sample' && <span className="ml-2 rounded bg-surface px-1.5 py-0.5 text-xs">sample</span>}
        <span className="ml-2">
          {rowCount.toLocaleString()} rows{dateRange ? `, ${shortDate(dateRange.start)} to ${shortDate(dateRange.end)}` : ''}
        </span>
      </p>
      <div className="flex gap-2">
        <button className="btn-secondary" onClick={() => fileInput.current?.click()} disabled={busy}>
          {uploadLabel || 'Upload new data'}
        </button>
        {upload.isPending ? (
          <button className="btn-ghost" onClick={cancelUpload}>
            Cancel
          </button>
        ) : (
          <button className="btn-ghost" onClick={() => { setSizeError(null); clearDataset(); }} disabled={busy}>
            Clear
          </button>
        )}
      </div>
      {error && <div className="w-full"><UploadErrors error={error} /></div>}
    </section>
  );
}
