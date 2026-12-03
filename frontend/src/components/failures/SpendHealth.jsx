import { money, ratio } from '@/lib/format';
import { SEVERITY_BAR } from './severity';

/** Every campaign's spend, coloured by problem severity, so the size of each problem is visible. */
export default function SpendHealth({ campaigns }) {
  const max = Math.max(...campaigns.map((c) => c.spend), 1);
  return (
    <section className="panel">
      <h2 className="font-semibold">Where your spend goes</h2>
      <p className="mt-1 text-sm text-ink-soft">Longer bars spent more. Ember bars have a problem; grey bars are healthy.</p>
      <ul className="mt-4 space-y-3">
        {campaigns.map((c) => (
          <li key={c.campaign}>
            <div className="flex justify-between gap-2 text-sm">
              <span className={`truncate ${c.severity ? 'font-medium' : 'text-ink-soft'}`}>{c.campaign}</span>
              <span className="shrink-0 tabular-nums text-ink-soft">
                {money(c.spend)}, {ratio(c.roas)}
              </span>
            </div>
            <div className="mt-1 h-2.5 rounded-full bg-surface">
              <div
                className={`h-full rounded-full ${c.severity ? SEVERITY_BAR[c.severity] : 'bg-ink-faint/30'}`}
                style={{ width: `${Math.max(1, (c.spend / max) * 100)}%` }}
              />
            </div>
          </li>
        ))}
      </ul>
    </section>
  );
}
