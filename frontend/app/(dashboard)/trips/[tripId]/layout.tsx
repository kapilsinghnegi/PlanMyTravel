'use client';

import { Suspense, type ReactNode } from 'react';
import { useParams } from 'next/navigation';
import { TripWorkspace } from '@/features/trip-creation/components/trip-workspace';
import { sectionToWorkspaceView } from '@/features/trip-creation/types';

function TripWorkspaceShell({ children }: { children: ReactNode }) {
  const params = useParams<{ tripId?: string; section?: string }>();
  const tripId = typeof params.tripId === 'string' ? params.tripId : null;
  const section =
    typeof params.section === 'string' ? params.section : 'assistant';
  const activeView = sectionToWorkspaceView(section);

  if (!tripId || !activeView) {
    return <>{children}</>;
  }

  return (
    <>
      <TripWorkspace
        key={tripId}
        tripId={tripId}
        activeView={activeView}
      />
      {children}
    </>
  );
}

export default function TripWorkspaceLayout({
  children,
}: {
  children: ReactNode;
}) {
  return (
    <Suspense fallback={<div className="bg-background min-h-dvh" />}>
      <TripWorkspaceShell>{children}</TripWorkspaceShell>
    </Suspense>
  );
}
