'use client';

import { useState, useSyncExternalStore } from 'react';
import Link from 'next/link';
import { useTheme } from 'next-themes';
import {
  Calendar,
  Check,
  ChevronsUpDown,
  Compass,
  FolderKanban,
  KeyRound,
  Layout,
  LogOut,
  MapPin,
  Monitor,
  Moon,
  PanelLeftClose,
  PanelLeftOpen,
  Plus,
  Search,
  Settings,
  Sun,
  TicketCheck,
  User,
  Wallet,
} from 'lucide-react';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuGroup,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';
import { cn } from '@/lib/utils';
import {
  workspaceHref,
  type TripSummary,
  type WorkspaceView,
} from '@/features/trip-creation/types';
import { Avatar, AvatarFallback, AvatarImage } from '@/components/ui/avatar';

interface SidebarUserInfo {
  name?: string | null;
  email?: string | null;
}

interface TripSidebarProps {
  collapsed: boolean;
  setCollapsed: (collapsed: boolean) => void;
  activeView: WorkspaceView;
  onSelectView: (view: WorkspaceView) => void;
  currentTripId?: string | null;
  currentTripName?: string | null;
  currentTripLifecycle?: 'active' | 'completed' | 'archived' | null;
  trips?: TripSummary[];
  onSelectTrip?: (tripId: string) => void;
  onCreateTrip?: () => void;
  creatingTrip?: boolean;
  onSignOut?: () => void;
  isMyTripsActive?: boolean;
  isAuthenticated?: boolean;
  user?: SidebarUserInfo | null;
}

const NAV_ITEMS: Array<{
  name: string;
  view: WorkspaceView;
  icon: typeof Layout;
}> = [
  { name: 'Assistant', view: 'overview', icon: Layout },
  { name: 'Research', view: 'research', icon: Search },
  { name: 'Attractions', view: 'attractions', icon: MapPin },
  { name: 'Itinerary', view: 'itinerary', icon: Calendar },
  { name: 'Budget', view: 'budget', icon: Wallet },
  { name: 'Bookings', view: 'bookings', icon: TicketCheck },
];

const noopSubscribe = () => () => {};

function lifecycleBadgeLabel(
  status?: 'active' | 'completed' | 'archived' | null
): string {
  if (status === 'completed') return 'Completed';
  if (status === 'archived') return 'Archived';
  return 'Active';
}

export function TripSidebar({
  collapsed,
  setCollapsed,
  activeView,
  onSelectView,
  currentTripId = null,
  currentTripName = null,
  currentTripLifecycle = null,
  trips = [],
  onSelectTrip,
  onCreateTrip,
  creatingTrip = false,
  onSignOut,
  isMyTripsActive = false,
  isAuthenticated = false,
  user = null,
}: TripSidebarProps) {
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [accountOpen, setAccountOpen] = useState(false);
  const { theme, setTheme } = useTheme();
  const mounted = useSyncExternalStore(
    noopSubscribe,
    () => true,
    () => false
  );

  const activeTrips = trips.filter((t) => t.lifecycleStatus === 'active');
  const olderTrips = trips.filter((t) => t.lifecycleStatus !== 'active');
  const resolvedTripLabel = currentTripName?.trim() || 'Untitled draft trip';
  const accountDisplayName =
    isAuthenticated && (user?.name?.trim() || user?.email?.trim())
      ? user.name?.trim() || user.email?.trim() || 'Account'
      : 'Guest';
  const accountSubtitle = isAuthenticated
    ? user?.email?.trim() || 'Signed in'
    : 'Guest session active';

  return (
    <div className="group flex h-full flex-col overflow-hidden">
      {/* Brand Header */}
      <div
        className={cn(
          'mt-16 flex shrink-0 items-center px-4 py-4 sm:mt-1',
          collapsed ? 'lg:justify-center' : 'justify-between'
        )}
      >
        <div className="flex min-w-0 items-center gap-2">
          <Link
            href="/my-trips"
            aria-label="PlanMyTravel My Trips"
            className={cn(
              'bg-accent flex size-9 shrink-0 items-center justify-center rounded-full text-white',
              collapsed && 'lg:group-hover:hidden'
            )}
          >
            <Compass size={20} />
          </Link>

          <div
            className={cn(
              'flex min-w-0 flex-col overflow-hidden transition-all duration-300',
              collapsed && 'lg:hidden'
            )}
          >
            <Link
              href="/my-trips"
              className="text-lg font-bold tracking-tight whitespace-nowrap"
            >
              PlanMyTravel<span className="text-accent">.</span>
            </Link>
            <p className="text-muted-foreground text-xs whitespace-nowrap">
              Trip workspace
            </p>
          </div>
        </div>

        {/* Desktop collapse button */}
        <button
          type="button"
          aria-label={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
          aria-expanded={!collapsed}
          onClick={() => setCollapsed(!collapsed)}
          className={cn(
            'hover:bg-muted hidden size-8 shrink-0 items-center justify-center rounded-lg transition-colors lg:flex'
          )}
        >
          {collapsed ? (
            <PanelLeftOpen size={18} className="hidden group-hover:block" />
          ) : (
            <PanelLeftClose size={18} />
          )}
        </button>
      </div>

      <div className="flex-1 space-y-5 overflow-x-hidden overflow-y-auto p-4">
        {/* Expanded-only My Trips primary link + New Trip CTA */}
        <div className="flex flex-col gap-2">
          {!collapsed && (
            <Link
              href="/my-trips"
              aria-current={isMyTripsActive ? 'page' : undefined}
              className={cn(
                'hover:bg-accent-soft hover:text-accent flex w-full items-center gap-3 rounded-xl px-3 py-2 text-sm font-medium transition-colors',
                isMyTripsActive
                  ? 'bg-accent-soft text-accent'
                  : 'text-foreground'
              )}
            >
              <FolderKanban size={17} className="shrink-0" />
              <span className="whitespace-nowrap">My Trips</span>
            </Link>
          )}

          {onCreateTrip ? (
            <Button
              type="button"
              variant="outline"
              disabled={creatingTrip}
              onClick={onCreateTrip}
              title={collapsed ? 'New trip' : undefined}
              aria-label="New trip"
              className={cn('w-full', collapsed && 'lg:justify-center lg:px-0')}
            >
              <Plus size={17} className="shrink-0" />
              <span className={cn(collapsed && 'lg:hidden')}>
                {creatingTrip ? 'Creating...' : 'New trip'}
              </span>
            </Button>
          ) : (
            <Link
              href="/trips/new"
              title={collapsed ? 'New trip' : undefined}
              aria-label="New trip"
              className={cn(
                'border-border hover:bg-muted inline-flex h-9 w-full items-center justify-center gap-2 rounded-xl border px-3 text-sm font-medium transition-colors',
                collapsed && 'lg:px-0'
              )}
            >
              <Plus size={17} className="shrink-0" />
              <span className={cn(collapsed && 'lg:hidden')}>New trip</span>
            </Link>
          )}
        </div>

        {/* Current Trip Selector */}
        {currentTripId && (
          <div className="flex flex-col gap-1.5">
            {!collapsed && (
              <p className="text-muted-foreground px-2 text-xs font-semibold tracking-wider uppercase">
                Current trip
              </p>
            )}
            <DropdownMenu>
              <DropdownMenuTrigger
                render={
                  <button
                    type="button"
                    aria-label={`Switch trip: ${resolvedTripLabel}`}
                    title={
                      collapsed
                        ? `Switch trip: ${resolvedTripLabel}`
                        : undefined
                    }
                    className={cn(
                      'border-border bg-background hover:bg-muted/70 flex w-full items-center gap-2.5 rounded-xl border px-3 py-2 text-left transition-colors',
                      collapsed && 'lg:justify-center lg:px-0'
                    )}
                  />
                }
              >
                <Compass size={16} className="text-accent shrink-0" />
                {!collapsed && (
                  <>
                    <div className="min-w-0 flex-1">
                      <p className="truncate text-sm font-semibold">
                        {resolvedTripLabel}
                      </p>
                      <div className="mt-0.5 flex items-center gap-1.5">
                        <Badge
                          variant={
                            currentTripLifecycle === 'completed'
                              ? 'secondary'
                              : currentTripLifecycle === 'archived'
                                ? 'outline'
                                : 'default'
                          }
                          className="h-4 px-1.5 text-[10px]"
                        >
                          {lifecycleBadgeLabel(currentTripLifecycle)}
                        </Badge>
                      </div>
                    </div>
                    <ChevronsUpDown
                      size={15}
                      className="text-muted-foreground shrink-0"
                    />
                  </>
                )}
              </DropdownMenuTrigger>

              <DropdownMenuContent align="start" className="w-72">
                {activeTrips.length > 0 && (
                  <DropdownMenuGroup>
                    <DropdownMenuLabel>Active trips</DropdownMenuLabel>
                    {activeTrips.slice(0, 8).map((trip) => (
                      <DropdownMenuItem
                        key={trip.id}
                        onClick={() => onSelectTrip?.(trip.id)}
                        className="flex items-center justify-between gap-2"
                      >
                        <span className="truncate font-medium">
                          {trip.displayName}
                        </span>
                        {trip.id === currentTripId && (
                          <Check size={14} className="text-accent shrink-0" />
                        )}
                      </DropdownMenuItem>
                    ))}
                  </DropdownMenuGroup>
                )}

                {olderTrips.length > 0 && (
                  <>
                    {activeTrips.length > 0 && <DropdownMenuSeparator />}
                    <DropdownMenuGroup>
                      <DropdownMenuLabel>Older trips</DropdownMenuLabel>
                      {olderTrips.slice(0, 5).map((trip) => (
                        <DropdownMenuItem
                          key={trip.id}
                          onClick={() => onSelectTrip?.(trip.id)}
                          className="flex items-center justify-between gap-2"
                        >
                          <span className="text-muted-foreground truncate">
                            {trip.displayName}
                          </span>
                          {trip.id === currentTripId && (
                            <Check size={14} className="text-accent shrink-0" />
                          )}
                        </DropdownMenuItem>
                      ))}
                    </DropdownMenuGroup>
                  </>
                )}

                {trips.length === 0 && (
                  <DropdownMenuItem disabled>
                    {resolvedTripLabel}
                  </DropdownMenuItem>
                )}

                <DropdownMenuSeparator />
                <DropdownMenuItem
                  render={<Link href="/my-trips" />}
                  className="font-medium"
                >
                  <FolderKanban size={14} />
                  View all trips in My Trips
                </DropdownMenuItem>
              </DropdownMenuContent>
            </DropdownMenu>
          </div>
        )}

        {/* Workspace Section Navigation */}
        <div className="flex flex-col gap-1">
          <p
            className={cn(
              'text-muted-foreground px-2 text-xs font-semibold tracking-wider uppercase',
              collapsed && 'lg:hidden'
            )}
          >
            Workspace
          </p>
          {NAV_ITEMS.map((item) => {
            const Icon = item.icon;
            const active = activeView === item.view;
            return (
              <Link
                key={item.name}
                href={workspaceHref(item.view, currentTripId)}
                title={collapsed ? item.name : undefined}
                aria-label={item.name}
                aria-current={active ? 'page' : undefined}
                onClick={(event) => {
                  event.preventDefault();
                  onSelectView(item.view);
                }}
                className={cn(
                  'hover:bg-accent-soft hover:text-accent flex w-full items-center gap-3 rounded-xl px-3 py-2.5 text-sm font-medium transition-colors',
                  active ? 'bg-accent-soft text-accent' : 'text-foreground',
                  collapsed && 'lg:justify-center lg:px-0'
                )}
              >
                <Icon size={18} className="shrink-0" />
                <span
                  className={cn('whitespace-nowrap', collapsed && 'lg:hidden')}
                >
                  {item.name}
                </span>
              </Link>
            );
          })}
        </div>
      </div>

      {/* Footer: Settings & Account */}
      <div className="border-border shrink-0 space-y-1.5 border-t p-3">
        <button
          type="button"
          onClick={() => setSettingsOpen(true)}
          title={collapsed ? 'Settings' : undefined}
          aria-label="Settings"
          className={cn(
            'hover:bg-muted text-muted-foreground hover:text-foreground flex w-full items-center gap-3 rounded-xl px-3 py-2 text-sm font-medium transition-colors',
            collapsed && 'lg:justify-center lg:px-0'
          )}
        >
          <Settings size={17} className="shrink-0" />
          <span className={cn('whitespace-nowrap', collapsed && 'lg:hidden')}>
            Settings
          </span>
        </button>

        <button
          type="button"
          onClick={() => setAccountOpen(true)}
          title={collapsed ? 'Account' : undefined}
          aria-label="Account"
          className={cn(
            'hover:bg-muted flex w-full items-center gap-3 rounded-xl px-3 py-2 text-left transition-colors',
            collapsed && 'lg:justify-center lg:px-0'
          )}
        >
          {/* <div className="bg-secondary text-secondary-foreground flex size-7 shrink-0 items-center justify-center rounded-full">
            <User size={15} />
          </div> */}
          <Avatar>
            <AvatarFallback>
              {user?.name?.[0] || <User size={15} />}
            </AvatarFallback>
          </Avatar>

          <div
            className={cn('flex min-w-0 flex-col', collapsed && 'lg:hidden')}
          >
            <p className="truncate text-sm font-semibold whitespace-nowrap">
              {accountDisplayName}
            </p>
            <p className="text-muted-foreground truncate text-xs whitespace-nowrap">
              {accountSubtitle}
            </p>
          </div>
        </button>
      </div>

      {/* Settings Dialog */}
      <Dialog open={settingsOpen} onOpenChange={setSettingsOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Workspace Settings</DialogTitle>
            <DialogDescription>
              Customize your appearance and trip workspace preferences.
            </DialogDescription>
          </DialogHeader>
          <div className="space-y-4">
            <div className="space-y-2">
              <p className="text-xs font-semibold tracking-wider uppercase">
                Theme
              </p>
              <div className="grid grid-cols-3 gap-2">
                <Button
                  type="button"
                  variant={mounted && theme === 'light' ? 'default' : 'outline'}
                  size="sm"
                  onClick={() => setTheme('light')}
                >
                  <Sun size={14} />
                  Light
                </Button>
                <Button
                  type="button"
                  variant={mounted && theme === 'dark' ? 'default' : 'outline'}
                  size="sm"
                  onClick={() => setTheme('dark')}
                >
                  <Moon size={14} />
                  Dark
                </Button>
                <Button
                  type="button"
                  variant={
                    mounted && theme === 'system' ? 'default' : 'outline'
                  }
                  size="sm"
                  onClick={() => setTheme('system')}
                >
                  <Monitor size={14} />
                  System
                </Button>
              </div>
            </div>
            <div className="border-border space-y-2 border-t pt-3">
              <p className="text-xs font-semibold tracking-wider uppercase">
                AI Providers (BYOK)
              </p>
              <p className="text-muted-foreground text-xs">
                {isAuthenticated
                  ? 'Manage your own Groq and Tavily API keys for planning and research.'
                  : 'Sign in to configure personal Groq and Tavily API keys.'}
              </p>
              <Link
                href="/settings/providers"
                onClick={() => setSettingsOpen(false)}
                className="border-border hover:bg-muted inline-flex h-9 items-center gap-2 rounded-xl border px-3 text-sm font-medium transition-colors"
              >
                <KeyRound size={14} />
                AI Provider Settings
              </Link>
            </div>
          </div>
          <DialogFooter showCloseButton />
        </DialogContent>
      </Dialog>

      {/* Account Dialog */}
      <Dialog open={accountOpen} onOpenChange={setAccountOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Account &amp; Session</DialogTitle>
            <DialogDescription>
              {isAuthenticated
                ? 'Manage your PlanMyTravel account and active session.'
                : 'You are currently planning in guest mode. Sign in to save trips across devices.'}
            </DialogDescription>
          </DialogHeader>
          <div className="border-border bg-muted/40 space-y-1.5 rounded-xl border p-3.5 text-xs">
            {isAuthenticated ? (
              <>
                <div className="flex items-center justify-between gap-2">
                  <p className="text-sm font-semibold">{accountDisplayName}</p>
                  <Badge variant="secondary">Signed in</Badge>
                </div>
                {user?.email && (
                  <p className="text-muted-foreground">{user.email}</p>
                )}
                <p className="text-muted-foreground pt-1">
                  Your trips, research, attractions, itineraries, and budgets
                  are synced to your account.
                </p>
              </>
            ) : (
              <>
                <div className="flex items-center justify-between gap-2">
                  <p className="text-sm font-semibold">Guest Travel Session</p>
                  <Badge variant="outline">Guest</Badge>
                </div>
                <p className="text-muted-foreground pt-1">
                  Trips created in guest mode are stored for this browser. Sign
                  in or create an account to claim them permanently.
                </p>
              </>
            )}
          </div>
          <DialogFooter className="flex-row flex-wrap justify-between gap-2 sm:justify-between">
            <div className="flex items-center gap-2">
              <Link
                href="/my-trips"
                onClick={() => setAccountOpen(false)}
                className="border-border hover:bg-muted inline-flex h-9 items-center justify-center rounded-xl border px-3 text-sm font-medium"
              >
                Go to My Trips
              </Link>
              {isAuthenticated && (
                <Link
                  href="/settings/providers"
                  onClick={() => setAccountOpen(false)}
                  className="border-border hover:bg-muted inline-flex h-9 items-center justify-center gap-1.5 rounded-xl border px-3 text-sm font-medium"
                >
                  <KeyRound size={14} />
                  AI Keys
                </Link>
              )}
              {!isAuthenticated && (
                <Link
                  href="/login?next=%2Fmy-trips"
                  onClick={() => setAccountOpen(false)}
                  className="bg-primary text-primary-foreground hover:bg-primary/90 inline-flex h-9 items-center justify-center rounded-xl px-3 text-sm font-medium"
                >
                  Sign in
                </Link>
              )}
            </div>
            {onSignOut && (
              <Button
                type="button"
                variant="destructive"
                onClick={() => {
                  setAccountOpen(false);
                  onSignOut();
                }}
              >
                <LogOut size={14} />
                {isAuthenticated ? 'Sign out' : 'End guest session'}
              </Button>
            )}
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
