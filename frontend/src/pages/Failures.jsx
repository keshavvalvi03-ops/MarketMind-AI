import { useMemo, useState } from 'react';
import { useFailures } from '@/api/marketing';
import DatasetPanel from '@/components/DatasetPanel';
import AccountAlerts from '@/components/failures/AccountAlerts';
import FailureCard from '@/components/failures/FailureCard';
import ReallocationPlan from '@/components/failures/ReallocationPlan';
import RiskSummary from '@/components/failures/RiskSummary';
import SpendHealth from '@/components/failures/SpendHealth';
import { useDataset } from '@/context/DatasetContext';
import { downloadCsv } from '@/lib/csv';

const FILTERS = [
  { value: 'all', label: 'All' },
  { value: 'critical', label: 'Critical' },
  { value: 'high', label: 'High' },
  { value: 'medium', label: 'Medium' },
  { value: 'low', label: 'Low' },
];
const SORTS = {
  score: { label: 'Severity', fn: (a, b) => b.score - a.score },
  money: { label: 'No-return spend', fn: (a, b) => b.money.at_risk - a.money.at_risk },
  spend: { label: 'Total spend', fn: (a, b) => b.metrics.spend - a.metrics.spend },
};

function exportCsv(failures) {
  downloadCsv(
    'marketmind-failures.csv',
    ['campaign', 'severity', 'score', 'confidence', 'breaks_at', 'strategy', 'budget_change', 'budget_change_pct',
      'no_return_spend', 'excess_cost_vs_average', 'roas', 'cpa', 'target', 'reasons'],
    failures.map((f) => [
      f.campaign, f.severity, f.score, f.confidence, f.diagnosis.short, f.strategy.title, f.strategy.budget_change,
      f.strategy.budget_change_pct, f.money.at_risk, f.money.excess_cost_vs_average, f.metrics.roas, f.metrics.cpa,
      f.strategy.target, f.reasons.join('; '),
    ]),
  );
}

function Results({ data }) {
  const [filter, setFilter] = useState('all');
  const [sort, setSort] = useState('score');
  const visible = useMemo(
    () => data.failures.filter((f) => filter === 'all' || f.severity === filter).sort(SORTS[sort].fn),
    [data.failures, filter, sort],
  );
  const counts = { all: data.count, ...data.summary.by_severity };

  return (
    <>
      <AccountAlerts alerts={data.account_alerts} />

      {data.data_warnings.length > 0 && (
        <section role="note" className="rounded-panel border border-surface-line bg-surface-raised px-4 py-3 text-sm text-ink-soft">
          <p className="font-medium text-ink">Read these results with care</p>
          <ul className="mt-1 list-disc pl-5">
            {data.data_warnings.map((w) => <li key={w}>{w}</li>)}
          </ul>
        </section>
      )}

      <RiskSummary data={data} />

      <div className="grid items-start gap-6 lg:grid-cols-[1fr_340px]">
        <section aria-labelledby="fail-heading" className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <h2 id="fail-heading" className="text-lg font-semibold">
              {data.count} {data.count === 1 ? 'campaign needs' : 'campaigns need'} attention
            </h2>
            <div className="flex flex-wrap items-center gap-2">
              <div role="group" aria-label="Filter by severity" className="flex rounded-md border border-surface-line bg-surface-raised p-0.5">
                {FILTERS.map((f) => (
                  <button
                    key={f.value}
                    aria-pressed={filter === f.value}
                    onClick={() => setFilter(f.value)}
                    className={`rounded px-2.5 py-1 text-sm ${filter === f.value ? 'bg-ember-100 font-medium text-ember-600' : 'text-ink-soft hover:text-ink'}`}
                  >
                    {f.label} <span className="tabular-nums text-ink-faint">{counts[f.value] ?? 0}</span>
                  </button>
                ))}
              </div>
              <label className="flex items-center gap-1.5 text-sm text-ink-soft">
                Sort by
                <select
                  value={sort}
                  onChange={(e) => setSort(e.target.value)}
                  className="rounded-md border border-surface-line bg-surface-raised px-2 py-1 text-ink"
                >
                  {Object.entries(SORTS).map(([k, v]) => <option key={k} value={k}>{v.label}</option>)}
                </select>
              </label>
              <button className="btn-secondary" onClick={() => exportCsv(visible)} disabled={!visible.length}>
                Download CSV
              </button>
            </div>
          </div>

          {data.count === 0 ? (
            <div className="panel text-sm text-ink-soft">
              <p className="font-medium text-ink">No underperforming campaigns in this data.</p>
              <p className="mt-1">Every campaign converts and earns back its spend at a cost close to your account average.</p>
            </div>
          ) : visible.length === 0 ? (
            <p className="panel text-sm text-ink-soft">No {filter} problems. Choose another filter to see the rest.</p>
          ) : (
            visible.map((f) => <FailureCard key={f.id} f={f} />)
          )}

          <ReallocationPlan plan={data.reallocation} />
        </section>

        <aside className="space-y-6 lg:sticky lg:top-6">
          <SpendHealth campaigns={data.campaigns} />
          <section className="panel text-sm">
            <h2 className="font-semibold">How this is calculated</h2>
            <ul className="mt-2 list-disc space-y-1 pl-5 text-ink-soft">
              {data.assumptions.map((a) => <li key={a}>{a}</li>)}
            </ul>
          </section>
        </aside>
      </div>
    </>
  );
}

export default function Failures() {
  const { rowCount, dataset, hasData } = useDataset();
  const query = useFailures(dataset, dataset?.version);

  return (
    <div className="space-y-6">
      <header>
        <h1 className="text-2xl font-bold tracking-tight">Failure detection</h1>
        <p className="mt-1 max-w-prose text-ink-soft">
          Campaigns that are wasting budget, where each one breaks down, and how to fix it.
        </p>
      </header>

      <DatasetPanel />

      {hasData && query.isPending && (
        <p className="panel text-sm text-ink-soft" role="status">Checking {rowCount.toLocaleString()} rows…</p>
      )}
      {hasData && query.isError && (
        <div role="alert" className="panel text-sm">
          <p className="font-medium text-ember-600">Could not analyse this data: {query.error.message}</p>
          <button className="btn-secondary mt-3" onClick={() => query.refetch()}>Try again</button>
        </div>
      )}
      {hasData && query.data && <Results data={query.data} />}
    </div>
  );
}
