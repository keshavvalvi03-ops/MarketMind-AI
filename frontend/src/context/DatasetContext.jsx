import { createContext, useCallback, useContext, useMemo, useState } from 'react';

/**
 * Holds the active marketing dataset (via shared datasetId for large datasets, or records for sample data)
 * so every page can analyse it without re-uploading or keeping gigabytes of rows in browser memory.
 */
const DatasetContext = createContext(null);
const STORAGE_KEY = 'marketmind.dataset.v1';
const MAX_PERSIST_CHARS = 4_000_000;
let versionSeq = Date.now();
const nextVersion = () => ++versionSeq;

function readStored() {
  try {
    const raw = sessionStorage.getItem(STORAGE_KEY);
    return raw ? JSON.parse(raw) : null;
  } catch {
    return null;
  }
}

export function DatasetProvider({ children }) {
  const [dataset, setDatasetState] = useState(readStored);

  const setDataset = useCallback((payload) => {
    const next = {
      datasetId: payload.datasetId || null,
      records: payload.records || null,
      filename: payload.filename,
      source: payload.source,
      rowCount: payload.rowCount ?? payload.records?.length ?? 0,
      dateRange: payload.dateRange || null,
      analytics: payload.analytics || null,
      columnMapping: payload.columnMapping || null,
      ignoredColumns: payload.ignoredColumns || [],
      derived: payload.derived || [],
      version: nextVersion(),
    };
    setDatasetState(next);
    try {
      const raw = JSON.stringify(next);
      if (raw.length <= MAX_PERSIST_CHARS) {
        sessionStorage.setItem(STORAGE_KEY, raw);
      } else {
        // Persist lightweight metadata + datasetId without oversized inline records/analytics arrays
        const compact = JSON.stringify({ ...next, records: null });
        if (compact.length <= MAX_PERSIST_CHARS) sessionStorage.setItem(STORAGE_KEY, compact);
        else sessionStorage.removeItem(STORAGE_KEY);
      }
    } catch {
      /* storage full or unavailable: keep in memory only */
    }
  }, []);

  const clearDataset = useCallback(() => {
    setDatasetState(null);
    try {
      sessionStorage.removeItem(STORAGE_KEY);
    } catch {
      /* ignore */
    }
  }, []);

  const value = useMemo(() => {
    const records = dataset?.records || [];
    const rowCount = dataset?.rowCount ?? records.length;
    let dateRange = dataset?.dateRange || null;
    if (!dateRange && records.length > 0) {
      const dates = records.map((r) => r.date).sort();
      dateRange = { start: dates[0], end: dates[dates.length - 1] };
    }
    return {
      dataset,
      datasetId: dataset?.datasetId || null,
      records,
      rowCount,
      hasData: Boolean(dataset?.datasetId || records.length > 0),
      dateRange,
      setDataset,
      clearDataset,
    };
  }, [dataset, setDataset, clearDataset]);

  return <DatasetContext.Provider value={value}>{children}</DatasetContext.Provider>;
}

export function useDataset() {
  const ctx = useContext(DatasetContext);
  if (!ctx) throw new Error('useDataset must be used inside <DatasetProvider>');
  return ctx;
}
