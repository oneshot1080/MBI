import React, { useEffect } from 'react';
import {
  LayoutDashboard,
  Terminal,
  AlertOctagon,
  ClipboardList,
  Sliders,
  FileText,
  Settings,
  BookOpen,
  Layers,
  Users,
  Send,
  Plug,
  X,
  CheckCircle2,
} from 'lucide-react';
import { useAuth } from '../lib/AuthContext';

export type ActiveTab =
  | 'overview'
  | 'operations'
  | 'sent-messages'
  | 'incidents'
  | 'review'
  | 'rules'
  | 'reports'
  | 'config'
  | 'profiles'
  | 'plugins'
  | 'docs'
  | 'users';

interface SidebarProps {
  activeTab: ActiveTab;
  onSelectTab: (tab: ActiveTab) => void;
  unreadIncidentsCount?: number;
  reviewQueueCount?: number;
  isMobileOpen?: boolean;
  onCloseMobile?: () => void;
}

interface NavGroup {
  title: string;
  items: {
    id: ActiveTab;
    label: string;
    icon: React.FC<{ className?: string }>;
    badge?: number;
    badgeTone?: 'rose' | 'amber';
  }[];
}

export const Sidebar: React.FC<SidebarProps> = ({
  activeTab,
  onSelectTab,
  unreadIncidentsCount = 0,
  reviewQueueCount = 0,
  isMobileOpen = false,
  onCloseMobile,
}) => {
  const { user } = useAuth();

  useEffect(() => {
    if (!isMobileOpen || !onCloseMobile) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onCloseMobile();
    };
    document.addEventListener('keydown', onKeyDown);
    return () => document.removeEventListener('keydown', onKeyDown);
  }, [isMobileOpen, onCloseMobile]);

  const groups: NavGroup[] = [
    {
      title: 'Giám sát & Phân tích',
      items: [
        {
          id: 'overview',
          label: 'Tổng quan',
          icon: LayoutDashboard,
        },
        {
          id: 'incidents',
          label: 'Sự cố',
          icon: AlertOctagon,
          badge: unreadIncidentsCount > 0 ? unreadIncidentsCount : undefined,
          badgeTone: 'rose',
        },
        {
          id: 'review',
          label: 'Rà soát',
          icon: ClipboardList,
          badge: reviewQueueCount > 0 ? reviewQueueCount : undefined,
          badgeTone: 'amber',
        },
        {
          id: 'reports',
          label: 'Khởi tạo Báo cáo',
          icon: FileText,
        },
      ],
    },
    {
      title: 'Vận hành & Quy tắc',
      items: [
        {
          id: 'operations',
          label: 'Vận hành & Tác vụ',
          icon: Terminal,
        },
        {
          id: 'sent-messages',
          label: 'Tin đã gửi Telegram',
          icon: Send,
        },
        {
          id: 'rules',
          label: 'Luật & Danh mục',
          icon: Sliders,
        },
        {
          id: 'config',
          label: 'Cấu hình Bundle',
          icon: Settings,
        },
      ],
    },
    {
      title: 'Hệ thống',
      items: [
        {
          id: 'profiles',
          label: 'Kênh & Profiles',
          icon: Layers,
        },
        ...(user?.role === 'admin' || user?.role === 'operator'
          ? [
              {
                id: 'plugins' as ActiveTab,
                label: 'Plugins & Tích hợp',
                icon: Plug,
              },
            ]
          : []),
        ...(user?.role === 'admin'
          ? [
              {
                id: 'users' as ActiveTab,
                label: 'Quản trị Người dùng',
                icon: Users,
              },
            ]
          : []),
        {
          id: 'docs',
          label: 'Tài liệu hướng dẫn',
          icon: BookOpen,
        },
      ],
    },
  ];

  const handleSelect = (tab: ActiveTab) => {
    onSelectTab(tab);
    onCloseMobile?.();
  };

  const navContent = (
    <div className="flex flex-col justify-between h-full">
      <nav aria-label="Điều hướng chính" className="space-y-5">
        {groups.map((group) => (
          <div key={group.title} className="space-y-1">
            <div className="px-3 py-1 text-[11px] font-semibold uppercase tracking-wider text-slate-400">
              {group.title}
            </div>
            {group.items.map((item) => {
              const Icon = item.icon;
              const isActive = activeTab === item.id;
              return (
                <button
                  type="button"
                  key={item.id}
                  onClick={() => handleSelect(item.id)}
                  aria-current={isActive ? 'page' : undefined}
                  className={`w-full flex items-center justify-between px-3 py-2.5 rounded-lg text-sm font-medium transition group focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-500 ${
                    isActive
                      ? 'bg-sky-500/15 text-sky-300 border border-sky-500/30'
                      : 'text-slate-300 hover:text-white hover:bg-slate-800/70 border border-transparent'
                  }`}
                >
                  <div className="flex items-center space-x-3 min-w-0">
                    <Icon
                      className={`w-4 h-4 shrink-0 transition ${
                        isActive ? 'text-sky-400' : 'text-slate-400 group-hover:text-slate-200'
                      }`}
                    />
                    <span className="truncate">{item.label}</span>
                  </div>
                  {item.badge !== undefined && (
                    <span
                      className={`px-1.5 py-0.5 text-xs font-semibold rounded-full border tabular-nums ${
                        item.badgeTone === 'amber'
                          ? 'bg-amber-500/15 text-amber-300 border-amber-500/30'
                          : 'bg-rose-500/15 text-rose-300 border-rose-500/30'
                      }`}
                    >
                      {item.badge}
                    </span>
                  )}
                </button>
              );
            })}
          </div>
        ))}
      </nav>

      <div className="mt-8 pt-4 border-t border-slate-800 px-3">
        <div className="flex items-center space-x-2 text-xs text-slate-300">
          <CheckCircle2 className="w-3.5 h-3.5 text-emerald-400 shrink-0" />
          <span>Hệ thống MBI sẵn sàng</span>
        </div>
        <p className="text-xs text-slate-400 mt-1">
          Điều hành tình báo đa kênh
        </p>
      </div>
    </div>
  );

  return (
    <>
      <aside className="hidden lg:flex w-64 border-r border-slate-800 bg-slate-900/60 p-4 flex-col shrink-0 min-h-[calc(100vh-4rem)]">
        {navContent}
      </aside>

      {isMobileOpen && (
        <div
          className="fixed inset-0 z-40 lg:hidden bg-slate-950/80 backdrop-blur-sm flex"
          onMouseDown={(e) => {
            if (e.target === e.currentTarget) onCloseMobile?.();
          }}
        >
          <aside className="w-72 max-w-[85vw] bg-slate-900 border-r border-slate-800 p-4 flex flex-col h-full overflow-y-auto shadow-2xl">
            <div className="flex items-center justify-between pb-3 mb-3 border-b border-slate-800">
              <span className="text-sm font-bold text-white">MBI Điều hướng</span>
              <button
                type="button"
                onClick={onCloseMobile}
                aria-label="Đóng menu"
                className="p-1.5 rounded-lg text-slate-400 hover:text-white hover:bg-slate-800 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-500"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
            {navContent}
          </aside>
        </div>
      )}
    </>
  );
};
