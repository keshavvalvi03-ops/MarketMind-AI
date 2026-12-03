import { createBrowserRouter } from 'react-router-dom';

import AppLayout from '@/layouts/AppLayout';
import Dashboard from '@/pages/Dashboard';
import Campaigns from '@/pages/Campaigns';
import Insights from '@/pages/Insights';
import Opportunities from '@/pages/Opportunities';
import Failures from '@/pages/Failures';
import Chat from '@/pages/Chat';
import NotFound from '@/pages/NotFound';

export const router = createBrowserRouter([
  {
    path: '/',
    element: <AppLayout />,
    errorElement: <NotFound />,
    children: [
      { index: true, element: <Dashboard /> },
      { path: 'opportunities', element: <Opportunities /> },
      { path: 'failures', element: <Failures /> },
      { path: 'chat', element: <Chat /> },
      { path: 'campaigns', element: <Campaigns /> },
      { path: 'insights', element: <Insights /> },
      { path: '*', element: <NotFound /> },
    ],
  },
]);
