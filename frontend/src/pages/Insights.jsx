import { useMemo } from 'react';
import { useForecast } from '@/api/analytics';
import { useDatasetSummary } from '@/api/marketing';
import TrendChart from '@/components/TrendChart';
import { useDataset } from '@/context/DatasetContext';

// Demo series: 28 days of conversions when no dataset is loaded.
const SERIES = Array.from({ length: 28 }, (_, i) => {
  const d = new Date(Date.UTC(2026, 8, 20 + i));
  return { date: d.toISOString().slice(0, 10), value: Math.round(60 + i * 2.4 + ((i * 7) % 11)) };
});

export default function Insights() {
  const { dataset, hasData } = useDataset();
  const summaryQuery = useDatasetSummary(dataset, dataset?.version);
  const analytics = dataset?.analytics || summaryQuery.data;
  const forecast = useForecast();

  const activeSeries = useMemo(() => {
    if (hasData && analytics?.daily_trends?.length >= 2) {
      return analytics.daily_trends.slice(-365).map((d) => ({ date: d.date, value: d.conversions }));
    }
    return SERIES;
  }, [hasData, analytics]);

  const chartData = useMemo(() => {
    if (!forecast.data) return activeSeries.map((p) => ({ date: p.date, actual: p.value }));
    const hist = forecast.data.history.map((p) => ({ date: p.date, actual: p.value }));
    const last = hist[hist.length - 1];
    return [
      ...hist.slice(0, -1),
      { ...last, forecast: last.actual }, // joins the two lines
      ...forecast.data.forecast.map((p) => ({ date: p.date, forecast: p.value })),
    ];
  }, [forecast.data, activeSeries]);

  return (
    <div className="space-y-6">
      <header>
        <h1 className="text-2xl font-bold tracking-tight">Insights</h1>
        <p className="mt-1 max-w-prose text-ink-soft">
          Project the next two weeks of conversions from the recent trend.
        </p>
      </header>

      <section className="panel">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h2 className="font-semibold">Daily conversions</h2>
          <button
            className="btn-primary"
            onClick={() => forecast.mutate({ series: activeSeries, horizon: 14 })}
            disabled={forecast.isPending}
          >
            {forecast.isPending ? 'Forecasting…' : 'Run forecast'}
          </button>
        </div>
        <div className="mt-4">
          <TrendChart data={chartData} height={320} />
        </div>
        {forecast.data && (
          <p className="mt-4 text-sm text-ink-soft">
            Trend: {forecast.data.slope_per_day > 0 ? '+' : ''}
            {forecast.data.slope_per_day} conversions per day (R² {forecast.data.r2}).
          </p>
        )}
        {forecast.isError && <p className="mt-4 text-sm text-ember-600">{forecast.error.message}</p>}
      </section>
    </div>
  );
}
