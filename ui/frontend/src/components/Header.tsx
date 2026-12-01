import React, { useEffect, useRef, useState } from 'react';
import { Shield, Bell, CheckCheck, RefreshCw, Layers, User as UserIcon, LogOut, Menu } from 'lucide-react';
import { PluginNotification, Profile } from '../types';
import { useAuth } from '../lib/AuthContext';

interface HeaderProps {
  profiles: Profile[];
  activeProfile: string;
  onSelectProfile: (id: string) => void;
  notifications: PluginNotification[];
  unreadNotificationsCount: number;
  onMarkNotificationRead: (notificationId: string) => void;
  onMarkAllNotificationsRead: () => void;
  onOpenNotificationTarget?: (notification: PluginNotification) => void;
  onRefresh: () => void;
  onOpenMobileMenu?: () => void;
  isRefreshing?: boolean;
}

const SEVERITY_DOT: Record<string, string> = {
  critical: 'bg-rose-500',
  high: 'bg-amber-400',
  warning: 'bg-yellow-400',
  info: 'bg-sky-400',
};

function formatNotificationTime(iso: string): string {
  try {
    return new Date(iso).toLocaleString('vi-VN', {
      hour: '2-digit',
      minute: '2-digit',
      day: '2-digit',
      month: '2-digit',
    });
  } catch {
    return iso;
  }
}

export const Header: React.FC<HeaderProps> = ({
  profiles,
  activeProfile,
  onSelectProfile,
  notifications,
  unreadNotificationsCount,
  onMarkNotificationRead,
  onMarkAllNotificationsRead,
  onOpenNotificationTarget,
  onRefresh,
  onOpenMobileMenu,
  isRefreshing = false,
}) => {
  const { user, logout } = useAuth();
  const [notifOpen, setNotifOpen] = useState(false);
  const [notifFilter, setNotifFilter] = useState<'all' | 'unread'>('all');
  const notifBoxRef = useRef<HTMLDivElement | null>(null);

  const canViewPluginNotifications = user?.role === 'admin' || user?.role === 'operator';

  useEffect(() => {
    if (!notifOpen) return;
    const handleClickOutside = (e: MouseEvent) => {
      if (notifBoxRef.current && !notifBoxRef.current.contains(e.target as Node)) {
        setNotifOpen(false);
      }
    };
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setNotifOpen(false);
    };
    document.addEventListener('mousedown', handleClickOutside);
    document.addEventListener('keydown', handleKeyDown);
    return () => {
      document.removeEventListener('mousedown', handleClickOutside);
      document.removeEventListener('keydown', handleKeyDown);
    };
  }, [notifOpen]);

  const visibleNotifications =
    notifFilter === 'unread' ? notifications.filter((n) => !n.is_read) : notifications;

  const getRoleBadge = (role: string) => {
    switch (role) {
      case 'admin':
        return 'bg-sky-500/15 text-sky-300 border-sky-500/30';
      case 'operator':
        return 'bg-emerald-500/10 text-emerald-300 border-emerald-500/30';
      default:
        return 'bg-slate-700/40 text-slate-300 border-slate-600/40';
    }
  };

  return (
    <header className="h-16 border-b border-slate-800 bg-slate-900/90 backdrop-blur px-4 md:px-6 flex items-center justify-between sticky top-0 z-30">
      <div className="flex items-center gap-3">
        {onOpenMobileMenu && (
          <button
            type="button"
            onClick={onOpenMobileMenu}
            aria-label="Mở menu điều hướng"
            className="lg:hidden p-2 rounded-lg bg-slate-800/70 border border-slate-700/70 text-slate-300 hover:text-white hover:bg-slate-800 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-500 transition"
          >
            <Menu className="w-5 h-5" />
          </button>
        )}

        <div className="flex items-center space-x-3">
          <div className="p-2 bg-sky-600 rounded-lg text-white">
            <Shield className="w-5 h-5" />
          </div>
          <div>
            <div className="flex items-center space-x-2">
              <span className="font-bold text-lg tracking-wide text-white">MBI</span>
              <span className="text-xs px-2 py-0.5 rounded-full font-semibold uppercase tracking-wider bg-sky-500/10 text-sky-400 border border-sky-500/20">
                v1.0.0
              </span>
            </div>
            <p className="text-xs text-slate-400 hidden sm:block">Multi-Channel Intelligence Platform</p>
          </div>
        </div>
      </div>

      <div className="flex items-center space-x-2.5 md:space-x-3">
        {/* Profile Switcher */}
        <div className="flex items-center space-x-2 bg-slate-800/80 border border-slate-700 rounded-lg px-2.5 md:px-3 py-1.5">
          <Layers className="w-4 h-4 text-sky-400 shrink-0" />
          <label htmlFor="mbi-profile-select" className="text-xs text-slate-300 font-medium hidden md:inline">
            Profile:
          </label>
          <select
            id="mbi-profile-select"
            value={activeProfile}
            onChange={(e) => onSelectProfile(e.target.value)}
            className="bg-transparent text-xs md:text-sm font-semibold text-slate-100 focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-500 rounded cursor-pointer pr-1 max-w-[140px] md:max-w-none"
          >
            {profiles.map((p) => (
              <option key={p.id} value={p.id} className="bg-slate-900 text-slate-200">
                {p.name} ({p.id.toUpperCase()})
              </option>
            ))}
          </select>
        </div>

        {/* Plugin Notifications Bell */}
        {canViewPluginNotifications && (
          <div className="relative" ref={notifBoxRef}>
            <button
              type="button"
              onClick={() => setNotifOpen((prev) => !prev)}
              aria-label="Thông báo từ Plugin"
              title="Thông báo từ Plugin"
              className="relative flex items-center space-x-1.5 px-2.5 md:px-3 py-1.5 rounded-lg bg-slate-800/70 border border-slate-700 text-slate-300 hover:text-white hover:bg-slate-800 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-500 transition"
            >
              <Bell className={`w-4 h-4 ${unreadNotificationsCount > 0 ? 'text-amber-300' : ''}`} />
              <span className="text-xs font-medium hidden sm:inline">Thông báo</span>
              {unreadNotificationsCount > 0 && (
                <span className="ml-0.5 px-1.5 py-0.5 min-w-[18px] text-center text-[10px] font-bold rounded-full bg-rose-500 text-white leading-none tabular-nums">
                  {unreadNotificationsCount > 99 ? '99+' : unreadNotificationsCount}
                </span>
              )}
            </button>

            {notifOpen && (
              <div className="absolute right-0 mt-2 w-80 sm:w-96 rounded-xl border border-slate-700/80 bg-slate-900 shadow-2xl z-50 overflow-hidden">
                <div className="px-3.5 py-2.5 border-b border-slate-800 flex items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <span className="text-xs font-bold text-white uppercase tracking-wide">
                      Thông báo Plugin
                    </span>
                    <div className="flex items-center rounded-md bg-slate-950 p-0.5 border border-slate-800 text-[11px]">
                      <button
                        type="button"
                        onClick={() => setNotifFilter('all')}
                        className={`px-2 py-0.5 rounded transition ${
                          notifFilter === 'all' ? 'bg-slate-800 text-white font-semibold' : 'text-slate-400 hover:text-slate-200'
                        }`}
                      >
                        Tất cả
                      </button>
                      <button
                        type="button"
                        onClick={() => setNotifFilter('unread')}
                        className={`px-2 py-0.5 rounded transition ${
                          notifFilter === 'unread' ? 'bg-slate-800 text-white font-semibold' : 'text-slate-400 hover:text-slate-200'
                        }`}
                      >
                        Chưa đọc ({unreadNotificationsCount})
                      </button>
                    </div>
                  </div>
                  {unreadNotificationsCount > 0 && (
                    <button
                      type="button"
                      onClick={onMarkAllNotificationsRead}
                      className="inline-flex items-center gap-1 text-[11px] font-medium text-sky-400 hover:text-sky-300 transition"
                    >
                      <CheckCheck className="w-3.5 h-3.5" />
                      <span>Đọc tất cả</span>
                    </button>
                  )}
                </div>

                <div className="max-h-96 overflow-y-auto divide-y divide-slate-800/80">
                  {visibleNotifications.length === 0 ? (
                    <div className="px-4 py-8 text-center text-xs text-slate-400">
                      {notifFilter === 'unread'
                        ? 'Không có thông báo chưa đọc.'
                        : 'Chưa có thông báo nào từ các plugin.'}
                    </div>
                  ) : (
                    visibleNotifications.map((item) => (
                      <button
                        key={item.notification_id}
                        type="button"
                        onClick={() => {
                          if (!item.is_read) onMarkNotificationRead(item.notification_id);
                          setNotifOpen(false);
                          onOpenNotificationTarget?.(item);
                        }}
                        className={`w-full text-left px-3.5 py-2.5 hover:bg-slate-800/70 transition flex items-start gap-2.5 ${
                          item.is_read ? 'opacity-75' : 'bg-sky-500/5'
                        }`}
                      >
                        <span
                          className={`mt-1.5 w-2 h-2 rounded-full shrink-0 ${
                            SEVERITY_DOT[item.severity] || 'bg-sky-400'
                          }`}
                        />
                        <div className="min-w-0 flex-1 space-y-1">
                          <div className="flex items-center justify-between gap-2">
                            <span className="text-[10px] font-semibold uppercase tracking-wide px-1.5 py-0.5 rounded bg-slate-800 text-sky-300 border border-slate-700 truncate max-w-[160px]">
                              {item.plugin_name || item.plugin_id}
                            </span>
                            <span className="text-[10px] text-slate-400 shrink-0">
                              {formatNotificationTime(item.created_at)}
                            </span>
                          </div>
                          <p className={`text-xs leading-snug ${item.is_read ? 'text-slate-300 font-medium' : 'text-white font-semibold'}`}>
                            {item.title}
                          </p>
                          {item.message && (
                            <p className="text-[11px] text-slate-400 line-clamp-2">
                              {item.message}
                            </p>
                          )}
                        </div>
                        {!item.is_read && (
                          <span className="mt-1.5 w-2 h-2 rounded-full bg-sky-400 shrink-0" aria-label="Chưa đọc" />
                        )}
                      </button>
                    ))
                  )}
                </div>
              </div>
            )}
          </div>
        )}

        {/* Global Refresh Button */}
        <button
          type="button"
          onClick={onRefresh}
          disabled={isRefreshing}
          aria-label="Làm mới dữ liệu"
          className="p-2 rounded-lg bg-slate-800/70 border border-slate-700 text-slate-300 hover:text-white hover:bg-slate-800 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-500 transition"
          title="Làm mới dữ liệu"
        >
          <RefreshCw className={`w-4 h-4 ${isRefreshing ? 'animate-spin text-sky-400' : ''}`} />
        </button>

        {/* User Pill & Logout */}
        {user && (
          <div className="flex items-center space-x-2 pl-2 border-l border-slate-800">
            <div className="hidden sm:flex items-center space-x-2 bg-slate-800/60 border border-slate-700/70 rounded-lg px-2.5 py-1.5">
              <div className="w-5 h-5 rounded-full bg-slate-700 flex items-center justify-center text-slate-200">
                <UserIcon className="w-3 h-3" />
              </div>
              <span className="text-xs font-medium text-slate-200">{user.username}</span>
              <span className={`text-[10px] font-bold uppercase px-1.5 py-0.5 rounded border ${getRoleBadge(user.role)}`}>
                {user.role}
              </span>
            </div>
            <button
              type="button"
              onClick={() => logout()}
              aria-label="Đăng xuất"
              className="p-2 rounded-lg bg-slate-800/70 border border-slate-700 text-slate-300 hover:text-rose-300 hover:bg-rose-500/10 hover:border-rose-500/30 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-rose-500 transition"
              title="Đăng xuất"
            >
              <LogOut className="w-4 h-4" />
            </button>
          </div>
        )}
      </div>
    </header>
  );
};
