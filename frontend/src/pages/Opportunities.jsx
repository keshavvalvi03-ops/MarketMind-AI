import { useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { useOpportunities } from '@/api/marketing';
import DatasetPanel from '@/components/DatasetPanel';
import OpportunityCard from '@/components/opportunities/OpportunityCard';
import RoasComparison from '@/components/opportunities/RoasComparison';
import ScenarioCalculator from '@/components/opportunities/ScenarioCalculator';
import UpliftSummary from '@/components/opportunities/UpliftSummary';
import { useDataset } from '@/context/DatasetContext';
import { downloadCsv } from '@/lib/csv';

const FILTERS = [
  { value: 'all', label: 'All' },
  { value: 'high', label: 'High' },
  { value: 'medium', label: 'Medium' },
  { value: 'low', label: 'Low' },
];
const SORTS = {
  score: { label: 'Score', fn: (a, b) => b.score - a.score },
  revenue: {
    label: 'Extra revenue',
    fn: (a, b) => b.recommendation.expected_impact.revenue - a.recommendation.expected_impact.revenue,
  },
};

function exportCsv(opportunities) {
  downloadCsv(
    'marketmind-opportunities.csv',
    ['campaign', 'priority', 'score', 'confidence', 'action', 'budget_change', 'budget_change_pct',
      'expected_revenue', 'expected_conversions', 'roas', 'cpa', 'reasons'],
    opportunities.map((o) => [
      o.campaign, o.priority, o.score, o.confidence, o.recommendation.title, o.recommendation.budget_change,
      o.recommendation.budget_change_pct, o.recommendation.expected_impact.revenue, o.recommendation.expected_impact.conversions,
      o.metrics.roas, o.metrics.cpa, o.reasons.join('; '),
    ]),
  );
}

function Results({ data, dataset, records }) {
  const [filter, setFilter] = useState('all');
  const [sort, setSort] = useState('score');

  const visible = useMemo(
    () => data.opportunities.filter((o) => filter === 'all' || o.priority === filter).sort(SORTS[sort].fn),
    [data.opportunities, filter, sort],
  );
  const counts = { all: data.count, ...data.summary.by_priority };

  return (
    <>
      {data.data_warnings.length > 0 && (
        <section role="note" className="rounded-panel border border-ember-500/40 bg-ember-100 px-4 py-3 text-sm text-ember-600">
          <p className="font-medium">Read these results with care</p>
          <ul className="mt-1 list-disc pl-5">
            {data.data_warnings.map((w) => <li key={w}>{w}</li>)}
          </ul>
        </section>
      )}

      <UpliftSummary data={data} />

      <div className="grid items-start gap-6 lg:grid-cols-[1fr_340px]">
        <section aria-labelledby="opp-heading" className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <h2 id="opp-heading" className="text-lg font-semibold">
              {data.count} {data.count === 1 ? 'opportunity' : 'opportunities'}
            </h2>
            <div className="flex flex-wrap items-center gap-2">
              <div role="group" aria-label="Filter by priority" className="flex rounded-md border border-surface-line bg-surface-raised p-0.5">
                {FILTERS.map((f) => (
                  <button
                    key={f.value}
                    aria-pressed={filter === f.value}
                    onClick={() => setFilter(f.value)}
                    className={`rounded px-2.5 py-1 text-sm ${filter === f.value ? 'bg-tide-50 font-medium text-tide-700' : 'text-ink-soft hover:text-ink'}`}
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
              <p className="font-medium text-ink">No growth opportunities in this data.</p>
              <p className="mt-1">
                No campaign is both profitable and ahead of your account average. Upload a longer period, or open{' '}
                <Link to="/failures" className="font-medium text-tide-700 hover:underline">Failure detection</Link> to see
                what to fix first.
              </p>
            </div>
          ) : visible.length === 0 ? (
            <p className="panel text-sm text-ink-soft">No {filter}-priority opportunities. Choose another filter to see the rest.</p>
          ) : (
            visible.map((o) => <OpportunityCard key={o.id} o={o} />)
          )}
        </section>

        <aside className="space-y-6 lg:sticky lg:top-6">
          <RoasComparison campaigns={data.campaigns} benchmark={data.benchmarks.roas} />
          <section className="panel text-sm">
            <h2 className="font-semibold">How estimates are made</h2>
            <ul className="mt-2 list-disc space-y-1 pl-5 text-ink-soft">
              {data.assumptions.map((a) => <li key={a}>{a}</li>)}
            </ul>
          </section>
        </aside>
      </div>

      <ScenarioCalculator dataset={dataset} records={records} currentSpend={data.summary.current_spend} />
    </>
  );
}

export default function Opportunities() {
  const { records, rowCount, dataset, hasData } = useDataset();
  const query = useOpportunities(dataset, dataset?.version);

  return (
    <div className="space-y-6">
      <header>
        <h1 className="text-2xl font-bold tracking-tight">Opportunity detection</h1>
        <p className="mt-1 max-w-prose text-ink-soft">
          Campaigns with room to grow, the evidence behind each one, and what to do next.
        </p>
      </header>

      <DatasetPanel />

      {hasData && query.isPending && (
        <p className="panel text-sm text-ink-soft" role="status">Analysing {rowCount.toLocaleString()} rows…</p>
      )}
      {hasData && query.isError && (
        <div role="alert" className="panel text-sm">
          <p className="font-medium text-ember-600">Could not analyse this data: {query.error.message}</p>
          <button className="btn-secondary mt-3" onClick={() => query.refetch()}>Try again</button>
        </div>
      )}
      {hasData && query.data && <Results data={query.data} dataset={dataset} records={records} />}
    </div>
  );
}
