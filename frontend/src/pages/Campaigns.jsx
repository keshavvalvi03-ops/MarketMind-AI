import { useMemo, useState } from 'react';
import { useCampaigns, useCreateCampaign } from '@/api/campaigns';
import { useDatasetCampaigns, useDatasetSummary } from '@/api/marketing';
import { useDataset } from '@/context/DatasetContext';
import { money, num, ratio } from '@/lib/format';

const CHANNELS = ['search', 'social', 'email', 'display', 'video', 'affiliate', 'other'];
const PAGE_SIZE = 50;

function NewCampaign() {
  const [name, setName] = useState('');
  const [channel, setChannel] = useState('search');
  const create = useCreateCampaign();

  const submit = (e) => {
    e.preventDefault();
    create.mutate({ name, channel }, { onSuccess: () => setName('') });
  };

  return (
    <form onSubmit={submit} className="panel flex flex-wrap items-end gap-3">
      <label className="flex flex-col text-sm">
        <span className="text-ink-soft">Campaign name</span>
        <input
          required
          value={name}
          onChange={(e) => setName(e.target.value)}
          className="mt-1 w-64 rounded-md border border-surface-line px-3 py-2"
        />
      </label>
      <label className="flex flex-col text-sm">
        <span className="text-ink-soft">Channel</span>
        <select
          value={channel}
          onChange={(e) => setChannel(e.target.value)}
          className="mt-1 rounded-md border border-surface-line px-3 py-2 capitalize"
        >
          {CHANNELS.map((c) => (
            <option key={c} value={c}>{c}</option>
          ))}
        </select>
      </label>
      <button type="submit" className="btn-primary" disabled={create.isPending}>
        {create.isPending ? 'Creating…' : 'Create campaign'}
      </button>
      {create.isError && <p className="w-full text-sm text-ember-600">{create.error.message}</p>}
    </form>
  );
}

function UploadedDatasetCampaigns({ dataset, datasetId }) {
  const [page, setPage] = useState(1);
  const paged = useDatasetCampaigns(datasetId, dataset?.version, { page, pageSize: PAGE_SIZE });
  const summaryQuery = useDatasetSummary(dataset, dataset?.version);
  const analytics = dataset?.analytics || summaryQuery.data;

  const { items, total, isLoading, isError, error } = useMemo(() => {
    if (datasetId) {
      return {
        items: paged.data?.items || [],
        total: paged.data?.total || 0,
        isLoading: paged.isLoading,
        isError: paged.isError,
        error: paged.error,
      };
    }
    const list = analytics?.campaigns || [];
    const start = (page - 1) * PAGE_SIZE;
    return {
      items: list.slice(start, start + PAGE_SIZE),
      total: list.length,
      isLoading: summaryQuery.isLoading,
      isError: summaryQuery.isError,
      error: summaryQuery.error,
    };
  }, [datasetId, paged.data, paged.isLoading, paged.isError, paged.error, analytics, summaryQuery.isLoading, summaryQuery.isError, summaryQuery.error, page]);

  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE));

  return (
    <section className="panel overflow-x-auto p-0">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-surface-line px-5 py-3">
        <p className="text-sm text-ink-soft">
          Showing campaigns from <span className="font-medium text-ink">{dataset.filename}</span> ({total.toLocaleString()} total)
        </p>
        {totalPages > 1 && (
          <div className="flex items-center gap-2 text-sm">
            <button className="btn-secondary" onClick={() => setPage((p) => Math.max(1, p - 1))} disabled={page <= 1}>
              Previous
            </button>
            <span className="tabular-nums text-ink-soft">
              Page {page} of {totalPages}
            </span>
            <button className="btn-secondary" onClick={() => setPage((p) => Math.min(totalPages, p + 1))} disabled={page >= totalPages}>
              Next
            </button>
          </div>
        )}
      </div>
      {isLoading && <p className="p-5 text-sm text-ink-soft">Loading campaigns…</p>}
      {isError && <p className="p-5 text-sm text-ember-600">Couldn’t load campaigns: {error.message}</p>}
      {!isLoading && !isError && items.length === 0 && (
        <p className="p-5 text-sm text-ink-soft">No campaigns found in this dataset.</p>
      )}
      {items.length > 0 && (
        <table className="w-full text-left text-sm">
          <thead className="border-b border-surface-line text-ink-soft">
            <tr>
              <th className="px-5 py-3 font-medium">Name</th>
              <th className="px-5 py-3 text-right font-medium">Spend</th>
              <th className="px-5 py-3 text-right font-medium">Revenue</th>
              <th className="px-5 py-3 text-right font-medium">Conversions</th>
              <th className="px-5 py-3 text-right font-medium">ROAS</th>
              <th className="px-5 py-3 text-right font-medium">Budget</th>
            </tr>
          </thead>
          <tbody className="tabular-nums">
            {items.map((c) => {
              const roas = c.roas != null ? c.roas : c.spend > 0 ? c.revenue / c.spend : 0;
              return (
                <tr key={c.campaign} className="border-b border-surface-line last:border-0">
                  <td className="px-5 py-3 font-medium">{c.campaign}</td>
                  <td className="px-5 py-3 text-right">{money(c.spend)}</td>
                  <td className="px-5 py-3 text-right">{money(c.revenue)}</td>
                  <td className="px-5 py-3 text-right">{num(c.conversions)}</td>
                  <td className="px-5 py-3 text-right">{ratio(roas)}</td>
                  <td className="px-5 py-3 text-right">{c.budget != null ? money(c.budget) : '–'}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      )}
    </section>
  );
}

export default function Campaigns() {
  const { dataset, datasetId, hasData } = useDataset();
  const hasBusinessId = Boolean(import.meta.env.VITE_BUSINESS_ID);
  const { data = [], isLoading, isError, error } = useCampaigns({ enabled: !hasData && hasBusinessId });

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-bold tracking-tight">Campaigns</h1>
      {(!hasData || hasBusinessId) && <NewCampaign />}

      {hasData ? (
        <UploadedDatasetCampaigns dataset={dataset} datasetId={datasetId} />
      ) : (
        <section className="panel overflow-x-auto p-0">
          {isLoading && <p className="p-5 text-sm text-ink-soft">Loading campaigns…</p>}
          {isError && <p className="p-5 text-sm text-ember-600">Couldn’t load campaigns: {error.message}</p>}
          {!isLoading && !isError && data.length === 0 && (
            <p className="p-5 text-sm text-ink-soft">No campaigns yet. Upload a CSV dataset or create your first campaign above.</p>
          )}
          {data.length > 0 && (
            <table className="w-full text-left text-sm">
              <thead className="border-b border-surface-line text-ink-soft">
                <tr>
                  <th className="px-5 py-3 font-medium">Name</th>
                  <th className="px-5 py-3 font-medium">Channel</th>
                  <th className="px-5 py-3 font-medium">Status</th>
                  <th className="px-5 py-3 text-right font-medium">Budget</th>
                </tr>
              </thead>
              <tbody>
                {data.map((c) => (
                  <tr key={c.id} className="border-b border-surface-line last:border-0">
                    <td className="px-5 py-3 font-medium">{c.name}</td>
                    <td className="px-5 py-3 capitalize">{c.channel}</td>
                    <td className="px-5 py-3 capitalize">{c.status}</td>
                    <td className="px-5 py-3 text-right tabular-nums">{Number(c.budget).toLocaleString()}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </section>
      )}
    </div>
  );
}
