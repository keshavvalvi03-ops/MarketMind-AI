import { Link } from 'react-router-dom';
import { money, ratio } from '@/lib/format';

/** Where the budget taken from failing campaigns could go: Module 1's best opportunities. */
export default function ReallocationPlan({ plan }) {
  if (!plan.freed_budget) return null;
  return (
    <section className="panel">
      <h2 className="font-semibold">Where to move the budget</h2>
      <p className="mt-1 max-w-prose text-sm text-ink-soft">
        The fixes above free up {money(plan.freed_budget)}.
        {plan.moves.length
          ? ` Moving ${money(plan.allocated)} into your strongest campaigns could bring in about ${money(plan.expected_revenue)}.`
          : ' No campaign currently shows enough growth signals to receive it.'}
      </p>
      {plan.moves.length > 0 && (
        <ul className="mt-4 divide-y divide-surface-line text-sm">
          {plan.moves.map((m) => (
            <li key={m.to_campaign} className="flex flex-wrap items-baseline justify-between gap-2 py-2">
              <span className="font-medium">{m.to_campaign}</span>
              <span className="tabular-nums text-ink-soft">
                +{money(m.amount)} at {ratio(m.observed_roas)}, about{' '}
                <span className="font-medium text-tide-700">+{money(m.expected_revenue)}</span>
              </span>
            </li>
          ))}
        </ul>
      )}
      {plan.unallocated > 0 && (
        <p className="mt-3 text-sm text-ink-soft">
          Keep the remaining {money(plan.unallocated)} unspent until the fixes are tested, rather than forcing it into
          campaigns past the size of their tested increase.
        </p>
      )}
      <Link to="/opportunities" className="mt-3 inline-block text-sm font-medium text-tide-700 hover:underline">
        See the opportunity details
      </Link>
    </section>
  );
}
