import React, { useState } from 'react';
import {
  Sliders,
  Plus,
  Trash2,
  Code2,
  Table as TableIcon,
  Check,
  Save,
  AlertCircle,
} from 'lucide-react';
import { RuleEntry, RulesData } from '../types';
import { api } from '../api';

interface RulesPageProps {
  rulesData: RulesData | null;
  activeProfile: string;
  onRefresh: () => void;
}

export const RulesPage: React.FC<RulesPageProps> = ({
  rulesData,
  activeProfile,
  onRefresh,
}) => {
  const [viewMode, setViewMode] = useState<'structured' | 'raw'>('structured');
  const [rawContent, setRawContent] = useState<string>('');
  const [isSavingRaw, setIsSavingRaw] = useState(false);
  const [rawMessage, setRawMessage] = useState<{ text: string; isError: boolean } | null>(null);

  // New Rule Modal State
  const [isAddModalOpen, setIsAddModalOpen] = useState(false);
  const [newRuleId, setNewRuleId] = useState('');
  const [newRulePriority, setNewRulePriority] = useState('medium');
  const [newRuleDesc, setNewRuleDesc] = useState('');
  const [isSubmittingNew, setIsSubmittingNew] = useState(false);
  const [addError, setAddError] = useState<string | null>(null);

  const handleToggle = async (rule: RuleEntry) => {
    try {
      await api.toggleRuleEntry(activeProfile, rule.id, !rule.enabled);
      onRefresh();
    } catch (err: any) {
      alert(`Lỗi bật/tắt luật: ${err.message}`);
    }
  };

  const handleDelete = async (ruleId: string) => {
    if (!window.confirm(`Bạn có chắc chắn muốn xóa luật '${ruleId}'?`)) return;
    try {
      await api.deleteRuleEntry(activeProfile, ruleId);
      onRefresh();
    } catch (err: any) {
      alert(`Lỗi xóa luật: ${err.message}`);
    }
  };

  const handleOpenRaw = async () => {
    try {
      const data = await api.getRawRules(activeProfile);
      setRawContent(data.raw_content);
      setViewMode('raw');
      setRawMessage(null);
    } catch (err: any) {
      alert(`Không thể tải file TOML: ${err.message}`);
    }
  };

  const handleSaveRaw = async () => {
    try {
      setIsSavingRaw(true);
      setRawMessage(null);
      await api.saveRawRules(activeProfile, rawContent);
      setRawMessage({ text: 'Lưu ruleset TOML thành công!', isError: false });
      onRefresh();
    } catch (err: any) {
      setRawMessage({ text: `Lỗi lưu TOML: ${err.message}`, isError: true });
    } finally {
      setIsSavingRaw(false);
    }
  };

  const handleCreateRule = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      setIsSubmittingNew(true);
      setAddError(null);
      await api.addRuleEntry(activeProfile, {
        id: newRuleId.trim(),
        priority: newRulePriority,
        description: newRuleDesc.trim(),
        enabled: true,
      });
      setIsAddModalOpen(false);
      setNewRuleId('');
      setNewRuleDesc('');
      onRefresh();
    } catch (err: any) {
      setAddError(err.message);
    } finally {
      setIsSubmittingNew(false);
    }
  };

  const getPriorityBadge = (p: string) => {
    switch (p.toLowerCase()) {
      case 'critical':
        return (
          <span className="px-2 py-0.5 rounded text-[11px] font-bold uppercase bg-rose-500/10 text-rose-400 border border-rose-500/30">
            Critical
          </span>
        );
      case 'high':
        return (
          <span className="px-2 py-0.5 rounded text-[11px] font-bold uppercase bg-amber-500/10 text-amber-400 border border-amber-500/30">
            High
          </span>
        );
      case 'medium':
        return (
          <span className="px-2 py-0.5 rounded text-[11px] font-bold uppercase bg-sky-500/10 text-sky-400 border border-sky-500/30">
            Medium
          </span>
        );
      default:
        return (
          <span className="px-2 py-0.5 rounded text-[11px] font-bold uppercase bg-slate-700/50 text-slate-300 border border-slate-600/30">
            {p}
          </span>
        );
    }
  };

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div>
          <div className="flex items-center space-x-2">
            <h2 className="text-xl font-bold text-white tracking-wide">
              Quản Lý Bộ Luật An Toàn (Security Ruleset)
            </h2>
            <span className="px-2 py-0.5 rounded text-xs font-semibold uppercase bg-sky-500/20 text-sky-400 border border-sky-500/30">
              {activeProfile.toUpperCase()}
            </span>
          </div>
          <p className="text-xs text-slate-400 mt-1">
            File rules: <code className="text-slate-300 font-mono">{rulesData?.file_path || 'rules.toml'}</code>
          </p>
        </div>

        <div className="flex items-center space-x-3">
          <div className="flex items-center bg-slate-900 border border-slate-800 rounded-lg p-1">
            <button
              onClick={() => setViewMode('structured')}
              className={`flex items-center space-x-1.5 px-3 py-1.5 rounded-md text-xs font-medium transition ${
                viewMode === 'structured'
                  ? 'bg-sky-600 text-white shadow-sm'
                  : 'text-slate-400 hover:text-slate-200'
              }`}
            >
              <TableIcon className="w-3.5 h-3.5" />
              <span>Dạng bảng</span>
            </button>
            <button
              onClick={handleOpenRaw}
              className={`flex items-center space-x-1.5 px-3 py-1.5 rounded-md text-xs font-medium transition ${
                viewMode === 'raw'
                  ? 'bg-sky-600 text-white shadow-sm'
                  : 'text-slate-400 hover:text-slate-200'
              }`}
            >
              <Code2 className="w-3.5 h-3.5" />
              <span>Sửa mã TOML</span>
            </button>
          </div>

          {viewMode === 'structured' && (
            <button
              onClick={() => setIsAddModalOpen(true)}
              className="px-3.5 py-2 rounded-lg text-xs font-semibold bg-sky-600 hover:bg-sky-500 text-white transition shadow-sm flex items-center space-x-1.5"
            >
              <Plus className="w-3.5 h-3.5" />
              <span>Thêm luật mới</span>
            </button>
          )}
        </div>
      </div>

      {/* Content Body */}
      {viewMode === 'structured' ? (
        <div className="bg-slate-900/70 border border-slate-800 rounded-xl overflow-hidden shadow-sm">
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="bg-slate-950/60 text-xs uppercase text-slate-400 border-b border-slate-800 font-semibold">
                <tr>
                  <th className="px-5 py-3 w-16">Bật/Tắt</th>
                  <th className="px-5 py-3">Mã Luật (ID)</th>
                  <th className="px-5 py-3">Mức Độ</th>
                  <th className="px-5 py-3">Mô Tả Tiêu Chí</th>
                  <th className="px-5 py-3 text-right">Hành Động</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/60 text-xs">
                {rulesData?.rules.map((rule) => (
                  <tr
                    key={rule.id}
                    className={`hover:bg-slate-800/30 transition ${
                      !rule.enabled ? 'opacity-50' : ''
                    }`}
                  >
                    <td className="px-5 py-4">
                      <button
                        onClick={() => handleToggle(rule)}
                        className={`w-9 h-5 rounded-full transition-colors relative flex items-center p-0.5 ${
                          rule.enabled ? 'bg-sky-600' : 'bg-slate-700'
                        }`}
                      >
                        <span
                          className={`w-4 h-4 rounded-full bg-white transition-transform ${
                            rule.enabled ? 'translate-x-4' : 'translate-x-0'
                          }`}
                        />
                      </button>
                    </td>
                    <td className="px-5 py-4 font-mono font-bold text-slate-200">
                      {rule.id}
                    </td>
                    <td className="px-5 py-4">{getPriorityBadge(rule.priority)}</td>
                    <td className="px-5 py-4 text-slate-300 font-sans max-w-md leading-relaxed">
                      {rule.description}
                    </td>
                    <td className="px-5 py-4 text-right font-sans">
                      <button
                        onClick={() => handleDelete(rule.id)}
                        className="p-1.5 rounded text-slate-400 hover:text-rose-400 hover:bg-rose-500/10 transition"
                        title="Xóa luật này"
                      >
                        <Trash2 className="w-4 h-4" />
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      ) : (
        /* Raw TOML Editor */
        <div className="space-y-4">
          {rawMessage && (
            <div
              className={`p-3 rounded-lg text-xs flex items-center space-x-2 ${
                rawMessage.isError
                  ? 'bg-rose-500/10 border border-rose-500/30 text-rose-300'
                  : 'bg-emerald-500/10 border border-emerald-500/30 text-emerald-300'
              }`}
            >
              <AlertCircle className="w-4 h-4 shrink-0" />
              <span>{rawMessage.text}</span>
            </div>
          )}

          <div className="bg-slate-950 border border-slate-800 rounded-xl overflow-hidden shadow-inner">
            <div className="p-3 bg-slate-900 border-b border-slate-800 flex items-center justify-between">
              <span className="text-xs font-mono text-slate-400">
                Chỉnh sửa trực tiếp file rules.toml
              </span>
              <button
                onClick={handleSaveRaw}
                disabled={isSavingRaw}
                className="px-3 py-1.5 rounded-lg text-xs font-semibold bg-emerald-600 hover:bg-emerald-500 text-white transition flex items-center space-x-1.5 shadow-sm"
              >
                <Save className="w-3.5 h-3.5" />
                <span>{isSavingRaw ? 'Đang lưu...' : 'Lưu thay đổi TOML'}</span>
              </button>
            </div>
            <textarea
              rows={22}
              value={rawContent}
              onChange={(e) => setRawContent(e.target.value)}
              className="w-full bg-slate-950 p-4 font-mono text-xs text-slate-200 focus:outline-none resize-none leading-relaxed"
              spellCheck={false}
            />
          </div>
        </div>
      )}

      {/* Add Rule Modal */}
      {isAddModalOpen && (
        <div className="fixed inset-0 z-50 bg-black/70 backdrop-blur-sm flex items-center justify-center p-4">
          <div className="bg-slate-900 border border-slate-800 rounded-xl shadow-2xl max-w-md w-full p-6 space-y-4">
            <h3 className="text-base font-bold text-white">Thêm Quy Tắc Cảnh Báo Mới</h3>
            {addError && (
              <div className="p-2.5 rounded bg-rose-500/10 border border-rose-500/30 text-rose-300 text-xs">
                {addError}
              </div>
            )}
            <form onSubmit={handleCreateRule} className="space-y-4">
              <div>
                <label className="block text-xs font-medium text-slate-300 mb-1">
                  Mã Quy Tắc (Rule ID)
                </label>
                <input
                  type="text"
                  required
                  placeholder="e.g. rule-critical-cve"
                  value={newRuleId}
                  onChange={(e) => setNewRuleId(e.target.value)}
                  className="w-full bg-slate-950 border border-slate-800 rounded-lg p-2.5 text-xs text-slate-200 focus:outline-none focus:border-sky-500 font-mono"
                />
              </div>

              <div>
                <label className="block text-xs font-medium text-slate-300 mb-1">
                  Mức Độ Ưu Tiên (Priority)
                </label>
                <select
                  value={newRulePriority}
                  onChange={(e) => setNewRulePriority(e.target.value)}
                  className="w-full bg-slate-950 border border-slate-800 rounded-lg p-2.5 text-xs text-slate-200 focus:outline-none focus:border-sky-500"
                >
                  <option value="critical">Critical</option>
                  <option value="high">High</option>
                  <option value="medium">Medium</option>
                  <option value="low">Low</option>
                </select>
              </div>

              <div>
                <label className="block text-xs font-medium text-slate-300 mb-1">
                  Mô Tả Quy Tắc
                </label>
                <textarea
                  rows={3}
                  required
                  placeholder="Mô tả tiêu chí kích hoạt và điều kiện phân loại..."
                  value={newRuleDesc}
                  onChange={(e) => setNewRuleDesc(e.target.value)}
                  className="w-full bg-slate-950 border border-slate-800 rounded-lg p-2.5 text-xs text-slate-200 focus:outline-none focus:border-sky-500"
                />
              </div>

              <div className="pt-2 flex items-center justify-end space-x-3">
                <button
                  type="button"
                  onClick={() => setIsAddModalOpen(false)}
                  className="px-4 py-2 text-xs font-medium rounded-lg text-slate-300 hover:bg-slate-800 transition"
                >
                  Hủy
                </button>
                <button
                  type="submit"
                  disabled={isSubmittingNew}
                  className="px-4 py-2 text-xs font-semibold rounded-lg bg-sky-600 hover:bg-sky-500 text-white transition shadow-sm"
                >
                  {isSubmittingNew ? 'Đang thêm...' : 'Lưu quy tắc'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
};
