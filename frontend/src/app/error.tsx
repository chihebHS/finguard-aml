"use client";

export default function Error({ error, reset }: { error: Error & { digest?: string }; reset: () => void }) {
  return (
    <div className="mx-auto max-w-xl rounded-xl border border-red-200 bg-red-50 p-6 text-sm text-red-700">
      <p className="font-semibold">Something went wrong</p>
      <p className="mt-1 text-red-600">{error.message}</p>
      <button onClick={reset} className="mt-4 rounded-lg bg-red-600 px-3 py-1.5 text-white hover:bg-red-700">
        Try again
      </button>
    </div>
  );
}
