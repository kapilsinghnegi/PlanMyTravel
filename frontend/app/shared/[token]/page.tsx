import { Suspense } from 'react';

import { SharedTripView } from '@/features/trip-creation/components/shared-trip-view';

async function SharedTripPageContent({
  params,
}: {
  params: Promise<{ token: string }>;
}) {
  const { token } = await params;
  const decoded = decodeURIComponent(token);
  return <SharedTripView key={decoded} token={decoded} />;
}

export default function SharedTripPage({
  params,
}: {
  params: Promise<{ token: string }>;
}) {
  return (
    <Suspense fallback={<div className="bg-background min-h-dvh" />}>
      <SharedTripPageContent params={params} />
    </Suspense>
  );
}
