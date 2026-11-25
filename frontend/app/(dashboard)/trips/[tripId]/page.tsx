import { Suspense } from 'react';
import { redirect } from 'next/navigation';

async function TripRootRedirect({
  params,
}: {
  params: Promise<{ tripId: string }>;
}) {
  const { tripId } = await params;
  return redirect(`/trips/${encodeURIComponent(tripId)}/assistant`);
}

export default function TripRootRedirectPage({
  params,
}: {
  params: Promise<{ tripId: string }>;
}) {
  return (
    <Suspense fallback={null}>
      <TripRootRedirect params={params} />
    </Suspense>
  );
}
