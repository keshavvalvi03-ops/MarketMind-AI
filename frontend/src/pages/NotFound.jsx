import { Link } from 'react-router-dom';

export default function NotFound() {
  return (
    <div className="mx-auto max-w-md py-24 text-center">
      <h1 className="text-2xl font-bold">This page doesn’t exist</h1>
      <p className="mt-2 text-ink-soft">Check the address, or head back to your overview.</p>
      <Link to="/" className="btn-primary mt-6">Go to overview</Link>
    </div>
  );
}
