import { useState } from 'react';
import { money, moneyPrecise, num, pct, ratio, signedPct } from '@/lib/format';

const PRIORITY_STYLE = {
  high: 'bg-tide-600 text-white',
  medium: 'bg-tide-100 text-tide-700',
  low: 'bg-surface text-ink-soft border border-surface-line',
};
const CONFIDENCE_TEXT = {
  high: 'High confidence',
  medium: 'Medium confidence',
  low: 'Low confidence, small sample',
};

function ScoreMeter({ score }) {
  return (
    <div className="w-28" aria-label={`Opportunity score ${score} out of 100`}>
      <div className="flex items-baseline justify-end gap-1">
        <span className="text-xl font-bold tabular-nums">{score}</span>
        <span className="text-xs text-ink-faint">/100</span>
      </div>
      <div className="mt-1 h-1.5 overflow-hidden rounded-full bg-surface-line">
        <div className="h-full rounded-full bg-tide-500" style={{ width: `${score}%` }} />
      </div>
    </div>
  );
}

function Comparison({ o }) {
  const m = o.metrics;
  const v = o.vs_benchmark;
  // For CPA, lower is better, so a negative difference is good.
  const rows = [
    ['ROAS', ratio(m.roas), v.roas_pct, false],
    ['Cost per acquisition', moneyPrecise(m.cpa), v.cpa_pct, true],
    ['Click-through rate', pct(m.ctr_pct, 2), v.ctr_pct, false],
    ['Conversion rate', pct(m.conversion_rate_pct, 2), v.conversion_rate_pct, false],
  ];
  return (
    <div className="mt-4 overflow-x-auto">
      <table className="w-full text-sm">
        <caption className="sr-only">{o.campaign} compared with account average</caption>
        <thead>
          <tr className="text-left text-ink-faint">
            <th className="py-1 font-normal">Metric</th>
            <th className="py-1 text-right font-normal">This campaign</th>
            <th className="py-1 text-right font-normal">vs account average</th>
          </tr>
        </thead>
        <tbody className="tabular-nums">
          {rows.map(([label, value, diff, lowerIsBetter]) => {
            const good = diff != null && (lowerIsBetter ? diff < 0 : diff > 0);
            return (
              <tr key={label} className="border-t border-surface-line">
                <td className="py-1.5">{label}</td>
                <td className="py-1.5 text-right">{value}</td>
                <td className={`py-1.5 text-right ${diff == null ? 'text-ink-faint' : good ? 'text-tide-700' : 'text-ember-600'}`}>
                  {signedPct(diff)}
                </td>
              </tr>
            );
          })}
          <tr className="border-t border-surface-line">
            <td className="py-1.5">Spend and revenue</td>
            <td className="py-1.5 text-right" colSpan={2}>
              {money(m.spend)} spent, {money(m.revenue)} earned, {num(m.conversions)} conversions over {m.active_days} days
              {m.budget != null && `, budget ${money(m.budget)}`}
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  );
}

export default function OpportunityCard({ o }) {
  const [open, setOpen] = useState(false);
  const rec = o.recommendation;
  const impact = rec.expected_impact;
  const detailsId = `details-${o.id.replace(/[^a-z0-9]/gi, '-')}`;

  return (
    <article className="panel">
      <header className="flex items-start justify-between gap-4">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <h3 className="text-lg font-semibold">{o.campaign}</h3>
            <span className={`rounded-full px-2 py-0.5 text-xs font-medium capitalize ${PRIORITY_STYLE[o.priority]}`}>
              {o.priority} priority
            </span>
          </div>
          <p className="mt-0.5 text-sm text-ink-faint">{CONFIDENCE_TEXT[o.confidence]}</p>
        </div>
        <ScoreMeter score={o.score} />
      </header>

      <div className="mt-4">
        <h4 className="text-sm font-medium text-ink-soft">Why this campaign</h4>
        <ul className="mt-1 space-y-1 text-sm">
          {o.signals.map((s) => (
            <li key={s.id} className="flex gap-2">
              <span aria-hidden className="mt-2 h-1.5 w-1.5 shrink-0 rounded-full bg-tide-500" />
              <span>
                <span className="font-medium">{s.label}.</span> <span className="text-ink-soft">{s.detail}</span>
              </span>
            </li>
          ))}
        </ul>
      </div>

      <div className="mt-4 rounded-md bg-tide-50 p-4">
        <h4 className="font-semibold text-tide-700">{rec.title}</h4>
        <dl className="mt-3 grid grid-cols-3 gap-3 text-sm">
          <div>
            <dt className="text-ink-faint">Budget change</dt>
            <dd className="font-semibold tabular-nums">
              {rec.budget_change ? `+${money(rec.budget_change)} (${pct(rec.budget_change_pct, 0)})` : 'None'}
            </dd>
          </div>
          <div>
            <dt className="text-ink-faint">Extra revenue</dt>
            <dd className="font-semibold tabular-nums text-tide-700">+{money(impact.revenue)}</dd>
          </div>
          <div>
            <dt className="text-ink-faint">Extra conversions</dt>
            <dd className="font-semibold tabular-nums">+{num(impact.conversions)}</dd>
          </div>
        </dl>
        <ol className="mt-3 list-decimal space-y-1 pl-5 text-sm">
          {rec.steps.map((step) => (
            <li key={step}>{step}</li>
          ))}
        </ol>
        <p className="mt-3 text-sm text-ink-soft">
          <span className="font-medium text-ink">Stop if: </span>
          {rec.guardrails.join(' ')}
        </p>
      </div>

      <button
        className="mt-3 text-sm font-medium text-tide-700 hover:underline"
        aria-expanded={open}
        aria-controls={detailsId}
        onClick={() => setOpen((v) => !v)}
      >
        {open ? 'Hide comparison' : 'Compare with account average'}
      </button>
      {open && (
        <div id={detailsId}>
          <Comparison o={o} />
        </div>
      )}
    </article>
  );
}
