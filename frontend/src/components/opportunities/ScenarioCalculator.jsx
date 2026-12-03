import { useState } from 'react';
import { useScenario } from '@/api/marketing';
import { money, ratio } from '@/lib/format';

const STRATEGIES = [
  { value: 'performance', label: 'Favour best performers', hint: 'Weights budget by ROAS and conversion volume.' },
  { value: 'preserve', label: 'Keep current mix', hint: 'Scales every campaign by the same proportion.' },
  { value: 'equal', label: 'Split evenly', hint: 'Gives each campaign the same share.' },
];

/** Try a total budget and see how it could be split and what revenue it might bring. */
export default function ScenarioCalculator({ dataset, records, currentSpend }) {
  const [budget, setBudget] = useState(Math.round(currentSpend * 1.15));
  const [strategy, setStrategy] = useState('performance');
  const [maxChange, setMaxChange] = useState(30);
  const scenario = useScenario();
  const r = scenario.data;
  const hint = STRATEGIES.find((s) => s.value === strategy)?.hint;

  const run = () =>
    scenario.mutate({ dataset, records, total_budget: Number(budget), strategy, max_change_pct: Number(maxChange) });
  const valid = Number(budget) > 0;

  return (
    <section className="panel">
      <h2 className="font-semibold">Try a different total budget</h2>
      <p className="mt-1 max-w-prose text-sm text-ink-soft">
        You spent {money(currentSpend)} in this period. Enter a total for the same length of time to see a suggested split.
      </p>

      <div className="mt-4 flex flex-wrap items-end gap-4">
        <label className="flex flex-col text-sm">
          <span className="text-ink-soft">Total budget</span>
          <input
            type="number"
            min="1"
            step="1000"
            value={budget}
            onChange={(e) => setBudget(e.target.value)}
            className="mt-1 w-44 rounded-md border border-surface-line bg-surface-raised px-3 py-2 tabular-nums"
          />
        </label>
        <label className="flex flex-col text-sm">
          <span className="text-ink-soft">How to split it</span>
          <select
            value={strategy}
            onChange={(e) => setStrategy(e.target.value)}
            className="mt-1 rounded-md border border-surface-line bg-surface-raised px-3 py-2"
          >
            {STRATEGIES.map((s) => (
              <option key={s.value} value={s.value}>{s.label}</option>
            ))}
          </select>
        </label>
        <label className="flex flex-col text-sm">
          <span className="text-ink-soft">Max change per campaign: {maxChange}%</span>
          <input
            type="range"
            min="5"
            max="100"
            step="5"
            value={maxChange}
            onChange={(e) => setMaxChange(e.target.value)}
            className="mt-3 w-44 accent-tide-600"
          />
        </label>
        <button className="btn-primary" onClick={run} disabled={!valid || scenario.isPending}>
          {scenario.isPending ? 'Calculating…' : 'Calculate split'}
        </button>
      </div>
      <p className="mt-2 text-xs text-ink-faint">{hint}</p>
      {scenario.isError && <p role="alert" className="mt-3 text-sm text-ember-600">{scenario.error.message}</p>}

      {r && (
        <div className="mt-6">
          <p className="text-sm">
            Estimated revenue <span className="font-semibold tabular-nums">{money(r.estimated_revenue)}</span>{' '}
            <span className={`tabular-nums ${r.estimated_revenue_delta >= 0 ? 'text-tide-700' : 'text-ember-600'}`}>
              ({r.estimated_revenue_delta >= 0 ? '+' : ''}
              {money(r.estimated_revenue_delta)} vs this period)
            </span>
          </p>
          {r.bounds_renormalized && (
            <p className="mt-1 text-xs text-ink-faint">
              The per-campaign limit could not fit this total exactly, so allocations were scaled to match it.
            </p>
          )}
          <div className="mt-3 overflow-x-auto">
            <table className="w-full min-w-[520px] text-sm">
              <thead>
                <tr className="text-left text-ink-faint">
                  <th className="py-1 font-normal">Campaign</th>
                  <th className="py-1 text-right font-normal">Current</th>
                  <th className="py-1 text-right font-normal">Suggested</th>
                  <th className="py-1 text-right font-normal">Change</th>
                  <th className="py-1 text-right font-normal">ROAS</th>
                  <th className="py-1 text-right font-normal">Est. revenue</th>
                </tr>
              </thead>
              <tbody className="tabular-nums">
                {r.allocations.map((a) => (
                  <tr key={a.campaign} className="border-t border-surface-line">
                    <td className="py-1.5">{a.campaign}</td>
                    <td className="py-1.5 text-right">{money(a.current_spend)}</td>
                    <td className="py-1.5 text-right font-medium">{money(a.proposed_budget)}</td>
                    <td className={`py-1.5 text-right ${a.budget_delta >= 0 ? 'text-tide-700' : 'text-ember-600'}`}>
                      {a.budget_delta >= 0 ? '+' : ''}
                      {money(a.budget_delta)}
                    </td>
                    <td className="py-1.5 text-right">{ratio(a.observed_roas)}</td>
                    <td className="py-1.5 text-right">{money(a.estimated_revenue)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <ul className="mt-3 space-y-0.5 text-xs text-ink-faint">
            {r.assumptions.map((a) => (
              <li key={a}>{a}</li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}
