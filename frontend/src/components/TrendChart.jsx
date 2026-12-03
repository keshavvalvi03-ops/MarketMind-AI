import {
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';

/**
 * data: [{ date: '2026-10-01', actual?: number, forecast?: number }]
 */
export default function TrendChart({ data, height = 280 }) {
  return (
    <div style={{ height }}>
      <ResponsiveContainer width="100%" height="100%">
        <LineChart data={data} margin={{ top: 8, right: 12, bottom: 0, left: -8 }}>
          <CartesianGrid stroke="#E3E7EE" vertical={false} />
          <XAxis dataKey="date" tick={{ fontSize: 12, fill: '#8A94A6' }} tickLine={false} axisLine={false} minTickGap={24} />
          <YAxis tick={{ fontSize: 12, fill: '#8A94A6' }} tickLine={false} axisLine={false} />
          <Tooltip contentStyle={{ borderRadius: 8, border: '1px solid #E3E7EE', fontSize: 13 }} />
          <Line type="monotone" dataKey="actual" name="Actual" stroke="#0F766E" strokeWidth={2} dot={false} />
          <Line
            type="monotone"
            dataKey="forecast"
            name="Forecast"
            stroke="#C2610C"
            strokeWidth={2}
            strokeDasharray="5 4"
            dot={false}
            connectNulls
          />
        </LineChart>
      </ResponsiveContainer>
    </div>
  );
}
