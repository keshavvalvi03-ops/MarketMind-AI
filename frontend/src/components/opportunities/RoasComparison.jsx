import { money, ratio } from '@/lib/format';

/** Every campaign's ROAS against the account average; flagged campaigns are highlighted. */
export default function RoasComparison({ campaigns, benchmark }) {
  const max = Math.max(benchmark, ...campaigns.map((c) => c.roas), 1) * 1.05;
  const benchLeft = `${(benchmark / max) * 100}%`;

  return (
    <section className="panel">
      <h2 className="font-semibold">Return on ad spend by campaign</h2>
      <p className="mt-1 text-sm text-ink-soft">
        The line marks your account average of {ratio(benchmark)}. Teal bars are campaigns with an opportunity.
      </p>
      <ul className="mt-4 space-y-3">
        {campaigns.map((c) => (
          <li key={c.campaign}>
            <div className="flex justify-between gap-2 text-sm">
              <span className={`truncate ${c.flagged ? 'font-medium' : 'text-ink-soft'}`}>{c.campaign}</span>
              <span className="shrink-0 tabular-nums">{ratio(c.roas)}</span>
            </div>
            <div className="relative mt-1 h-2.5 rounded-full bg-surface">
              <div
                className={`h-full rounded-full ${c.flagged ? 'bg-tide-500' : 'bg-ink-faint/40'}`}
                style={{ width: `${Math.max(1, (c.roas / max) * 100)}%` }}
                title={`${money(c.spend)} spent, ${money(c.revenue)} revenue`}
              />
              <div aria-hidden className="absolute -top-1 h-[18px] w-0.5 bg-ink" style={{ left: benchLeft }} />
            </div>
          </li>
        ))}
      </ul>
    </section>
  );
}
