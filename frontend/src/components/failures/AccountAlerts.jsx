/** Problems that affect the whole account rather than one campaign, e.g. a tracking outage. */
export default function AccountAlerts({ alerts }) {
  if (!alerts?.length) return null;
  return (
    <section className="space-y-3">
      {alerts.map((a) => (
        <div key={a.id} role="alert" className="rounded-panel border-l-4 border-ember-600 bg-ember-100 px-4 py-3">
          <p className="font-semibold text-ember-600">{a.title}</p>
          <p className="mt-1 text-sm text-ink">{a.detail}</p>
          <ul className="mt-2 list-disc space-y-0.5 pl-5 text-sm text-ink-soft">
            {a.steps.map((s) => <li key={s}>{s}</li>)}
          </ul>
        </div>
      ))}
    </section>
  );
}
