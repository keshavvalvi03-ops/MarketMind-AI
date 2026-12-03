import { money, num, pct, ratio, shortDate } from '@/lib/format';

const TREND = {
  growth: { text: 'Conversions are growing', tone: 'text-tide-700' },
  decline: { text: 'Conversions are declining', tone: 'text-ember-600' },
  stable: { text: 'Conversions are steady', tone: 'text-ink-soft' },
};

/** The headline: how much more revenue the recommended moves could bring in. */
export default function UpliftSummary({ data }) {
  const s = data.summary;
  const b = data.benchmarks;
  const trend = TREND[data.trend_signal] || TREND.stable;
  const extraPct = s.current_spend ? (s.recommended_budget_increase / s.current_spend) * 100 : 0;

  return (
    <section className="panel grid gap-6 lg:grid-cols-[1.4fr_1fr]">
      <div>
        <p className="text-sm text-ink-soft">
          Estimated extra revenue over a period like {shortDate(s.period_start)} to {shortDate(s.period_end)}
        </p>
        <p className="mt-1 text-3xl font-bold tabular-nums tracking-tight text-tide-700 sm:text-[3.2rem] sm:leading-[3.4rem]">
          +{money(s.projected_revenue_uplift)}
        </p>
        <p className="mt-2 max-w-prose text-ink-soft">
          {data.count === 0
            ? 'No campaign shows enough evidence to justify more spend yet.'
            : `By moving ${money(s.recommended_budget_increase)} of extra budget (${pct(extraPct, 0)} more than today) into ${s.campaigns_flagged} of your ${s.campaigns_analyzed} campaigns, for about ${num(s.projected_conversion_uplift)} more conversions.`}
        </p>
      </div>
      <dl className="grid grid-cols-2 gap-x-6 gap-y-3 self-end text-sm">
        <div>
          <dt className="text-ink-faint">Account ROAS</dt>
          <dd className="font-semibold tabular-nums">{ratio(b.roas)}</dd>
        </div>
        <div>
          <dt className="text-ink-faint">Account CPA</dt>
          <dd className="font-semibold tabular-nums">{money(b.cpa)}</dd>
        </div>
        <div>
          <dt className="text-ink-faint">Click-through rate</dt>
          <dd className="font-semibold tabular-nums">{pct(b.ctr_pct, 2)}</dd>
        </div>
        <div>
          <dt className="text-ink-faint">Conversion rate</dt>
          <dd className="font-semibold tabular-nums">{pct(b.conversion_rate_pct, 2)}</dd>
        </div>
        <div className="col-span-2 border-t border-surface-line pt-3">
          <dt className="sr-only">Trend</dt>
          <dd className={trend.tone}>
            {trend.text} ({data.conversion_trend_pct > 0 ? '+' : ''}
            {pct(data.conversion_trend_pct, 0)} second half vs first half)
          </dd>
        </div>
      </dl>
    </section>
  );
}
