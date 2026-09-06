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
  Edit3,
  Search,
} from 'lucide-react';
import { RuleEntry, RulesData } from '../types';
import { api } from '../api';

interface RulesPageProps {
  rulesData: RulesData | null;
  activeProfile: string;
  onRefresh: () => void | Promise<void>;
}

export const RulesPage: React.FC<RulesPageProps> = ({
  rulesData,
  activeProfile,
  onRefresh,
}) => {
  const [viewMode, setViewMode] = useState<'structured' | 'raw' | 'catalogs'>('structured');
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
  const [search, setSearch] = useState('');
  const [priorityFilter, setPriorityFilter] = useState('all');
  const [editingRule, setEditingRule] = useState<RuleEntry | null>(null);
  const [editPriority, setEditPriority] = useState('medium');
  const [editDescription, setEditDescription] = useState('');
  const [editCriteria, setEditCriteria] = useState('');
  const [editEnabled, setEditEnabled] = useState(true);
  const [editError, setEditError] = useState<string | null>(null);
  const [selectedCatalog, setSelectedCatalog] = useState('');
  const [catalogItems, setCatalogItems] = useState('');
  const [catalogMessage, setCatalogMessage] = useState<string | null>(null);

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

  const handleOpenEdit = (rule: RuleEntry) => {
    setEditingRule(rule);
    setEditPriority(rule.priority);
    setEditDescription(rule.description);
    setEditCriteria(rule.criteria ? JSON.stringify(rule.criteria, null, 2) : '{}');
    setEditEnabled(rule.enabled);
    setEditError(null);
  };

  const handleSaveEdit = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!editingRule) return;
    try {
      const criteria = JSON.parse(editCriteria || '{}') as Record<string, unknown>;
      await api.updateRuleEntry(activeProfile, editingRule.id, {
        priority: editPriority,
        description: editDescription.trim(),
        enabled: editEnabled,
        criteria,
      });
      setEditingRule(null);
      await onRefresh();
    } catch (err: any) {
      setEditError(err.message);
    }
  };

  const handleSelectCatalog = (name: string) => {
    setSelectedCatalog(name);
    setCatalogItems((rulesData?.catalogs[name] || []).join('\n'));
    setCatalogMessage(null);
  };

  const handleSaveCatalog = async () => {
    if (!selectedCatalog) return;
    try {
      const result = await api.updateCatalog(
        activeProfile,
        selectedCatalog,
        catalogItems.split(/\r?\n/).map((item) => item.trim()).filter(Boolean),
      );
      setCatalogMessage(`${result.message} (deployment pending)`);
      await onRefresh();
    } catch (err: any) {
      setCatalogMessage(`Lỗi lưu catalog: ${err.message}`);
    }
  };

  const filteredRules = (rulesData?.rules || []).filter((rule) => {
    const query = search.trim().toLowerCase();
    const matchesSearch = !query || rule.id.toLowerCase().includes(query) || rule.description.toLowerCase().includes(query);
    const matchesPriority = priorityFilter === 'all' || rule.priority === priorityFilter;
    return matchesSearch && matchesPriority;
  });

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
              onClick={() => setViewMode('catalogs')}
              className={`flex items-center space-x-1.5 px-3 py-1.5 rounded-md text-xs font-medium transition ${
                viewMode === 'catalogs'
                  ? 'bg-sky-600 text-white shadow-sm'
                  : 'text-slate-400 hover:text-slate-200'
              }`}
            >
              <Sliders className="w-3.5 h-3.5" />
              <span>Catalogs</span>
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
          <div className="flex flex-col gap-2 border-b border-slate-800 bg-slate-950/60 p-4 sm:flex-row">
            <label className="flex flex-1 items-center gap-2 rounded-lg border border-slate-800 bg-slate-950 px-3 py-2 text-xs text-slate-400">
              <Search className="h-4 w-4" />
              <input value={search} onChange={(event) => setSearch(event.target.value)} placeholder="Tìm theo ID hoặc mô tả" className="w-full bg-transparent text-slate-200 outline-none" />
            </label>
            <select value={priorityFilter} onChange={(event) => setPriorityFilter(event.target.value)} className="rounded-lg border border-slate-800 bg-slate-950 px-3 py-2 text-xs text-slate-200">
              <option value="all">Tất cả priority</option>
              {(rulesData?.priorities || []).map((priority) => <option key={priority} value={priority}>{priority}</option>)}
            </select>
          </div>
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
                {filteredRules.map((rule) => (
                  <tr
                    key={rule.id}
                    className={`hover:bg-slate-800/30 transition ${
                      !rule.enabled ? 'opacity-50' : ''
                    }`}
                  >
                    <td className="px-5 py-4">
                      <button
                        onClick={() => handleOpenEdit(rule)}
                        className="mr-2 p-1.5 rounded text-slate-400 hover:text-sky-400 hover:bg-sky-500/10 transition"
                        title="Chỉnh sửa luật này"
                      >
                        <Edit3 className="w-4 h-4" />
                      </button>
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
      ) : viewMode === 'raw' ? (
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
      ) : (
        <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
          <div className="space-y-2 rounded-xl border border-slate-800 bg-slate-900/70 p-3">
            <div className="px-2 py-2 text-xs font-semibold uppercase tracking-wider text-slate-400">Catalogs ({Object.keys(rulesData?.catalogs || {}).length})</div>
            {Object.keys(rulesData?.catalogs || {}).map((name) => (
              <button key={name} onClick={() => handleSelectCatalog(name)} className={`w-full rounded-lg p-2 text-left text-xs ${selectedCatalog === name ? 'bg-sky-600 text-white' : 'text-slate-300 hover:bg-slate-800'}`}>
                {name}<span className="float-right text-slate-500">{rulesData?.catalogs[name].length}</span>
              </button>
            ))}
          </div>
          <div className="lg:col-span-2 rounded-xl border border-slate-800 bg-slate-900/70 p-5">
            {selectedCatalog ? (
              <>
                <div className="mb-3 flex items-center justify-between"><h3 className="text-sm font-bold text-white">Catalog: {selectedCatalog}</h3><button onClick={handleSaveCatalog} className="rounded-lg bg-emerald-600 px-3 py-2 text-xs font-semibold text-white">Lưu catalog</button></div>
                <textarea value={catalogItems} onChange={(event) => setCatalogItems(event.target.value)} rows={20} className="w-full rounded-lg border border-slate-800 bg-slate-950 p-4 font-mono text-xs text-slate-200 outline-none" placeholder="Mỗi dòng một giá trị" />
                {catalogMessage && <p className="mt-2 text-xs text-slate-300">{catalogMessage}</p>}
              </>
            ) : <p className="text-xs text-slate-500">Chọn một catalog để chỉnh sửa.</p>}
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

      {editingRule && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4 backdrop-blur-sm">
          <div className="w-full max-w-lg space-y-4 rounded-xl border border-slate-800 bg-slate-900 p-6 shadow-2xl">
            <h3 className="text-base font-bold text-white">Chỉnh sửa quy tắc: {editingRule.id}</h3>
            {editError && <div className="rounded border border-rose-500/30 bg-rose-500/10 p-2.5 text-xs text-rose-300">{editError}</div>}
            <form onSubmit={handleSaveEdit} className="space-y-3">
              <select value={editPriority} onChange={(event) => setEditPriority(event.target.value)} className="w-full rounded-lg border border-slate-800 bg-slate-950 p-2.5 text-xs text-slate-200">
                {(rulesData?.priorities || []).map((priority) => <option key={priority} value={priority}>{priority}</option>)}
              </select>
              <textarea required rows={3} value={editDescription} onChange={(event) => setEditDescription(event.target.value)} className="w-full rounded-lg border border-slate-800 bg-slate-950 p-2.5 text-xs text-slate-200" />
              <textarea rows={7} value={editCriteria} onChange={(event) => setEditCriteria(event.target.value)} className="w-full rounded-lg border border-slate-800 bg-slate-950 p-2.5 font-mono text-xs text-slate-200" placeholder="criteria JSON" />
              <label className="flex items-center gap-2 text-xs text-slate-300"><input type="checkbox" checked={editEnabled} onChange={(event) => setEditEnabled(event.target.checked)} /> Enabled</label>
              <div className="flex justify-end gap-2"><button type="button" onClick={() => setEditingRule(null)} className="rounded-lg px-3 py-2 text-xs text-slate-300 hover:bg-slate-800">Huỷ</button><button type="submit" className="rounded-lg bg-emerald-600 px-4 py-2 text-xs font-semibold text-white">Lưu thay đổi</button></div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
};
