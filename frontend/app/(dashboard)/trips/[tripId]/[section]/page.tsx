import { Suspense } from 'react';
import { notFound } from 'next/navigation';
import { sectionToWorkspaceView } from '@/features/trip-creation/types';

async function TripSectionGuard({
  params,
}: {
  params: Promise<{ tripId: string; section: string }>;
}) {
  const { section } = await params;
  if (!sectionToWorkspaceView(section)) {
    notFound();
  }
  return null;
}

export default function TripSectionPage({
  params,
}: {
  params: Promise<{ tripId: string; section: string }>;
}) {
  return (
    <Suspense fallback={null}>
      <TripSectionGuard params={params} />
    </Suspense>
  );
}
