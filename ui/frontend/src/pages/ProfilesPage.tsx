import React, { useState } from 'react';
import {
  AlertCircle,
  CheckCircle2,
  ExternalLink,
  Pencil,
  Plus,
  Rocket,
  Trash2,
} from 'lucide-react';
import { api } from '../api';
import { Profile } from '../types';

interface ProfilesPageProps {
  profiles: Profile[];
  activeProfile: string;
  onSelectProfile: (id: string) => void;
  onProfilesChanged: () => Promise<void>;
  onApplyDeployment: () => Promise<void>;
  onNavigate: (tab: 'operations' | 'incidents' | 'rules' | 'config') => void;
}

interface ProfileForm {
  id: string;
  name: string;
  domain: string;
  description: string;
  enabled: boolean;
}

const emptyForm: ProfileForm = {
  id: '',
  name: '',
  domain: '',
  description: '',
  enabled: false,
};

export const ProfilesPage: React.FC<ProfilesPageProps> = ({
  profiles,
  activeProfile,
  onSelectProfile,
  onProfilesChanged,
  onApplyDeployment,
  onNavigate,
}) => {
  const [form, setForm] = useState<ProfileForm>(emptyForm);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [isBusy, setIsBusy] = useState(false);
  const [message, setMessage] = useState<{ text: string; error: boolean } | null>(null);
  const selectedProfile = profiles.find((profile) => profile.id === activeProfile) || null;

  const startCreate = () => {
    setEditingId(null);
    setForm(emptyForm);
    setMessage(null);
  };

  const startEdit = (profile: Profile) => {
    setEditingId(profile.id);
    setForm({
      id: profile.id,
      name: profile.name,
      domain: profile.domain,
      description: profile.description,
      enabled: profile.enabled,
    });
    setMessage(null);
  };

  const submit = async (event: React.FormEvent) => {
    event.preventDefault();
    try {
      setIsBusy(true);
      setMessage(null);
      if (editingId) {
        await api.updateProfile(editingId, {
          name: form.name,
          domain: form.domain,
          description: form.description,
          enabled: form.enabled,
        });
        setMessage({ text: `Đã cập nhật profile '${editingId}'.`, error: false });
      } else {
        const created = await api.createProfile(form);
        onSelectProfile(created.id);
        setMessage({ text: `Đã tạo profile '${created.id}'.`, error: false });
      }
      await onProfilesChanged();
      setEditingId(null);
      setForm(emptyForm);
    } catch (error) {
      setMessage({ text: error instanceof Error ? error.message : 'Thao tác thất bại.', error: true });
    } finally {
      setIsBusy(false);
    }
  };

  const remove = async (profile: Profile) => {
    try {
      setIsBusy(true);
      setMessage(null);
      const preflight = await api.getProfileDeletePreflight(profile.id);
      const activeWarning = preflight.active_units.length
        ? `\nĐang active: ${preflight.active_units.join(', ')}.`
        : '';
      const retained = preflight.retained_paths.length
        ? `\nDữ liệu giữ lại: ${preflight.retained_paths.join(', ')}.`
        : '';
      const confirmed = window.confirm(
        `Xoá profile '${profile.id}'?${activeWarning}${retained}\nBackup cấu hình tại ${preflight.backup_directory}.`,
      );
      if (!confirmed) return;
      const nextProfile = profiles.find((item) => item.id !== profile.id)?.id || '';
      await api.deleteProfile(profile.id);
      onSelectProfile(nextProfile);
      await onProfilesChanged();
      setMessage({ text: `Đã xoá profile '${profile.id}'.`, error: false });
    } catch (error) {
      setMessage({ text: error instanceof Error ? error.message : 'Xoá profile thất bại.', error: true });
    } finally {
      setIsBusy(false);
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-4 md:flex-row md:items-center md:justify-between">
        <div>
          <h2 className="text-xl font-bold tracking-wide text-white">Quản lý Profiles</h2>
          <p className="mt-1 text-xs text-slate-400">
            Quản lý metadata, trạng thái hoạt động và deployment của mọi profile.
          </p>
        </div>
        <div className="flex gap-2">
          <button
            onClick={startCreate}
            className="flex items-center gap-2 rounded-lg bg-sky-600 px-3 py-2 text-xs font-semibold text-white hover:bg-sky-500"
          >
            <Plus className="h-4 w-4" /> Thêm profile
          </button>
          <button
            onClick={() => void onApplyDeployment()}
            disabled={isBusy}
            className="flex items-center gap-2 rounded-lg border border-amber-500/30 bg-amber-500/10 px-3 py-2 text-xs font-semibold text-amber-300 hover:bg-amber-500/20 disabled:opacity-50"
          >
            <Rocket className="h-4 w-4" /> Áp dụng deployment
          </button>
        </div>
      </div>

      {selectedProfile && (
        <section className="rounded-xl border border-sky-500/20 bg-sky-500/5 p-5">
          <div className="flex flex-col gap-4 lg:flex-row lg:items-start lg:justify-between">
            <div>
              <div className="flex items-center gap-2">
                <h3 className="text-lg font-bold text-white">Workspace: {selectedProfile.name}</h3>
                <span className="rounded bg-sky-500/10 px-2 py-0.5 font-mono text-[11px] text-sky-300">
                  {selectedProfile.id}
                </span>
              </div>
              <p className="mt-1 text-xs text-slate-400">{selectedProfile.description || selectedProfile.domain}</p>
            </div>
            <div className="flex flex-wrap gap-2">
              {([
                ['config', 'Cấu hình & prompt'],
                ['rules', 'Rules & catalogs'],
                ['incidents', 'Sự kiện'],
                ['operations', 'Vận hành'],
              ] as const).map(([tab, label]) => (
                <button
                  key={tab}
                  onClick={() => onNavigate(tab)}
                  className="inline-flex items-center gap-1 rounded-lg border border-slate-700 px-3 py-1.5 text-xs text-slate-200 hover:border-sky-500 hover:text-sky-300"
                >
                  {label} <ExternalLink className="h-3 w-3" />
                </button>
              ))}
            </div>
          </div>
          <div className="mt-5 grid grid-cols-2 gap-3 text-xs md:grid-cols-4 lg:grid-cols-8">
            <WorkspaceValue label="Mode" value={selectedProfile.mode} />
            <WorkspaceValue label="Timezone" value={selectedProfile.timezone} />
            <WorkspaceValue label="Nguồn" value={selectedProfile.source?.channel || selectedProfile.source?.type} />
            <WorkspaceValue label="Đích" value={String(selectedProfile.destination?.chat || selectedProfile.destination?.type || '—')} />
            <WorkspaceValue label="Analyzer" value={selectedProfile.analyzer?.model || selectedProfile.analyzer?.vendor} />
            <WorkspaceValue label="Rules" value={String(selectedProfile.metrics?.rules_count ?? '—')} />
            <WorkspaceValue label="Events" value={String(selectedProfile.metrics?.checkpoint || '—')} />
            <WorkspaceValue label="Runtime" value={selectedProfile.runtime_state || 'unknown'} />
          </div>
          <div className="mt-3 rounded-lg border border-slate-800 bg-slate-950/60 px-3 py-2 font-mono text-[11px] text-slate-500">
            DB: {selectedProfile.runtime?.database || selectedProfile.runtime?.database_path || '—'}
          </div>
        </section>
      )}

      {message && (
        <div
          className={`flex items-center gap-2 rounded-xl border p-3 text-xs ${
            message.error
              ? 'border-rose-500/30 bg-rose-500/10 text-rose-300'
              : 'border-emerald-500/30 bg-emerald-500/10 text-emerald-300'
          }`}
        >
          {message.error ? <AlertCircle className="h-4 w-4" /> : <CheckCircle2 className="h-4 w-4" />}
          {message.text}
        </div>
      )}

      <div className="overflow-hidden rounded-xl border border-slate-800 bg-slate-900/70">
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="border-b border-slate-800 bg-slate-950 text-slate-400">
              <tr>
                <th className="px-4 py-3">Profile</th>
                <th className="px-4 py-3">Domain</th>
                <th className="px-4 py-3">Config</th>
                <th className="px-4 py-3">Runtime</th>
                <th className="px-4 py-3">Deployment</th>
                <th className="px-4 py-3 text-right">Thao tác</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800">
              {profiles.map((profile) => (
                <tr key={profile.id} className={profile.id === activeProfile ? 'bg-sky-500/5' : ''}>
                  <td className="px-4 py-3">
                    <button onClick={() => onSelectProfile(profile.id)} className="text-left">
                      <div className="font-semibold text-white">{profile.name}</div>
                      <div className="font-mono text-[11px] text-slate-500">{profile.id}</div>
                    </button>
                  </td>
                  <td className="px-4 py-3 text-slate-300">{profile.domain}</td>
                  <td className="px-4 py-3">
                    <span className={profile.enabled ? 'text-emerald-400' : 'text-slate-500'}>
                      {profile.config_state || (profile.enabled ? 'enabled' : 'disabled')}
                    </span>
                  </td>
                  <td className="px-4 py-3 text-slate-300">{profile.runtime_state || 'unknown'}</td>
                  <td className="px-4 py-3 text-slate-300">{profile.deployment_state || 'unknown'}</td>
                  <td className="px-4 py-3">
                    <div className="flex justify-end gap-2">
                      <button
                        onClick={() => startEdit(profile)}
                        className="rounded-md border border-slate-700 p-1.5 text-slate-300 hover:border-sky-500 hover:text-sky-300"
                        title="Sửa profile"
                      >
                        <Pencil className="h-3.5 w-3.5" />
                      </button>
                      <button
                        onClick={() => void remove(profile)}
                        disabled={isBusy}
                        className="rounded-md border border-rose-500/30 p-1.5 text-rose-300 hover:bg-rose-500/10 disabled:opacity-50"
                        title="Xoá profile"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    </div>
                  </td>
                </tr>
              ))}
              {profiles.length === 0 && (
                <tr>
                  <td colSpan={6} className="px-4 py-10 text-center text-slate-500">
                    Chưa có profile nào.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </div>

      {(editingId !== null || form.id === '') && (
        <form onSubmit={submit} className="space-y-4 rounded-xl border border-slate-800 bg-slate-900/70 p-5">
          <div className="flex items-center justify-between">
            <h3 className="text-sm font-bold text-white">{editingId ? 'Sửa profile' : 'Tạo profile mới'}</h3>
            {editingId && <span className="font-mono text-xs text-slate-500">{editingId}</span>}
          </div>
          <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
            <label className="text-xs text-slate-400">
              ID
              <input
                required
                disabled={editingId !== null}
                value={form.id}
                onChange={(event) => setForm({ ...form, id: event.target.value })}
                placeholder="profile-id"
                className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white outline-none focus:border-sky-500 disabled:opacity-50"
              />
            </label>
            <label className="text-xs text-slate-400">
              Tên hiển thị
              <input
                required
                value={form.name}
                onChange={(event) => setForm({ ...form, name: event.target.value })}
                className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white outline-none focus:border-sky-500"
              />
            </label>
            <label className="text-xs text-slate-400">
              Domain
              <input
                required
                value={form.domain}
                onChange={(event) => setForm({ ...form, domain: event.target.value })}
                className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white outline-none focus:border-sky-500"
              />
            </label>
            <label className="flex items-center gap-2 self-end pb-2 text-xs text-slate-300">
              <input
                type="checkbox"
                checked={form.enabled}
                onChange={(event) => setForm({ ...form, enabled: event.target.checked })}
              />
              Bật profile sau khi lưu
            </label>
          </div>
          <label className="block text-xs text-slate-400">
            Mô tả
            <textarea
              rows={3}
              value={form.description}
              onChange={(event) => setForm({ ...form, description: event.target.value })}
              className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white outline-none focus:border-sky-500"
            />
          </label>
          <div className="flex justify-end gap-2">
            <button
              type="button"
              onClick={() => {
                setEditingId(null);
                setForm(emptyForm);
              }}
              className="rounded-lg border border-slate-700 px-3 py-2 text-xs text-slate-300 hover:bg-slate-800"
            >
              Huỷ
            </button>
            <button
              type="submit"
              disabled={isBusy}
              className="rounded-lg bg-emerald-600 px-4 py-2 text-xs font-semibold text-white hover:bg-emerald-500 disabled:opacity-50"
            >
              {isBusy ? 'Đang lưu...' : 'Lưu profile'}
            </button>
          </div>
        </form>
      )}
    </div>
  );
};

const WorkspaceValue: React.FC<{ label: string; value?: string | null }> = ({ label, value }) => (
  <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-3">
    <div className="text-[10px] uppercase tracking-wide text-slate-500">{label}</div>
    <div className="mt-1 truncate font-semibold text-slate-200">{value || '—'}</div>
  </div>
);
