import React, { useEffect, useState, useCallback } from 'react';
import {
  Users,
  Shield,
  ShieldAlert,
  ShieldCheck,
  UserPlus,
  Key,
  Trash2,
  Lock,
  RefreshCw,
  CheckCircle2,
  XCircle,
  AlertTriangle,
  Copy,
  Check,
  Plug,
  Plus,
  X,
} from 'lucide-react';
import { UserRecord, UserApiKey } from '../types';
import { api } from '../api';
import { useAuth } from '../lib/AuthContext';
import { Modal } from '../components/Modal';
import { ConfirmModal } from '../components/ConfirmModal';
import { useToast } from '../lib/ToastContext';

export const UsersAdminPage: React.FC = () => {
  const { user: currentUser } = useAuth();
  const toast = useToast();
  const [users, setUsers] = useState<UserRecord[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [successMsg, setSuccessMsg] = useState<string | null>(null);

  const [isCreateModalOpen, setIsCreateModalOpen] = useState(false);
  const [isResetPwdModalOpen, setIsResetPwdModalOpen] = useState(false);
  const [isApiKeysModalOpen, setIsApiKeysModalOpen] = useState(false);
  const [selectedUser, setSelectedUser] = useState<UserRecord | null>(null);
  const [confirmDeleteUser, setConfirmDeleteUser] = useState<UserRecord | null>(null);
  const [confirmRevokeKey, setConfirmRevokeKey] = useState<string | null>(null);

  const [newUsername, setNewUsername] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [newRole, setNewRole] = useState<'admin' | 'operator' | 'viewer'>('viewer');
  const [resetPasswordVal, setResetPasswordVal] = useState('');

  const [userApiKeys, setUserApiKeys] = useState<UserApiKey[]>([]);
  const [keyDescription, setKeyDescription] = useState('');
  const [copiedKey, setCopiedKey] = useState<string | null>(null);
  const [newlyCreatedKey, setNewlyCreatedKey] = useState<string | null>(null);

  const showNotification = useCallback(
    (msg: string, isError = false) => {
      if (isError) {
        setError(msg);
        toast.error(msg);
      } else {
        setSuccessMsg(msg);
        toast.success(msg);
      }
    },
    [toast]
  );

  const loadUsers = useCallback(async () => {
    try {
      setLoading(true);
      setError(null);
      const res = await api.getUsers();
      setUsers(res.users || []);
    } catch (err: any) {
      showNotification(err.message || 'Không thể tải danh sách người dùng', true);
    } finally {
      setLoading(false);
    }
  }, [showNotification]);

  useEffect(() => {
    loadUsers();
  }, [loadUsers]);

  const handleCreateUser = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newUsername.trim() || !newPassword) {
      showNotification('Vui lòng nhập đầy đủ tên đăng nhập và mật khẩu', true);
      return;
    }
    try {
      await api.createUser(newUsername.trim(), newPassword, newRole);
      showNotification(`Tạo người dùng '${newUsername.trim()}' thành công`);
      setIsCreateModalOpen(false);
      setNewUsername('');
      setNewPassword('');
      setNewRole('viewer');
      loadUsers();
    } catch (err: any) {
      showNotification(err.message || 'Lỗi khi tạo người dùng', true);
    }
  };

  const handleRoleChange = async (targetUser: UserRecord, role: string) => {
    try {
      await api.updateUserRole(targetUser.id, role);
      showNotification(`Đã chuyển vai trò của '${targetUser.username}' thành ${role.toUpperCase()}`);
      loadUsers();
    } catch (err: any) {
      showNotification(err.message || 'Không thể thay đổi vai trò', true);
    }
  };

  const handleToggleStatus = async (targetUser: UserRecord) => {
    const nextStatus = !targetUser.is_active;
    try {
      await api.updateUserStatus(targetUser.id, nextStatus);
      showNotification(`Đã ${nextStatus ? 'kích hoạt' : 'vô hiệu hóa'} tài khoản '${targetUser.username}'`);
      loadUsers();
    } catch (err: any) {
      showNotification(err.message || 'Lỗi khi thay đổi trạng thái tài khoản', true);
    }
  };

  const executeDeleteUser = async () => {
    if (!confirmDeleteUser) return;
    try {
      await api.deleteUser(confirmDeleteUser.id);
      showNotification(`Đã xóa tài khoản '${confirmDeleteUser.username}' thành công`);
      setConfirmDeleteUser(null);
      loadUsers();
    } catch (err: any) {
      showNotification(err.message || 'Lỗi khi xóa người dùng', true);
    }
  };

  const handleResetPassword = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedUser || !resetPasswordVal) return;
    try {
      await api.adminResetPassword(selectedUser.id, resetPasswordVal);
      showNotification(`Đã đặt lại mật khẩu cho '${selectedUser.username}'`);
      setIsResetPwdModalOpen(false);
      setResetPasswordVal('');
      setSelectedUser(null);
    } catch (err: any) {
      showNotification(err.message || 'Lỗi khi đặt lại mật khẩu', true);
    }
  };

  const openApiKeysModal = async (targetUser: UserRecord) => {
    setSelectedUser(targetUser);
    setNewlyCreatedKey(null);
    setKeyDescription('');
    setIsApiKeysModalOpen(true);
    try {
      const res = await api.getUserApiKeys(targetUser.id);
      setUserApiKeys(res.api_keys || []);
    } catch (err: any) {
      showNotification(err.message || 'Không thể tải danh sách API Keys', true);
    }
  };

  const handleCreateApiKey = async () => {
    if (!selectedUser) return;
    try {
      const res = await api.createUserApiKey(selectedUser.id, keyDescription);
      setNewlyCreatedKey(res.api_key);
      setKeyDescription('');
      const listRes = await api.getUserApiKeys(selectedUser.id);
      setUserApiKeys(listRes.api_keys || []);
      showNotification('Tạo API Key mới thành công');
    } catch (err: any) {
      showNotification(err.message || 'Lỗi khi tạo API Key', true);
    }
  };

  const executeRevokeApiKey = async () => {
    if (!selectedUser || !confirmRevokeKey) return;
    try {
      await api.revokeApiKey(confirmRevokeKey);
      const listRes = await api.getUserApiKeys(selectedUser.id);
      setUserApiKeys(listRes.api_keys || []);
      setConfirmRevokeKey(null);
      showNotification('Đã thu hồi API Key');
    } catch (err: any) {
      showNotification(err.message || 'Lỗi khi thu hồi API Key', true);
    }
  };

  const copyToClipboard = (text: string) => {
    navigator.clipboard.writeText(text);
    setCopiedKey(text);
    window.setTimeout(() => setCopiedKey(null), 2500);
  };

  const counts = {
    total: users.length,
    admin: users.filter((u) => u.role === 'admin').length,
    operator: users.filter((u) => u.role === 'operator').length,
    viewer: users.filter((u) => u.role === 'viewer').length,
    plugin: users.filter((u) => u.role === 'plugin').length,
  };

  return (
    <div className="max-w-7xl mx-auto space-y-6">
      {/* Page Header */}
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4 pb-6 border-b border-slate-800">
        <div className="flex items-center space-x-3">
          <div className="p-2.5 bg-sky-500/10 border border-sky-500/20 rounded-xl text-sky-400">
            <Users className="w-6 h-6" />
          </div>
          <div>
            <h2 className="text-xl font-bold text-white tracking-tight">Quản trị Người dùng & Phân quyền</h2>
            <p className="text-xs text-slate-400 mt-0.5">
              Quản lý tài khoản, vai trò truy cập (Admin / Operator / Viewer / Plugin) và API Key hệ thống
            </p>
          </div>
        </div>

        <div className="flex items-center space-x-3">
          <button
            type="button"
            onClick={loadUsers}
            disabled={loading}
            className="flex items-center space-x-2 px-3.5 py-2 bg-slate-800 hover:bg-slate-700 text-slate-200 rounded-lg text-xs font-medium border border-slate-700 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-500 transition"
          >
            <RefreshCw className={`w-4 h-4 ${loading ? 'animate-spin text-sky-400' : ''}`} />
            <span>Làm mới</span>
          </button>

          <button
            type="button"
            onClick={() => setIsCreateModalOpen(true)}
            className="flex items-center space-x-2 px-4 py-2 bg-sky-600 hover:bg-sky-500 text-white rounded-lg text-xs font-semibold focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-400 transition"
          >
            <UserPlus className="w-4 h-4" />
            <span>Thêm người dùng</span>
          </button>
        </div>
      </div>

      {error && (
        <div role="alert" className="p-4 bg-rose-500/10 border border-rose-500/30 rounded-xl flex items-center justify-between text-rose-200 text-sm">
          <div className="flex items-center space-x-2.5">
            <AlertTriangle className="w-5 h-5 text-rose-400 shrink-0" />
            <span>{error}</span>
          </div>
          <button type="button" onClick={() => setError(null)} aria-label="Đóng thông báo lỗi" className="text-rose-300 hover:text-white">
            <X className="w-4 h-4" />
          </button>
        </div>
      )}

      {successMsg && (
        <div role="status" className="p-4 bg-emerald-500/10 border border-emerald-500/30 rounded-xl flex items-center justify-between text-emerald-200 text-sm">
          <div className="flex items-center space-x-2.5">
            <CheckCircle2 className="w-5 h-5 text-emerald-400 shrink-0" />
            <span>{successMsg}</span>
          </div>
          <button type="button" onClick={() => setSuccessMsg(null)} aria-label="Đóng thông báo" className="text-emerald-300 hover:text-white">
            <X className="w-4 h-4" />
          </button>
        </div>
      )}

      {/* Metric Cards */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-4 tabular-nums">
        <div className="bg-slate-900 border border-slate-800 rounded-xl p-5">
          <div className="flex items-center justify-between text-slate-400 text-xs font-semibold uppercase tracking-wider">
            <span>Tổng tài khoản</span>
            <Users className="w-4 h-4 text-slate-400" />
          </div>
          <div className="mt-2 text-3xl font-bold text-white">{counts.total}</div>
        </div>

        <div className="bg-slate-900 border border-slate-800 rounded-xl p-5">
          <div className="flex items-center justify-between text-amber-300 text-xs font-semibold uppercase tracking-wider">
            <span>Quản trị viên (Admin)</span>
            <ShieldAlert className="w-4 h-4 text-amber-400" />
          </div>
          <div className="mt-2 text-3xl font-bold text-amber-300">{counts.admin}</div>
          <p className="text-xs text-slate-400 mt-1">Toàn quyền hệ thống & phân quyền</p>
        </div>

        <div className="bg-slate-900 border border-slate-800 rounded-xl p-5">
          <div className="flex items-center justify-between text-sky-300 text-xs font-semibold uppercase tracking-wider">
            <span>Vận hành viên (Operator)</span>
            <Shield className="w-4 h-4 text-sky-400" />
          </div>
          <div className="mt-2 text-3xl font-bold text-sky-300">{counts.operator}</div>
          <p className="text-xs text-slate-400 mt-1">Quản lý Sự cố & Luật an toàn</p>
        </div>

        <div className="bg-slate-900 border border-slate-800 rounded-xl p-5">
          <div className="flex items-center justify-between text-slate-300 text-xs font-semibold uppercase tracking-wider">
            <span>Người xem (Viewer)</span>
            <ShieldCheck className="w-4 h-4 text-emerald-400" />
          </div>
          <div className="mt-2 text-3xl font-bold text-slate-100">{counts.viewer}</div>
          <p className="text-xs text-slate-400 mt-1">Chỉ xem dữ liệu</p>
        </div>

        <div className="bg-slate-900 border border-slate-800 rounded-xl p-5">
          <div className="flex items-center justify-between text-violet-300 text-xs font-semibold uppercase tracking-wider">
            <span>Dịch vụ (Plugin)</span>
            <Plug className="w-4 h-4 text-violet-400" />
          </div>
          <div className="mt-2 text-3xl font-bold text-violet-300">{counts.plugin}</div>
          <p className="text-xs text-slate-400 mt-1">Chỉ callback & đồng bộ SDK</p>
        </div>
      </div>

      {/* Users Table */}
      <div className="bg-slate-900 border border-slate-800 rounded-xl overflow-hidden">
        <div className="p-4 border-b border-slate-800 flex items-center justify-between">
          <h3 className="text-sm font-semibold text-slate-100">Danh sách tài khoản hệ thống</h3>
          <span className="text-xs text-slate-400 tabular-nums">Hiển thị {users.length} tài khoản</span>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full text-left border-collapse text-sm">
            <thead>
              <tr className="border-b border-slate-800 text-xs font-semibold text-slate-400 uppercase tracking-wider bg-slate-950/60">
                <th className="py-3 px-4">Tên tài khoản</th>
                <th className="py-3 px-4">Vai trò</th>
                <th className="py-3 px-4">Trạng thái</th>
                <th className="py-3 px-4">Ngày tạo</th>
                <th className="py-3 px-4 text-right">Thao tác</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/70 text-slate-300">
              {users.map((u) => {
                const isCurrent = u.id === currentUser?.id;
                return (
                  <tr key={u.id} className="hover:bg-slate-800/30 transition">
                    <td className="py-3 px-4">
                      <div className="flex items-center space-x-3">
                        <div className="w-8 h-8 rounded-lg bg-slate-800 border border-slate-700 flex items-center justify-center font-bold text-slate-200">
                          {u.username.charAt(0).toUpperCase()}
                        </div>
                        <div>
                          <div className="font-medium text-white flex items-center gap-2">
                            <span>{u.username}</span>
                            {isCurrent && (
                              <span className="text-[11px] bg-sky-500/15 text-sky-300 border border-sky-500/30 px-1.5 py-0.5 rounded font-semibold">
                                Bạn
                              </span>
                            )}
                          </div>
                          <span className="text-xs text-slate-400 tabular-nums">UID: #{u.id}</span>
                        </div>
                      </div>
                    </td>

                    <td className="py-3 px-4">
                      {u.role === 'plugin' ? (
                        <span
                          className="inline-flex items-center gap-1.5 text-xs font-bold uppercase rounded-lg px-2.5 py-1.5 border bg-violet-500/10 text-violet-300 border-violet-500/30 select-none"
                          title="Tài khoản dịch vụ plugin (vai trò cố định, bị cô lập quyền RBAC)"
                        >
                          <Plug className="w-3.5 h-3.5" />
                          <span>PLUGIN</span>
                        </span>
                      ) : (
                        <select
                          value={u.role}
                          onChange={(e) => handleRoleChange(u, e.target.value)}
                          disabled={isCurrent}
                          aria-label={`Vai trò của ${u.username}`}
                          className={`text-xs font-bold uppercase rounded-lg px-2.5 py-1.5 border focus:outline-none focus:ring-2 focus:ring-sky-500 cursor-pointer ${
                            u.role === 'admin'
                              ? 'bg-amber-500/10 text-amber-300 border-amber-500/30'
                              : u.role === 'operator'
                              ? 'bg-sky-500/10 text-sky-300 border-sky-500/30'
                              : 'bg-slate-800 text-slate-300 border-slate-700'
                          } ${isCurrent ? 'cursor-not-allowed opacity-80' : ''}`}
                        >
                          <option value="admin" className="bg-slate-900 text-amber-300">ADMIN</option>
                          <option value="operator" className="bg-slate-900 text-sky-300">OPERATOR</option>
                          <option value="viewer" className="bg-slate-900 text-slate-300">VIEWER</option>
                        </select>
                      )}
                    </td>

                    <td className="py-3 px-4">
                      <button
                        type="button"
                        onClick={() => handleToggleStatus(u)}
                        disabled={isCurrent}
                        className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs font-medium border transition ${
                          u.is_active
                            ? 'bg-emerald-500/10 text-emerald-300 border-emerald-500/30 hover:bg-emerald-500/20'
                            : 'bg-rose-500/10 text-rose-300 border-rose-500/30 hover:bg-rose-500/20'
                        } ${isCurrent ? 'cursor-not-allowed opacity-80' : ''}`}
                        title={isCurrent ? 'Không thể vô hiệu hóa chính mình' : 'Nhấn để bật/tắt'}
                      >
                        {u.is_active ? <CheckCircle2 className="w-3.5 h-3.5" /> : <XCircle className="w-3.5 h-3.5" />}
                        <span>{u.is_active ? 'Kích hoạt' : 'Vô hiệu hóa'}</span>
                      </button>
                    </td>

                    <td className="py-3 px-4 text-xs text-slate-400 tabular-nums">
                      {new Date(u.created_at).toLocaleDateString('vi-VN', {
                        year: 'numeric',
                        month: 'short',
                        day: 'numeric',
                        hour: '2-digit',
                        minute: '2-digit',
                      })}
                    </td>

                    <td className="py-3 px-4 text-right">
                      <div className="flex items-center justify-end space-x-2">
                        <button
                          type="button"
                          onClick={() => openApiKeysModal(u)}
                          aria-label={`Quản lý API Keys của ${u.username}`}
                          className="p-1.5 rounded-lg bg-slate-800 text-slate-300 hover:text-sky-300 hover:bg-sky-500/10 border border-slate-700 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-500 transition"
                          title="Quản lý API Keys"
                        >
                          <Key className="w-4 h-4" />
                        </button>

                        {u.role !== 'plugin' && (
                          <button
                            type="button"
                            onClick={() => {
                              setSelectedUser(u);
                              setResetPasswordVal('');
                              setIsResetPwdModalOpen(true);
                            }}
                            aria-label={`Đặt lại mật khẩu cho ${u.username}`}
                            className="p-1.5 rounded-lg bg-slate-800 text-slate-300 hover:text-amber-300 hover:bg-amber-500/10 border border-slate-700 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-500 transition"
                            title="Đặt lại mật khẩu"
                          >
                            <Lock className="w-4 h-4" />
                          </button>
                        )}

                        <button
                          type="button"
                          onClick={() => {
                            if (isCurrent) {
                              showNotification('Bạn không thể tự xóa tài khoản của chính mình', true);
                              return;
                            }
                            setConfirmDeleteUser(u);
                          }}
                          disabled={isCurrent}
                          aria-label={`Xóa tài khoản ${u.username}`}
                          className={`p-1.5 rounded-lg bg-slate-800 text-slate-400 hover:text-rose-300 hover:bg-rose-500/10 border border-slate-700 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-rose-500 transition ${
                            isCurrent ? 'opacity-30 cursor-not-allowed' : ''
                          }`}
                          title={isCurrent ? 'Không thể xóa chính mình' : 'Xóa tài khoản'}
                        >
                          <Trash2 className="w-4 h-4" />
                        </button>
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </div>

      {/* Modal: Create User */}
      <Modal
        isOpen={isCreateModalOpen}
        onClose={() => setIsCreateModalOpen(false)}
        title="Thêm tài khoản mới"
        subtitle="Tạo tài khoản và phân quyền vai trò người dùng"
        maxWidthClass="max-w-md"
        icon={
          <div className="p-2 bg-sky-500/10 border border-sky-500/20 rounded-xl text-sky-400">
            <UserPlus className="w-5 h-5" />
          </div>
        }
      >
        <form onSubmit={handleCreateUser} className="space-y-4">
          <div>
            <label htmlFor="mbi-create-username" className="block text-xs font-semibold text-slate-300 uppercase tracking-wider mb-1.5">
              Tên đăng nhập
            </label>
            <input
              id="mbi-create-username"
              type="text"
              required
              value={newUsername}
              onChange={(e) => setNewUsername(e.target.value)}
              placeholder="Ví dụ: operator_sec"
              className="w-full px-3.5 py-2.5 bg-slate-950 border border-slate-800 rounded-xl text-sm text-slate-100 placeholder-slate-400 focus:outline-none focus:ring-2 focus:ring-sky-500"
              autoFocus
            />
          </div>

          <div>
            <label htmlFor="mbi-create-password" className="block text-xs font-semibold text-slate-300 uppercase tracking-wider mb-1.5">
              Mật khẩu khởi tạo
            </label>
            <input
              id="mbi-create-password"
              type="password"
              required
              value={newPassword}
              onChange={(e) => setNewPassword(e.target.value)}
              placeholder="Tối thiểu 6 ký tự"
              className="w-full px-3.5 py-2.5 bg-slate-950 border border-slate-800 rounded-xl text-sm text-slate-100 placeholder-slate-400 focus:outline-none focus:ring-2 focus:ring-sky-500"
            />
          </div>

          <div>
            <label htmlFor="mbi-create-role" className="block text-xs font-semibold text-slate-300 uppercase tracking-wider mb-1.5">
              Vai trò
            </label>
            <select
              id="mbi-create-role"
              value={newRole}
              onChange={(e) => setNewRole(e.target.value as any)}
              className="w-full px-3.5 py-2.5 bg-slate-950 border border-slate-800 rounded-xl text-sm text-slate-100 focus:outline-none focus:ring-2 focus:ring-sky-500"
            >
              <option value="viewer">VIEWER - Chỉ xem dữ liệu</option>
              <option value="operator">OPERATOR - Vận hành sự cố & luật</option>
              <option value="admin">ADMIN - Toàn quyền quản trị</option>
            </select>
          </div>

          <div className="pt-3 flex items-center justify-end space-x-3">
            <button
              type="button"
              onClick={() => setIsCreateModalOpen(false)}
              className="px-4 py-2 bg-slate-800 hover:bg-slate-700 text-slate-300 rounded-lg text-xs font-semibold transition"
            >
              Hủy
            </button>
            <button
              type="submit"
              className="px-4 py-2 bg-sky-600 hover:bg-sky-500 text-white rounded-lg text-xs font-semibold transition"
            >
              Tạo tài khoản
            </button>
          </div>
        </form>
      </Modal>

      {/* Modal: Reset Password */}
      <Modal
        isOpen={isResetPwdModalOpen && selectedUser !== null}
        onClose={() => setIsResetPwdModalOpen(false)}
        title="Đặt lại mật khẩu"
        subtitle={
          selectedUser ? (
            <>
              Cập nhật mật khẩu cho: <span className="text-amber-300 font-semibold">{selectedUser.username}</span>
            </>
          ) : undefined
        }
        maxWidthClass="max-w-md"
        icon={
          <div className="p-2 bg-amber-500/10 border border-amber-500/20 rounded-xl text-amber-400">
            <Lock className="w-5 h-5" />
          </div>
        }
      >
        <form onSubmit={handleResetPassword} className="space-y-4">
          <div>
            <label htmlFor="mbi-reset-password" className="block text-xs font-semibold text-slate-300 uppercase tracking-wider mb-1.5">
              Mật khẩu mới
            </label>
            <input
              id="mbi-reset-password"
              type="password"
              required
              value={resetPasswordVal}
              onChange={(e) => setResetPasswordVal(e.target.value)}
              placeholder="Tối thiểu 6 ký tự"
              className="w-full px-3.5 py-2.5 bg-slate-950 border border-slate-800 rounded-xl text-sm text-slate-100 placeholder-slate-400 focus:outline-none focus:ring-2 focus:ring-sky-500"
              autoFocus
            />
          </div>

          <div className="pt-3 flex items-center justify-end space-x-3">
            <button
              type="button"
              onClick={() => setIsResetPwdModalOpen(false)}
              className="px-4 py-2 bg-slate-800 hover:bg-slate-700 text-slate-300 rounded-lg text-xs font-semibold transition"
            >
              Hủy
            </button>
            <button
              type="submit"
              className="px-4 py-2 bg-amber-600 hover:bg-amber-500 text-white rounded-lg text-xs font-semibold transition"
            >
              Lưu mật khẩu mới
            </button>
          </div>
        </form>
      </Modal>

      {/* Modal: API Keys Management */}
      <Modal
        isOpen={isApiKeysModalOpen && selectedUser !== null}
        onClose={() => setIsApiKeysModalOpen(false)}
        title="Quản lý API Keys"
        subtitle={
          selectedUser ? (
            <>
              Cấp phát & thu hồi API Key cho <span className="text-sky-300 font-semibold">{selectedUser.username}</span>
            </>
          ) : undefined
        }
        maxWidthClass="max-w-xl"
        icon={
          <div className="p-2 bg-sky-500/10 border border-sky-500/20 rounded-xl text-sky-400">
            <Key className="w-5 h-5" />
          </div>
        }
        footer={
          <button
            type="button"
            onClick={() => setIsApiKeysModalOpen(false)}
            className="px-4 py-2 bg-slate-800 hover:bg-slate-700 text-slate-200 rounded-lg text-xs font-semibold transition"
          >
            Đóng
          </button>
        }
      >
        <div className="space-y-5">
          {newlyCreatedKey && (
            <div className="p-4 bg-sky-950/50 border border-sky-500/40 rounded-xl space-y-2">
              <div className="text-xs font-semibold text-sky-300">
                API Key vừa tạo (hãy lưu lại ngay vì chỉ hiển thị một lần):
              </div>
              <div className="flex items-center justify-between bg-slate-950 p-2.5 rounded-lg border border-slate-800">
                <code className="text-xs text-sky-300 break-all select-all font-mono">{newlyCreatedKey}</code>
                <button
                  type="button"
                  onClick={() => copyToClipboard(newlyCreatedKey)}
                  aria-label="Sao chép API Key"
                  className="p-1.5 ml-2 rounded hover:bg-slate-800 text-slate-300 hover:text-white shrink-0"
                >
                  {copiedKey === newlyCreatedKey ? (
                    <Check className="w-4 h-4 text-emerald-400" />
                  ) : (
                    <Copy className="w-4 h-4" />
                  )}
                </button>
              </div>
            </div>
          )}

          <div className="flex items-center gap-3">
            <input
              type="text"
              value={keyDescription}
              onChange={(e) => setKeyDescription(e.target.value)}
              placeholder="Mô tả mục đích (Ví dụ: Script tự động...)"
              className="flex-1 px-3.5 py-2 bg-slate-950 border border-slate-800 rounded-xl text-sm text-slate-100 placeholder-slate-400 focus:outline-none focus:ring-2 focus:ring-sky-500"
            />
            <button
              type="button"
              onClick={handleCreateApiKey}
              className="flex items-center space-x-1.5 px-4 py-2 bg-sky-600 hover:bg-sky-500 text-white rounded-xl text-xs font-semibold transition shrink-0"
            >
              <Plus className="w-4 h-4" />
              <span>Tạo Key mới</span>
            </button>
          </div>

          <div className="space-y-2.5">
            <h4 className="text-xs font-semibold text-slate-400 uppercase tracking-wider">
              Danh sách Keys hiện có ({userApiKeys.length})
            </h4>
            {userApiKeys.length === 0 ? (
              <div className="text-center py-6 text-sm text-slate-400 border border-dashed border-slate-800 rounded-xl">
                Chưa có API Key nào được cấp cho người dùng này.
              </div>
            ) : (
              userApiKeys.map((k) => (
                <div
                  key={k.key}
                  className="p-3 bg-slate-950/60 border border-slate-800 rounded-xl flex items-center justify-between text-sm"
                >
                  <div className="space-y-0.5 min-w-0 pr-3">
                    <div className="flex items-center gap-2">
                      <span className="font-mono text-xs text-slate-200">
                        {k.key.substring(0, 12)}...{k.key.substring(k.key.length - 6)}
                      </span>
                      <span className="text-xs text-slate-400">
                        ({k.description || 'Không có mô tả'})
                      </span>
                    </div>
                    <div className="text-xs text-slate-400 tabular-nums">
                      Tạo lúc: {new Date(k.created_at).toLocaleString('vi-VN')}
                    </div>
                  </div>

                  <div className="flex items-center space-x-2 shrink-0">
                    <button
                      type="button"
                      onClick={() => copyToClipboard(k.key)}
                      aria-label="Sao chép Key"
                      className="p-1.5 rounded-lg bg-slate-800 text-slate-300 hover:text-white transition"
                    >
                      {copiedKey === k.key ? <Check className="w-3.5 h-3.5 text-emerald-400" /> : <Copy className="w-3.5 h-3.5" />}
                    </button>
                    <button
                      type="button"
                      onClick={() => setConfirmRevokeKey(k.key)}
                      aria-label="Thu hồi Key"
                      className="p-1.5 rounded-lg bg-slate-800 text-slate-300 hover:text-rose-300 hover:bg-rose-500/10 transition"
                    >
                      <Trash2 className="w-3.5 h-3.5" />
                    </button>
                  </div>
                </div>
              ))
            )}
          </div>
        </div>
      </Modal>

      <ConfirmModal
        isOpen={confirmDeleteUser !== null}
        onClose={() => setConfirmDeleteUser(null)}
        onConfirm={executeDeleteUser}
        title="Xóa tài khoản vĩnh viễn?"
        message={`Xác nhận xóa vĩnh viễn tài khoản '${confirmDeleteUser?.username || ''}'? Người dùng sẽ không thể đăng nhập lại.`}
        confirmText="Xóa tài khoản"
        confirmVariant="danger"
      />

      <ConfirmModal
        isOpen={confirmRevokeKey !== null}
        onClose={() => setConfirmRevokeKey(null)}
        onConfirm={executeRevokeApiKey}
        title="Thu hồi API Key?"
        message="Mọi tích hợp hoặc script đang sử dụng API Key này sẽ bị từ chối truy cập ngay lập tức."
        confirmText="Thu hồi Key"
        confirmVariant="danger"
      />
    </div>
  );
};
