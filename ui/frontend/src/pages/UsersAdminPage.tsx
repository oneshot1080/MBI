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
  Plus,
  X,
} from 'lucide-react';
import { UserRecord, UserApiKey } from '../types';
import { api } from '../api';
import { useAuth } from '../lib/AuthContext';

export const UsersAdminPage: React.FC = () => {
  const { user: currentUser } = useAuth();
  const [users, setUsers] = useState<UserRecord[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [successMsg, setSuccessMsg] = useState<string | null>(null);

  // Modals state
  const [isCreateModalOpen, setIsCreateModalOpen] = useState(false);
  const [isResetPwdModalOpen, setIsResetPwdModalOpen] = useState(false);
  const [isApiKeysModalOpen, setIsApiKeysModalOpen] = useState(false);
  const [selectedUser, setSelectedUser] = useState<UserRecord | null>(null);

  // Form states
  const [newUsername, setNewUsername] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [newRole, setNewRole] = useState<'admin' | 'operator' | 'viewer'>('viewer');
  const [resetPasswordVal, setResetPasswordVal] = useState('');

  // API Keys state
  const [userApiKeys, setUserApiKeys] = useState<UserApiKey[]>([]);
  const [keyDescription, setKeyDescription] = useState('');
  const [copiedKey, setCopiedKey] = useState<string | null>(null);
  const [newlyCreatedKey, setNewlyCreatedKey] = useState<string | null>(null);

  const showNotification = (msg: string, isError = false) => {
    if (isError) {
      setError(msg);
      setTimeout(() => setError(null), 5000);
    } else {
      setSuccessMsg(msg);
      setTimeout(() => setSuccessMsg(null), 4000);
    }
  };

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
  }, []);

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

  const handleDeleteUser = async (targetUser: UserRecord) => {
    if (targetUser.id === currentUser?.id) {
      showNotification('Bạn không thể tự xóa tài khoản của chính mình', true);
      return;
    }
    if (!window.confirm(`Bạn có chắc chắn muốn xóa vĩnh viễn tài khoản '${targetUser.username}'?`)) {
      return;
    }
    try {
      await api.deleteUser(targetUser.id);
      showNotification(`Đã xóa tài khoản '${targetUser.username}' thành công`);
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

  const handleRevokeApiKey = async (key: string) => {
    if (!selectedUser) return;
    if (!window.confirm('Bạn có chắc chắn muốn thu hồi API Key này?')) return;
    try {
      await api.revokeApiKey(key);
      const listRes = await api.getUserApiKeys(selectedUser.id);
      setUserApiKeys(listRes.api_keys || []);
      showNotification('Đã thu hồi API Key');
    } catch (err: any) {
      showNotification(err.message || 'Lỗi khi thu hồi API Key', true);
    }
  };

  const copyToClipboard = (text: string) => {
    navigator.clipboard.writeText(text);
    setCopiedKey(text);
    setTimeout(() => setCopiedKey(null), 2500);
  };

  const counts = {
    total: users.length,
    admin: users.filter((u) => u.role === 'admin').length,
    operator: users.filter((u) => u.role === 'operator').length,
    viewer: users.filter((u) => u.role === 'viewer').length,
  };

  return (
    <div className="p-8 max-w-7xl mx-auto space-y-6">
      {/* Page Header */}
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4 pb-6 border-b border-slate-800">
        <div>
          <div className="flex items-center space-x-3">
            <div className="p-2.5 bg-purple-500/10 border border-purple-500/20 rounded-xl text-purple-400">
              <Users className="w-6 h-6" />
            </div>
            <div>
              <h1 className="text-2xl font-bold text-white tracking-tight">Quản trị Người dùng & Phân quyền</h1>
              <p className="text-sm text-slate-400 mt-0.5">
                Quản lý tài khoản, vai trò RBAC (PyCasbin) và cấp phát API Key hệ thống
              </p>
            </div>
          </div>
        </div>

        <div className="flex items-center space-x-3">
          <button
            onClick={loadUsers}
            disabled={loading}
            className="flex items-center space-x-2 px-3.5 py-2 bg-slate-800 hover:bg-slate-700 active:bg-slate-800 text-slate-200 rounded-xl text-sm font-medium border border-slate-700 transition"
          >
            <RefreshCw className={`w-4 h-4 ${loading ? 'animate-spin text-purple-400' : ''}`} />
            <span>Làm mới</span>
          </button>

          <button
            onClick={() => setIsCreateModalOpen(true)}
            className="flex items-center space-x-2 px-4 py-2 bg-purple-600 hover:bg-purple-500 active:bg-purple-700 text-white rounded-xl text-sm font-semibold shadow-lg shadow-purple-500/20 transition"
          >
            <UserPlus className="w-4 h-4" />
            <span>Thêm tài khoản</span>
          </button>
        </div>
      </div>

      {/* Notifications */}
      {error && (
        <div className="p-4 bg-rose-500/10 border border-rose-500/30 rounded-xl text-rose-300 text-sm flex items-center justify-between animate-in fade-in">
          <div className="flex items-center space-x-3">
            <AlertTriangle className="w-5 h-5 text-rose-400 shrink-0" />
            <span>{error}</span>
          </div>
          <button onClick={() => setError(null)} className="text-rose-400 hover:text-white">
            <X className="w-4 h-4" />
          </button>
        </div>
      )}

      {successMsg && (
        <div className="p-4 bg-emerald-500/10 border border-emerald-500/30 rounded-xl text-emerald-300 text-sm flex items-center justify-between animate-in fade-in">
          <div className="flex items-center space-x-3">
            <CheckCircle2 className="w-5 h-5 text-emerald-400 shrink-0" />
            <span>{successMsg}</span>
          </div>
          <button onClick={() => setSuccessMsg(null)} className="text-emerald-400 hover:text-white">
            <X className="w-4 h-4" />
          </button>
        </div>
      )}

      {/* Metric Cards */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        <div className="bg-slate-900/60 border border-slate-800 rounded-xl p-5 shadow-sm">
          <div className="flex items-center justify-between text-slate-400 text-xs font-semibold uppercase tracking-wider">
            <span>Tổng người dùng</span>
            <Users className="w-4 h-4 text-slate-400" />
          </div>
          <div className="mt-2 text-3xl font-extrabold text-white">{counts.total}</div>
        </div>

        <div className="bg-slate-900/60 border border-purple-500/20 rounded-xl p-5 shadow-sm">
          <div className="flex items-center justify-between text-purple-400 text-xs font-semibold uppercase tracking-wider">
            <span>Quản trị viên (Admin)</span>
            <ShieldAlert className="w-4 h-4 text-purple-400" />
          </div>
          <div className="mt-2 text-3xl font-extrabold text-purple-400">{counts.admin}</div>
          <p className="text-[11px] text-slate-400 mt-1">Toàn quyền hệ thống & RBAC</p>
        </div>

        <div className="bg-slate-900/60 border border-sky-500/20 rounded-xl p-5 shadow-sm">
          <div className="flex items-center justify-between text-sky-400 text-xs font-semibold uppercase tracking-wider">
            <span>Vận hành viên (Operator)</span>
            <Shield className="w-4 h-4 text-sky-400" />
          </div>
          <div className="mt-2 text-3xl font-extrabold text-sky-400">{counts.operator}</div>
          <p className="text-[11px] text-slate-400 mt-1">Quản lý Incidents & Rules</p>
        </div>

        <div className="bg-slate-900/60 border border-slate-700/50 rounded-xl p-5 shadow-sm">
          <div className="flex items-center justify-between text-slate-400 text-xs font-semibold uppercase tracking-wider">
            <span>Người xem (Viewer)</span>
            <ShieldCheck className="w-4 h-4 text-slate-400" />
          </div>
          <div className="mt-2 text-3xl font-extrabold text-slate-200">{counts.viewer}</div>
          <p className="text-[11px] text-slate-400 mt-1">Chỉ đọc dữ liệu (Read-only)</p>
        </div>
      </div>

      {/* Users Table */}
      <div className="bg-slate-900/60 border border-slate-800 rounded-xl overflow-hidden shadow-sm">
        <div className="p-4 border-b border-slate-800 flex items-center justify-between">
          <h2 className="text-sm font-semibold text-slate-200">Danh sách tài khoản hệ thống</h2>
          <span className="text-xs text-slate-400">Hiển thị {users.length} tài khoản</span>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full text-left border-collapse text-sm">
            <thead>
              <tr className="border-b border-slate-800 text-xs font-semibold text-slate-400 uppercase tracking-wider bg-slate-950/40">
                <th className="py-3 px-4">Tên tài khoản</th>
                <th className="py-3 px-4">Vai trò (Role)</th>
                <th className="py-3 px-4">Trạng thái</th>
                <th className="py-3 px-4">Ngày tạo</th>
                <th className="py-3 px-4 text-right">Thao tác</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/60 text-slate-300">
              {users.map((u) => {
                const isCurrent = u.id === currentUser?.id;
                return (
                  <tr key={u.id} className="hover:bg-slate-800/30 transition">
                    <td className="py-3 px-4">
                      <div className="flex items-center space-x-3">
                        <div className="w-8 h-8 rounded-lg bg-slate-800 border border-slate-700 flex items-center justify-center font-bold text-slate-300">
                          {u.username.charAt(0).toUpperCase()}
                        </div>
                        <div>
                          <div className="font-medium text-white flex items-center gap-2">
                            <span>{u.username}</span>
                            {isCurrent && (
                              <span className="text-[10px] bg-blue-500/20 text-blue-300 border border-blue-500/30 px-1.5 py-0.2 rounded font-semibold">
                                Bạn
                              </span>
                            )}
                          </div>
                          <span className="text-xs text-slate-400">UID: #{u.id}</span>
                        </div>
                      </div>
                    </td>

                    <td className="py-3 px-4">
                      <select
                        value={u.role}
                        onChange={(e) => handleRoleChange(u, e.target.value)}
                        disabled={isCurrent}
                        className={`text-xs font-bold uppercase rounded-lg px-2.5 py-1 border focus:outline-none cursor-pointer ${
                          u.role === 'admin'
                            ? 'bg-purple-500/10 text-purple-400 border-purple-500/30'
                            : u.role === 'operator'
                            ? 'bg-sky-500/10 text-sky-400 border-sky-500/30'
                            : 'bg-slate-500/10 text-slate-400 border-slate-500/30'
                        } ${isCurrent ? 'cursor-not-allowed opacity-80' : ''}`}
                      >
                        <option value="admin" className="bg-slate-900 text-purple-400">ADMIN</option>
                        <option value="operator" className="bg-slate-900 text-sky-400">OPERATOR</option>
                        <option value="viewer" className="bg-slate-900 text-slate-300">VIEWER</option>
                      </select>
                    </td>

                    <td className="py-3 px-4">
                      <button
                        onClick={() => handleToggleStatus(u)}
                        disabled={isCurrent}
                        className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs font-medium border transition ${
                          u.is_active
                            ? 'bg-emerald-500/10 text-emerald-400 border-emerald-500/30 hover:bg-emerald-500/20'
                            : 'bg-rose-500/10 text-rose-400 border-rose-500/30 hover:bg-rose-500/20'
                        } ${isCurrent ? 'cursor-not-allowed opacity-80' : ''}`}
                        title={isCurrent ? 'Không thể vô hiệu hóa chính mình' : 'Nhấn để bật/tắt'}
                      >
                        {u.is_active ? <CheckCircle2 className="w-3.5 h-3.5" /> : <XCircle className="w-3.5 h-3.5" />}
                        <span>{u.is_active ? 'Kích hoạt' : 'Vô hiệu hóa'}</span>
                      </button>
                    </td>

                    <td className="py-3 px-4 text-xs text-slate-400">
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
                          onClick={() => openApiKeysModal(u)}
                          className="p-1.5 rounded-lg bg-slate-800 text-slate-300 hover:text-sky-400 hover:bg-sky-500/10 border border-slate-700 transition"
                          title="Quản lý API Keys"
                        >
                          <Key className="w-4 h-4" />
                        </button>

                        <button
                          onClick={() => {
                            setSelectedUser(u);
                            setResetPasswordVal('');
                            setIsResetPwdModalOpen(true);
                          }}
                          className="p-1.5 rounded-lg bg-slate-800 text-slate-300 hover:text-amber-400 hover:bg-amber-500/10 border border-slate-700 transition"
                          title="Đặt lại mật khẩu"
                        >
                          <Lock className="w-4 h-4" />
                        </button>

                        <button
                          onClick={() => handleDeleteUser(u)}
                          disabled={isCurrent}
                          className={`p-1.5 rounded-lg bg-slate-800 text-slate-400 hover:text-rose-400 hover:bg-rose-500/10 border border-slate-700 transition ${
                            isCurrent ? 'opacity-30 cursor-not-allowed hover:bg-slate-800 hover:text-slate-400' : ''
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
      {isCreateModalOpen && (
        <div className="fixed inset-0 z-50 bg-black/60 backdrop-blur-sm flex items-center justify-center p-4">
          <div className="bg-slate-900 border border-slate-800 rounded-2xl w-full max-w-md p-6 shadow-2xl relative">
            <button
              onClick={() => setIsCreateModalOpen(false)}
              className="absolute top-4 right-4 text-slate-400 hover:text-white"
            >
              <X className="w-5 h-5" />
            </button>

            <div className="flex items-center space-x-3 mb-6">
              <div className="p-2.5 bg-purple-500/10 border border-purple-500/20 rounded-xl text-purple-400">
                <UserPlus className="w-5 h-5" />
              </div>
              <div>
                <h3 className="text-lg font-bold text-white">Thêm tài khoản mới</h3>
                <p className="text-xs text-slate-400">Tạo tài khoản và phân quyền vai trò người dùng</p>
              </div>
            </div>

            <form onSubmit={handleCreateUser} className="space-y-4">
              <div>
                <label className="block text-xs font-semibold text-slate-300 uppercase tracking-wider mb-1.5">
                  Tên đăng nhập
                </label>
                <input
                  type="text"
                  required
                  value={newUsername}
                  onChange={(e) => setNewUsername(e.target.value)}
                  placeholder="Ví dụ: operator_sec"
                  className="w-full px-3.5 py-2.5 bg-slate-950 border border-slate-800 rounded-xl text-sm text-slate-100 placeholder-slate-500 focus:outline-none focus:ring-2 focus:ring-purple-500/50"
                  autoFocus
                />
              </div>

              <div>
                <label className="block text-xs font-semibold text-slate-300 uppercase tracking-wider mb-1.5">
                  Mật khẩu khởi tạo
                </label>
                <input
                  type="password"
                  required
                  value={newPassword}
                  onChange={(e) => setNewPassword(e.target.value)}
                  placeholder="Tối thiểu 6 ký tự"
                  className="w-full px-3.5 py-2.5 bg-slate-950 border border-slate-800 rounded-xl text-sm text-slate-100 placeholder-slate-500 focus:outline-none focus:ring-2 focus:ring-purple-500/50"
                />
              </div>

              <div>
                <label className="block text-xs font-semibold text-slate-300 uppercase tracking-wider mb-1.5">
                  Vai trò (Role)
                </label>
                <select
                  value={newRole}
                  onChange={(e) => setNewRole(e.target.value as any)}
                  className="w-full px-3.5 py-2.5 bg-slate-950 border border-slate-800 rounded-xl text-sm text-slate-100 focus:outline-none focus:ring-2 focus:ring-purple-500/50"
                >
                  <option value="viewer">VIEWER - Chỉ xem dữ liệu (Read-only)</option>
                  <option value="operator">OPERATOR - Vận hành (Sửa incident, chạy pipeline)</option>
                  <option value="admin">ADMIN - Toàn quyền quản trị hệ thống</option>
                </select>
              </div>

              <div className="pt-4 flex items-center justify-end space-x-3">
                <button
                  type="button"
                  onClick={() => setIsCreateModalOpen(false)}
                  className="px-4 py-2 bg-slate-800 hover:bg-slate-700 text-slate-300 rounded-xl text-sm font-medium transition"
                >
                  Hủy
                </button>
                <button
                  type="submit"
                  className="px-5 py-2 bg-purple-600 hover:bg-purple-500 text-white rounded-xl text-sm font-semibold shadow-lg shadow-purple-500/20 transition"
                >
                  Tạo tài khoản
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Modal: Reset Password */}
      {isResetPwdModalOpen && selectedUser && (
        <div className="fixed inset-0 z-50 bg-black/60 backdrop-blur-sm flex items-center justify-center p-4">
          <div className="bg-slate-900 border border-slate-800 rounded-2xl w-full max-w-md p-6 shadow-2xl relative">
            <button
              onClick={() => setIsResetPwdModalOpen(false)}
              className="absolute top-4 right-4 text-slate-400 hover:text-white"
            >
              <X className="w-5 h-5" />
            </button>

            <div className="flex items-center space-x-3 mb-6">
              <div className="p-2.5 bg-amber-500/10 border border-amber-500/20 rounded-xl text-amber-400">
                <Lock className="w-5 h-5" />
              </div>
              <div>
                <h3 className="text-lg font-bold text-white">Đặt lại mật khẩu</h3>
                <p className="text-xs text-slate-400">
                  Cập nhật mật khẩu mới cho tài khoản: <span className="text-amber-400 font-semibold">{selectedUser.username}</span>
                </p>
              </div>
            </div>

            <form onSubmit={handleResetPassword} className="space-y-4">
              <div>
                <label className="block text-xs font-semibold text-slate-300 uppercase tracking-wider mb-1.5">
                  Mật khẩu mới
                </label>
                <input
                  type="password"
                  required
                  value={resetPasswordVal}
                  onChange={(e) => setResetPasswordVal(e.target.value)}
                  placeholder="Tối thiểu 6 ký tự"
                  className="w-full px-3.5 py-2.5 bg-slate-950 border border-slate-800 rounded-xl text-sm text-slate-100 placeholder-slate-500 focus:outline-none focus:ring-2 focus:ring-amber-500/50"
                  autoFocus
                />
              </div>

              <div className="pt-4 flex items-center justify-end space-x-3">
                <button
                  type="button"
                  onClick={() => setIsResetPwdModalOpen(false)}
                  className="px-4 py-2 bg-slate-800 hover:bg-slate-700 text-slate-300 rounded-xl text-sm font-medium transition"
                >
                  Hủy
                </button>
                <button
                  type="submit"
                  className="px-5 py-2 bg-amber-600 hover:bg-amber-500 text-white rounded-xl text-sm font-semibold shadow-lg shadow-amber-500/20 transition"
                >
                  Lưu mật khẩu mới
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Modal: API Keys Management */}
      {isApiKeysModalOpen && selectedUser && (
        <div className="fixed inset-0 z-50 bg-black/60 backdrop-blur-sm flex items-center justify-center p-4">
          <div className="bg-slate-900 border border-slate-800 rounded-2xl w-full max-w-xl p-6 shadow-2xl relative max-h-[90vh] overflow-y-auto">
            <button
              onClick={() => setIsApiKeysModalOpen(false)}
              className="absolute top-4 right-4 text-slate-400 hover:text-white"
            >
              <X className="w-5 h-5" />
            </button>

            <div className="flex items-center space-x-3 mb-6">
              <div className="p-2.5 bg-sky-500/10 border border-sky-500/20 rounded-xl text-sky-400">
                <Key className="w-5 h-5" />
              </div>
              <div>
                <h3 className="text-lg font-bold text-white">Quản lý API Keys</h3>
                <p className="text-xs text-slate-400">
                  Cấp phát và thu hồi API Key cho: <span className="text-sky-400 font-semibold">{selectedUser.username}</span>
                </p>
              </div>
            </div>

            {/* Newly Created Key Display */}
            {newlyCreatedKey && (
              <div className="mb-6 p-4 bg-sky-950/60 border border-sky-500/40 rounded-xl space-y-2">
                <div className="flex items-center justify-between text-xs font-semibold text-sky-400">
                  <span>API Key vừa tạo (Hãy lưu lại ngay vì chỉ hiển thị một lần):</span>
                </div>
                <div className="flex items-center justify-between bg-slate-950 p-2.5 rounded-lg border border-slate-800">
                  <code className="text-xs text-sky-300 break-all select-all font-mono">
                    {newlyCreatedKey}
                  </code>
                  <button
                    onClick={() => copyToClipboard(newlyCreatedKey)}
                    className="p-1.5 ml-2 rounded hover:bg-slate-800 text-slate-400 hover:text-white shrink-0"
                    title="Sao chép"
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

            {/* Create API Key Form */}
            <div className="flex items-center gap-3 mb-6">
              <input
                type="text"
                value={keyDescription}
                onChange={(e) => setKeyDescription(e.target.value)}
                placeholder="Mô tả mục đích (Ví dụ: GitHub Action, CLI script...)"
                className="flex-1 px-3.5 py-2 bg-slate-950 border border-slate-800 rounded-xl text-sm text-slate-100 placeholder-slate-500 focus:outline-none focus:ring-2 focus:ring-sky-500/50"
              />
              <button
                onClick={handleCreateApiKey}
                className="flex items-center space-x-1.5 px-4 py-2 bg-sky-600 hover:bg-sky-500 text-white rounded-xl text-sm font-semibold shadow-md shadow-sky-500/20 transition shrink-0"
              >
                <Plus className="w-4 h-4" />
                <span>Tạo Key mới</span>
              </button>
            </div>

            {/* Key list */}
            <div className="space-y-3">
              <h4 className="text-xs font-semibold text-slate-400 uppercase tracking-wider">
                Danh sách Keys hiện hữu ({userApiKeys.length})
              </h4>
              {userApiKeys.length === 0 ? (
                <div className="text-center py-6 text-sm text-slate-500 border border-dashed border-slate-800 rounded-xl">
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
                        <span className="font-mono text-xs text-slate-300">
                          {k.key.substring(0, 12)}...{k.key.substring(k.key.length - 6)}
                        </span>
                        <span className="text-[11px] text-slate-400 italic">
                          ({k.description || 'Không có mô tả'})
                        </span>
                      </div>
                      <div className="text-[11px] text-slate-400">
                        Tạo lúc: {new Date(k.created_at).toLocaleString('vi-VN')}
                      </div>
                    </div>

                    <div className="flex items-center space-x-2 shrink-0">
                      <button
                        onClick={() => copyToClipboard(k.key)}
                        className="p-1.5 rounded-lg bg-slate-800 text-slate-400 hover:text-white transition"
                        title="Sao chép Key"
                      >
                        {copiedKey === k.key ? <Check className="w-3.5 h-3.5 text-emerald-400" /> : <Copy className="w-3.5 h-3.5" />}
                      </button>
                      <button
                        onClick={() => handleRevokeApiKey(k.key)}
                        className="p-1.5 rounded-lg bg-slate-800 text-slate-400 hover:text-rose-400 hover:bg-rose-500/10 transition"
                        title="Thu hồi Key"
                      >
                        <Trash2 className="w-3.5 h-3.5" />
                      </button>
                    </div>
                  </div>
                ))
              )}
            </div>

            <div className="mt-6 pt-4 border-t border-slate-800 flex justify-end">
              <button
                onClick={() => setIsApiKeysModalOpen(false)}
                className="px-4 py-2 bg-slate-800 hover:bg-slate-700 text-slate-300 rounded-xl text-sm font-medium transition"
              >
                Đóng
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
