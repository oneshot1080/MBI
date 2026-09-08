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
import { RuleEntry, RuleFieldSchema, RulesData } from '../types';
import { api } from '../api';

interface RulesPageProps {
  rulesData: RulesData | null;
  activeProfile: string;
  onRefresh: () => void | Promise<void>;
}

interface RuleDraft {
  id: string;
  priority: string;
  description: string;
  enabled: boolean;
  criteria: Record<string, unknown>;
  dedup: NonNullable<RuleEntry['dedup']>;
  admission: Record<string, string[]>;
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

  const [ruleEditorMode, setRuleEditorMode] = useState<'create' | 'edit' | null>(null);
  const [ruleDraft, setRuleDraft] = useState<RuleDraft | null>(null);
  const [isSavingRule, setIsSavingRule] = useState(false);
  const [ruleEditorError, setRuleEditorError] = useState<string | null>(null);
  const [newCriterionKey, setNewCriterionKey] = useState('');
  const [search, setSearch] = useState('');
  const [priorityFilter, setPriorityFilter] = useState('all');
  const [selectedCatalog, setSelectedCatalog] = useState('');
  const [catalogItems, setCatalogItems] = useState('');
  const [catalogMessage, setCatalogMessage] = useState<string | null>(null);

  const profileFields = rulesData?.profile_fields || [];
  const identityFieldOptions = profileFields.filter((f) => f.dedup_identity);
  const materialFieldOptions = profileFields.filter((f) => f.material_fact);
  const admissionFieldOptions = profileFields.filter((f) => f.allowed_values && f.allowed_values.length > 0);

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

  const openCreateRule = () => {
    setRuleEditorMode('create');
    setRuleDraft({
      id: '',
      priority: rulesData?.priorities[0] || 'medium',
      description: '',
      enabled: true,
      criteria: {},
      dedup: { enabled: false, ttl_hours: 'unlimited', identity_fields: [], material_fact_types: [], authoritative_sources: [] },
      admission: {},
    });
    setNewCriterionKey('');
    setRuleEditorError(null);
  };

  const handleOpenEdit = (rule: RuleEntry) => {
    setRuleEditorMode('edit');
    setRuleDraft({
      id: rule.id,
      priority: rule.priority,
      description: rule.description,
      enabled: rule.enabled,
      criteria: { ...(rule.criteria || {}) },
      dedup: rule.dedup ? { ...rule.dedup } : { enabled: false, ttl_hours: 'unlimited', identity_fields: [], material_fact_types: [], authoritative_sources: [] },
      admission: rule.admission ? { ...rule.admission } : {},
    });
    setNewCriterionKey('');
    setRuleEditorError(null);
  };

  const closeRuleEditor = () => {
    setRuleEditorMode(null);
    setRuleDraft(null);
    setRuleEditorError(null);
  };

  const updateDraft = (changes: Partial<RuleDraft>) => {
    setRuleDraft((draft) => (draft ? { ...draft, ...changes } : draft));
  };

  const updateCriterion = (key: string, value: unknown) => {
    setRuleDraft((draft) => (draft ? { ...draft, criteria: { ...draft.criteria, [key]: value } } : draft));
  };

  const removeCriterion = (key: string) => {
    setRuleDraft((draft) => {
      if (!draft) return draft;
      const criteria = { ...draft.criteria };
      delete criteria[key];
      return { ...draft, criteria };
    });
  };

  const handleSaveRule = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!ruleDraft || !ruleDraft.id.trim() || !ruleDraft.description.trim()) {
      setRuleEditorError('Vui lòng điền đủ các trường bắt buộc có dấu *.');
      return;
    }
    try {
      setIsSavingRule(true);
      setRuleEditorError(null);
      const cleanAdmission = Object.keys(ruleDraft.admission).length > 0 ? ruleDraft.admission : undefined;
      if (ruleEditorMode === 'create') {
        await api.addRuleEntry(activeProfile, {
          ...ruleDraft,
          id: ruleDraft.id.trim(),
          description: ruleDraft.description.trim(),
          admission: cleanAdmission,
        });
      } else {
        await api.updateRuleEntry(activeProfile, ruleDraft.id, {
          priority: ruleDraft.priority,
          description: ruleDraft.description.trim(),
          enabled: ruleDraft.enabled,
          criteria: ruleDraft.criteria,
          dedup: ruleDraft.dedup,
          admission: cleanAdmission,
        });
      }
      closeRuleEditor();
      await onRefresh();
    } catch (err: any) {
      setRuleEditorError(err.message);
    } finally {
      setIsSavingRule(false);
    }
  };

  const renderCriterion = (field: RuleFieldSchema, value: unknown) => {
    const inputClass = 'w-full rounded-lg border border-slate-800 bg-slate-950 p-2.5 text-xs text-slate-200 outline-none focus:border-sky-500';
    if (field.kind === 'boolean') {
      return <label className="flex items-center gap-2 text-xs text-slate-300"><input type="checkbox" checked={Boolean(value)} onChange={(event) => updateCriterion(field.key, event.target.checked)} /> Bật điều kiện này</label>;
    }
    if (field.kind === 'catalog' || field.kind === 'catalogs') {
      const multiple = field.kind === 'catalogs';
      return <select multiple={multiple} value={multiple ? (Array.isArray(value) ? value.map(String) : []) : String(value ?? '')} onChange={(event) => updateCriterion(field.key, multiple ? Array.from(event.target.selectedOptions, (option) => option.value) : event.target.value)} className={`${inputClass} ${multiple ? 'min-h-24' : ''}`}>
        {!multiple && <option value="">Chọn catalog...</option>}
        {Object.keys(rulesData?.catalogs || {}).map((catalog) => <option key={catalog} value={catalog}>{catalog}</option>)}
      </select>;
    }
    if (field.kind === 'lines') {
      return <textarea rows={3} value={Array.isArray(value) ? value.join('\n') : String(value ?? '')} onChange={(event) => updateCriterion(field.key, event.target.value.split(/\r?\n/).map((line) => line.trim()).filter(Boolean))} className={inputClass} placeholder="Mỗi dòng một giá trị" />;
    }
    return <input type={field.kind === 'number' ? 'number' : 'text'} step={field.kind === 'number' ? '0.1' : undefined} value={String(value ?? '')} onChange={(event) => updateCriterion(field.key, field.kind === 'number' ? (event.target.value === '' ? '' : Number(event.target.value)) : event.target.value)} className={inputClass} />;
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
              onClick={openCreateRule}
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
                  <th className="px-5 py-3">Dedup</th>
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
                    <td className="px-5 py-4 text-xs font-mono whitespace-nowrap">
                      {rule.dedup?.enabled ? (
                        <span className="inline-flex items-center gap-1 rounded bg-sky-950/60 border border-sky-800/50 px-2 py-0.5 text-[11px] text-sky-400">
                          {rule.dedup.ttl_hours === 'unlimited' ? 'Vô hạn' : `${rule.dedup.ttl_hours}h`} · {(rule.dedup.identity_fields || []).join(', ') || 'none'}
                        </span>
                      ) : (
                        <span className="text-slate-500">Tắt</span>
                      )}
                    </td>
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

      {ruleEditorMode && ruleDraft && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4 backdrop-blur-sm">
          <div className="max-h-[90vh] w-full max-w-2xl overflow-y-auto rounded-xl border border-slate-800 bg-slate-900 p-6 shadow-2xl">
            <div className="mb-5 flex items-start justify-between gap-4">
              <div><h3 className="text-base font-bold text-white">{ruleEditorMode === 'create' ? 'Thêm quy tắc cảnh báo' : 'Chỉnh sửa quy tắc'}</h3><p className="mt-1 text-xs text-slate-400">Các trường có <span className="text-rose-300">*</span> là bắt buộc. Điều kiện lọc là tùy chọn; hệ thống tự sinh JSON.</p></div>
              <span className="rounded border border-sky-500/30 bg-sky-500/10 px-2 py-1 text-[10px] font-semibold uppercase text-sky-300">{activeProfile}</span>
            </div>
            {ruleEditorError && <div className="mb-4 rounded border border-rose-500/30 bg-rose-500/10 p-2.5 text-xs text-rose-300">{ruleEditorError}</div>}
            <form onSubmit={handleSaveRule} className="space-y-5">
              <section className="grid gap-4 rounded-lg border border-slate-800 bg-slate-950/40 p-4 md:grid-cols-2">
                <label className="text-xs text-slate-300">Mã quy tắc <span className="text-rose-300">*</span><input required pattern="[A-Za-z0-9_-]+" disabled={ruleEditorMode === 'edit'} value={ruleDraft.id} onChange={(event) => updateDraft({ id: event.target.value })} placeholder="rule-critical-cve" className="mt-1 w-full rounded-lg border border-slate-800 bg-slate-950 p-2.5 font-mono text-xs text-slate-200 outline-none focus:border-sky-500 disabled:opacity-60" /><span className="mt-1 block text-[10px] text-slate-500">Chỉ dùng chữ, số, dấu gạch ngang hoặc gạch dưới.</span></label>
                <label className="text-xs text-slate-300">Mức độ ưu tiên <span className="text-rose-300">*</span><select required value={ruleDraft.priority} onChange={(event) => updateDraft({ priority: event.target.value })} className="mt-1 w-full rounded-lg border border-slate-800 bg-slate-950 p-2.5 text-xs text-slate-200 outline-none focus:border-sky-500">{(rulesData?.priorities || []).map((priority) => <option key={priority} value={priority}>{priority}</option>)}</select><span className="mt-1 block text-[10px] text-slate-500">Profile này cho phép: {(rulesData?.priorities || []).join(', ')}.</span></label>
                <label className="text-xs text-slate-300 md:col-span-2">Mô tả quy tắc <span className="text-rose-300">*</span><textarea required rows={3} value={ruleDraft.description} onChange={(event) => updateDraft({ description: event.target.value })} placeholder="Mô tả điều kiện và mục đích của quy tắc..." className="mt-1 w-full rounded-lg border border-slate-800 bg-slate-950 p-2.5 text-xs text-slate-200 outline-none focus:border-sky-500" /></label>
                <label className="flex items-center gap-2 text-xs text-slate-300 md:col-span-2"><input type="checkbox" checked={ruleDraft.enabled} onChange={(event) => updateDraft({ enabled: event.target.checked })} /> Kích hoạt ngay sau khi lưu <span className="text-slate-500">(tùy chọn)</span></label>
              </section>

              <section className="rounded-lg border border-slate-800 bg-slate-950/40 p-4 space-y-3">
                <h4 className="text-xs font-bold uppercase tracking-wider text-slate-300">Dedup / TTL theo rule</h4>
                <label className="flex items-center gap-2 text-xs text-slate-300"><input type="checkbox" checked={ruleDraft.dedup.enabled} onChange={(event) => updateDraft({ dedup: { ...ruleDraft.dedup, enabled: event.target.checked } })} /> Bật dedup</label>
                <label className="block text-xs text-slate-300">TTL (giờ hoặc 'unlimited')<input disabled={!ruleDraft.dedup.enabled} value={ruleDraft.dedup.ttl_hours} onChange={(event) => updateDraft({ dedup: { ...ruleDraft.dedup, ttl_hours: event.target.value === 'unlimited' ? 'unlimited' : Number(event.target.value) || 0 } })} className="mt-1 w-full rounded-lg border border-slate-800 bg-slate-950 p-2.5 text-xs text-slate-200 disabled:opacity-50" /></label>

                <div className="space-y-1.5">
                  <label className="block text-xs text-slate-300">
                    Identity fields (chọn từ metadata profile)
                  </label>
                  <div className="flex flex-wrap gap-2 mt-1">
                    {(identityFieldOptions.length > 0 ? identityFieldOptions : profileFields).map((field) => {
                      const isSelected = ruleDraft.dedup.identity_fields.includes(field.key);
                      return (
                        <button
                          key={field.key}
                          type="button"
                          disabled={!ruleDraft.dedup.enabled}
                          onClick={() => {
                            const next = isSelected
                              ? ruleDraft.dedup.identity_fields.filter((k) => k !== field.key)
                              : [...ruleDraft.dedup.identity_fields, field.key];
                            updateDraft({ dedup: { ...ruleDraft.dedup, identity_fields: next } });
                          }}
                          className={`px-2.5 py-1 rounded text-xs border transition ${
                            isSelected
                              ? 'bg-sky-600/30 border-sky-500 text-sky-200 font-semibold'
                              : 'bg-slate-950 border-slate-800 text-slate-400 hover:border-slate-700'
                          } disabled:opacity-40`}
                        >
                          {field.label} ({field.key})
                        </button>
                      );
                    })}
                  </div>
                  {ruleDraft.dedup.enabled && ruleDraft.dedup.identity_fields.length === 0 && (
                    <p className="text-[10px] text-amber-400">Bắt buộc chọn ít nhất một identity field khi bật dedup.</p>
                  )}
                </div>

                <div className="space-y-1.5">
                  <label className="block text-xs text-slate-300">
                    Material fact types (chọn từ metadata profile)
                  </label>
                  <div className="flex flex-wrap gap-2 mt-1">
                    {(materialFieldOptions.length > 0 ? materialFieldOptions : profileFields).map((field) => {
                      const isSelected = ruleDraft.dedup.material_fact_types.includes(field.key);
                      return (
                        <button
                          key={field.key}
                          type="button"
                          disabled={!ruleDraft.dedup.enabled}
                          onClick={() => {
                            const next = isSelected
                              ? ruleDraft.dedup.material_fact_types.filter((k) => k !== field.key)
                              : [...ruleDraft.dedup.material_fact_types, field.key];
                            updateDraft({ dedup: { ...ruleDraft.dedup, material_fact_types: next } });
                          }}
                          className={`px-2.5 py-1 rounded text-xs border transition ${
                            isSelected
                              ? 'bg-emerald-600/30 border-emerald-500 text-emerald-200 font-semibold'
                              : 'bg-slate-950 border-slate-800 text-slate-400 hover:border-slate-700'
                          } disabled:opacity-40`}
                        >
                          {field.label} ({field.key})
                        </button>
                      );
                    })}
                  </div>
                </div>

                <label className="block text-xs text-slate-300">Authoritative sources (mỗi dòng một domain)<textarea disabled={!ruleDraft.dedup.enabled} value={ruleDraft.dedup.authoritative_sources.join('\n')} onChange={(event) => updateDraft({ dedup: { ...ruleDraft.dedup, authoritative_sources: event.target.value.split('\n').map((value) => value.trim()).filter(Boolean) } })} className="mt-1 w-full rounded-lg border border-slate-800 bg-slate-950 p-2.5 text-xs text-slate-200 disabled:opacity-50" /></label>
              </section>

              {admissionFieldOptions.length > 0 && (
                <section className="rounded-lg border border-slate-800 bg-slate-950/40 p-4 space-y-3">
                  <h4 className="text-xs font-bold uppercase tracking-wider text-slate-300">
                    Thu nhận theo điều kiện (Rule Admission)
                  </h4>
                  <p className="text-[10px] text-slate-500">
                    Chỉ cho phép rule kích hoạt khi các trường schema có giá trị thuộc tập được chọn.
                  </p>
                  {admissionFieldOptions.map((field) => {
                    const currentValues = ruleDraft.admission[field.key] || [];
                    return (
                      <div key={field.key} className="space-y-1.5">
                        <label className="text-xs font-medium text-slate-300">
                          {field.label} ({field.key})
                        </label>
                        <div className="flex flex-wrap gap-2">
                          {field.allowed_values.map((val) => {
                            const isSelected = currentValues.includes(val);
                            return (
                              <button
                                key={val}
                                type="button"
                                onClick={() => {
                                  const next = isSelected
                                    ? currentValues.filter((v) => v !== val)
                                    : [...currentValues, val];
                                  const newAdmission = { ...ruleDraft.admission };
                                  if (next.length > 0) {
                                    newAdmission[field.key] = next;
                                  } else {
                                    delete newAdmission[field.key];
                                  }
                                  updateDraft({ admission: newAdmission });
                                }}
                                className={`px-2.5 py-1 rounded text-xs border transition ${
                                  isSelected
                                    ? 'bg-amber-600/30 border-amber-500 text-amber-200 font-semibold'
                                    : 'bg-slate-950 border-slate-800 text-slate-400 hover:border-slate-700'
                                }`}
                              >
                                {val}
                              </button>
                            );
                          })}
                        </div>
                      </div>
                    );
                  })}
                </section>
              )}

              <section className="rounded-lg border border-slate-800 bg-slate-950/40 p-4">
                <div className="mb-3 flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between"><div><h4 className="text-xs font-bold uppercase tracking-wider text-slate-300">Điều kiện lọc <span className="font-normal normal-case text-slate-500">(tùy chọn)</span></h4><p className="mt-1 text-[10px] text-slate-500">Chọn điều kiện cần dùng. Không cần biết cấu trúc JSON.</p></div><div className="flex gap-2"><select value={newCriterionKey} onChange={(event) => setNewCriterionKey(event.target.value)} className="rounded-lg border border-slate-800 bg-slate-950 px-2 py-2 text-xs text-slate-200"><option value="">Thêm điều kiện...</option>{(rulesData?.rule_schema?.fields || []).filter((field) => !(field.key in ruleDraft.criteria)).map((field) => <option key={field.key} value={field.key}>{field.label}</option>)}</select><button type="button" disabled={!newCriterionKey} onClick={() => { const field = rulesData?.rule_schema?.fields.find((item) => item.key === newCriterionKey); if (field) updateCriterion(field.key, field.kind === 'boolean' ? false : field.kind === 'catalogs' || field.kind === 'lines' ? [] : ''); setNewCriterionKey(''); }} className="rounded-lg bg-sky-600 px-3 py-2 text-xs font-semibold text-white disabled:cursor-not-allowed disabled:opacity-40">Thêm</button></div></div>
                <div className="space-y-3">{Object.entries(ruleDraft.criteria).map(([key, value]) => { const field = rulesData?.rule_schema?.fields.find((item) => item.key === key); if (!field) return null; return <div key={key} className="rounded-lg border border-slate-800 p-3"><div className="mb-2 flex items-start justify-between gap-3"><div><label className="text-xs font-semibold text-slate-200">{field.label}</label><p className="mt-1 text-[10px] text-slate-500">{field.help}</p></div><button type="button" onClick={() => removeCriterion(key)} className="text-[10px] text-slate-500 hover:text-rose-300">Bỏ điều kiện</button></div>{renderCriterion(field, value)}</div>; })}</div>
                {!Object.keys(ruleDraft.criteria).length && <p className="rounded border border-dashed border-slate-800 p-4 text-center text-xs text-slate-500">Chưa có điều kiện tùy chọn.</p>}
              </section>
              <div className="flex justify-end gap-2"><button type="button" onClick={closeRuleEditor} className="rounded-lg px-3 py-2 text-xs text-slate-300 hover:bg-slate-800">Hủy</button><button type="submit" disabled={isSavingRule} className="rounded-lg bg-emerald-600 px-4 py-2 text-xs font-semibold text-white disabled:opacity-50">{isSavingRule ? 'Đang lưu...' : ruleEditorMode === 'create' ? 'Tạo quy tắc' : 'Lưu thay đổi'}</button></div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
};
