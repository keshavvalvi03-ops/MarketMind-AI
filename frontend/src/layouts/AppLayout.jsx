import { NavLink, Outlet } from 'react-router-dom';
import { useHealth } from '@/api/health';

const NAV = [
  { to: '/', label: 'Overview', end: true },
  { to: '/opportunities', label: 'Opportunities' },
  { to: '/failures', label: 'Failures' },
  { to: '/chat', label: 'Ask MarketMind' },
  { to: '/campaigns', label: 'Campaigns' },
  { to: '/insights', label: 'Insights' },
];

function ApiStatus() {
  const { data, isError, isLoading } = useHealth();
  const ok = data?.status === 'ok';
  const label = isLoading ? 'Checking API' : isError ? 'API offline' : ok ? 'API connected' : 'Database offline';
  return (
    <span className="flex items-center gap-2 text-xs text-ink-soft">
      <span
        aria-hidden
        className={`h-2 w-2 rounded-full ${ok ? 'bg-tide-500' : isLoading ? 'bg-ink-faint' : 'bg-ember-500'}`}
      />
      {label}
    </span>
  );
}

export default function AppLayout() {
  return (
    <div className="min-h-screen md:grid md:grid-cols-[220px_1fr]">
      <aside className="border-b border-surface-line bg-surface-raised px-5 py-4 md:min-h-screen md:border-b-0 md:border-r">
        <p className="text-lg font-bold tracking-tight">MarketMind</p>
        <nav className="mt-4 flex gap-1 md:mt-8 md:flex-col">
          {NAV.map(({ to, label, end }) => (
            <NavLink
              key={to}
              to={to}
              end={end}
              className={({ isActive }) =>
                `rounded-md px-3 py-2 text-sm font-medium ${
                  isActive ? 'bg-tide-50 text-tide-700' : 'text-ink-soft hover:bg-surface hover:text-ink'
                }`
              }
            >
              {label}
            </NavLink>
          ))}
        </nav>
        <div className="mt-4 md:mt-10">
          <ApiStatus />
        </div>
      </aside>

      <main className="mx-auto w-full max-w-6xl px-5 py-8 md:px-10">
        <Outlet />
      </main>
    </div>
  );
}
