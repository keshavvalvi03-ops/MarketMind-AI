/**
 * Renders the small text format the chatbot uses: paragraphs, "- " bullets and **bold**.
 * Built from React elements (never innerHTML), so model or user text cannot inject markup.
 */
function Inline({ text }) {
  const parts = text.split(/(\*\*[^*]+\*\*)/g);
  return parts.map((p, i) =>
    p.startsWith('**') && p.endsWith('**') && p.length > 4 ? <strong key={i} className="font-semibold">{p.slice(2, -2)}</strong> : p,
  );
}

export default function RichText({ text }) {
  const blocks = [];
  for (const raw of text.split('\n')) {
    const line = raw.trim();
    if (!line) continue;
    const bullet = /^[-•*]\s+/.test(line);
    const content = line.replace(/^[-•*]\s+/, '');
    const last = blocks[blocks.length - 1];
    if (bullet && last?.type === 'list') last.items.push(content);
    else blocks.push(bullet ? { type: 'list', items: [content] } : { type: 'p', text: content });
  }
  return (
    <div className="space-y-2">
      {blocks.map((b, i) =>
        b.type === 'list' ? (
          <ul key={i} className="list-disc space-y-1 pl-5">
            {b.items.map((it, j) => <li key={j}><Inline text={it} /></li>)}
          </ul>
        ) : (
          <p key={i}><Inline text={b.text} /></p>
        ),
      )}
    </div>
  );
}
