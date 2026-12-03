import { money, pct, shortDate } from '@/lib/format';

/** The headline: how much spend produced nothing, and what the fixes free up. */
export default function RiskSummary({ data }) {
  const s = data.summary;
  const counts = s.by_severity;
  const parts = ['critical', 'high', 'medium', 'low'].filter((k) => counts[k]).map((k) => `${counts[k]} ${k}`);

  return (
    <section className="panel grid gap-6 lg:grid-cols-[1.4fr_1fr]">
      <div>
        <p className="text-sm text-ink-soft">
          Spend that produced no return, {shortDate(s.period_start)} to {shortDate(s.period_end)}
        </p>
        <p className={`mt-1 text-3xl font-bold tabular-nums tracking-tight sm:text-[3.2rem] sm:leading-[3.4rem] ${s.money_at_risk > 0 ? 'text-ember-600' : 'text-tide-700'}`}>
          {money(s.money_at_risk)}
        </p>
        <p className="mt-2 max-w-prose text-ink-soft">
          {data.count === 0
            ? 'Every campaign is converting and earning back its spend.'
            : `That is ${pct(s.share_of_spend_at_risk_pct, 0)} of your ${money(s.current_spend)} spend. ${s.campaigns_flagged} of ${s.campaigns_analyzed} campaigns need attention (${parts.join(', ')}).`}
        </p>
      </div>
      <dl className="grid grid-cols-2 gap-x-6 gap-y-3 self-end text-sm">
        <div>
          <dt className="text-ink-faint">Budget to take back</dt>
          <dd className="font-semibold tabular-nums">{money(s.recommended_budget_cut)}</dd>
        </div>
        <div>
          <dt className="text-ink-faint">Paid above average CPA</dt>
          <dd className="font-semibold tabular-nums">{money(s.excess_cost_vs_average)}</dd>
        </div>
        <div>
          <dt className="text-ink-faint">Account ROAS</dt>
          <dd className="font-semibold tabular-nums">{Number(data.benchmarks.roas).toFixed(2)}x</dd>
        </div>
        <div>
          <dt className="text-ink-faint">Account CPA</dt>
          <dd className="font-semibold tabular-nums">{money(data.benchmarks.cpa)}</dd>
        </div>
      </dl>
    </section>
  );
}
