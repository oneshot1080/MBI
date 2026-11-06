import React from 'react';
import {
  LayoutDashboard,
  Terminal,
  AlertOctagon,
  Sliders,
  FileText,
  Settings,
  BookOpen,
  Radio,
  Layers,
  Users,
} from 'lucide-react';
import { useAuth } from '../lib/AuthContext';

export type ActiveTab =
  | 'overview'
  | 'operations'
  | 'incidents'
  | 'rules'
  | 'reports'
  | 'config'
  | 'profiles'
  | 'docs'
  | 'users';

interface SidebarProps {
  activeTab: ActiveTab;
  onSelectTab: (tab: ActiveTab) => void;
  unreadIncidentsCount?: number;
}

export const Sidebar: React.FC<SidebarProps> = ({
  activeTab,
  onSelectTab,
  unreadIncidentsCount = 0,
}) => {
  const { user } = useAuth();
  const navItems = [
    {
      id: 'overview' as ActiveTab,
      label: 'Tổng quan hệ thống',
      icon: LayoutDashboard,
    },
    {
      id: 'operations' as ActiveTab,
      label: 'Vận hành & Tác vụ',
      icon: Terminal,
    },
    {
      id: 'incidents' as ActiveTab,
      label: 'Incidents',
      icon: AlertOctagon,
      badge: unreadIncidentsCount > 0 ? unreadIncidentsCount : undefined,
    },
    {
      id: 'rules' as ActiveTab,
      label: 'Luật an toàn & Catalogs',
      icon: Sliders,
    },
    {
      id: 'reports' as ActiveTab,
      label: 'Khởi tạo Báo cáo AI',
      icon: FileText,
    },
    {
      id: 'config' as ActiveTab,
      label: 'Cấu hình Bundle',
      icon: Settings,
    },
    {
      id: 'profiles' as ActiveTab,
      label: 'Quản lý Profiles',
      icon: Layers,
    },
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
      id: 'docs' as ActiveTab,
      label: 'Tài liệu kiến trúc',
      icon: BookOpen,
    },
  ];

  return (
    <aside className="w-64 border-r border-slate-800 bg-slate-900/50 p-4 flex flex-col justify-between shrink-0 min-h-[calc(100vh-4rem)]">
      <div className="space-y-1">
        <div className="px-3 py-2 text-xs font-semibold uppercase tracking-wider text-slate-400">
          Điều hướng
        </div>
        {navItems.map((item) => {
          const Icon = item.icon;
          const isActive = activeTab === item.id;
          return (
            <button
              key={item.id}
              onClick={() => onSelectTab(item.id)}
              className={`w-full flex items-center justify-between px-3 py-2.5 rounded-lg text-sm font-medium transition group ${
                isActive
                  ? 'bg-sky-500/10 text-sky-400 border border-sky-500/20 shadow-sm shadow-sky-500/5'
                  : 'text-slate-300 hover:text-white hover:bg-slate-800/60'
              }`}
            >
              <div className="flex items-center space-x-3">
                <Icon
                  className={`w-4 h-4 transition ${
                    isActive
                      ? 'text-sky-400'
                      : 'text-slate-400 group-hover:text-slate-200'
                  }`}
                />
                <span>{item.label}</span>
              </div>
              {item.badge !== undefined && (
                <span className="px-1.5 py-0.5 text-xs font-semibold rounded-full bg-rose-500/20 text-rose-400 border border-rose-500/30">
                  {item.badge}
                </span>
              )}
            </button>
          );
        })}
      </div>

      <div className="mt-8 pt-4 border-t border-slate-800/80 px-3">
        <div className="flex items-center space-x-2 text-xs text-slate-400">
          <Radio className="w-3.5 h-3.5 text-emerald-400 animate-pulse" />
          <span>Backend: uvicorn (Starlette)</span>
        </div>
        <p className="text-[11px] text-slate-500 mt-1">
          Hệ quản trị đa kênh phân tán MBI
        </p>
      </div>
    </aside>
  );
};
