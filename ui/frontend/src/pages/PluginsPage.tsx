import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  Bell,
  Check,
  CheckCircle2,
  Clock,
  Copy,
  Download,
  ExternalLink,
  KeyRound,
  Loader2,
  Play,
  Plug,
  Plus,
  Power,
  RefreshCw,
  Search,
  Send,
  Settings2,
  ShieldAlert,
  Square,
  Ticket,
  Trash2,
  Users,
  XCircle,
} from 'lucide-react';
import { api } from '../api';
import { useAuth } from '../lib/AuthContext';
import { useToast } from '../lib/ToastContext';
import { MarkdownContent } from '../components/MarkdownContent';
import { Modal } from '../components/Modal';
import { ConfirmModal } from '../components/ConfirmModal';
import {
  PluginActionSpec,
  PluginFieldSchema,
  PluginInviteCode,
  PluginNotification,
  PluginNotifyPolicy,
  PluginOperatorUser,
  PluginRecord,
  PluginRowActionSpec,
  PluginRun,
  PluginTableOutput,
} from '../types';

interface PluginsPageProps {
  activeProfile: string;
  onNotificationsChanged?: () => void;
}

const STATUS_BADGE: Record<string, string> = {
  approved: 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30',
  pending: 'bg-amber-500/15 text-amber-300 border-amber-500/30',
  rejected: 'bg-rose-500/15 text-rose-300 border-rose-500/30',
  ok: 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30',
  degraded: 'bg-amber-500/15 text-amber-300 border-amber-500/30',
  unreachable: 'bg-rose-500/15 text-rose-300 border-rose-500/30',
  succeeded: 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30',
  running: 'bg-sky-500/15 text-sky-300 border-sky-500/30',
  accepted: 'bg-sky-500/15 text-sky-300 border-sky-500/30',
  failed: 'bg-rose-500/15 text-rose-300 border-rose-500/30',
};

function renderFieldInput(
  field: PluginFieldSchema,
  value: unknown,
  onChange: (nextVal: unknown) => void
) {
  const ftype = field.secret ? 'secret' : field.type || 'string';
  const baseClass =
    'w-full px-3 py-2 rounded-lg bg-slate-950 border border-slate-700 text-sm text-slate-100 placeholder-slate-500 focus:outline-none focus:ring-2 focus:ring-sky-500';

  if (ftype === 'boolean') {
    return (
      <label className="inline-flex items-center gap-2 text-sm text-slate-200 cursor-pointer">
        <input
          type="checkbox"
          checked={Boolean(value)}
          onChange={(e) => onChange(e.target.checked)}
          className="rounded border-slate-600 bg-slate-900 text-sky-500 focus:ring-sky-500"
        />
        <span>{field.description || field.label || field.key}</span>
      </label>
    );
  }
  if (ftype === 'select' && Array.isArray(field.options) && field.options.length > 0) {
    return (
      <select
        value={String(value ?? field.default ?? '')}
        onChange={(e) => onChange(e.target.value)}
        className={baseClass}
      >
        <option value="">-- Chọn --</option>
        {field.options.map((opt) => (
          <option key={opt} value={opt}>
            {opt}
          </option>
        ))}
      </select>
    );
  }
  if (ftype === 'textarea') {
    return (
      <textarea
        rows={3}
        value={String(value ?? '')}
        onChange={(e) => onChange(e.target.value)}
        placeholder={field.description || ''}
        className={baseClass}
      />
    );
  }
  if (ftype === 'number' || ftype === 'integer') {
    return (
      <input
        type="number"
        value={value === undefined || value === null ? '' : String(value)}
        onChange={(e) => onChange(e.target.value === '' ? '' : Number(e.target.value))}
        placeholder={field.description || ''}
        className={baseClass}
      />
    );
  }
  return (
    <input
      type={ftype === 'secret' ? 'password' : 'text'}
      value={String(value ?? '')}
      onChange={(e) => onChange(e.target.value)}
      placeholder={ftype === 'secret' ? 'Nhập giá trị mới (để trống nếu giữ nguyên)' : field.description || ''}
      className={baseClass}
    />
  );
}

export const PluginsPage: React.FC<PluginsPageProps> = ({
  activeProfile,
  onNotificationsChanged,
}) => {
  const { user } = useAuth();
  const toast = useToast();
  const isAdmin = user?.role === 'admin';

  const [plugins, setPlugins] = useState<PluginRecord[]>([]);
  const [invites, setInvites] = useState<PluginInviteCode[]>([]);
  const [showInvites, setShowInvites] = useState(false);
  const [reviewItems, setReviewItems] = useState<PluginNotification[]>([]);
  const [captionDrafts, setCaptionDrafts] = useState<Record<string, string>>({});
  const [reviewingId, setReviewingId] = useState<string | null>(null);
  const [showReviewHistory, setShowReviewHistory] = useState(false);
  const [operators, setOperators] = useState<PluginOperatorUser[]>([]);
  const [loading, setLoading] = useState(true);
  const [selectedPluginId, setSelectedPluginId] = useState<string | null>(null);
  const [selectedActionId, setSelectedActionId] = useState<string | null>(null);
  const [actionInputs, setActionInputs] = useState<Record<string, unknown>>({});
  const [runs, setRuns] = useState<PluginRun[]>([]);
  const [activeRun, setActiveRun] = useState<PluginRun | null>(null);
  const [isRunningAction, setIsRunningAction] = useState(false);
  const [tableSearch, setTableSearch] = useState('');

  // Admin modals & forms
  const [credsModal, setCredsModal] = useState<{
    pluginName: string;
    service_username: string;
    api_key: string;
    invoke_secret: string;
  } | null>(null);
  const [configDraft, setConfigDraft] = useState<Record<string, unknown>>({});
  const [baseUrlDraft, setBaseUrlDraft] = useState('');
  const [localPathDraft, setLocalPathDraft] = useState('');
  const [localCommandDraft, setLocalCommandDraft] = useState('');
  const [autoStartDraft, setAutoStartDraft] = useState(true);
  const [notifyPolicyDraft, setNotifyPolicyDraft] = useState<PluginNotifyPolicy>({
    allow_notifications: true,
    allow_attachments: false,
    allow_pending_review: false,
    allowed_extensions: ['.docx', '.xlsx', '.pdf', '.csv', '.txt'],
    max_per_minute: 15,
    max_per_day: 100,
    max_pending: 20,
    max_storage_mb: 200,
  });
  const [isSavingConfig, setIsSavingConfig] = useState(false);
  const [isTogglingProcess, setIsTogglingProcess] = useState(false);
  const [assignDraft, setAssignDraft] = useState<number[]>([]);
  const [isSavingAssign, setIsSavingAssign] = useState(false);
  const [showAdminPanel, setShowAdminPanel] = useState<'none' | 'config' | 'assign'>('none');
  const [deleteTarget, setDeleteTarget] = useState<PluginRecord | null>(null);

  // Row detail modal (when clicking row_action inside a table output)
  const [rowDetailRun, setRowDetailRun] = useState<PluginRun | null>(null);
  const [rowDetailLoading, setRowDetailLoading] = useState(false);
  const [rowPromptState, setRowPromptState] = useState<{
    actionSpec: PluginActionSpec;
    label: string;
    inputs: Record<string, unknown>;
  } | null>(null);

  const loadPlugins = useCallback(async () => {
    try {
      setLoading(true);
      const [data, invData, notifData] = await Promise.all([
        api.getPlugins(),
        api.getPluginInvites().catch(() => ({ invites: [] as PluginInviteCode[] })),
        api.listPluginNotifications({ limit: 50 }).catch(() => ({
          notifications: [] as PluginNotification[],
          unread_count: 0,
          pending_review_count: 0,
        })),
      ]);
      setPlugins(data.plugins || []);
      setInvites(invData.invites || []);
      const relevantReviews = (notifData.notifications || []).filter(
        (n) => n.review_status && n.review_status !== 'none'
      );
      setReviewItems(relevantReviews);
      setCaptionDrafts((prev) => {
        const next = { ...prev };
        for (const n of relevantReviews) {
          if (next[n.notification_id] === undefined) {
            next[n.notification_id] = n.title;
          }
        }
        return next;
      });
      if (data.operators) setOperators(data.operators);
      setSelectedPluginId((prev) => {
        const approved = (data.plugins || []).filter((p) => p.status === 'approved');
        if (prev && approved.some((p) => p.plugin_id === prev)) return prev;
        return approved[0]?.plugin_id || null;
      });
    } catch (err: any) {
      toast.error(err?.message || 'Không thể tải danh sách plugin.');
    } finally {
      setLoading(false);
    }
  }, [toast]);

  const handleApproveTelegram = async (item: PluginNotification) => {
    try {
      setReviewingId(item.notification_id);
      const caption = (captionDrafts[item.notification_id] ?? item.title).trim();
      const res = await api.approvePluginNotificationTelegram(item.notification_id, caption);
      toast.success(
        `Đã gửi báo cáo "${item.artifact_filename || item.title}" lên Telegram (ID ${res.telegram_message_id}).`
      );
      await loadPlugins();
      onNotificationsChanged?.();
    } catch (err: any) {
      toast.error(err?.message || 'Không thể duyệt gửi Telegram.');
    } finally {
      setReviewingId(null);
    }
  };

  const handleRejectReview = async (item: PluginNotification) => {
    try {
      setReviewingId(item.notification_id);
      await api.rejectPluginNotification(item.notification_id);
      toast.success(`Đã bỏ qua báo cáo "${item.title}".`);
      await loadPlugins();
      onNotificationsChanged?.();
    } catch (err: any) {
      toast.error(err?.message || 'Không thể cập nhật trạng thái duyệt.');
    } finally {
      setReviewingId(null);
    }
  };

  const handleCreateInvites = async () => {
    try {
      await api.createPluginInvites(5);
      toast.success('Đã tạo thêm 5 mã giới thiệu mới.');
      await loadPlugins();
    } catch (err: any) {
      toast.error(err?.message || 'Không thể tạo mã giới thiệu.');
    }
  };

  const handleAssignInvite = async (code: string, rawVal: string) => {
    try {
      const uid = rawVal ? Number(rawVal) : null;
      await api.assignPluginInvite(code, uid);
      toast.success(uid ? `Đã phân bổ mã ${code} cho Operator.` : `Đã hủy phân bổ mã ${code}.`);
      await loadPlugins();
    } catch (err: any) {
      toast.error(err?.message || 'Không thể cập nhật phân bổ mã.');
    }
  };

  const handleRevokeInvite = async (code: string) => {
    try {
      await api.revokePluginInvite(code);
      toast.success(`Đã thu hồi mã ${code}.`);
      await loadPlugins();
    } catch (err: any) {
      toast.error(err?.message || 'Không thể thu hồi mã giới thiệu.');
    }
  };

  useEffect(() => {
    loadPlugins();
  }, [loadPlugins]);

  const pendingPlugins = useMemo(() => plugins.filter((p) => p.status === 'pending'), [plugins]);
  const approvedPlugins = useMemo(() => plugins.filter((p) => p.status === 'approved'), [plugins]);
  const pendingReviewItems = useMemo(
    () => reviewItems.filter((n) => n.review_status === 'pending'),
    [reviewItems]
  );
  const resolvedReviewItems = useMemo(
    () => reviewItems.filter((n) => n.review_status === 'approved' || n.review_status === 'rejected'),
    [reviewItems]
  );
  const selectedPlugin = useMemo(
    () => approvedPlugins.find((p) => p.plugin_id === selectedPluginId) || null,
    [approvedPlugins, selectedPluginId]
  );

  // Sync selected action, config draft, assignments, and run history when plugin changes
  useEffect(() => {
    if (!selectedPlugin) {
      setSelectedActionId(null);
      setRuns([]);
      setActiveRun(null);
      return;
    }
    const actions = selectedPlugin.manifest?.actions || [];
    setSelectedActionId((prev) => (prev && actions.some((a) => a.id === prev) ? prev : actions[0]?.id || null));
    setConfigDraft({ ...(selectedPlugin.config || {}) });
    setBaseUrlDraft(selectedPlugin.base_url || '');
    setLocalPathDraft(selectedPlugin.local_path || '');
    setLocalCommandDraft(selectedPlugin.local_command || '');
    setAutoStartDraft(selectedPlugin.auto_start !== false);
    if (selectedPlugin.notify_policy) {
      setNotifyPolicyDraft({ ...selectedPlugin.notify_policy });
    }
    setAssignDraft([...(selectedPlugin.assigned_user_ids || [])]);
    setShowAdminPanel('none');
    api
      .getPluginRuns(selectedPlugin.plugin_id, 25)
      .then((res) => {
        setRuns(res.runs || []);
        setActiveRun((res.runs || [])[0] || null);
      })
      .catch(() => {
        setRuns([]);
        setActiveRun(null);
      });
  }, [selectedPlugin]);

  // Reset action inputs to defaults when switching action
  const selectedAction: PluginActionSpec | null = useMemo(() => {
    if (!selectedPlugin || !selectedActionId) return null;
    return (selectedPlugin.manifest?.actions || []).find((a) => a.id === selectedActionId) || null;
  }, [selectedPlugin, selectedActionId]);

  useEffect(() => {
    const defaults: Record<string, unknown> = {};
    for (const field of selectedAction?.input_schema || []) {
      if (field.default !== undefined) defaults[field.key] = field.default;
    }
    setActionInputs(defaults);
  }, [selectedAction]);

  // Poll active async run until terminal
  useEffect(() => {
    if (!activeRun || (activeRun.status !== 'running' && activeRun.status !== 'accepted')) return;
    const timer = window.setInterval(async () => {
      try {
        const res = await api.getPluginRun(activeRun.run_id);
        setActiveRun(res.run);
        setRuns((prev) => prev.map((r) => (r.run_id === res.run.run_id ? res.run : r)));
      } catch {
        // ignore transient poll error
      }
    }, 2000);
    return () => window.clearInterval(timer);
  }, [activeRun]);

  const handleApprove = async (plugin: PluginRecord) => {
    try {
      const res = await api.approvePlugin(plugin.registration_id);
      toast.success(`Đã duyệt plugin "${plugin.name}" và tạo tài khoản dịch vụ.`);
      if (res.credentials) {
        setCredsModal({
          pluginName: plugin.name,
          service_username: res.credentials.username,
          api_key: res.credentials.mbi_api_key,
          invoke_secret: res.credentials.invoke_secret,
        });
      }
      await loadPlugins();
    } catch (err: any) {
      toast.error(err?.message || 'Không thể duyệt plugin.');
    }
  };

  const handleReject = async (plugin: PluginRecord) => {
    try {
      await api.rejectPlugin(plugin.registration_id);
      toast.success(`Đã từ chối yêu cầu đăng ký "${plugin.name}".`);
      await loadPlugins();
    } catch (err: any) {
      toast.error(err?.message || 'Không thể từ chối plugin.');
    }
  };

  const handleToggleEnabled = async (plugin: PluginRecord) => {
    try {
      await api.updatePlugin(plugin.plugin_id, { enabled: !plugin.enabled });
      toast.success(plugin.enabled ? `Đã tắt plugin "${plugin.name}".` : `Đã bật plugin "${plugin.name}".`);
      await loadPlugins();
    } catch (err: any) {
      toast.error(err?.message || 'Không thể cập nhật trạng thái plugin.');
    }
  };

  const handleRefreshHealth = async (plugin: PluginRecord) => {
    try {
      const res = await api.refreshPlugin(plugin.plugin_id);
      toast.success(`Kiểm tra kết nối "${plugin.name}": ${res.health.toUpperCase()}`);
      await loadPlugins();
    } catch (err: any) {
      toast.error(err?.message || 'Không thể kiểm tra kết nối plugin.');
    }
  };

  const handleSaveConfig = async () => {
    if (!selectedPlugin) return;
    try {
      setIsSavingConfig(true);
      await api.updatePlugin(selectedPlugin.plugin_id, {
        base_url: baseUrlDraft.trim() || undefined,
        config: configDraft,
        local_path: localPathDraft.trim(),
        local_command: localCommandDraft.trim(),
        auto_start: autoStartDraft,
        notify_policy: {
          allow_notifications: notifyPolicyDraft.allow_notifications,
          allow_attachments: notifyPolicyDraft.allow_attachments,
          allow_pending_review: notifyPolicyDraft.allow_pending_review,
          max_per_minute: notifyPolicyDraft.max_per_minute,
          max_per_day: notifyPolicyDraft.max_per_day,
          max_pending: notifyPolicyDraft.max_pending,
          max_storage_mb: notifyPolicyDraft.max_storage_mb,
        },
      });
      toast.success('Đã lưu cấu hình plugin.');
      await loadPlugins();
      setShowAdminPanel('none');
    } catch (err: any) {
      toast.error(err?.message || 'Không thể lưu cấu hình plugin.');
    } finally {
      setIsSavingConfig(false);
    }
  };

  const handleStartLocalPlugin = async (plugin: PluginRecord) => {
    try {
      setIsTogglingProcess(true);
      const res = await api.startPlugin(plugin.plugin_id);
      if (res.started) {
        toast.success(`Đã khởi chạy "${plugin.name}" (PID ${res.managed_pid ?? '—'}).`);
      } else {
        toast.error(`Không thể kết nối tới "${plugin.name}" sau khi khởi chạy (${res.health}).`);
      }
      await loadPlugins();
    } catch (err: any) {
      toast.error(err?.message || 'Không thể khởi chạy plugin local.');
    } finally {
      setIsTogglingProcess(false);
    }
  };

  const handleStopLocalPlugin = async (plugin: PluginRecord) => {
    try {
      setIsTogglingProcess(true);
      await api.stopPlugin(plugin.plugin_id);
      toast.success(`Đã dừng tiến trình local của "${plugin.name}".`);
      await loadPlugins();
    } catch (err: any) {
      toast.error(err?.message || 'Không thể dừng plugin local.');
    } finally {
      setIsTogglingProcess(false);
    }
  };

  const handleSaveAssignments = async () => {
    if (!selectedPlugin) return;
    try {
      setIsSavingAssign(true);
      await api.setPluginAssignments(selectedPlugin.plugin_id, assignDraft);
      toast.success('Đã cập nhật danh sách Operator được phân bổ.');
      await loadPlugins();
      setShowAdminPanel('none');
    } catch (err: any) {
      toast.error(err?.message || 'Không thể cập nhật phân quyền plugin.');
    } finally {
      setIsSavingAssign(false);
    }
  };

  const handleDeletePlugin = async () => {
    if (!deleteTarget) return;
    try {
      await api.deletePlugin(deleteTarget.plugin_id);
      toast.success(`Đã xóa plugin "${deleteTarget.name}".`);
      setDeleteTarget(null);
      await loadPlugins();
    } catch (err: any) {
      toast.error(err?.message || 'Không thể xóa plugin.');
    }
  };

  const handleRunAction = async () => {
    if (!selectedPlugin || !selectedAction) return;
    try {
      setIsRunningAction(true);
      const res = await api.runPluginAction(selectedPlugin.plugin_id, selectedAction.id, {
        profile_id: activeProfile,
        inputs: actionInputs,
      });
      setActiveRun(res.run);
      setRuns((prev) => [res.run, ...prev.filter((r) => r.run_id !== res.run.run_id)]);
      if (res.run.status === 'failed') {
        toast.error(res.run.error_message || 'Plugin trả về lỗi khi thực thi.');
      } else {
        toast.success(
          res.run.status === 'accepted' || res.run.status === 'running'
            ? 'Đã gửi yêu cầu chạy nền, đang chờ plugin trả kết quả...'
            : res.run.summary || 'Thực thi action thành công.'
        );
      }
    } catch (err: any) {
      toast.error(err?.message || 'Không thể thực thi action.');
    } finally {
      setIsRunningAction(false);
    }
  };

  const executeRowAction = async (actionId: string, inputs: Record<string, unknown>) => {
    if (!selectedPlugin) return;
    try {
      setRowPromptState(null);
      setRowDetailLoading(true);
      setRowDetailRun(null);
      const res = await api.runPluginAction(selectedPlugin.plugin_id, actionId, {
        profile_id: activeProfile,
        inputs,
      });
      setRowDetailRun(res.run);
    } catch (err: any) {
      toast.error(err?.message || 'Không thể tải chi tiết bản ghi.');
    } finally {
      setRowDetailLoading(false);
    }
  };

  const handleRowAction = async (
    rowAction: PluginRowActionSpec,
    row: Record<string, unknown>
  ) => {
    if (!selectedPlugin) return;
    const mappedInputs: Record<string, unknown> = {};
    const paramMap = rowAction.param_map || {};
    for (const [paramKey, colKey] of Object.entries(paramMap)) {
      mappedInputs[paramKey] = row[colKey];
    }
    if (Object.keys(mappedInputs).length === 0) {
      Object.assign(mappedInputs, row);
    }

    const targetSpec = (selectedPlugin.manifest?.actions || []).find(
      (a) => a.id === rowAction.action_id
    );
    if (rowAction.prompt_options && targetSpec && (targetSpec.input_schema || []).length > 0) {
      const initialInputs: Record<string, unknown> = {};
      for (const f of targetSpec.input_schema || []) {
        if (f.key in mappedInputs) {
          initialInputs[f.key] = mappedInputs[f.key];
        } else if (f.default !== undefined) {
          initialInputs[f.key] = f.default;
        } else if (f.type === 'boolean') {
          initialInputs[f.key] = false;
        } else {
          initialInputs[f.key] = '';
        }
      }
      setRowPromptState({
        actionSpec: targetSpec,
        label: rowAction.label || targetSpec.label || targetSpec.id,
        inputs: initialInputs,
      });
      return;
    }

    await executeRowAction(rowAction.action_id, mappedInputs);
  };

  const copyText = (text: string, label: string) => {
    navigator.clipboard.writeText(text).then(() => toast.success(`Đã sao chép ${label}.`));
  };

  const renderRunOutput = (run: PluginRun, allowRowAction = true) => {
    if (run.status === 'running' || run.status === 'accepted') {
      return (
        <div className="p-6 rounded-xl bg-slate-900/70 border border-slate-800 flex items-center gap-3 text-sky-300 text-sm">
          <Loader2 className="w-5 h-5 animate-spin shrink-0" />
          <span>Plugin đang xử lý tác vụ bất đồng bộ... Kết quả sẽ tự động cập nhật khi có callback.</span>
        </div>
      );
    }
    if (run.status === 'failed') {
      return (
        <div className="p-4 rounded-xl bg-rose-500/10 border border-rose-500/30 text-rose-200 text-sm">
          <strong>Lỗi thực thi:</strong> {run.error_message || 'Không rõ nguyên nhân.'}
        </div>
      );
    }
    if (run.output_type === 'table' && run.output_data && typeof run.output_data === 'object') {
      const table = run.output_data as PluginTableOutput;
      const columns = Array.isArray(table.columns) ? table.columns : [];
      const rawRows = Array.isArray(table.rows) ? table.rows : [];
      const singleRowAction = allowRowAction ? table.row_action || selectedAction?.row_action : undefined;
      const rowActions: PluginRowActionSpec[] = allowRowAction
        ? (table.row_actions && table.row_actions.length > 0
            ? table.row_actions
            : selectedAction?.row_actions && selectedAction.row_actions.length > 0
              ? selectedAction.row_actions
              : singleRowAction
                ? [singleRowAction]
                : [])
        : [];
      const q = tableSearch.trim().toLowerCase();
      const filteredRows = q
        ? rawRows.filter((r) => JSON.stringify(r).toLowerCase().includes(q))
        : rawRows;

      return (
        <div className="space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="relative flex-1 min-w-[220px] max-w-sm">
              <Search className="w-4 h-4 text-slate-400 absolute left-3 top-2.5" />
              <input
                type="text"
                value={tableSearch}
                onChange={(e) => setTableSearch(e.target.value)}
                placeholder="Lọc nhanh trong bảng kết quả..."
                className="w-full pl-9 pr-3 py-1.5 rounded-lg bg-slate-950 border border-slate-700 text-xs text-slate-100 placeholder-slate-500 focus:outline-none focus:ring-2 focus:ring-sky-500"
              />
            </div>
            <span className="text-xs text-slate-400">
              Hiển thị {filteredRows.length}/{rawRows.length} bản ghi
            </span>
          </div>
          <div className="overflow-x-auto rounded-xl border border-slate-800">
            <table className="w-full text-left text-xs">
              <thead className="bg-slate-900 text-slate-300 border-b border-slate-800">
                <tr>
                  {columns.map((col) => (
                    <th key={col.key} className="px-3 py-2.5 font-semibold whitespace-nowrap">
                      {col.label || col.key}
                    </th>
                  ))}
                  {rowActions.length > 0 && <th className="px-3 py-2.5 font-semibold text-right">Thao tác</th>}
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/80 bg-slate-950/60">
                {filteredRows.length === 0 ? (
                  <tr>
                    <td colSpan={columns.length + (rowActions.length > 0 ? 1 : 0)} className="px-4 py-6 text-center text-slate-400">
                      Không có dữ liệu phù hợp.
                    </td>
                  </tr>
                ) : (
                  filteredRows.map((row, idx) => (
                    <tr key={idx} className="hover:bg-slate-900/60 transition">
                      {columns.map((col) => (
                        <td key={col.key} className="px-3 py-2 text-slate-200 max-w-xs truncate">
                          {row[col.key] === null || row[col.key] === undefined ? '—' : String(row[col.key])}
                        </td>
                      ))}
                      {rowActions.length > 0 && (
                        <td className="px-3 py-2 text-right whitespace-nowrap">
                          <div className="inline-flex items-center justify-end gap-1.5">
                            {rowActions.map((ra, raIdx) => (
                              <button
                                key={`${ra.action_id}-${raIdx}`}
                                type="button"
                                onClick={() => handleRowAction(ra, row)}
                                className={
                                  raIdx === 0
                                    ? 'inline-flex items-center gap-1 px-2.5 py-1 rounded-md bg-sky-500/15 hover:bg-sky-500/25 text-sky-300 border border-sky-500/30 font-medium transition'
                                    : 'inline-flex items-center gap-1 px-2.5 py-1 rounded-md bg-emerald-500/15 hover:bg-emerald-500/25 text-emerald-300 border border-emerald-500/30 font-medium transition'
                                }
                              >
                                {raIdx === 0 ? <ExternalLink className="w-3 h-3" /> : <Download className="w-3 h-3" />}
                                <span>{ra.label || 'Chi tiết'}</span>
                              </button>
                            ))}
                          </div>
                        </td>
                      )}
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </div>
      );
    }
    if (run.output_type === 'markdown') {
      const md =
        typeof run.output_data === 'string'
          ? run.output_data
          : typeof (run.output_data as any)?.markdown === 'string'
            ? (run.output_data as any).markdown
            : JSON.stringify(run.output_data, null, 2);
      return (
        <div className="p-4 rounded-xl bg-slate-950/70 border border-slate-800 prose prose-invert max-w-none text-sm">
          <MarkdownContent content={md} />
        </div>
      );
    }
    if (run.output_type === 'file') {
      return (
        <div className="p-4 rounded-xl bg-slate-950/70 border border-slate-800 flex items-center justify-between gap-4">
          <div className="text-sm text-slate-200">
            Tệp kết quả: <span className="font-mono text-sky-300">{run.artifact_filename || 'artifact.bin'}</span>
          </div>
          <a
            href={api.downloadPluginArtifactUrl(run.run_id)}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-sky-600 hover:bg-sky-500 text-white text-xs font-semibold transition"
          >
            <Download className="w-3.5 h-3.5" />
            <span>Tải xuống</span>
          </a>
        </div>
      );
    }
    return (
      <pre className="p-4 rounded-xl bg-slate-950 border border-slate-800 text-xs text-slate-200 overflow-x-auto max-h-96">
        {JSON.stringify(run.output_data, null, 2)}
      </pre>
    );
  };

  if (loading && plugins.length === 0) {
    return (
      <div className="flex items-center justify-center py-20 text-slate-400 gap-2">
        <Loader2 className="w-5 h-5 animate-spin text-sky-400" />
        <span>Đang tải danh sách Plugins...</span>
      </div>
    );
  }

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-xl font-bold text-white flex items-center gap-2.5">
            <Plug className="w-5 h-5 text-sky-400" />
            <span>Plugins &amp; Tích hợp Bên ngoài</span>
          </h1>
          <p className="text-sm text-slate-400 mt-1">
            {isAdmin
              ? 'Duyệt yêu cầu đăng ký từ dịch vụ bên ngoài, cấp tài khoản plugin và phân bổ quyền sử dụng cho Operator.'
              : 'Thực thi các workflow tích hợp ngoài đã được Admin phân bổ cho tài khoản của bạn.'}
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => setShowInvites((v) => !v)}
            className={`inline-flex items-center gap-1.5 px-3 py-2 rounded-lg text-xs font-semibold border transition ${
              showInvites
                ? 'bg-sky-500/20 text-sky-300 border-sky-500/40'
                : 'bg-slate-800 hover:bg-slate-700 text-slate-200 border-slate-700'
            }`}
          >
            <Ticket className="w-3.5 h-3.5" />
            <span>
              Mã giới thiệu ({invites.filter((i) => i.status === 'active').length} khả dụng)
            </span>
          </button>
          <button
            type="button"
            onClick={loadPlugins}
            className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-200 text-xs font-semibold border border-slate-700 transition"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />
            <span>Làm mới</span>
          </button>
        </div>
      </div>

      {/* Plugin Telegram Approval Queue (Cách A) */}
      {(pendingReviewItems.length > 0 || resolvedReviewItems.length > 0) && (
        <section className="rounded-xl border border-amber-500/30 bg-amber-500/5 p-4 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 className="text-sm font-semibold text-white flex items-center gap-2">
                <Bell className="w-4 h-4 text-amber-400" />
                <span>Chờ duyệt gửi Telegram</span>
                {pendingReviewItems.length > 0 && (
                  <span className="px-2 py-0.5 text-[10px] font-bold rounded-full bg-amber-500/20 text-amber-200 border border-amber-500/40 tabular-nums">
                    {pendingReviewItems.length} chờ duyệt
                  </span>
                )}
              </h2>
              <p className="text-xs text-slate-400 mt-0.5">
                Báo cáo do plugin tự động tạo sẵn — tải xem trước tệp .docx và duyệt gửi lên kênh Telegram mặc định (MTI_DESTINATION_CHAT).
              </p>
            </div>
            {resolvedReviewItems.length > 0 && (
              <button
                type="button"
                onClick={() => setShowReviewHistory((v) => !v)}
                className="text-xs font-medium text-sky-400 hover:text-sky-300 transition"
              >
                {showReviewHistory ? 'Ẩn lịch sử đã duyệt' : `Xem lịch sử đã duyệt (${resolvedReviewItems.length})`}
              </button>
            )}
          </div>

          {pendingReviewItems.length === 0 ? (
            <div className="text-xs text-slate-400 py-2">
              Hiện không có báo cáo nào đang chờ duyệt.
            </div>
          ) : (
            <div className="space-y-2.5">
              {pendingReviewItems.map((item) => {
                const isBusy = reviewingId === item.notification_id;
                return (
                  <div
                    key={item.notification_id}
                    className="rounded-lg border border-slate-800 bg-slate-950/80 p-3.5 space-y-2.5"
                  >
                    <div className="flex flex-wrap items-start justify-between gap-3">
                      <div className="space-y-1 min-w-0 flex-1">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="text-[10px] font-bold uppercase px-1.5 py-0.5 rounded bg-slate-800 text-sky-300 border border-slate-700">
                            {item.plugin_name || item.plugin_id}
                          </span>
                          <span
                            className={`text-[10px] font-bold uppercase px-1.5 py-0.5 rounded border ${
                              item.severity === 'critical'
                                ? 'bg-rose-500/15 text-rose-300 border-rose-500/30'
                                : item.severity === 'high'
                                  ? 'bg-amber-500/15 text-amber-300 border-amber-500/30'
                                  : 'bg-sky-500/15 text-sky-300 border-sky-500/30'
                            }`}
                          >
                            {item.severity}
                          </span>
                          <span className="text-[11px] text-slate-400">
                            {new Date(item.created_at).toLocaleString('vi-VN')}
                          </span>
                        </div>
                        <p className="text-sm font-semibold text-white">{item.title}</p>
                        {item.message && <p className="text-xs text-slate-300">{item.message}</p>}
                        {item.artifact_filename && (
                          <div className="flex flex-wrap items-center gap-2 text-xs text-slate-400">
                            <span className="font-mono">Tệp: {item.artifact_filename}</span>
                            {(item.metadata?.file_verification as { engine?: string; label?: string } | undefined)
                              ?.engine === 'magika' && (
                              <span className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded bg-emerald-500/15 text-emerald-300 border border-emerald-500/30 font-medium text-[11px]">
                                Magika ✓{' '}
                                {(item.metadata?.file_verification as { label?: string } | undefined)?.label ||
                                  'verified'}
                              </span>
                            )}
                          </div>
                        )}
                      </div>

                      {item.has_artifact && (
                        <a
                          href={api.downloadPluginNotificationArtifactUrl(item.notification_id)}
                          download={item.artifact_filename || undefined}
                          className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-100 text-xs font-semibold border border-slate-700 transition shrink-0"
                        >
                          <Download className="w-3.5 h-3.5" />
                          <span>Tải tệp xem trước</span>
                        </a>
                      )}
                    </div>

                    {isAdmin && (
                      <div className="flex flex-wrap items-center gap-2 pt-2 border-t border-slate-800/80">
                        <input
                          type="text"
                          value={captionDrafts[item.notification_id] ?? item.title}
                          onChange={(e) =>
                            setCaptionDrafts((prev) => ({
                              ...prev,
                              [item.notification_id]: e.target.value,
                            }))
                          }
                          placeholder="Caption gửi kèm Telegram..."
                          className="flex-1 min-w-[220px] px-3 py-1.5 rounded-lg bg-slate-900 border border-slate-700 text-xs text-slate-100 placeholder-slate-500 focus:outline-none focus:ring-2 focus:ring-sky-500"
                        />
                        <button
                          type="button"
                          disabled={isBusy || !item.has_artifact}
                          onClick={() => handleApproveTelegram(item)}
                          className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 disabled:opacity-50 text-white text-xs font-semibold transition"
                        >
                          {isBusy ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Send className="w-3.5 h-3.5" />}
                          <span>Duyệt &amp; Gửi Telegram</span>
                        </button>
                        <button
                          type="button"
                          disabled={isBusy}
                          onClick={() => handleRejectReview(item)}
                          className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-slate-800 hover:bg-rose-500/20 hover:text-rose-200 disabled:opacity-50 text-slate-300 text-xs font-semibold border border-slate-700 transition"
                        >
                          <XCircle className="w-3.5 h-3.5" />
                          <span>Bỏ qua</span>
                        </button>
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          )}

          {showReviewHistory && resolvedReviewItems.length > 0 && (
            <div className="pt-2 border-t border-slate-800 space-y-1.5">
              <p className="text-[11px] font-semibold uppercase tracking-wide text-slate-400">
                Đã xử lý gần đây
              </p>
              {resolvedReviewItems.slice(0, 10).map((item) => (
                <div
                  key={item.notification_id}
                  className="flex flex-wrap items-center justify-between gap-2 px-3 py-2 rounded-lg bg-slate-950/50 border border-slate-800/80 text-xs"
                >
                  <div className="flex items-center gap-2 min-w-0">
                    <span
                      className={`px-1.5 py-0.5 text-[10px] font-bold uppercase rounded border ${
                        item.review_status === 'approved'
                          ? 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30'
                          : 'bg-rose-500/15 text-rose-300 border-rose-500/30'
                      }`}
                    >
                      {item.review_status === 'approved' ? 'Đã gửi Telegram' : 'Đã bỏ qua'}
                    </span>
                    <span className="text-slate-200 truncate">{item.title}</span>
                  </div>
                  <div className="flex items-center gap-3 text-[11px] text-slate-400 shrink-0">
                    <span>{item.reviewed_by}</span>
                    {item.telegram_message_id && <span>TG #{item.telegram_message_id}</span>}
                    {item.has_artifact && (
                      <a
                        href={api.downloadPluginNotificationArtifactUrl(item.notification_id)}
                        download={item.artifact_filename || undefined}
                        className="text-sky-400 hover:text-sky-300 inline-flex items-center gap-1"
                      >
                        <Download className="w-3 h-3" />
                        <span>Tải</span>
                      </a>
                    )}
                  </div>
                </div>
              ))}
            </div>
          )}
        </section>
      )}

      {/* Invite Codes Panel (Admin manages & assigns; Operator views own assigned codes) */}
      {showInvites && (
        <section className="rounded-xl border border-slate-800 bg-slate-900/70 p-4 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 className="text-sm font-semibold text-white flex items-center gap-2">
                <Ticket className="w-4 h-4 text-sky-400" />
                <span>
                  {isAdmin ? 'Quản lý Mã giới thiệu đăng ký Plugin' : 'Mã giới thiệu được Admin phân bổ cho bạn'}
                </span>
              </h2>
              <p className="text-xs text-slate-400 mt-0.5">
                {isAdmin
                  ? 'Service bên ngoài bắt buộc gửi header X-Plugin-Invite-Code (hoặc biến MBI_PLUGIN_INVITE_CODE) khi đăng ký. Hệ thống tự tạo thêm 5 mã khi hết.'
                  : 'Sử dụng các mã dưới đây (X-Plugin-Invite-Code) khi đăng ký dịch vụ plugin mới với MBI.'}
              </p>
            </div>
            {isAdmin && (
              <button
                type="button"
                onClick={handleCreateInvites}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-sky-600 hover:bg-sky-500 text-white text-xs font-semibold transition"
              >
                <Plus className="w-3.5 h-3.5" />
                <span>Tạo thêm 5 mã</span>
              </button>
            )}
          </div>

          {invites.length === 0 ? (
            <div className="text-xs text-slate-400 py-4 text-center">
              Chưa có mã giới thiệu nào được phân bổ cho tài khoản của bạn.
            </div>
          ) : (
            <div className="overflow-x-auto rounded-lg border border-slate-800">
              <table className="w-full text-left text-xs">
                <thead className="bg-slate-950/80 text-slate-400 border-b border-slate-800">
                  <tr>
                    <th className="px-3 py-2 font-semibold">Mã giới thiệu</th>
                    <th className="px-3 py-2 font-semibold">Trạng thái</th>
                    <th className="px-3 py-2 font-semibold">Plugin đã sử dụng</th>
                    {isAdmin && <th className="px-3 py-2 font-semibold">Phân bổ cho Operator</th>}
                    <th className="px-3 py-2 font-semibold text-right">Thao tác</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-800/70 bg-slate-950/40">
                  {invites.map((inv) => (
                    <tr key={inv.code} className="hover:bg-slate-900/50">
                      <td className="px-3 py-2 font-mono text-sky-300 font-semibold">{inv.code}</td>
                      <td className="px-3 py-2">
                        <span
                          className={`px-2 py-0.5 text-[10px] font-semibold uppercase rounded-full border ${
                            inv.status === 'active'
                              ? 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30'
                              : inv.status === 'used'
                                ? 'bg-sky-500/15 text-sky-300 border-sky-500/30'
                                : 'bg-rose-500/15 text-rose-300 border-rose-500/30'
                          }`}
                        >
                          {inv.status === 'active' ? 'Khả dụng' : inv.status === 'used' ? 'Đã dùng' : 'Đã thu hồi'}
                        </span>
                      </td>
                      <td className="px-3 py-2 font-mono text-slate-200">
                        {inv.used_by_plugin_id ? (
                          <span>
                            {inv.used_by_plugin_id}
                            {inv.used_at && (
                              <span className="text-[10px] text-slate-500 ml-1.5">
                                ({new Date(inv.used_at).toLocaleString('vi-VN')})
                              </span>
                            )}
                          </span>
                        ) : (
                          <span className="text-slate-500">—</span>
                        )}
                      </td>
                      {isAdmin && (
                        <td className="px-3 py-2">
                          <select
                            value={inv.assigned_user_id ?? ''}
                            onChange={(e) => handleAssignInvite(inv.code, e.target.value)}
                            aria-label={`Phân bổ mã ${inv.code}`}
                            className="bg-slate-900 border border-slate-700 rounded-md px-2 py-1 text-xs text-slate-200 focus:outline-none focus:ring-2 focus:ring-sky-500"
                          >
                            <option value="">— Chưa phân bổ —</option>
                            {operators.map((op) => (
                              <option key={op.id} value={op.id}>
                                {op.username}
                              </option>
                            ))}
                          </select>
                        </td>
                      )}
                      <td className="px-3 py-2 text-right whitespace-nowrap space-x-1.5">
                        <button
                          type="button"
                          onClick={() => copyText(inv.code, `mã ${inv.code}`)}
                          className="inline-flex items-center gap-1 px-2 py-1 rounded bg-slate-800 hover:bg-slate-700 text-slate-200 border border-slate-700"
                        >
                          <Copy className="w-3 h-3" />
                          <span>Sao chép</span>
                        </button>
                        {isAdmin && inv.status === 'active' && (
                          <button
                            type="button"
                            onClick={() => handleRevokeInvite(inv.code)}
                            className="inline-flex items-center gap-1 px-2 py-1 rounded bg-rose-500/15 hover:bg-rose-500/25 text-rose-300 border border-rose-500/30"
                          >
                            <XCircle className="w-3 h-3" />
                            <span>Thu hồi</span>
                          </button>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      )}

      {/* Admin-only Pending Approval Queue */}
      {isAdmin && pendingPlugins.length > 0 && (
        <section className="rounded-xl border border-amber-500/30 bg-amber-500/5 p-4 space-y-3">
          <div className="flex items-center gap-2 text-amber-300 text-sm font-semibold">
            <ShieldAlert className="w-4 h-4" />
            <span>Yêu cầu đăng ký Plugin chờ Admin duyệt ({pendingPlugins.length})</span>
          </div>
          <div className="grid gap-3 md:grid-cols-2">
            {pendingPlugins.map((p) => (
              <div
                key={p.registration_id}
                className="p-3.5 rounded-lg bg-slate-900/90 border border-slate-800 flex flex-col justify-between gap-3"
              >
                <div>
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-semibold text-white text-sm">{p.name}</span>
                    <span className="text-[11px] font-mono px-2 py-0.5 rounded bg-slate-800 text-slate-300">
                      {p.plugin_id}
                    </span>
                  </div>
                  <p className="text-xs text-slate-400 mt-1">{p.description || 'Không có mô tả'}</p>
                  <div className="text-[11px] font-mono text-sky-400 mt-1.5 break-all">{p.base_url}</div>
                  {p.local_path && (
                    <div className="text-[11px] font-mono text-emerald-400/90 mt-1 break-all">
                      Local: {p.local_path}
                    </div>
                  )}
                </div>
                <div className="flex items-center gap-2 pt-2 border-t border-slate-800">
                  <button
                    type="button"
                    onClick={() => handleApprove(p)}
                    className="flex-1 inline-flex items-center justify-center gap-1.5 px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-semibold transition"
                  >
                    <CheckCircle2 className="w-3.5 h-3.5" />
                    <span>Duyệt &amp; Cấp tài khoản</span>
                  </button>
                  <button
                    type="button"
                    onClick={() => handleReject(p)}
                    className="inline-flex items-center justify-center gap-1 px-3 py-1.5 rounded-lg bg-rose-500/15 hover:bg-rose-500/25 text-rose-300 border border-rose-500/30 text-xs font-semibold transition"
                  >
                    <XCircle className="w-3.5 h-3.5" />
                    <span>Từ chối</span>
                  </button>
                </div>
              </div>
            ))}
          </div>
        </section>
      )}

      {/* Main Split View: Plugin List + Workspace */}
      {approvedPlugins.length === 0 ? (
        <div className="p-10 rounded-xl bg-slate-900/60 border border-slate-800 text-center space-y-2">
          <Plug className="w-8 h-8 text-slate-500 mx-auto" />
          <div className="text-sm font-semibold text-slate-200">
            {isAdmin ? 'Chưa có plugin nào được duyệt' : 'Bạn chưa được Admin phân bổ plugin nào'}
          </div>
          <p className="text-xs text-slate-400 max-w-md mx-auto">
            {isAdmin
              ? 'Khởi chạy dịch vụ plugin ngoài và gọi POST /api/plugins/register để gửi yêu cầu đăng ký vào hàng đợi duyệt.'
              : 'Liên hệ quản trị viên để được cấp quyền truy cập các plugin tích hợp.'}
          </p>
        </div>
      ) : (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
          {/* Sidebar list of plugins */}
          <div className="lg:col-span-4 space-y-2.5">
            {approvedPlugins.map((p) => {
              const isSelected = p.plugin_id === selectedPlugin?.plugin_id;
              return (
                <button
                  type="button"
                  key={p.plugin_id}
                  onClick={() => setSelectedPluginId(p.plugin_id)}
                  className={`w-full text-left p-3.5 rounded-xl border transition ${
                    isSelected
                      ? 'bg-sky-500/10 border-sky-500/40 ring-1 ring-sky-500/30'
                      : 'bg-slate-900/60 border-slate-800 hover:border-slate-700'
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-semibold text-sm text-white truncate">{p.name}</span>
                    <span
                      className={`px-2 py-0.5 text-[10px] font-semibold uppercase rounded-full border ${
                        p.enabled
                          ? STATUS_BADGE[p.health_status] || 'bg-slate-800 text-slate-300 border-slate-700'
                          : 'bg-slate-800 text-slate-400 border-slate-700'
                      }`}
                    >
                      {p.enabled ? p.health_status : 'tắt'}
                    </span>
                  </div>
                  <p className="text-xs text-slate-400 mt-1 line-clamp-2">{p.description || p.plugin_id}</p>
                  <div className="mt-2 flex items-center justify-between text-[11px] text-slate-500">
                    <span className="font-mono">v{p.version}</span>
                    {isAdmin && (
                      <span>{p.assigned_user_ids.length} operator được cấp quyền</span>
                    )}
                  </div>
                </button>
              );
            })}
          </div>

          {/* Selected Plugin Workspace */}
          {selectedPlugin && (
            <div className="lg:col-span-8 space-y-5">
              {/* Plugin Top Bar */}
              <div className="p-4 rounded-xl bg-slate-900/70 border border-slate-800 space-y-3">
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div>
                    <div className="flex flex-wrap items-center gap-2">
                      <h2 className="text-base font-bold text-white">{selectedPlugin.name}</h2>
                      <span className="text-xs font-mono text-slate-400">({selectedPlugin.plugin_id})</span>
                      {isAdmin && selectedPlugin.local_path && (
                        <span
                          className={`px-2 py-0.5 text-[10px] font-mono rounded-full border ${
                            selectedPlugin.managed_running
                              ? 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30'
                              : 'bg-slate-800 text-slate-300 border-slate-700'
                          }`}
                          title={selectedPlugin.local_path}
                        >
                          {selectedPlugin.managed_running
                            ? `Local · PID ${selectedPlugin.managed_pid ?? '?'}`
                            : 'Local'}
                        </span>
                      )}
                    </div>
                    <p className="text-xs text-slate-400 mt-0.5">{selectedPlugin.description}</p>
                  </div>
                  {isAdmin && (
                    <div className="flex flex-wrap items-center gap-1.5">
                      {selectedPlugin.local_path && selectedPlugin.enabled && (
                        selectedPlugin.managed_running ? (
                          <button
                            type="button"
                            disabled={isTogglingProcess}
                            onClick={() => handleStopLocalPlugin(selectedPlugin)}
                            className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg bg-rose-500/10 hover:bg-rose-500/20 text-rose-300 border border-rose-500/30 text-xs font-medium transition disabled:opacity-50"
                            title="Dừng tiến trình local đang chạy"
                          >
                            {isTogglingProcess ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Square className="w-3.5 h-3.5" />}
                            <span>Dừng</span>
                          </button>
                        ) : selectedPlugin.health_status !== 'online' ? (
                          <button
                            type="button"
                            disabled={isTogglingProcess}
                            onClick={() => handleStartLocalPlugin(selectedPlugin)}
                            className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-medium transition disabled:opacity-50"
                            title="Khởi chạy plugin local trên máy"
                          >
                            {isTogglingProcess ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Play className="w-3.5 h-3.5" />}
                            <span>Khởi chạy</span>
                          </button>
                        ) : null
                      )}
                      <button
                        type="button"
                        onClick={() => setShowAdminPanel(showAdminPanel === 'assign' ? 'none' : 'assign')}
                        className={`inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg text-xs font-medium border transition ${
                          showAdminPanel === 'assign'
                            ? 'bg-sky-500/20 text-sky-300 border-sky-500/40'
                            : 'bg-slate-800 text-slate-200 border-slate-700 hover:bg-slate-700'
                        }`}
                      >
                        <Users className="w-3.5 h-3.5" />
                        <span>Phân bổ Operator ({selectedPlugin.assigned_user_ids.length})</span>
                      </button>
                      <button
                        type="button"
                        onClick={() => setShowAdminPanel(showAdminPanel === 'config' ? 'none' : 'config')}
                        className={`inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg text-xs font-medium border transition ${
                          showAdminPanel === 'config'
                            ? 'bg-sky-500/20 text-sky-300 border-sky-500/40'
                            : 'bg-slate-800 text-slate-200 border-slate-700 hover:bg-slate-700'
                        }`}
                      >
                        <Settings2 className="w-3.5 h-3.5" />
                        <span>Cấu hình</span>
                      </button>
                      <button
                        type="button"
                        onClick={() => handleRefreshHealth(selectedPlugin)}
                        className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-200 text-xs font-medium border border-slate-700 transition"
                        title="Kiểm tra kết nối & cập nhật manifest"
                      >
                        <RefreshCw className="w-3.5 h-3.5" />
                      </button>
                      <button
                        type="button"
                        onClick={() => handleToggleEnabled(selectedPlugin)}
                        className={`inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg text-xs font-medium border transition ${
                          selectedPlugin.enabled
                            ? 'bg-amber-500/10 text-amber-300 border-amber-500/30 hover:bg-amber-500/20'
                            : 'bg-emerald-500/10 text-emerald-300 border-emerald-500/30 hover:bg-emerald-500/20'
                        }`}
                      >
                        <Power className="w-3.5 h-3.5" />
                        <span>{selectedPlugin.enabled ? 'Tắt' : 'Bật'}</span>
                      </button>
                      <button
                        type="button"
                        onClick={() => setDeleteTarget(selectedPlugin)}
                        className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg bg-rose-500/10 hover:bg-rose-500/20 text-rose-300 border border-rose-500/30 text-xs font-medium transition"
                        title="Xóa plugin"
                      >
                        <Trash2 className="w-3.5 h-3.5" />
                      </button>
                    </div>
                  )}
                </div>

                {/* Admin Assignment Panel */}
                {isAdmin && showAdminPanel === 'assign' && (
                  <div className="pt-3 border-t border-slate-800 space-y-3">
                    <div className="text-xs font-semibold text-slate-200">
                      Chọn tài khoản Operator được phép sử dụng plugin này:
                    </div>
                    {operators.length === 0 ? (
                      <div className="text-xs text-slate-400">
                        Chưa có tài khoản Operator nào. Tạo Operator trong mục Quản trị Người dùng.
                      </div>
                    ) : (
                      <div className="grid sm:grid-cols-2 gap-2">
                        {operators.map((op) => {
                          const checked = assignDraft.includes(op.id);
                          return (
                            <label
                              key={op.id}
                              className={`flex items-center gap-2.5 p-2.5 rounded-lg border text-xs cursor-pointer transition ${
                                checked
                                  ? 'bg-sky-500/10 border-sky-500/40 text-sky-200'
                                  : 'bg-slate-950/60 border-slate-800 text-slate-300 hover:border-slate-700'
                              }`}
                            >
                              <input
                                type="checkbox"
                                checked={checked}
                                onChange={(e) => {
                                  setAssignDraft((prev) =>
                                    e.target.checked ? [...prev, op.id] : prev.filter((id) => id !== op.id)
                                  );
                                }}
                                className="rounded border-slate-600 bg-slate-900 text-sky-500"
                              />
                              <span className="font-medium">{op.username}</span>
                              {!op.is_active && <span className="text-[10px] text-rose-400">(đã khóa)</span>}
                            </label>
                          );
                        })}
                      </div>
                    )}
                    <div className="flex justify-end gap-2">
                      <button
                        type="button"
                        onClick={() => setShowAdminPanel('none')}
                        className="px-3 py-1.5 rounded-lg bg-slate-800 text-slate-300 text-xs"
                      >
                        Đóng
                      </button>
                      <button
                        type="button"
                        disabled={isSavingAssign}
                        onClick={handleSaveAssignments}
                        className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-sky-600 hover:bg-sky-500 text-white text-xs font-semibold disabled:opacity-50"
                      >
                        {isSavingAssign ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Check className="w-3.5 h-3.5" />}
                        <span>Lưu phân bổ</span>
                      </button>
                    </div>
                  </div>
                )}

                {/* Admin Config Panel */}
                {isAdmin && showAdminPanel === 'config' && (
                  <div className="pt-3 border-t border-slate-800 space-y-4">
                    <div className="space-y-3">
                      <div className="text-xs font-semibold text-slate-200">
                        Kết nối &amp; Tự động khởi chạy trên máy (Local Runtime):
                      </div>
                      <div className="grid sm:grid-cols-2 gap-3">
                        <div className="space-y-1">
                          <label className="block text-xs font-medium text-slate-300">Base URL</label>
                          <input
                            type="text"
                            value={baseUrlDraft}
                            onChange={(e) => setBaseUrlDraft(e.target.value)}
                            placeholder="http://127.0.0.1:9102"
                            className="w-full px-3 py-2 rounded-lg bg-slate-950 border border-slate-700 text-sm text-slate-100 placeholder-slate-500 focus:outline-none focus:ring-2 focus:ring-sky-500 font-mono"
                          />
                        </div>
                        <div className="space-y-1">
                          <label className="block text-xs font-medium text-slate-300">Đường dẫn local trên máy</label>
                          <input
                            type="text"
                            value={localPathDraft}
                            onChange={(e) => setLocalPathDraft(e.target.value)}
                            placeholder="/home/nguyenluu/Desktop/VTI/vti_plugin.py"
                            className="w-full px-3 py-2 rounded-lg bg-slate-950 border border-slate-700 text-sm text-slate-100 placeholder-slate-500 focus:outline-none focus:ring-2 focus:ring-sky-500 font-mono"
                          />
                        </div>
                        <div className="space-y-1 sm:col-span-2">
                          <label className="block text-xs font-medium text-slate-300">Lệnh khởi chạy (tùy chọn)</label>
                          <input
                            type="text"
                            value={localCommandDraft}
                            onChange={(e) => setLocalCommandDraft(e.target.value)}
                            placeholder="Để trống để tự động chạy bằng .venv / uv run / python"
                            className="w-full px-3 py-2 rounded-lg bg-slate-950 border border-slate-700 text-sm text-slate-100 placeholder-slate-500 focus:outline-none focus:ring-2 focus:ring-sky-500 font-mono"
                          />
                        </div>
                      </div>
                      <label className="inline-flex items-center gap-2 text-xs text-slate-200 cursor-pointer">
                        <input
                          type="checkbox"
                          checked={autoStartDraft}
                          onChange={(e) => setAutoStartDraft(e.target.checked)}
                          className="rounded border-slate-600 bg-slate-900 text-sky-500 focus:ring-sky-500"
                        />
                        <span>Tự động kích hoạt khi khởi động MBI</span>
                      </label>
                    </div>

                    <div className="pt-3 border-t border-slate-800/80 space-y-3">
                      <div className="text-xs font-semibold text-slate-200">Thông số Plugin:</div>
                      {(selectedPlugin.manifest?.config_schema || []).length === 0 ? (
                        <div className="text-xs text-slate-400">Plugin này không khai báo config_schema.</div>
                      ) : (
                        <div className="grid sm:grid-cols-2 gap-3">
                          {(selectedPlugin.manifest?.config_schema || []).map((field) => (
                            <div key={field.key} className="space-y-1">
                              <label className="block text-xs font-medium text-slate-300">
                                {field.label || field.key}
                                {field.required && <span className="text-rose-400 ml-0.5">*</span>}
                              </label>
                              {renderFieldInput(field, configDraft[field.key], (val) =>
                                setConfigDraft((prev) => ({ ...prev, [field.key]: val }))
                              )}
                            </div>
                          ))}
                        </div>
                      )}
                    </div>

                    <div className="pt-3 border-t border-slate-800/80 space-y-3">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="text-xs font-semibold text-slate-200">
                          Chính sách thông báo &amp; Giới hạn (Bảo mật):
                        </div>
                        {selectedPlugin.notify_usage && (
                          <div className="text-[11px] text-slate-400 font-mono">
                            Chờ duyệt: {selectedPlugin.notify_usage.pending_count}/{notifyPolicyDraft.max_pending} · 24h:{' '}
                            {selectedPlugin.notify_usage.last_24h_count}/{notifyPolicyDraft.max_per_day} · Đĩa:{' '}
                            {(selectedPlugin.notify_usage.storage_bytes / (1024 * 1024)).toFixed(1)}/
                            {notifyPolicyDraft.max_storage_mb} MB
                          </div>
                        )}
                      </div>
                      <div className="flex flex-wrap gap-4">
                        <label className="inline-flex items-center gap-2 text-xs text-slate-200 cursor-pointer">
                          <input
                            type="checkbox"
                            checked={notifyPolicyDraft.allow_notifications}
                            onChange={(e) =>
                              setNotifyPolicyDraft((prev) => ({ ...prev, allow_notifications: e.target.checked }))
                            }
                            className="rounded border-slate-600 bg-slate-900 text-sky-500 focus:ring-sky-500"
                          />
                          <span>Cho phép gửi thông báo</span>
                        </label>
                        <label className="inline-flex items-center gap-2 text-xs text-slate-200 cursor-pointer">
                          <input
                            type="checkbox"
                            checked={notifyPolicyDraft.allow_attachments}
                            onChange={(e) =>
                              setNotifyPolicyDraft((prev) => ({ ...prev, allow_attachments: e.target.checked }))
                            }
                            className="rounded border-slate-600 bg-slate-900 text-sky-500 focus:ring-sky-500"
                          />
                          <span>Cho phép đính kèm tệp</span>
                        </label>
                        <label className="inline-flex items-center gap-2 text-xs text-slate-200 cursor-pointer">
                          <input
                            type="checkbox"
                            checked={notifyPolicyDraft.allow_pending_review}
                            onChange={(e) =>
                              setNotifyPolicyDraft((prev) => ({ ...prev, allow_pending_review: e.target.checked }))
                            }
                            className="rounded border-slate-600 bg-slate-900 text-sky-500 focus:ring-sky-500"
                          />
                          <span>Cho phép tạo mục chờ duyệt Telegram</span>
                        </label>
                      </div>
                      <div className="grid sm:grid-cols-4 gap-3">
                        <div className="space-y-1">
                          <label className="block text-[11px] font-medium text-slate-300">Tối đa / phút</label>
                          <input
                            type="number"
                            min={1}
                            max={600}
                            value={notifyPolicyDraft.max_per_minute}
                            onChange={(e) =>
                              setNotifyPolicyDraft((prev) => ({
                                ...prev,
                                max_per_minute: Math.max(1, Number(e.target.value) || 1),
                              }))
                            }
                            className="w-full px-2.5 py-1.5 rounded-lg bg-slate-950 border border-slate-700 text-xs text-slate-100"
                          />
                        </div>
                        <div className="space-y-1">
                          <label className="block text-[11px] font-medium text-slate-300">Tối đa / ngày</label>
                          <input
                            type="number"
                            min={1}
                            max={10000}
                            value={notifyPolicyDraft.max_per_day}
                            onChange={(e) =>
                              setNotifyPolicyDraft((prev) => ({
                                ...prev,
                                max_per_day: Math.max(1, Number(e.target.value) || 1),
                              }))
                            }
                            className="w-full px-2.5 py-1.5 rounded-lg bg-slate-950 border border-slate-700 text-xs text-slate-100"
                          />
                        </div>
                        <div className="space-y-1">
                          <label className="block text-[11px] font-medium text-slate-300">Tối đa chờ duyệt</label>
                          <input
                            type="number"
                            min={0}
                            max={500}
                            value={notifyPolicyDraft.max_pending}
                            onChange={(e) =>
                              setNotifyPolicyDraft((prev) => ({
                                ...prev,
                                max_pending: Math.max(0, Number(e.target.value) || 0),
                              }))
                            }
                            className="w-full px-2.5 py-1.5 rounded-lg bg-slate-950 border border-slate-700 text-xs text-slate-100"
                          />
                        </div>
                        <div className="space-y-1">
                          <label className="block text-[11px] font-medium text-slate-300">Quota đĩa (MB)</label>
                          <input
                            type="number"
                            min={1}
                            max={2048}
                            value={notifyPolicyDraft.max_storage_mb}
                            onChange={(e) =>
                              setNotifyPolicyDraft((prev) => ({
                                ...prev,
                                max_storage_mb: Math.max(1, Number(e.target.value) || 1),
                              }))
                            }
                            className="w-full px-2.5 py-1.5 rounded-lg bg-slate-950 border border-slate-700 text-xs text-slate-100"
                          />
                        </div>
                      </div>
                    </div>
                    <div className="flex justify-end gap-2">
                      <button
                        type="button"
                        onClick={() => setShowAdminPanel('none')}
                        className="px-3 py-1.5 rounded-lg bg-slate-800 text-slate-300 text-xs"
                      >
                        Đóng
                      </button>
                      <button
                        type="button"
                        disabled={isSavingConfig}
                        onClick={handleSaveConfig}
                        className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-sky-600 hover:bg-sky-500 text-white text-xs font-semibold disabled:opacity-50"
                      >
                        {isSavingConfig ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Check className="w-3.5 h-3.5" />}
                        <span>Lưu cấu hình</span>
                      </button>
                    </div>
                  </div>
                )}
              </div>

              {/* Action Runner */}
              <div className="p-4 rounded-xl bg-slate-900/70 border border-slate-800 space-y-4">
                <div className="flex flex-wrap items-center gap-2">
                  {(selectedPlugin.manifest?.actions || []).map((action) => (
                    <button
                      type="button"
                      key={action.id}
                      onClick={() => setSelectedActionId(action.id)}
                      className={`px-3 py-1.5 rounded-lg text-xs font-semibold border transition ${
                        selectedActionId === action.id
                          ? 'bg-sky-500/20 text-sky-300 border-sky-500/40'
                          : 'bg-slate-950/70 text-slate-300 border-slate-800 hover:border-slate-700'
                      }`}
                    >
                      {action.label || action.id}
                    </button>
                  ))}
                </div>

                {selectedAction && (
                  <div className="space-y-3">
                    {selectedAction.description && (
                      <p className="text-xs text-slate-400">{selectedAction.description}</p>
                    )}
                    {(selectedAction.input_schema || []).length > 0 && (
                      <div className="grid sm:grid-cols-2 gap-3">
                        {(selectedAction.input_schema || []).map((field) => (
                          <div key={field.key} className="space-y-1">
                            <label className="block text-xs font-medium text-slate-300">
                              {field.label || field.key}
                              {field.required && <span className="text-rose-400 ml-0.5">*</span>}
                            </label>
                            {renderFieldInput(field, actionInputs[field.key], (val) =>
                              setActionInputs((prev) => ({ ...prev, [field.key]: val }))
                            )}
                          </div>
                        ))}
                      </div>
                    )}
                    <div className="flex items-center justify-between pt-1">
                      <span className="text-[11px] text-slate-500">
                        Chế độ: <strong className="text-slate-300">{selectedAction.mode || 'sync'}</strong> • Đầu ra:{' '}
                        <strong className="text-slate-300">{selectedAction.output_type || 'json'}</strong>
                      </span>
                      <button
                        type="button"
                        disabled={!selectedPlugin.enabled || isRunningAction}
                        onClick={handleRunAction}
                        className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-sky-600 hover:bg-sky-500 text-white text-xs font-semibold disabled:opacity-50 transition"
                      >
                        {isRunningAction ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Play className="w-3.5 h-3.5" />}
                        <span>Chạy Action</span>
                      </button>
                    </div>
                  </div>
                )}
              </div>

              {/* Active Run Output */}
              {activeRun && (
                <div className="p-4 rounded-xl bg-slate-900/70 border border-slate-800 space-y-3">
                  <div className="flex flex-wrap items-center justify-between gap-2 pb-2 border-b border-slate-800">
                    <div className="flex items-center gap-2">
                      <span className="text-xs font-semibold text-white">Kết quả: {activeRun.action_id}</span>
                      <span
                        className={`px-2 py-0.5 text-[10px] font-semibold uppercase rounded-full border ${
                          STATUS_BADGE[activeRun.status] || 'bg-slate-800 text-slate-300 border-slate-700'
                        }`}
                      >
                        {activeRun.status}
                      </span>
                    </div>
                    <span className="text-[11px] text-slate-400">
                      Bởi {activeRun.triggered_by} • {new Date(activeRun.started_at).toLocaleString()}
                    </span>
                  </div>
                  {activeRun.summary && <p className="text-xs text-slate-300">{activeRun.summary}</p>}
                  {renderRunOutput(activeRun)}
                </div>
              )}

              {/* Run History */}
              {runs.length > 0 && (
                <div className="p-4 rounded-xl bg-slate-900/50 border border-slate-800 space-y-2.5">
                  <div className="text-xs font-semibold text-slate-300 flex items-center gap-1.5">
                    <Clock className="w-3.5 h-3.5 text-slate-400" />
                    <span>Lịch sử thực thi gần đây</span>
                  </div>
                  <div className="space-y-1.5 max-h-52 overflow-y-auto">
                    {runs.map((r) => (
                      <button
                        type="button"
                        key={r.run_id}
                        onClick={() => setActiveRun(r)}
                        className={`w-full flex items-center justify-between gap-2 px-3 py-2 rounded-lg text-xs border transition ${
                          activeRun?.run_id === r.run_id
                            ? 'bg-sky-500/10 border-sky-500/30 text-white'
                            : 'bg-slate-950/50 border-slate-800/80 text-slate-300 hover:border-slate-700'
                        }`}
                      >
                        <div className="flex items-center gap-2 min-w-0">
                          <span
                            className={`px-1.5 py-0.5 text-[10px] font-semibold uppercase rounded border ${
                              STATUS_BADGE[r.status] || 'bg-slate-800 text-slate-300 border-slate-700'
                            }`}
                          >
                            {r.status}
                          </span>
                          <span className="font-mono truncate">{r.action_id}</span>
                          {r.summary && <span className="text-slate-400 truncate hidden sm:inline">— {r.summary}</span>}
                        </div>
                        <span className="text-[11px] text-slate-500 shrink-0">
                          {new Date(r.started_at).toLocaleTimeString()}
                        </span>
                      </button>
                    ))}
                  </div>
                </div>
              )}
            </div>
          )}
        </div>
      )}

      {/* One-time Credentials Reveal Modal (Admin) */}
      <Modal
        isOpen={credsModal !== null}
        onClose={() => setCredsModal(null)}
        title={`Thông tin xác thực Plugin: ${credsModal?.pluginName || ''}`}
        subtitle="Hiển thị 1 lần duy nhất. Plugin cũng có thể tự nhận 1 lần qua endpoint claim."
        icon={<KeyRound className="w-5 h-5 text-emerald-400" />}
      >
        {credsModal && (
          <div className="space-y-3 text-xs">
            {[
              { label: 'Service Account', value: credsModal.service_username },
              { label: 'X-API-Key (Plugin -> MBI)', value: credsModal.api_key },
              { label: 'Invoke Secret (MBI -> Plugin)', value: credsModal.invoke_secret },
            ].map((item) => (
              <div key={item.label} className="p-3 rounded-lg bg-slate-950 border border-slate-800 space-y-1">
                <div className="flex items-center justify-between">
                  <span className="text-slate-400 font-medium">{item.label}</span>
                  <button
                    type="button"
                    onClick={() => copyText(item.value, item.label)}
                    className="inline-flex items-center gap-1 text-sky-400 hover:text-sky-300"
                  >
                    <Copy className="w-3 h-3" />
                    <span>Sao chép</span>
                  </button>
                </div>
                <div className="font-mono text-emerald-300 break-all">{item.value}</div>
              </div>
            ))}
          </div>
        )}
      </Modal>

      {/* Row Action Options Modal */}
      <Modal
        isOpen={rowPromptState !== null}
        onClose={() => setRowPromptState(null)}
        title={rowPromptState ? rowPromptState.label : 'Tùy chọn xuất báo cáo'}
        subtitle={rowPromptState?.actionSpec.description}
        maxWidthClass="max-w-lg"
      >
        {rowPromptState && (
          <div className="space-y-4">
            {(rowPromptState.actionSpec.input_schema || []).map((field) => (
              <div key={field.key} className="space-y-1.5">
                {field.type !== 'boolean' && (
                  <label className="block text-xs font-medium text-slate-300">
                    {field.label || field.key}
                    {field.required && <span className="text-rose-400 ml-1">*</span>}
                  </label>
                )}
                {renderFieldInput(field, rowPromptState.inputs[field.key], (nextVal) =>
                  setRowPromptState((prev) =>
                    prev ? { ...prev, inputs: { ...prev.inputs, [field.key]: nextVal } } : null
                  )
                )}
                {field.type !== 'boolean' && field.description && (
                  <p className="text-[11px] text-slate-500">{field.description}</p>
                )}
              </div>
            ))}
            <div className="flex items-center justify-end gap-2 pt-2 border-t border-slate-800">
              <button
                type="button"
                onClick={() => setRowPromptState(null)}
                className="px-3 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-300 text-xs font-medium transition"
              >
                Hủy
              </button>
              <button
                type="button"
                onClick={() =>
                  executeRowAction(rowPromptState.actionSpec.id, rowPromptState.inputs)
                }
                className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-lg bg-sky-600 hover:bg-sky-500 text-white text-xs font-semibold transition"
              >
                <Play className="w-3.5 h-3.5" />
                <span>Thực thi</span>
              </button>
            </div>
          </div>
        )}
      </Modal>

      {/* Row Detail Modal */}
      <Modal
        isOpen={rowDetailLoading || rowDetailRun !== null}
        onClose={() => {
          setRowDetailRun(null);
          setRowDetailLoading(false);
        }}
        title={rowDetailRun ? `Chi tiết: ${rowDetailRun.summary || rowDetailRun.action_id}` : 'Đang tải chi tiết...'}
        maxWidthClass="max-w-3xl"
      >
        {rowDetailLoading ? (
          <div className="flex items-center justify-center py-10 gap-2 text-slate-300 text-sm">
            <Loader2 className="w-5 h-5 animate-spin text-sky-400" />
            <span>Đang gọi plugin để lấy dữ liệu chi tiết...</span>
          </div>
        ) : (
          rowDetailRun && renderRunOutput(rowDetailRun, false)
        )}
      </Modal>

      {/* Delete Confirmation Modal */}
      <ConfirmModal
        isOpen={deleteTarget !== null}
        onClose={() => setDeleteTarget(null)}
        onConfirm={handleDeletePlugin}
        title="Xóa Plugin?"
        message={`Xóa plugin "${deleteTarget?.name || ''}" sẽ vô hiệu hóa tài khoản dịch vụ tương ứng và xóa toàn bộ phân bổ Operator.`}
        confirmText="Xóa Plugin"
        confirmVariant="danger"
      />
    </div>
  );
};
