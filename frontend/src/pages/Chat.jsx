import { useEffect, useRef, useState } from 'react';
import { useAsk, useChatStatus } from '@/api/chat';
import { AssistantMessage, UserMessage } from '@/components/chat/Message';
import DatasetPanel from '@/components/DatasetPanel';
import { useDataset } from '@/context/DatasetContext';
import { currencySymbol } from '@/lib/format';

const STARTERS = [
  'How are we doing overall?',
  'Where should I spend more?',
  'Which campaign is wasting money?',
  'What should I cut?',
  'What if I increase budget by 20%?',
  'Which campaigns are declining?',
];
const STORAGE_PREFIX = 'marketmind.chat.';

function load(key) {
  try {
    return JSON.parse(sessionStorage.getItem(key)) || [];
  } catch {
    return [];
  }
}

export default function Chat() {
  const { records, rowCount, dataset, hasData } = useDataset();
  const storageKey = `${STORAGE_PREFIX}${dataset?.version ?? 'none'}`;
  const [messages, setMessages] = useState(() => load(storageKey));
  const [draft, setDraft] = useState('');
  const ask = useAsk();
  const status = useChatStatus();
  const endRef = useRef(null);
  const inputRef = useRef(null);

  // A new dataset starts a new conversation; answers about old data would be misleading.
  useEffect(() => setMessages(load(storageKey)), [storageKey]);
  useEffect(() => {
    try {
      sessionStorage.setItem(storageKey, JSON.stringify(messages.slice(-60)));
    } catch {
      /* storage full: keep in memory */
    }
  }, [messages, storageKey]);
  useEffect(() => endRef.current?.scrollIntoView?.({ behavior: 'smooth', block: 'end' }), [messages.length, ask.isPending]);

  const send = (text) => {
    const question = text.trim();
    if (!question || ask.isPending || !hasData) return;
    const lastAnswer = [...messages].reverse().find((m) => m.role === 'assistant');
    const history = messages.slice(-6).map((m) => ({ role: m.role, content: m.role === 'user' ? m.text : m.answer }));
    setMessages((ms) => [...ms, { role: 'user', text: question }]);
    setDraft('');
    ask.mutate(
      { question, dataset, records, context: lastAnswer?.context ?? null, history, currency_symbol: currencySymbol },
      { onSuccess: (res) => setMessages((ms) => [...ms, { role: 'assistant', ...res }]) },
    );
  };

  const retry = () => {
    const lastUser = [...messages].reverse().find((m) => m.role === 'user');
    if (!lastUser) return;
    setMessages((ms) => ms.slice(0, ms.lastIndexOf(lastUser)));
    send(lastUser.text);
  };

  const onKeyDown = (e) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      send(draft);
    }
  };

  const lastIndex = messages.length - 1;
  const llm = status.data?.llm_enabled;

  return (
    <div className="space-y-6">
      <header className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold tracking-tight">Ask MarketMind</h1>
          <p className="mt-1 max-w-prose text-ink-soft">
            Ask about your campaigns in plain language. Every answer is worked out from the data you loaded.
          </p>
        </div>
        {status.data && (
          <p className="text-xs text-ink-faint">{llm ? `AI writing: ${status.data.model}` : 'Direct answers (no AI writer configured)'}</p>
        )}
      </header>

      <DatasetPanel />

      {hasData && (
        <section className="panel flex flex-col gap-4 p-4 sm:p-5" aria-label="Conversation">
          <div role="log" aria-live="polite" className="flex flex-col gap-4">
            {messages.length === 0 && (
              <div>
                <p className="text-sm text-ink-soft">Start with one of these, or type your own question.</p>
                <div className="mt-3 flex flex-wrap gap-2">
                  {STARTERS.map((s) => (
                    <button key={s} onClick={() => send(s)} disabled={ask.isPending}
                      className="rounded-full border border-surface-line bg-surface px-3 py-1.5 text-sm hover:border-tide-500 hover:text-tide-700">
                      {s}
                    </button>
                  ))}
                </div>
              </div>
            )}
            {messages.map((m, i) =>
              m.role === 'user' ? (
                <UserMessage key={i} text={m.text} />
              ) : (
                <AssistantMessage key={i} m={m} onAsk={send} busy={ask.isPending} showSuggestions={i === lastIndex && !ask.isPending} />
              ),
            )}
            {ask.isPending && <p role="status" className="text-sm text-ink-faint">Working it out from {rowCount.toLocaleString()} rows…</p>}
            {ask.isError && (
              <div role="alert" className="rounded-md bg-ember-100 px-3 py-2 text-sm text-ember-600">
                Could not get an answer: {ask.error.message}{' '}
                <button className="font-semibold underline" onClick={retry}>Try again</button>
              </div>
            )}
            <div ref={endRef} />
          </div>

          <form className="flex items-end gap-2 border-t border-surface-line pt-4" onSubmit={(e) => { e.preventDefault(); send(draft); }}>
            <label htmlFor="chat-input" className="sr-only">Your question</label>
            <textarea id="chat-input" ref={inputRef} rows={1} maxLength={1000} value={draft}
              onChange={(e) => setDraft(e.target.value)} onKeyDown={onKeyDown}
              placeholder="e.g. Should I pause Display - Awareness?"
              className="max-h-40 min-h-[42px] flex-1 resize-y rounded-md border border-surface-line bg-surface-raised px-3 py-2" />
            <button type="submit" className="btn-primary" disabled={!draft.trim() || ask.isPending}>Ask</button>
          </form>
          <div className="flex justify-between text-xs text-ink-faint">
            <span>Enter to send, Shift+Enter for a new line</span>
            {messages.length > 0 && (
              <button className="hover:text-ink" onClick={() => { setMessages([]); ask.reset(); inputRef.current?.focus(); }}>
                Clear conversation
              </button>
            )}
          </div>
        </section>
      )}
    </div>
  );
}
