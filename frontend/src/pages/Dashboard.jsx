import { useMemo } from 'react';
import { useDatasetSummary } from '@/api/marketing';
import TrendChart from '@/components/TrendChart';
import { useDataset } from '@/context/DatasetContext';
import { money, num, pct, ratio, signedPct } from '@/lib/format';

// Placeholder data until a dataset is loaded.
const SAMPLE = Array.from({ length: 21 }, (_, i) => ({
  date: `Oct ${i + 1}`,
  actual: Math.round(1200 + i * 38 + Math.sin(i / 2) * 140),
}));

const KPIS = [
  { label: 'Spend this month', value: '₹4.2L', change: '+6% vs last month' },
  { label: 'Conversions', value: '1,938', change: '+11% vs last month' },
  { label: 'Cost per acquisition', value: '₹217', change: '−4% vs last month' },
];

export default function Dashboard() {
  const { dataset, hasData } = useDataset();
  const summaryQuery = useDatasetSummary(dataset, dataset?.version);
  const analytics = dataset?.analytics || summaryQuery.data;

  const kpis = useMemo(() => {
    if (!hasData || !analytics?.overall) return KPIS;
    const o = analytics.overall;
    return [
      { label: 'Total spend', value: money(o.spend), change: `ROAS ${ratio(o.roas)}` },
      {
        label: 'Conversions',
        value: num(o.conversions),
        change: `${signedPct(analytics.conversion_trend_pct)} second half vs first`,
      },
      { label: 'Cost per acquisition', value: money(o.cpa), change: `CTR ${pct(o.ctr_pct, 2)}` },
    ];
  }, [hasData, analytics]);

  const chartData = useMemo(() => {
    if (!hasData || !analytics?.daily_trends?.length) return SAMPLE;
    const daily = analytics.daily_trends;
    const step = Math.max(1, Math.ceil(daily.length / 365));
    return daily
      .filter((_, idx) => idx % step === 0 || idx === daily.length - 1)
      .map((d) => ({ date: d.date, actual: d.conversions }));
  }, [hasData, analytics]);

  return (
    <div className="space-y-8">
      <header>
        <h1 className="text-2xl font-bold tracking-tight">Overview</h1>
        <p className="mt-1 max-w-prose text-ink-soft">How your campaigns are performing across every channel.</p>
      </header>

      <section className="grid gap-4 sm:grid-cols-3">
        {kpis.map((k) => (
          <div key={k.label} className="panel">
            <p className="text-sm text-ink-soft">{k.label}</p>
            <p className="mt-2 text-xl font-semibold tabular-nums">{k.value}</p>
            <p className="mt-1 text-xs text-ink-faint">{k.change}</p>
          </div>
        ))}
      </section>

      <section className="panel">
        <h2 className="font-semibold">{hasData && analytics ? 'Daily conversions' : 'Daily sessions'}</h2>
        <div className="mt-4">
          <TrendChart data={chartData} />
        </div>
      </section>
    </div>
  );
}
