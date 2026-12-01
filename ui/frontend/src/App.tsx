import React, { Suspense, useEffect, useState, useCallback, useRef } from 'react';
import { AuthProvider, useAuth } from './lib/AuthContext';
import { ToastProvider, useToast } from './lib/ToastContext';
import { LoginPage } from './pages/LoginPage';
import { AlertCircle, Loader2, RefreshCw } from 'lucide-react';
import { Header } from './components/Header';
import { Sidebar, ActiveTab } from './components/Sidebar';
import { JobModal } from './components/JobModal';
import { ConfirmModal } from './components/ConfirmModal';
import { OverviewPage } from './pages/OverviewPage';
import { IncidentsPage } from './pages/IncidentsPage';
import { ReviewPage } from './pages/ReviewPage';

const OperationsPage = React.lazy(() =>
  import('./pages/OperationsPage').then((m) => ({ default: m.OperationsPage }))
);
const SentMessagesPage = React.lazy(() =>
  import('./pages/SentMessagesPage').then((m) => ({ default: m.SentMessagesPage }))
);
const RulesPage = React.lazy(() =>
  import('./pages/RulesPage').then((m) => ({ default: m.RulesPage }))
);
const ReportGeneratorPage = React.lazy(() =>
  import('./pages/ReportGeneratorPage').then((m) => ({ default: m.ReportGeneratorPage }))
);
const ConfigPage = React.lazy(() =>
  import('./pages/ConfigPage').then((m) => ({ default: m.ConfigPage }))
);
const DocsPage = React.lazy(() =>
  import('./pages/DocsPage').then((m) => ({ default: m.DocsPage }))
);
const UsersAdminPage = React.lazy(() =>
  import('./pages/UsersAdminPage').then((m) => ({ default: m.UsersAdminPage }))
);
const ProfilesPage = React.lazy(() =>
  import('./pages/ProfilesPage').then((m) => ({ default: m.ProfilesPage }))
);
const PluginsPage = React.lazy(() =>
  import('./pages/PluginsPage').then((m) => ({ default: m.PluginsPage }))
);
import {
  IncidentPage,
  IncidentQuery,
  JobRecord,
  OperationSpec,
  PluginNotification,
  Profile,
  RulesData,
  ScheduledOperation,
  TelemetryData,
} from './types';
import { api } from './api';

const VALID_TABS: readonly ActiveTab[] = [
  'overview',
  'operations',
  'sent-messages',
  'incidents',
  'review',
  'rules',
  'reports',
  'config',
  'profiles',
  'plugins',
  'docs',
  'users',
];

function readUrlNavigation(): { tab: ActiveTab; profile: string } {
  const params = new URLSearchParams(window.location.search);
  const rawTab = params.get('tab') as ActiveTab | null;
  let tab: ActiveTab = rawTab && VALID_TABS.includes(rawTab) ? rawTab : 'overview';
  // Backwards compatibility for legacy ?tab=incidents&view=review bookmarks
  if (tab === 'incidents' && params.get('view') === 'review') {
    tab = 'review';
  }
  const profile = params.get('profile')?.trim() || 'mti';
  return { tab, profile };
}

const DashboardApp: React.FC = () => {
  const { user } = useAuth();
  const toast = useToast();
  const initialNav = useRef(readUrlNavigation()).current;

  const [activeTab, setActiveTab] = useState<ActiveTab>(initialNav.tab);
  const [profiles, setProfiles] = useState<Profile[]>([]);
  const [activeProfile, setActiveProfile] = useState<string>(initialNav.profile);
  const [telemetry, setTelemetry] = useState<TelemetryData | null>(null);
  const [specs, setSpecs] = useState<OperationSpec[]>([]);
  const [jobs, setJobs] = useState<JobRecord[]>([]);
  const [scheduledOperations, setScheduledOperations] = useState<ScheduledOperation[]>([]);
  const [incidentPage, setIncidentPage] = useState<IncidentPage>({ incidents: [], total: 0, next_cursor: null });
  const [rulesData, setRulesData] = useState<RulesData | null>(null);
  const [reviewQueueCount, setReviewQueueCount] = useState<number>(0);

  const [isRefreshing, setIsRefreshing] = useState(false);
  const [isInitialLoading, setIsInitialLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [isMobileSidebarOpen, setIsMobileSidebarOpen] = useState(false);
  const [activeJobIdModal, setActiveJobIdModal] = useState<string | null>(null);
  const [isJobModalOpen, setIsJobModalOpen] = useState(false);
  const [pluginNotifications, setPluginNotifications] = useState<PluginNotification[]>([]);
  const [unreadNotificationsCount, setUnreadNotificationsCount] = useState(0);

  // Unsaved-changes guard shared across editors
  const [dirtyReason, setDirtyReason] = useState<string | null>(null);
  const [pendingNavAction, setPendingNavAction] = useState<{
    label: string;
    apply: () => void;
  } | null>(null);

  const handleDirtyChange = useCallback((isDirty: boolean, label?: string) => {
    setDirtyReason(isDirty ? label || 'nội dung đang chỉnh sửa' : null);
  }, []);

  useEffect(() => {
    if (!dirtyReason) return;
    const onBeforeUnload = (e: BeforeUnloadEvent) => {
      e.preventDefault();
      e.returnValue = '';
    };
    window.addEventListener('beforeunload', onBeforeUnload);
    return () => window.removeEventListener('beforeunload', onBeforeUnload);
  }, [dirtyReason]);

  // Keep URL synchronized with current tab/profile
  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    params.set('tab', activeTab);
    params.set('profile', activeProfile);
    params.delete('view');
    const nextUrl = `${window.location.pathname}?${params.toString()}`;
    window.history.replaceState(null, '', nextUrl);
  }, [activeTab, activeProfile]);

  const guardedNavigate = useCallback(
    (label: string, action: () => void) => {
      if (dirtyReason) {
        setPendingNavAction({ label, apply: action });
      } else {
        action();
      }
    },
    [dirtyReason]
  );

  const handleSelectTab = useCallback(
    (tab: ActiveTab) => {
      if (tab === activeTab) return;
      guardedNavigate(`chuyển sang mục "${tab}"`, () => {
        setDirtyReason(null);
        setActiveTab(tab);
      });
    },
    [activeTab, guardedNavigate]
  );

  const handleSelectProfile = useCallback(
    (profileId: string) => {
      if (profileId === activeProfile) return;
      guardedNavigate(`chuyển sang profile "${profileId.toUpperCase()}"`, () => {
        setDirtyReason(null);
        setActiveProfile(profileId);
      });
    },
    [activeProfile, guardedNavigate]
  );

  // Load available profiles once (and when profiles are created/deleted)
  const loadProfiles = useCallback(async () => {
    try {
      const profilesList = await api.getProfiles();
      setProfiles(profilesList);
    } catch (err: any) {
      const msg = err?.message || 'Không thể tải danh sách profiles MBI.';
      setLoadError(msg);
      toast.error(msg, 'Lỗi kết nối dữ liệu');
    }
  }, [toast]);

  // Unified core telemetry + incident feed for active profile (zero duplicate API calls)
  const loadProfileCoreData = useCallback(async () => {
    try {
      setIsRefreshing(true);
      setLoadError(null);
      const [telData, incCards, rq] = await Promise.all([
        api.getTelemetry(activeProfile),
        api.getIncidents(activeProfile, { sort: 'latest' }),
        api.incidentWorkflow<{ total: number }>(activeProfile, 'review?limit=1&hours=72').catch(() => ({ total: 0 })),
      ]);
      setTelemetry(telData);
      setIncidentPage(incCards);
      setReviewQueueCount(Number((rq as any)?.total || 0));
    } catch (err: any) {
      const msg = err?.message || 'Không thể tải dữ liệu cho profile hiện tại.';
      setLoadError(msg);
    } finally {
      setIsRefreshing(false);
      setIsInitialLoading(false);
    }
  }, [activeProfile]);

  // Lazy-load Operations specs & job history only when viewing Operations tab or Job Modal
  const loadOperationsData = useCallback(async () => {
    try {
      const [opSpecs, profJobs, scheduled] = await Promise.all([
        specs.length > 0 ? Promise.resolve(specs) : api.getOperationSpecs(),
        api.getJobs(activeProfile, 50),
        api.getScheduledOperations(activeProfile),
      ]);
      setSpecs(opSpecs);
      setJobs(profJobs);
      setScheduledOperations(scheduled);
    } catch {
      // non-fatal for background lazy fetch
    }
  }, [activeProfile, specs]);

  // Lazy-load Rules only when viewing Rules tab
  const loadRulesData = useCallback(async () => {
    try {
      const rData = await api.getRules(activeProfile);
      setRulesData(rData);
    } catch {
      setRulesData(null);
    }
  }, [activeProfile]);

  // Load plugin notifications (for admin and assigned operators)
  const loadPluginNotifications = useCallback(async () => {
    if (user?.role !== 'admin' && user?.role !== 'operator') {
      setPluginNotifications([]);
      setUnreadNotificationsCount(0);
      return;
    }
    try {
      const res = await api.listPluginNotifications({ limit: 50 });
      setPluginNotifications(res.notifications || []);
      setUnreadNotificationsCount(Number(res.unread_count || 0));
    } catch {
      // non-fatal for background poll
    }
  }, [user?.role]);

  const handleMarkNotificationRead = useCallback(async (notificationId: string) => {
    setPluginNotifications((prev) =>
      prev.map((n) => (n.notification_id === notificationId ? { ...n, is_read: true } : n))
    );
    setUnreadNotificationsCount((c) => Math.max(0, c - 1));
    try {
      await api.markPluginNotificationRead(notificationId);
      await loadPluginNotifications();
    } catch {
      // ignore transient error
    }
  }, [loadPluginNotifications]);

  const handleMarkAllNotificationsRead = useCallback(async () => {
    setPluginNotifications((prev) => prev.map((n) => ({ ...n, is_read: true })));
    setUnreadNotificationsCount(0);
    try {
      await api.markAllPluginNotificationsRead();
      await loadPluginNotifications();
    } catch {
      // ignore transient error
    }
  }, [loadPluginNotifications]);

  const refreshActiveView = useCallback(() => {
    void loadProfiles();
    void loadProfileCoreData();
    void loadPluginNotifications();
    if (activeTab === 'operations' || isJobModalOpen) {
      void loadOperationsData();
    }
    if (activeTab === 'rules') {
      void loadRulesData();
    }
  }, [activeTab, isJobModalOpen, loadProfiles, loadProfileCoreData, loadPluginNotifications, loadOperationsData, loadRulesData]);

  useEffect(() => {
    void loadProfiles();
  }, [loadProfiles]);

  useEffect(() => {
    void loadProfileCoreData();
  }, [loadProfileCoreData]);

  useEffect(() => {
    if (user?.role !== 'admin' && user?.role !== 'operator') return;
    void loadPluginNotifications();
    const timer = window.setInterval(() => {
      void loadPluginNotifications();
    }, 30000);
    const onFocus = () => void loadPluginNotifications();
    window.addEventListener('focus', onFocus);
    return () => {
      window.clearInterval(timer);
      window.removeEventListener('focus', onFocus);
    };
  }, [user?.role, loadPluginNotifications]);

  useEffect(() => {
    if (activeTab === 'operations' || isJobModalOpen) {
      void loadOperationsData();
    }
  }, [activeTab, isJobModalOpen, activeProfile, loadOperationsData]);

  useEffect(() => {
    if (activeTab === 'rules') {
      void loadRulesData();
    }
  }, [activeTab, activeProfile, loadRulesData]);

  // Periodic polling for running jobs without resetting timer on every tick
  const hasRunningJobs = jobs.some((j) => j.status === 'running' || j.status === 'pending');
  useEffect(() => {
    if (!hasRunningJobs) return;
    const interval = window.setInterval(async () => {
      try {
        const updatedJobs = await api.getJobs(activeProfile, 100);
        setJobs(updatedJobs);
      } catch {
        // ignore transient poll errors
      }
    }, 2500);

    return () => window.clearInterval(interval);
  }, [hasRunningJobs, activeProfile]);

  const handleRunOperation = async (key: string, confirmed: boolean) => {
    const job = await api.runOperation(key, activeProfile, confirmed);
    setActiveJobIdModal(job.id);
    setIsJobModalOpen(true);
    const updated = await api.getJobs(activeProfile, 100);
    setJobs(updated);
  };

  const [isIncidentsLoading, setIsIncidentsLoading] = useState(false);

  const handleLoadIncidents = async (query: IncidentQuery) => {
    setIsIncidentsLoading(true);
    try {
      setIncidentPage(await api.getIncidents(activeProfile, query));
    } catch (err: any) {
      toast.error(err?.message || 'Không thể tải danh sách sự cố.');
    } finally {
      setIsIncidentsLoading(false);
    }
  };

  const currentProfileObj = profiles.find((p) => p.id === activeProfile) || null;
  const runningJobsCount = jobs.filter(
    (j) => j.status === 'running' || j.status === 'pending'
  ).length;

  return (
    <div className="min-h-screen bg-slate-950 text-slate-100 flex flex-col font-sans selection:bg-sky-600/30 selection:text-sky-100">
      <Header
        profiles={profiles}
        activeProfile={activeProfile}
        onSelectProfile={handleSelectProfile}
        notifications={pluginNotifications}
        unreadNotificationsCount={unreadNotificationsCount}
        onMarkNotificationRead={handleMarkNotificationRead}
        onMarkAllNotificationsRead={handleMarkAllNotificationsRead}
        onOpenNotificationTarget={(notif) => {
          if (notif.review_status === 'pending' && activeTab !== 'plugins') {
            handleSelectTab('plugins');
          }
        }}
        onRefresh={refreshActiveView}
        onOpenMobileMenu={() => setIsMobileSidebarOpen(true)}
        isRefreshing={isRefreshing}
      />

      <div className="flex-1 flex overflow-hidden">
        <Sidebar
          activeTab={activeTab}
          onSelectTab={(tab) => handleSelectTab(tab)}
          unreadIncidentsCount={incidentPage.total}
          reviewQueueCount={reviewQueueCount}
          isMobileOpen={isMobileSidebarOpen}
          onCloseMobile={() => setIsMobileSidebarOpen(false)}
        />

        <main className="flex-1 p-4 sm:p-6 md:p-8 overflow-y-auto max-h-[calc(100vh-4rem)]">
          {loadError && (
            <div
              role="alert"
              className="mb-6 p-4 bg-rose-500/10 border border-rose-500/30 rounded-xl flex flex-wrap items-center justify-between gap-3 text-rose-200 text-sm"
            >
              <div className="flex items-center gap-2.5">
                <AlertCircle className="w-5 h-5 text-rose-400 shrink-0" />
                <span>{loadError}</span>
              </div>
              <button
                type="button"
                onClick={refreshActiveView}
                className="px-3 py-1.5 rounded-lg bg-rose-600 hover:bg-rose-500 text-white text-xs font-semibold flex items-center gap-1.5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-rose-400 transition"
              >
                <RefreshCw className="w-3.5 h-3.5" />
                <span>Thử lại</span>
              </button>
            </div>
          )}

          <Suspense
            fallback={
              <div className="flex items-center justify-center py-20 text-slate-400 text-xs gap-2">
                <Loader2 className="w-4 h-4 animate-spin text-sky-400" />
                <span>Đang tải giao diện...</span>
              </div>
            }
          >
            {activeTab === 'overview' && (
              <OverviewPage
                telemetry={telemetry}
                profile={currentProfileObj}
                profiles={profiles}
                isLoading={isInitialLoading && !telemetry}
                onSelectProfile={handleSelectProfile}
                onNavigate={(tab) => handleSelectTab(tab)}
                onTriggerQuickOp={(key) => handleRunOperation(key, false)}
              />
            )}

            {activeTab === 'operations' && (
              <OperationsPage
                specs={specs}
                jobs={jobs}
                scheduled={scheduledOperations}
                activeProfile={activeProfile}
                timezone={currentProfileObj?.timezone}
                onRunOperation={handleRunOperation}
                onViewJobLogs={(id) => {
                  setActiveJobIdModal(id);
                  setIsJobModalOpen(true);
                }}
                onNavigateReview={() => handleSelectTab('review')}
                isRunningAny={runningJobsCount > 0}
              />
            )}

            {activeTab === 'sent-messages' && (
              <SentMessagesPage
                activeProfile={activeProfile}
                timezone={currentProfileObj?.timezone}
              />
            )}

            {activeTab === 'incidents' && (
              <IncidentsPage
                page={incidentPage}
                activeProfile={activeProfile}
                timezone={currentProfileObj?.timezone}
                onLoad={handleLoadIncidents}
                isLoading={isIncidentsLoading}
              />
            )}

            {activeTab === 'review' && (
              <ReviewPage
                activeProfile={activeProfile}
                onQueueCountChange={setReviewQueueCount}
                onChanged={loadProfileCoreData}
                onNavigateIncidents={() => handleSelectTab('incidents')}
              />
            )}

            {activeTab === 'rules' && (
              <RulesPage
                rulesData={rulesData}
                activeProfile={activeProfile}
                onRefresh={loadRulesData}
                onDirtyChange={handleDirtyChange}
              />
            )}

            {activeTab === 'reports' && (
              <ReportGeneratorPage
                activeProfile={activeProfile}
                onDirtyChange={handleDirtyChange}
              />
            )}

            {activeTab === 'config' && (
              <ConfigPage
                activeProfile={activeProfile}
                onDirtyChange={handleDirtyChange}
              />
            )}

            {activeTab === 'profiles' && (
              <ProfilesPage
                profiles={profiles}
                activeProfile={activeProfile}
                onSelectProfile={handleSelectProfile}
                onProfilesChanged={loadProfiles}
                onNavigate={(tab) => handleSelectTab(tab)}
              />
            )}

            {activeTab === 'plugins' && (user?.role === 'admin' || user?.role === 'operator') && (
              <PluginsPage
                activeProfile={activeProfile}
                onNotificationsChanged={loadPluginNotifications}
              />
            )}

            {activeTab === 'docs' && <DocsPage />}

            {activeTab === 'users' && user?.role === 'admin' && <UsersAdminPage />}
          </Suspense>
        </main>
      </div>

      <JobModal
        isOpen={isJobModalOpen}
        onClose={() => setIsJobModalOpen(false)}
        jobId={activeJobIdModal}
        profileId={activeProfile}
        timezone={currentProfileObj?.timezone}
      />

      <ConfirmModal
        isOpen={pendingNavAction !== null}
        onClose={() => setPendingNavAction(null)}
        onConfirm={() => {
          const action = pendingNavAction;
          setPendingNavAction(null);
          action?.apply();
        }}
        title="Thay đổi chưa được lưu"
        message={`Bạn đang có ${dirtyReason || 'dữ liệu chưa lưu'}. Nếu tiếp tục ${pendingNavAction?.label || 'chuyển màn hình'}, các thay đổi chưa lưu sẽ bị hủy bỏ.`}
        confirmText="Bỏ thay đổi và tiếp tục"
        confirmVariant="warning"
      />
    </div>
  );
};

const AppContent: React.FC = () => {
  const { user, loading } = useAuth();

  if (loading) {
    return (
      <div className="min-h-screen bg-slate-950 flex flex-col items-center justify-center text-slate-300">
        <Loader2 className="w-8 h-8 animate-spin text-sky-500 mb-3" />
        <span className="text-sm font-medium tracking-wide">Đang khởi tạo phiên làm việc MBI...</span>
      </div>
    );
  }

  if (!user) {
    return <LoginPage />;
  }

  return <DashboardApp />;
};

export const App: React.FC = () => {
  return (
    <AuthProvider>
      <ToastProvider>
        <AppContent />
      </ToastProvider>
    </AuthProvider>
  );
};
