import { money, num, pct, ratio } from '@/lib/format';

/**
 * Impressions -> clicks -> conversions -> revenue for one campaign. Each step shows the rate that
 * leads into it against the account average, and the stage where the campaign breaks is marked.
 */
export default function FunnelBreak({ funnel, stagesAffected, primaryStage }) {
  const f = funnel;
  const steps = [
    { key: 'reach', label: 'Impressions', value: num(f.impressions) },
    { key: 'click', label: 'Clicks', value: num(f.clicks), rate: `CTR ${pct(f.ctr_pct, 2)}`, bench: pct(f.benchmark_ctr_pct, 2),
      weak: f.ctr_pct < f.benchmark_ctr_pct * 0.75 },
    { key: 'conversion', label: 'Conversions', value: num(f.conversions), rate: `${pct(f.conversion_rate_pct, 2)} convert`,
      bench: pct(f.benchmark_conversion_rate_pct, 2), weak: f.conversion_rate_pct < f.benchmark_conversion_rate_pct * 0.75 },
    { key: 'value', label: 'Revenue', value: money(f.revenue), rate: `ROAS ${ratio(f.roas)}`, bench: ratio(f.benchmark_roas),
      weak: f.roas < 1 || f.roas < f.benchmark_roas * 0.5 },
  ];

  return (
    <ol className="grid grid-cols-2 gap-px overflow-hidden rounded-md border border-surface-line bg-surface-line sm:grid-cols-4" aria-label="Funnel">
      {steps.map((s) => {
        const isPrimary = s.key === primaryStage;
        const affected = isPrimary || stagesAffected.includes(s.key);
        return (
          <li key={s.key} className={`relative p-3 ${isPrimary ? 'bg-ember-100' : 'bg-surface-raised'}`}>
            <p className="text-xs text-ink-faint">{s.label}</p>
            <p className="mt-0.5 font-semibold tabular-nums">{s.value}</p>
            {s.rate && (
              <p className={`mt-1 text-xs tabular-nums ${s.weak ? 'text-ember-600' : 'text-ink-soft'}`}>
                {s.rate} <span className="text-ink-faint">(account {s.bench})</span>
              </p>
            )}
            {isPrimary && <p className="mt-1 text-xs font-semibold text-ember-600">Breaks here</p>}
            {!isPrimary && affected && <p className="mt-1 text-xs text-ember-600">Also weak</p>}
          </li>
        );
      })}
    </ol>
  );
}
