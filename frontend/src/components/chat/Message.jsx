import { Link } from 'react-router-dom';
import RichText from './RichText';

function DataTable({ table }) {
  return (
    <div className="mt-3 overflow-x-auto rounded-md border border-surface-line">
      <table className="w-full min-w-[420px] text-sm">
        <thead className="bg-surface text-left text-ink-faint">
          <tr>{table.columns.map((c) => <th key={c} className="px-3 py-1.5 font-normal">{c}</th>)}</tr>
        </thead>
        <tbody className="tabular-nums">
          {table.rows.map((r) => (
            <tr key={r[0]} className="border-t border-surface-line">
              {r.map((cell, i) => <td key={i} className={`px-3 py-1.5 ${i === 0 ? 'font-medium' : ''}`}>{cell}</td>)}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function UserMessage({ text }) {
  return (
    <div className="flex justify-end">
      <p className="max-w-[85%] whitespace-pre-wrap rounded-panel rounded-br-sm bg-tide-600 px-4 py-2.5 text-white">{text}</p>
    </div>
  );
}

export function AssistantMessage({ m, onAsk, showSuggestions, busy }) {
  const source = m.engine === 'llm' ? `Written by ${m.model} from your data` : 'Answered from your data';
  return (
    <div className="max-w-[92%]">
      <div className="rounded-panel rounded-bl-sm border border-surface-line bg-surface-raised px-4 py-3">
        <RichText text={m.answer} />
        {m.evidence?.length > 0 && (
          <dl className="mt-3 flex flex-wrap gap-2 text-xs">
            {m.evidence.map((e) => (
              <div key={e.label} className="rounded bg-surface px-2 py-1">
                <dt className="inline text-ink-faint">{e.label} </dt>
                <dd className="inline font-semibold tabular-nums">{e.value}</dd>
              </div>
            ))}
          </dl>
        )}
        {m.table && <DataTable table={m.table} />}
        {m.links?.length > 0 && (
          <p className="mt-3 flex flex-wrap gap-x-4 gap-y-1 text-sm">
            {m.links.map((l) => (
              <Link key={l.to + l.label} to={l.to} className="font-medium text-tide-700 hover:underline">{l.label}</Link>
            ))}
          </p>
        )}
      </div>
      <p className="mt-1 px-1 text-xs text-ink-faint">
        {source}
        {m.llm_error && ' (the AI writer was unavailable, so this is the direct answer)'}
      </p>
      {showSuggestions && m.suggestions?.length > 0 && (
        <div className="mt-2 flex flex-wrap gap-2">
          {m.suggestions.map((s) => (
            <button key={s} className="rounded-full border border-surface-line bg-surface-raised px-3 py-1 text-sm text-ink-soft hover:border-tide-500 hover:text-tide-700 disabled:opacity-50"
              onClick={() => onAsk(s)} disabled={busy}>
              {s}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
