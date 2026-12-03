import { Link } from 'react-router-dom';
import { money } from '@/lib/format';
import FunnelBreak from './FunnelBreak';
import { SEVERITY_STYLE } from './severity';

const CONFIDENCE_TEXT = {
  high: 'High confidence',
  medium: 'Medium confidence',
  low: 'Low confidence, small sample',
};

function ScoreMeter({ score }) {
  return (
    <div className="w-28" aria-label={`Severity score ${score} out of 100`}>
      <div className="flex items-baseline justify-end gap-1">
        <span className="text-xl font-bold tabular-nums">{score}</span>
        <span className="text-xs text-ink-faint">/100</span>
      </div>
      <div className="mt-1 h-1.5 overflow-hidden rounded-full bg-surface-line">
        <div className="h-full rounded-full bg-ember-500" style={{ width: `${score}%` }} />
      </div>
    </div>
  );
}

export default function FailureCard({ f }) {
  const st = f.strategy;
  const trendOnly = ['trend', 'pacing'].includes(f.diagnosis.stage);

  return (
    <article className="panel">
      <header className="flex items-start justify-between gap-4">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <h3 className="text-lg font-semibold">{f.campaign}</h3>
            <span className={`rounded-full px-2 py-0.5 text-xs font-medium capitalize ${SEVERITY_STYLE[f.severity]}`}>
              {f.severity}
            </span>
          </div>
          <p className="mt-0.5 text-sm text-ink-soft">
            {f.diagnosis.label}. <span className="text-ink-faint">{CONFIDENCE_TEXT[f.confidence]}</span>
          </p>
        </div>
        <ScoreMeter score={f.score} />
      </header>

      <div className="mt-4">
        <FunnelBreak
          funnel={f.funnel}
          stagesAffected={f.diagnosis.stages_affected}
          primaryStage={trendOnly ? null : f.diagnosis.stage}
        />
      </div>

      <div className="mt-4">
        <h4 className="text-sm font-medium text-ink-soft">What we found</h4>
        <ul className="mt-1 space-y-1 text-sm">
          {f.signals.map((s) => (
            <li key={s.id} className="flex gap-2">
              <span aria-hidden className="mt-2 h-1.5 w-1.5 shrink-0 rounded-full bg-ember-500" />
              <span>
                <span className="font-medium">{s.label}.</span> <span className="text-ink-soft">{s.detail}</span>
              </span>
            </li>
          ))}
        </ul>
      </div>

      <div className="mt-4 rounded-md border-l-4 border-ember-500 bg-surface p-4">
        <h4 className="font-semibold">{st.title}</h4>
        <dl className="mt-3 grid grid-cols-3 gap-3 text-sm">
          <div>
            <dt className="text-ink-faint">Budget change</dt>
            <dd className="font-semibold tabular-nums">
              {st.budget_change ? `−${money(-st.budget_change)} (${Math.abs(st.budget_change_pct).toFixed(0)}%)` : 'Keep as is'}
            </dd>
          </div>
          <div>
            <dt className="text-ink-faint">No-return spend</dt>
            <dd className={`font-semibold tabular-nums ${f.money.at_risk ? 'text-ember-600' : ''}`}>{money(f.money.at_risk)}</dd>
          </div>
          <div>
            <dt className="text-ink-faint">Above average CPA</dt>
            <dd className="font-semibold tabular-nums">{money(f.money.excess_cost_vs_average)}</dd>
          </div>
        </dl>
        <ol className="mt-3 list-decimal space-y-1 pl-5 text-sm">
          {st.steps.map((step) => <li key={step}>{step}</li>)}
        </ol>
        <p className="mt-3 text-sm text-ink-soft">
          <span className="font-medium text-ink">Fixed when: </span>
          {st.target}
        </p>
      </div>

      {f.related_opportunity && (
        <p className="mt-3 rounded-md bg-tide-50 px-3 py-2 text-sm text-ink-soft">
          <span className="font-medium text-tide-700">Also a growth opportunity</span> (score {f.related_opportunity.score}:{' '}
          {f.related_opportunity.signals.join(', ').toLowerCase()}). {f.related_opportunity.note}{' '}
          <Link to="/opportunities" className="font-medium text-tide-700 hover:underline">See opportunity</Link>
        </p>
      )}
    </article>
  );
}
