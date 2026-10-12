import React, { useState, useRef, useEffect } from 'react';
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
  X,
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

interface LinesTextareaProps {
  value: string[] | string;
  onChange: (lines: string[]) => void;
  className?: string;
  placeholder?: string;
  rows?: number;
  disabled?: boolean;
}

const LinesTextarea: React.FC<LinesTextareaProps> = ({
  value,
  onChange,
  className,
  placeholder,
  rows = 3,
  disabled = false,
}) => {
  const toText = (val: string[] | string) =>
    Array.isArray(val) ? val.join('\n') : typeof val === 'string' ? val : '';

  const [localText, setLocalText] = useState(() => toText(value));
  const isInternalChangeRef = useRef(false);

  useEffect(() => {
    if (isInternalChangeRef.current) {
      isInternalChangeRef.current = false;
      return;
    }
    setLocalText(toText(value));
  }, [value]);

  const handleChange = (e: React.ChangeEvent<HTMLTextAreaElement>) => {
    const nextText = e.target.value;
    isInternalChangeRef.current = true;
    setLocalText(nextText);
    const parsed = nextText
      .split(/\r?\n/)
      .map((item) => item.trim())
      .filter(Boolean);
    onChange(parsed);
  };

  return (
    <textarea
      rows={rows}
      value={localText}
      onChange={handleChange}
      className={className}
      placeholder={placeholder}
      disabled={disabled}
      spellCheck={false}
    />
  );
};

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
  const [catalogMessage, setCatalogMessage] = useState<{ text: string; isError: boolean } | null>(null);
  const [isSavingCatalog, setIsSavingCatalog] = useState(false);
  const [isDeletingCatalog, setIsDeletingCatalog] = useState(false);

  const [showAddCatalogModal, setShowAddCatalogModal] = useState(false);
  const [newCatalogName, setNewCatalogName] = useState('');
  const [newCatalogItems, setNewCatalogItems] = useState('');
  const [addCatalogError, setAddCatalogError] = useState<string | null>(null);
  const [isAddingCatalog, setIsAddingCatalog] = useState(false);

  const [showRenameModal, setShowRenameModal] = useState(false);
  const [renameCatalogName, setRenameCatalogName] = useState('');
  const [renameCatalogError, setRenameCatalogError] = useState<string | null>(null);
  const [isRenaming, setIsRenaming] = useState(false);

  const [showCustomCriterionModal, setShowCustomCriterionModal] = useState(false);
  const [customCriterionKey, setCustomCriterionKey] = useState('');
  const [customCriterionKind, setCustomCriterionKind] = useState<'lines' | 'catalog' | 'catalogs' | 'boolean' | 'number' | 'text'>('lines');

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

  const handleAddCustomCriterion = (e: React.FormEvent) => {
    e.preventDefault();
    const cleanKey = customCriterionKey.trim().toLowerCase().replace(/\s+/g, '_');
    if (!cleanKey) return;
    if (!/^[a-z0-9_-]+$/.test(cleanKey)) {
      alert('Tên khóa điều kiện chỉ được chứa chữ cái thường, số, dấu gạch ngang (-) và gạch dưới (_).');
      return;
    }
    if (ruleDraft && cleanKey in ruleDraft.criteria) {
      alert(`Điều kiện '${cleanKey}' đã có trong quy tắc này.`);
      return;
    }
    const defaultValue =
      customCriterionKind === 'boolean'
        ? false
        : customCriterionKind === 'number'
        ? 0
        : customCriterionKind === 'catalogs' || customCriterionKind === 'lines'
        ? []
        : '';
    updateCriterion(cleanKey, defaultValue);
    setShowCustomCriterionModal(false);
    setCustomCriterionKey('');
  };

  const renderCriterion = (field: RuleFieldSchema, value: unknown) => {
    const inputClass =
      'w-full rounded-lg border border-slate-800 bg-slate-950 p-2.5 text-xs text-slate-200 outline-none focus:border-sky-500 transition leading-relaxed';
    const catalogNames = Object.keys(rulesData?.catalogs || {});

    if (field.kind === 'boolean') {
      return (
        <label className="flex items-center space-x-2.5 text-xs text-slate-300 cursor-pointer select-none">
          <input
            type="checkbox"
            checked={Boolean(value)}
            onChange={(event) => updateCriterion(field.key, event.target.checked)}
            className="w-4 h-4 rounded border-slate-700 text-sky-600 focus:ring-sky-500 bg-slate-950"
          />
          <span>Kích hoạt điều kiện này ({Boolean(value) ? 'Đang bật' : 'Đang tắt'})</span>
        </label>
      );
    }

    if (field.kind === 'catalog') {
      return (
        <select
          value={String(value ?? '')}
          onChange={(event) => updateCriterion(field.key, event.target.value)}
          className={inputClass}
        >
          <option value="">-- Chọn catalog... --</option>
          {catalogNames.map((catalog) => (
            <option key={catalog} value={catalog}>
              {catalog} ({rulesData?.catalogs[catalog]?.length || 0} mục)
            </option>
          ))}
        </select>
      );
    }

    if (field.kind === 'catalogs') {
      const selectedCatalogs = Array.isArray(value) ? value.map(String) : [];
      return (
        <div className="space-y-2">
          <div className="text-[11px] text-slate-400">Chọn các catalog áp dụng (nhấn để bật/tắt):</div>
          <div className="flex flex-wrap gap-2">
            {catalogNames.map((catalog) => {
              const isSelected = selectedCatalogs.includes(catalog);
              return (
                <button
                  key={catalog}
                  type="button"
                  onClick={() => {
                    const next = isSelected
                      ? selectedCatalogs.filter((c) => c !== catalog)
                      : [...selectedCatalogs, catalog];
                    updateCriterion(field.key, next);
                  }}
                  className={`px-2.5 py-1 rounded text-xs border transition flex items-center space-x-1.5 ${
                    isSelected
                      ? 'bg-sky-600/30 border-sky-500 text-sky-200 font-semibold shadow-sm'
                      : 'bg-slate-950 border-slate-800 text-slate-400 hover:border-slate-700'
                  }`}
                >
                  {isSelected && <Check className="w-3 h-3 text-sky-400 flex-shrink-0" />}
                  <span>{catalog}</span>
                  <span className="text-[10px] text-slate-500 font-mono">
                    ({rulesData?.catalogs[catalog]?.length || 0})
                  </span>
                </button>
              );
            })}
          </div>
          {catalogNames.length === 0 && (
            <p className="text-[11px] text-slate-500">Chưa có catalog nào trong profile này.</p>
          )}
        </div>
      );
    }

    if (field.kind === 'lines') {
      const lineArray = Array.isArray(value) ? value : [];
      return (
        <div className="space-y-1.5">
          <div className="flex items-center justify-between text-[11px] text-slate-400">
            <span>Danh sách từ khóa (mỗi dòng một giá trị, nhấn Enter để xuống dòng):</span>
            <span className="font-mono text-slate-500">{lineArray.length} từ khóa</span>
          </div>
          <LinesTextarea
            rows={4}
            value={lineArray}
            onChange={(lines) => updateCriterion(field.key, lines)}
            className={inputClass}
            placeholder="Nhập từ khóa hoặc mẫu nhận diện...&#10;Mỗi dòng một từ khóa&#10;Nhấn Enter để xuống dòng mới"
          />
        </div>
      );
    }

    if (field.kind === 'number') {
      return (
        <input
          type="number"
          step={field.key.includes('cvss') ? '0.1' : '1'}
          value={value === undefined || value === null ? '' : String(value)}
          onChange={(event) => {
            const val = event.target.value === '' ? '' : Number(event.target.value);
            updateCriterion(field.key, val);
          }}
          className={inputClass}
          placeholder="Nhập giá trị số..."
        />
      );
    }

    return (
      <input
        type="text"
        value={String(value ?? '')}
        onChange={(event) => updateCriterion(field.key, event.target.value)}
        className={inputClass}
        placeholder="Nhập giá trị văn bản..."
      />
    );
  };

  const getRulesUsingCatalog = (catalogName: string): RuleEntry[] => {
    if (!rulesData?.rules) return [];
    return rulesData.rules.filter((rule) => {
      if (!rule.criteria) return false;
      return Object.values(rule.criteria).some((val) => {
        if (typeof val === 'string' && val === catalogName) return true;
        if (Array.isArray(val) && val.includes(catalogName)) return true;
        return false;
      });
    });
  };

  const handleSelectCatalog = (name: string) => {
    setSelectedCatalog(name);
    setCatalogItems((rulesData?.catalogs[name] || []).join('\n'));
    setCatalogMessage(null);
  };

  const handleSaveCatalog = async () => {
    if (!selectedCatalog) return;
    try {
      setIsSavingCatalog(true);
      const items = catalogItems
        .split(/\r?\n/)
        .map((item) => item.trim())
        .filter(Boolean);
      const result = await api.updateCatalog(activeProfile, selectedCatalog, items);
      setCatalogMessage({ text: `${result.message} (deployment pending)`, isError: false });
      await onRefresh();
    } catch (err: any) {
      setCatalogMessage({ text: `Lỗi lưu catalog: ${err.message}`, isError: true });
    } finally {
      setIsSavingCatalog(false);
    }
  };

  const handleCreateCatalog = async (e: React.FormEvent) => {
    e.preventDefault();
    const name = newCatalogName.trim();
    if (!name) {
      setAddCatalogError('Tên catalog không được để trống.');
      return;
    }
    if (!/^[A-Za-z0-9_-]+$/.test(name)) {
      setAddCatalogError('Tên catalog chỉ được chứa chữ cái, số, dấu gạch ngang (-) và gạch dưới (_).');
      return;
    }
    if (rulesData?.catalogs && name in rulesData.catalogs) {
      setAddCatalogError(`Catalog '${name}' đã tồn tại.`);
      return;
    }

    try {
      setIsAddingCatalog(true);
      setAddCatalogError(null);
      const items = newCatalogItems
        .split(/\r?\n/)
        .map((item) => item.trim())
        .filter(Boolean);
      await api.addCatalog(activeProfile, name, items);
      setShowAddCatalogModal(false);
      setNewCatalogName('');
      setNewCatalogItems('');
      await onRefresh();
      setSelectedCatalog(name);
      setCatalogItems(items.join('\n'));
      setCatalogMessage({ text: `Catalog '${name}' đã được tạo thành công.`, isError: false });
    } catch (err: any) {
      setAddCatalogError(err.message || 'Lỗi tạo catalog');
    } finally {
      setIsAddingCatalog(false);
    }
  };

  const handleRenameCatalog = async (e: React.FormEvent) => {
    e.preventDefault();
    const newName = renameCatalogName.trim();
    if (!newName) {
      setRenameCatalogError('Tên mới không được để trống.');
      return;
    }
    if (!/^[A-Za-z0-9_-]+$/.test(newName)) {
      setRenameCatalogError('Tên catalog chỉ được chứa chữ cái, số, dấu gạch ngang (-) và gạch dưới (_).');
      return;
    }
    if (newName !== selectedCatalog && rulesData?.catalogs && newName in rulesData.catalogs) {
      setRenameCatalogError(`Catalog '${newName}' đã tồn tại.`);
      return;
    }

    try {
      setIsRenaming(true);
      setRenameCatalogError(null);
      const items = catalogItems
        .split(/\r?\n/)
        .map((item) => item.trim())
        .filter(Boolean);
      await api.updateCatalog(activeProfile, selectedCatalog, items, newName);
      setShowRenameModal(false);
      setSelectedCatalog(newName);
      await onRefresh();
      setCatalogMessage({ text: `Đã đổi tên catalog thành '${newName}'.`, isError: false });
    } catch (err: any) {
      setRenameCatalogError(err.message || 'Lỗi đổi tên catalog');
    } finally {
      setIsRenaming(false);
    }
  };

  const handleDeleteCatalog = async () => {
    if (!selectedCatalog) return;
    const rulesUsing = getRulesUsingCatalog(selectedCatalog);
    let confirmPrompt = `Bạn có chắc chắn muốn xóa catalog '${selectedCatalog}'?`;
    if (rulesUsing.length > 0) {
      const ruleIds = rulesUsing.map((r) => r.id).join(', ');
      confirmPrompt += `\n\nCẢNH BÁO: Catalog này đang được tham chiếu bởi các quy tắc: ${ruleIds}.\nViệc xóa có thể ảnh hưởng đến kết quả đánh giá cảnh báo!`;
    }
    if (!window.confirm(confirmPrompt)) return;

    try {
      setIsDeletingCatalog(true);
      await api.deleteCatalog(activeProfile, selectedCatalog);
      setSelectedCatalog('');
      setCatalogItems('');
      setCatalogMessage(null);
      await onRefresh();
    } catch (err: any) {
      alert(`Lỗi xóa catalog: ${err.message}`);
    } finally {
      setIsDeletingCatalog(false);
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
      {(rulesData?.warnings || []).length > 0 && <div role="status" className="rounded-xl border border-amber-700 p-4 text-sm text-amber-200 space-y-1">
        <h2 className="font-semibold">Cảnh báo dedup policy</h2>
        {rulesData?.warnings?.map(warning => <p key={`${warning.rule_id}-${warning.code}`}>{warning.rule_id}: {warning.message}</p>)}
      </div>}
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
            <div className="flex items-center justify-between px-2 py-2">
              <span className="text-xs font-semibold uppercase tracking-wider text-slate-400">
                Catalogs ({Object.keys(rulesData?.catalogs || {}).length})
              </span>
              <button
                type="button"
                onClick={() => {
                  setNewCatalogName('');
                  setNewCatalogItems('');
                  setAddCatalogError(null);
                  setShowAddCatalogModal(true);
                }}
                className="flex items-center space-x-1 rounded-lg bg-sky-600 hover:bg-sky-500 px-2.5 py-1 text-xs font-semibold text-white transition shadow-sm"
                title="Tạo catalog mới"
              >
                <Plus className="w-3.5 h-3.5" />
                <span>Thêm</span>
              </button>
            </div>
            {Object.keys(rulesData?.catalogs || {}).length === 0 ? (
              <p className="px-2 py-4 text-xs text-slate-500 text-center">Chưa có catalog nào.</p>
            ) : (
              Object.keys(rulesData?.catalogs || {}).map((name) => (
                <button
                  key={name}
                  type="button"
                  onClick={() => handleSelectCatalog(name)}
                  className={`w-full rounded-lg p-2 text-left text-xs transition flex items-center justify-between ${
                    selectedCatalog === name
                      ? 'bg-sky-600 text-white font-medium shadow-sm'
                      : 'text-slate-300 hover:bg-slate-800'
                  }`}
                >
                  <span className="truncate">{name}</span>
                  <span
                    className={`text-[11px] px-1.5 py-0.5 rounded ${
                      selectedCatalog === name ? 'bg-sky-700 text-sky-100' : 'bg-slate-800 text-slate-400'
                    }`}
                  >
                    {rulesData?.catalogs[name].length}
                  </span>
                </button>
              ))
            )}
          </div>

          <div className="lg:col-span-2 rounded-xl border border-slate-800 bg-slate-900/70 p-5">
            {selectedCatalog ? (
              <>
                <div className="mb-4 flex flex-wrap items-center justify-between gap-3 pb-3 border-b border-slate-800">
                  <div className="flex items-center space-x-2">
                    <h3 className="text-sm font-bold text-white flex items-center gap-2">
                      <span className="text-slate-400 font-normal">Catalog:</span>
                      <span className="font-mono text-sky-400 bg-sky-950/60 px-2 py-0.5 rounded border border-sky-800/50">
                        {selectedCatalog}
                      </span>
                    </h3>
                    <button
                      type="button"
                      onClick={() => {
                        setRenameCatalogName(selectedCatalog);
                        setRenameCatalogError(null);
                        setShowRenameModal(true);
                      }}
                      className="p-1.5 text-slate-400 hover:text-sky-300 hover:bg-slate-800 rounded transition"
                      title="Đổi tên catalog"
                    >
                      <Edit3 className="w-3.5 h-3.5" />
                    </button>
                  </div>
                  <div className="flex items-center space-x-2">
                    <button
                      type="button"
                      onClick={handleDeleteCatalog}
                      disabled={isDeletingCatalog}
                      className="flex items-center space-x-1.5 rounded-lg bg-rose-900/30 hover:bg-rose-900/60 border border-rose-800/40 px-3 py-1.5 text-xs font-semibold text-rose-300 transition"
                      title="Xóa catalog này"
                    >
                      <Trash2 className="w-3.5 h-3.5" />
                      <span>{isDeletingCatalog ? 'Đang xóa...' : 'Xóa catalog'}</span>
                    </button>
                    <button
                      type="button"
                      onClick={handleSaveCatalog}
                      disabled={isSavingCatalog}
                      className="flex items-center space-x-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 px-3.5 py-1.5 text-xs font-semibold text-white transition shadow-sm"
                    >
                      <Save className="w-3.5 h-3.5" />
                      <span>{isSavingCatalog ? 'Đang lưu...' : 'Lưu catalog'}</span>
                    </button>
                  </div>
                </div>

                <div className="space-y-2">
                  <div className="flex items-center justify-between">
                    <label className="text-xs text-slate-400">
                      Danh sách phần tử (mỗi dòng một giá trị):
                    </label>
                    <span className="text-[11px] text-slate-500">
                      {catalogItems.split(/\r?\n/).filter((line) => line.trim()).length} phần tử
                    </span>
                  </div>
                  <textarea
                    value={catalogItems}
                    onChange={(event) => setCatalogItems(event.target.value)}
                    rows={18}
                    className="w-full rounded-lg border border-slate-800 bg-slate-950 p-4 font-mono text-xs text-slate-200 outline-none focus:border-sky-500 transition leading-relaxed"
                    placeholder="Mỗi dòng một giá trị"
                  />
                </div>

                {catalogMessage && (
                  <div
                    className={`mt-3 rounded-lg p-3 text-xs flex items-center space-x-2 ${
                      catalogMessage.isError
                        ? 'border border-rose-500/30 bg-rose-500/10 text-rose-300'
                        : 'border border-emerald-500/30 bg-emerald-500/10 text-emerald-300'
                    }`}
                  >
                    {catalogMessage.isError && <AlertCircle className="w-4 h-4 shrink-0" />}
                    <span>{catalogMessage.text}</span>
                  </div>
                )}
              </>
            ) : (
              <div className="flex flex-col items-center justify-center py-20 text-slate-500">
                <Sliders className="w-10 h-10 mb-2 stroke-[1.5] text-slate-600" />
                <p className="text-xs">Chọn một catalog từ danh sách bên trái hoặc nhấn "+ Thêm" để tạo mới.</p>
              </div>
            )}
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
            {ruleDraft.enabled && ruleDraft.dedup.enabled && <div role="status" className="mb-4 rounded border border-amber-700 p-3 text-xs text-amber-200 space-y-1">
              {!ruleDraft.dedup.material_fact_types.length && <p>material_fact_types rỗng có thể suppression fact mới.</p>}
              {ruleDraft.dedup.identity_fields.length <= 1 && <p>Identity rộng có thể gom nhiều sự việc; kiểm tra mẫu trước khi lưu.</p>}
              {ruleDraft.dedup.ttl_hours === 'unlimited' && <p>TTL vô hạn có thể gom tin nhiều năm sau vào cùng sự việc.</p>}
            </div>}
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

                <div className="space-y-1">
                  <div className="flex items-center justify-between">
                    <label className="block text-xs text-slate-300">
                      Authoritative sources (mỗi dòng một domain, nhấn Enter để xuống dòng)
                    </label>
                    <span className="text-[10px] text-slate-500 font-mono">
                      {ruleDraft.dedup.authoritative_sources.length} domains
                    </span>
                  </div>
                  <LinesTextarea
                    disabled={!ruleDraft.dedup.enabled}
                    value={ruleDraft.dedup.authoritative_sources}
                    onChange={(sources) =>
                      updateDraft({ dedup: { ...ruleDraft.dedup, authoritative_sources: sources } })
                    }
                    className="mt-1 w-full rounded-lg border border-slate-800 bg-slate-950 p-2.5 text-xs text-slate-200 outline-none focus:border-sky-500 disabled:opacity-50"
                    placeholder="example.com&#10;security.org"
                    rows={3}
                  />
                </div>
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

              <section className="rounded-lg border border-slate-800 bg-slate-950/40 p-4 space-y-3">
                <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between border-b border-slate-800/80 pb-3">
                  <div>
                    <h4 className="text-xs font-bold uppercase tracking-wider text-slate-300">
                      Điều kiện lọc <span className="font-normal normal-case text-slate-500">(tùy chọn)</span>
                    </h4>
                    <p className="mt-0.5 text-[11px] text-slate-400">
                      Thêm, chỉnh sửa và xóa các điều kiện so khớp cho quy tắc này.
                    </p>
                  </div>
                  <div className="flex flex-wrap items-center gap-2">
                    <select
                      value={newCriterionKey}
                      onChange={(e) => {
                        if (e.target.value === '__custom__') {
                          setShowCustomCriterionModal(true);
                          setNewCriterionKey('');
                        } else {
                          setNewCriterionKey(e.target.value);
                        }
                      }}
                      className="rounded-lg border border-slate-800 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-200 outline-none focus:border-sky-500"
                    >
                      <option value="">-- Chọn điều kiện có sẵn --</option>
                      <option value="__custom__">+ Thêm điều kiện tùy chỉnh...</option>
                      {(rulesData?.rule_schema?.fields || [])
                        .filter((field) => !(field.key in ruleDraft.criteria))
                        .map((field) => (
                          <option key={field.key} value={field.key}>
                            {field.label} ({field.key})
                          </option>
                        ))}
                    </select>
                    <button
                      type="button"
                      disabled={!newCriterionKey}
                      onClick={() => {
                        const field = rulesData?.rule_schema?.fields.find((item) => item.key === newCriterionKey);
                        if (field) {
                          updateCriterion(
                            field.key,
                            field.kind === 'boolean'
                              ? false
                              : field.kind === 'number'
                              ? 0
                              : field.kind === 'catalogs' || field.kind === 'lines'
                              ? []
                              : ''
                          );
                        }
                        setNewCriterionKey('');
                      }}
                      className="rounded-lg bg-sky-600 hover:bg-sky-500 px-3 py-1.5 text-xs font-semibold text-white disabled:cursor-not-allowed disabled:opacity-40 transition flex items-center space-x-1 shadow-sm"
                    >
                      <Plus className="w-3.5 h-3.5" />
                      <span>Thêm</span>
                    </button>
                    <button
                      type="button"
                      onClick={() => setShowCustomCriterionModal(true)}
                      className="rounded-lg border border-slate-700 hover:bg-slate-800 px-2.5 py-1.5 text-xs font-medium text-slate-300 transition"
                      title="Tự định nghĩa khóa điều kiện mới"
                    >
                      Tùy chỉnh
                    </button>
                  </div>
                </div>

                <div className="space-y-3">
                  {Object.entries(ruleDraft.criteria).map(([key, value]) => {
                    let field = rulesData?.rule_schema?.fields.find((item) => item.key === key);
                    if (!field) {
                      const isBool = typeof value === 'boolean';
                      const isNum = typeof value === 'number';
                      const isArray = Array.isArray(value);
                      const kind = isBool ? 'boolean' : isNum ? 'number' : isArray ? 'lines' : 'text';
                      field = {
                        key,
                        label: key.replace(/_/g, ' ').replace(/\b\w/g, (c) => c.toUpperCase()),
                        kind,
                        help: 'Điều kiện tùy chỉnh hoặc mở rộng.',
                        required: false,
                      };
                    }
                    return (
                      <div
                        key={key}
                        className="rounded-lg border border-slate-800 bg-slate-900/50 p-3.5 space-y-3 shadow-sm transition hover:border-slate-700"
                      >
                        <div className="flex items-start justify-between gap-3 border-b border-slate-800/80 pb-2">
                          <div>
                            <div className="flex flex-wrap items-center gap-2">
                              <span className="text-xs font-bold text-white">{field.label}</span>
                              <span className="text-[10px] font-mono text-slate-400 bg-slate-950 px-1.5 py-0.5 rounded border border-slate-800">
                                {field.key}
                              </span>
                              <span className="text-[10px] px-1.5 py-0.5 rounded bg-sky-950/70 text-sky-300 border border-sky-800/60 font-mono">
                                {field.kind === 'lines'
                                  ? 'danh sách dòng'
                                  : field.kind === 'catalogs'
                                  ? 'nhiều catalog'
                                  : field.kind === 'catalog'
                                  ? '1 catalog'
                                  : field.kind === 'boolean'
                                  ? 'bật/tắt'
                                  : field.kind === 'number'
                                  ? 'số'
                                  : 'văn bản'}
                              </span>
                            </div>
                            {field.help && <p className="mt-1 text-[11px] text-slate-400">{field.help}</p>}
                          </div>
                          <button
                            type="button"
                            onClick={() => removeCriterion(key)}
                            className="flex items-center space-x-1 text-xs text-rose-400 hover:text-rose-200 hover:bg-rose-950/60 border border-rose-800/50 rounded-lg px-2.5 py-1 transition flex-shrink-0"
                            title={`Xóa điều kiện ${field.label}`}
                          >
                            <Trash2 className="w-3.5 h-3.5" />
                            <span>Xóa điều kiện</span>
                          </button>
                        </div>
                        <div>{renderCriterion(field, value)}</div>
                      </div>
                    );
                  })}
                </div>

                {!Object.keys(ruleDraft.criteria).length && (
                  <div className="rounded-lg border border-dashed border-slate-800 p-6 text-center text-xs text-slate-500">
                    Chưa có điều kiện lọc nào. Chọn một điều kiện từ menu trên hoặc nhấn "Tùy chỉnh" để thêm.
                  </div>
                )}
              </section>
              <div className="flex justify-end gap-2"><button type="button" onClick={closeRuleEditor} className="rounded-lg px-3 py-2 text-xs text-slate-300 hover:bg-slate-800">Hủy</button><button type="submit" disabled={isSavingRule} className="rounded-lg bg-emerald-600 px-4 py-2 text-xs font-semibold text-white disabled:opacity-50">{isSavingRule ? 'Đang lưu...' : ruleEditorMode === 'create' ? 'Tạo quy tắc' : 'Lưu thay đổi'}</button></div>
            </form>
          </div>
        </div>
      )}

      {/* Modal: Thêm catalog mới */}
      {showAddCatalogModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4 backdrop-blur-sm">
          <div className="w-full max-w-md rounded-xl border border-slate-800 bg-slate-900 p-6 shadow-2xl space-y-4">
            <div className="flex items-start justify-between">
              <div>
                <h3 className="text-base font-bold text-white">Thêm catalog mới</h3>
                <p className="mt-1 text-xs text-slate-400">
                  Tạo catalog mới để dùng trong các quy tắc lọc.
                </p>
              </div>
              <button
                type="button"
                onClick={() => setShowAddCatalogModal(false)}
                className="text-slate-400 hover:text-slate-200 p-1"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            {addCatalogError && (
              <div className="rounded border border-rose-500/30 bg-rose-500/10 p-2.5 text-xs text-rose-300">
                {addCatalogError}
              </div>
            )}

            <form onSubmit={handleCreateCatalog} className="space-y-4">
              <div>
                <label className="text-xs text-slate-300 block mb-1">
                  Tên catalog <span className="text-rose-300">*</span>
                </label>
                <input
                  required
                  pattern="[A-Za-z0-9_-]+"
                  value={newCatalogName}
                  onChange={(e) => setNewCatalogName(e.target.value)}
                  placeholder="ví dụ: cloud_services"
                  className="w-full rounded-lg border border-slate-800 bg-slate-950 p-2.5 font-mono text-xs text-slate-200 outline-none focus:border-sky-500"
                />
                <span className="mt-1 block text-[10px] text-slate-500">
                  Chỉ dùng chữ cái, số, dấu gạch ngang (-) hoặc gạch dưới (_).
                </span>
              </div>

              <div>
                <label className="text-xs text-slate-300 block mb-1">
                  Các phần tử ban đầu (mỗi dòng một giá trị)
                </label>
                <textarea
                  rows={5}
                  value={newCatalogItems}
                  onChange={(e) => setNewCatalogItems(e.target.value)}
                  placeholder="AWS&#10;Azure&#10;GCP"
                  className="w-full rounded-lg border border-slate-800 bg-slate-950 p-2.5 font-mono text-xs text-slate-200 outline-none focus:border-sky-500"
                />
              </div>

              <div className="flex justify-end space-x-2 pt-2">
                <button
                  type="button"
                  onClick={() => setShowAddCatalogModal(false)}
                  className="px-3 py-1.5 rounded-lg border border-slate-700 hover:bg-slate-800 text-xs font-semibold text-slate-300 transition"
                >
                  Hủy
                </button>
                <button
                  type="submit"
                  disabled={isAddingCatalog}
                  className="px-4 py-1.5 rounded-lg bg-sky-600 hover:bg-sky-500 text-xs font-semibold text-white transition flex items-center space-x-1.5 shadow-sm disabled:opacity-50"
                >
                  <Plus className="w-3.5 h-3.5" />
                  <span>{isAddingCatalog ? 'Đang tạo...' : 'Tạo catalog'}</span>
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Modal: Đổi tên catalog */}
      {showRenameModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4 backdrop-blur-sm">
          <div className="w-full max-w-md rounded-xl border border-slate-800 bg-slate-900 p-6 shadow-2xl space-y-4">
            <div className="flex items-start justify-between">
              <div>
                <h3 className="text-base font-bold text-white">Đổi tên catalog</h3>
                <p className="mt-1 text-xs text-slate-400">
                  Đổi tên catalog <span className="font-mono text-sky-300">{selectedCatalog}</span>.
                </p>
              </div>
              <button
                type="button"
                onClick={() => setShowRenameModal(false)}
                className="text-slate-400 hover:text-slate-200 p-1"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            {renameCatalogError && (
              <div className="rounded border border-rose-500/30 bg-rose-500/10 p-2.5 text-xs text-rose-300">
                {renameCatalogError}
              </div>
            )}

            <form onSubmit={handleRenameCatalog} className="space-y-4">
              <div>
                <label className="text-xs text-slate-300 block mb-1">
                  Tên mới <span className="text-rose-300">*</span>
                </label>
                <input
                  required
                  pattern="[A-Za-z0-9_-]+"
                  value={renameCatalogName}
                  onChange={(e) => setRenameCatalogName(e.target.value)}
                  className="w-full rounded-lg border border-slate-800 bg-slate-950 p-2.5 font-mono text-xs text-slate-200 outline-none focus:border-sky-500"
                />
                <span className="mt-1 block text-[10px] text-slate-500">
                  Chỉ dùng chữ cái, số, dấu gạch ngang (-) hoặc gạch dưới (_).
                </span>
              </div>

              <div className="flex justify-end space-x-2 pt-2">
                <button
                  type="button"
                  onClick={() => setShowRenameModal(false)}
                  className="px-3 py-1.5 rounded-lg border border-slate-700 hover:bg-slate-800 text-xs font-semibold text-slate-300 transition"
                >
                  Hủy
                </button>
                <button
                  type="submit"
                  disabled={isRenaming}
                  className="px-4 py-1.5 rounded-lg bg-sky-600 hover:bg-sky-500 text-xs font-semibold text-white transition flex items-center space-x-1.5 shadow-sm disabled:opacity-50"
                >
                  <Save className="w-3.5 h-3.5" />
                  <span>{isRenaming ? 'Đang lưu...' : 'Lưu tên mới'}</span>
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Modal: Thêm điều kiện tùy chỉnh */}
      {showCustomCriterionModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4 backdrop-blur-sm">
          <div className="w-full max-w-md rounded-xl border border-slate-800 bg-slate-900 p-6 shadow-2xl space-y-4">
            <div className="flex items-start justify-between">
              <div>
                <h3 className="text-base font-bold text-white">Thêm điều kiện tùy chỉnh</h3>
                <p className="mt-1 text-xs text-slate-400">
                  Tạo khóa điều kiện lọc tùy ý cho quy tắc này.
                </p>
              </div>
              <button
                type="button"
                onClick={() => setShowCustomCriterionModal(false)}
                className="text-slate-400 hover:text-slate-200 p-1"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <form onSubmit={handleAddCustomCriterion} className="space-y-4">
              <div>
                <label className="text-xs text-slate-300 block mb-1">
                  Tên khóa điều kiện (Field Key) <span className="text-rose-300">*</span>
                </label>
                <input
                  required
                  pattern="[a-zA-Z0-9_-]+"
                  value={customCriterionKey}
                  onChange={(e) => setCustomCriterionKey(e.target.value)}
                  placeholder="ví dụ: target_industries, cvss_max"
                  className="w-full rounded-lg border border-slate-800 bg-slate-950 p-2.5 font-mono text-xs text-slate-200 outline-none focus:border-sky-500"
                />
                <span className="mt-1 block text-[10px] text-slate-500">
                  Chỉ dùng chữ cái, số, dấu gạch ngang (-) hoặc gạch dưới (_).
                </span>
              </div>

              <div>
                <label className="text-xs text-slate-300 block mb-1">
                  Kiểu dữ liệu <span className="text-rose-300">*</span>
                </label>
                <select
                  value={customCriterionKind}
                  onChange={(e) => setCustomCriterionKind(e.target.value as any)}
                  className="w-full rounded-lg border border-slate-800 bg-slate-950 p-2.5 text-xs text-slate-200 outline-none focus:border-sky-500"
                >
                  <option value="lines">Danh sách dòng / từ khóa (lines)</option>
                  <option value="catalogs">Nhiều catalogs (catalogs)</option>
                  <option value="catalog">1 catalog đơn (catalog)</option>
                  <option value="text">Văn bản (text)</option>
                  <option value="number">Số (number)</option>
                  <option value="boolean">Bật / Tắt (boolean)</option>
                </select>
              </div>

              <div className="flex justify-end space-x-2 pt-2">
                <button
                  type="button"
                  onClick={() => setShowCustomCriterionModal(false)}
                  className="px-3 py-1.5 rounded-lg border border-slate-700 hover:bg-slate-800 text-xs font-semibold text-slate-300 transition"
                >
                  Hủy
                </button>
                <button
                  type="submit"
                  className="px-4 py-1.5 rounded-lg bg-sky-600 hover:bg-sky-500 text-xs font-semibold text-white transition flex items-center space-x-1.5 shadow-sm"
                >
                  <Plus className="w-3.5 h-3.5" />
                  <span>Thêm điều kiện</span>
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
};
