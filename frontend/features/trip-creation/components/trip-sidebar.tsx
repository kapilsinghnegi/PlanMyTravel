'use client';

import Link from 'next/link';
import {
  Calendar,
  Compass,
  Layout,
  MapPin,
  PanelLeftClose,
  PanelLeftOpen,
  Plus,
  Save,
  Search,
  User,
  Wallet,
} from 'lucide-react';
import { Button } from '@/components/ui/button';
import { cn } from '@/lib/utils';
import {
  workspaceHref,
  type WorkspaceView,
} from '@/features/trip-creation/types';

interface TripSidebarProps {
  collapsed: boolean;
  setCollapsed: (collapsed: boolean) => void;
  activeView: WorkspaceView;
  onSelectView: (view: WorkspaceView) => void;
}

export function TripSidebar({
  collapsed,
  setCollapsed,
  activeView,
  onSelectView,
}: TripSidebarProps) {
  const NAV_ITEMS: Array<{
    name: string;
    view: WorkspaceView;
    icon: typeof Layout;
  }> = [
    { name: 'Overview', view: 'overview', icon: Layout },
    { name: 'Research', view: 'research', icon: Search },
    { name: 'Attractions', view: 'attractions', icon: MapPin },
    { name: 'Itinerary', view: 'itinerary', icon: Calendar },
    { name: 'Budget', view: 'budget', icon: Wallet },
  ];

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
            href="/"
            aria-label="PlanMyTravel home"
            className={cn(
              'bg-primary flex size-9 shrink-0 items-center justify-center rounded-xl text-white',
              collapsed && 'group-hover:w-0'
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
              href="/"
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
        {/* New Trip */}
        <Button
          type="button"
          variant="outline"
          className={cn('w-full', collapsed && 'lg:justify-center lg:px-0')}
          disabled
        >
          <Plus size={17} className="shrink-0" />
          <span className={cn(collapsed && 'lg:hidden')}>New trip</span>{' '}
        </Button>

        {/* Navigation */}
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
                href={workspaceHref(item.view)}
                title={collapsed ? item.name : undefined}
                aria-label={item.name}
                aria-current={active ? 'page' : undefined}
                onClick={(event) => {
                  event.preventDefault();
                  onSelectView(item.view);
                }}
                className={cn(
                  'hover:bg-accent-soft hover:text-accent flex w-full items-center gap-3 rounded-xl px-3 py-2.5 text-sm font-medium transition-colors',
                  active
                    ? 'bg-accent-soft text-accent'
                    : 'text-foreground',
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

        {/* Saved Trips */}
        <div className="flex flex-col gap-1">
          <p
            className={cn(
              'text-muted-foreground px-2 text-xs font-semibold tracking-wider uppercase',
              collapsed && 'lg:hidden'
            )}
          >
            Saved trips
          </p>
          <div
            className={cn(
              'border-border bg-muted/50 flex flex-col items-center justify-center rounded-xl border border-dashed p-4 text-center',
              collapsed && 'lg:border-transparent lg:bg-transparent lg:p-2'
            )}
            title={collapsed ? 'No saved trips yet' : undefined}
          >
            <Save size={19} className="text-muted-foreground" />{' '}
            <p
              className={cn(
                'text-muted-foreground mt-2 text-xs',
                collapsed && 'lg:hidden'
              )}
            >
              No saved trips yet
            </p>
          </div>
        </div>
      </div>

      {/* User Profile */}
      <div className="border-border shrink-0 border-t p-4">
        <div
          className={cn(
            'flex items-center gap-3',
            collapsed && 'lg:justify-center'
          )}
        >
          <div className="bg-secondary text-secondary-foreground flex size-8 shrink-0 items-center justify-center rounded-full">
            <User size={16} />
          </div>

          <div
            className={cn('flex min-w-0 flex-col', collapsed && 'lg:hidden')}
          >
            <p className="text-sm font-semibold whitespace-nowrap">
              Guest user
            </p>
            <p className="text-muted-foreground text-xs whitespace-nowrap">
              Session-only plan
            </p>
          </div>
        </div>
      </div>
    </div>
  );
}
