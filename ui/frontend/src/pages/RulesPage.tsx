import React, { useState, useRef, useEffect, useCallback } from 'react';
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
  Loader2,
  ChevronDown,
  ChevronUp,
  Sparkles,
} from 'lucide-react';
import { RuleEntry, RuleFieldSchema, RulesData } from '../types';
import { api } from '../api';
import { Modal } from '../components/Modal';
import { ConfirmModal } from '../components/ConfirmModal';
import { useToast } from '../lib/ToastContext';

interface RulesPageProps {
  rulesData: RulesData | null;
  activeProfile: string;
  onRefresh: () => void | Promise<void>;
  onDirtyChange?: (isDirty: boolean, label?: string) => void;
}

interface RulePreset {
  key: string;
  label: string;
  hint: string;
  priority: string;
  dedup: NonNullable<RuleEntry['dedup']>;
  criteria: Record<string, unknown>;
}

const RULE_PRESETS: RulePreset[] = [
  {
    key: 'vuln_product',
    label: 'Lỗ hổng sản phẩm / hãng',
    hint: 'Gộp theo CVE + sản phẩm, cập nhật khi có bản vá / khai thác mới',
    priority: 'high',
    dedup: {
      enabled: true,
      ttl_hours: 'unlimited',
      identity_fields: ['identifiers', 'vendors_products'],
      material_fact_types: ['cve', 'affected_product', 'exploitation'],
      authoritative_sources: [],
    },
    criteria: { requires_explicit_source_evidence: true },
  },
  {
    key: 'malware',
    label: 'Mã độc / Chiến dịch mới',
    hint: 'Gộp theo tên dòng mã độc, theo dõi nhóm tấn công & nạn nhân',
    priority: 'high',
    dedup: {
      enabled: true,
      ttl_hours: 'unlimited',
      identity_fields: ['malware'],
      material_fact_types: ['victims', 'actors', 'malware'],
      authoritative_sources: [],
    },
    criteria: { requires_explicit_source_evidence: true },
  },
  {
    key: 'intrusion',
    label: 'Sự cố xâm nhập / Nạn nhân',
    hint: 'Gộp theo tổ chức bị tấn công trong 7 ngày (168h)',
    priority: 'high',
    dedup: {
      enabled: true,
      ttl_hours: 168,
      identity_fields: ['victims'],
      material_fact_types: ['victims', 'actors', 'malware', 'impact'],
      authoritative_sources: [],
    },
    criteria: { requires_explicit_source_evidence: true },
  },
  {
    key: 'advisory',
    label: 'Advisory / Bản vá định kỳ',
    hint: 'Gộp theo mã advisory + hãng trong 72h',
    priority: 'critical',
    dedup: {
      enabled: true,
      ttl_hours: 72,
      identity_fields: ['advisory_id', 'vendor'],
      material_fact_types: ['cve', 'affected_product', 'exploitation'],
      authoritative_sources: [],
    },
    criteria: { requires_explicit_source_evidence: true },
  },
];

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
  onDirtyChange,
}) => {
  const toast = useToast();
  const [viewMode, setViewMode] = useState<'structured' | 'raw' | 'catalogs'>('structured');
  const [rawContent, setRawContent] = useState<string>('');
  const [rawSavedContent, setRawSavedContent] = useState<string>('');
  const [isSavingRaw, setIsSavingRaw] = useState(false);
  const [rawMessage, setRawMessage] = useState<{ text: string; isError: boolean } | null>(null);

  const [ruleEditorMode, setRuleEditorMode] = useState<'create' | 'edit' | null>(null);
  const [ruleDraft, setRuleDraft] = useState<RuleDraft | null>(null);
  const [selectedPresetKey, setSelectedPresetKey] = useState<string>('vuln_product');
  const [showAdvancedRuleConfig, setShowAdvancedRuleConfig] = useState<boolean>(false);
  const [ruleInitialSnapshot, setRuleInitialSnapshot] = useState<string>('');
  const [isSavingRule, setIsSavingRule] = useState(false);
  const [togglingRuleId, setTogglingRuleId] = useState<string | null>(null);
  const [ruleEditorError, setRuleEditorError] = useState<string | null>(null);
  const [newCriterionKey, setNewCriterionKey] = useState('');
  const [search, setSearch] = useState('');
  const [priorityFilter, setPriorityFilter] = useState('all');
  const [selectedCatalog, setSelectedCatalog] = useState('');
  const [catalogItems, setCatalogItems] = useState('');
  const [catalogSavedItems, setCatalogSavedItems] = useState('');
  const [catalogMessage, setCatalogMessage] = useState<{ text: string; isError: boolean } | null>(null);
  const [isSavingCatalog, setIsSavingCatalog] = useState(false);
  const [isDeletingCatalog, setIsDeletingCatalog] = useState(false);

  const [pendingConfirm, setPendingConfirm] = useState<{
    title: string;
    message: string;
    confirmText: string;
    confirmVariant: 'danger' | 'warning' | 'primary';
    targetUnit?: string;
    sideEffects?: string[];
    action: () => Promise<void> | void;
  } | null>(null);
  const [isConfirmExecuting, setIsConfirmExecuting] = useState(false);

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

  const isRawDirty = viewMode === 'raw' && rawContent !== rawSavedContent;
  const isCatalogDirty = viewMode === 'catalogs' && Boolean(selectedCatalog) && catalogItems !== catalogSavedItems;
  const isRuleEditorDirty = Boolean(ruleEditorMode && ruleDraft && JSON.stringify(ruleDraft) !== ruleInitialSnapshot);
  const isAnyDirty = isRawDirty || isCatalogDirty || isRuleEditorDirty;

  useEffect(() => {
    if (!onDirtyChange) return;
    if (isRuleEditorDirty) {
      onDirtyChange(true, 'Trình chỉnh sửa quy tắc đang có thay đổi chưa lưu');
    } else if (isRawDirty) {
      onDirtyChange(true, 'Trình soạn thảo rules.toml đang có thay đổi chưa lưu');
    } else if (isCatalogDirty) {
      onDirtyChange(true, `Catalog '${selectedCatalog}' đang có thay đổi chưa lưu`);
    } else {
      onDirtyChange(false);
    }
  }, [isRuleEditorDirty, isRawDirty, isCatalogDirty, selectedCatalog, onDirtyChange]);

  useEffect(() => {
    return () => {
      onDirtyChange?.(false);
    };
  }, [onDirtyChange]);

  const handleToggle = async (rule: RuleEntry) => {
    try {
      setTogglingRuleId(rule.id);
      await api.toggleRuleEntry(activeProfile, rule.id, !rule.enabled);
      await onRefresh();
      toast.success(`Đã ${rule.enabled ? 'tắt' : 'bật'} quy tắc '${rule.id}'.`);
    } catch (err: any) {
      toast.error(`Lỗi bật/tắt luật: ${err.message}`);
    } finally {
      setTogglingRuleId(null);
    }
  };

  const handleDelete = (ruleId: string) => {
    setPendingConfirm({
      title: 'Xóa quy tắc lọc cảnh báo',
      message: `Bạn có chắc chắn muốn xóa quy tắc '${ruleId}'?`,
      confirmText: 'Xóa quy tắc',
      confirmVariant: 'danger',
      targetUnit: `rule:${ruleId}`,
      sideEffects: [
        'Xóa vĩnh viễn quy tắc khỏi file rules.toml của profile hiện tại.',
        'Các bản tin thu thập về sau sẽ không còn khớp quy tắc này.',
      ],
      action: async () => {
        try {
          await api.deleteRuleEntry(activeProfile, ruleId);
          await onRefresh();
          toast.success(`Đã xóa quy tắc '${ruleId}'.`);
        } catch (err: any) {
          toast.error(`Lỗi xóa luật: ${err.message}`);
        }
      },
    });
  };

  const openCreateRule = () => {
    const defaultPreset = RULE_PRESETS[0];
    const allowedPrios = rulesData?.priorities || [];
    const prio = allowedPrios.includes(defaultPreset.priority) ? defaultPreset.priority : (allowedPrios[0] || 'high');
    const initialDraft: RuleDraft = {
      id: '',
      priority: prio,
      description: '',
      enabled: true,
      criteria: { ...defaultPreset.criteria },
      dedup: {
        ...defaultPreset.dedup,
        identity_fields: [...defaultPreset.dedup.identity_fields],
        material_fact_types: [...defaultPreset.dedup.material_fact_types],
        authoritative_sources: [...defaultPreset.dedup.authoritative_sources],
      },
      admission: {},
    };
    setRuleEditorMode('create');
    setSelectedPresetKey(defaultPreset.key);
    setShowAdvancedRuleConfig(false);
    setRuleDraft(initialDraft);
    setRuleInitialSnapshot(JSON.stringify(initialDraft));
    setNewCriterionKey('');
    setRuleEditorError(null);
  };

  const applyPresetToDraft = (preset: RulePreset) => {
    setSelectedPresetKey(preset.key);
    const allowedPrios = rulesData?.priorities || [];
    const prio = allowedPrios.includes(preset.priority) ? preset.priority : (allowedPrios[0] || 'high');
    setRuleDraft((draft) =>
      draft
        ? {
            ...draft,
            priority: prio,
            criteria: { ...preset.criteria, ...draft.criteria },
            dedup: {
              ...preset.dedup,
              identity_fields: [...preset.dedup.identity_fields],
              material_fact_types: [...preset.dedup.material_fact_types],
              authoritative_sources: [...preset.dedup.authoritative_sources],
            },
          }
        : draft
    );
  };

  const handleOpenEdit = (rule: RuleEntry) => {
    const initialDraft: RuleDraft = {
      id: rule.id,
      priority: rule.priority,
      description: rule.description,
      enabled: rule.enabled,
      criteria: { ...(rule.criteria || {}) },
      dedup: rule.dedup ? { ...rule.dedup } : { enabled: false, ttl_hours: 'unlimited', identity_fields: [], material_fact_types: [], authoritative_sources: [] },
      admission: rule.admission ? { ...rule.admission } : {},
    };
    setRuleEditorMode('edit');
    setShowAdvancedRuleConfig(false);
    setRuleDraft(initialDraft);
    setRuleInitialSnapshot(JSON.stringify(initialDraft));
    setNewCriterionKey('');
    setRuleEditorError(null);
  };

  const closeRuleEditor = () => {
    setRuleEditorMode(null);
    setRuleDraft(null);
    setRuleInitialSnapshot('');
    setRuleEditorError(null);
  };

  const requestCloseRuleEditor = () => {
    if (isRuleEditorDirty) {
      setPendingConfirm({
        title: 'Bỏ thay đổi quy tắc chưa lưu?',
        message: 'Biểu mẫu quy tắc hiện tại đang có thay đổi chưa lưu. Đóng ngay sẽ làm mất dữ liệu vừa nhập.',
        confirmText: 'Đóng và bỏ thay đổi',
        confirmVariant: 'warning',
        action: () => {
          closeRuleEditor();
        },
      });
      return;
    }
    closeRuleEditor();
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

  const saveCurrentRule = useCallback(async () => {
    if (!ruleDraft || !ruleDraft.id.trim() || !ruleDraft.description.trim()) {
      setRuleEditorError('Vui lòng điền đủ các trường bắt buộc có dấu *.');
      return;
    }
    if (ruleDraft.dedup.enabled && ruleDraft.dedup.identity_fields.length === 0) {
      setRuleEditorError('Khi bật chống trùng lặp (dedup), bắt buộc chọn ít nhất 1 trường định danh (identity field).');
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
      const savedId = ruleDraft.id.trim();
      closeRuleEditor();
      await onRefresh();
      toast.success(ruleEditorMode === 'create' ? `Đã tạo quy tắc '${savedId}'.` : `Đã lưu thay đổi quy tắc '${savedId}'.`);
    } catch (err: any) {
      setRuleEditorError(err.message);
    } finally {
      setIsSavingRule(false);
    }
  }, [ruleDraft, ruleEditorMode, activeProfile, onRefresh, toast]);

  const handleSaveRule = async (event: React.FormEvent) => {
    event.preventDefault();
    await saveCurrentRule();
  };

  const handleAddCustomCriterion = (e: React.FormEvent) => {
    e.preventDefault();
    const cleanKey = customCriterionKey.trim().toLowerCase().replace(/\s+/g, '_');
    if (!cleanKey) return;
    if (!/^[a-z0-9_-]+$/.test(cleanKey)) {
      toast.warning('Tên khóa điều kiện chỉ được chứa chữ cái thường, số, dấu gạch ngang (-) và gạch dưới (_).');
      return;
    }
    if (ruleDraft && cleanKey in ruleDraft.criteria) {
      toast.warning(`Điều kiện '${cleanKey}' đã có trong quy tắc này.`);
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

  const applySelectCatalog = (name: string) => {
    const initial = (rulesData?.catalogs[name] || []).join('\n');
    setSelectedCatalog(name);
    setCatalogItems(initial);
    setCatalogSavedItems(initial);
    setCatalogMessage(null);
  };

  const handleSelectCatalog = (name: string) => {
    if (name === selectedCatalog) return;
    if (isCatalogDirty) {
      setPendingConfirm({
        title: 'Chuyển catalog khi chưa lưu?',
        message: `Catalog '${selectedCatalog}' đang có thay đổi chưa lưu. Chuyển sang '${name}' sẽ bỏ các thay đổi này.`,
        confirmText: 'Chuyển và bỏ thay đổi',
        confirmVariant: 'warning',
        action: () => applySelectCatalog(name),
      });
      return;
    }
    applySelectCatalog(name);
  };

  const handleSaveCatalog = useCallback(async () => {
    if (!selectedCatalog) return;
    try {
      setIsSavingCatalog(true);
      const items = catalogItems
        .split(/\r?\n/)
        .map((item) => item.trim())
        .filter(Boolean);
      const result = await api.updateCatalog(activeProfile, selectedCatalog, items);
      setCatalogSavedItems(catalogItems);
      setCatalogMessage({ text: `${result.message} (sẽ áp dụng từ phiên chạy kế tiếp)`, isError: false });
      toast.success(`Đã lưu catalog '${selectedCatalog}'.`);
      await onRefresh();
    } catch (err: any) {
      setCatalogMessage({ text: `Lỗi lưu catalog: ${err.message}`, isError: true });
      toast.error(`Lỗi lưu catalog: ${err.message}`);
    } finally {
      setIsSavingCatalog(false);
    }
  }, [selectedCatalog, catalogItems, activeProfile, onRefresh, toast]);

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
      const joined = items.join('\n');
      setSelectedCatalog(name);
      setCatalogItems(joined);
      setCatalogSavedItems(joined);
      setCatalogMessage({ text: `Catalog '${name}' đã được tạo thành công.`, isError: false });
      toast.success(`Đã tạo catalog '${name}'.`);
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
      setCatalogSavedItems(catalogItems);
      await onRefresh();
      setCatalogMessage({ text: `Đã đổi tên catalog thành '${newName}'.`, isError: false });
      toast.success(`Đã đổi tên catalog thành '${newName}'.`);
    } catch (err: any) {
      setRenameCatalogError(err.message || 'Lỗi đổi tên catalog');
    } finally {
      setIsRenaming(false);
    }
  };

  const handleDeleteCatalog = () => {
    if (!selectedCatalog) return;
    const targetName = selectedCatalog;
    const rulesUsing = getRulesUsingCatalog(targetName);
    const sideEffects: string[] = [
      `Xóa catalog '${targetName}' khỏi bộ quy tắc của profile ${activeProfile.toUpperCase()}.`,
    ];
    if (rulesUsing.length > 0) {
      sideEffects.push(
        `Cảnh báo: Đang được tham chiếu bởi các quy tắc: ${rulesUsing.map((r) => r.id).join(', ')}. Việc xóa có thể làm sai lệch kết quả đánh giá cảnh báo!`
      );
    }
    setPendingConfirm({
      title: 'Xóa catalog khỏi ruleset',
      message: `Bạn có chắc chắn muốn xóa catalog '${targetName}'?`,
      confirmText: 'Xóa catalog',
      confirmVariant: 'danger',
      targetUnit: `catalog:${targetName}`,
      sideEffects,
      action: async () => {
        try {
          setIsDeletingCatalog(true);
          await api.deleteCatalog(activeProfile, targetName);
          setSelectedCatalog('');
          setCatalogItems('');
          setCatalogSavedItems('');
          setCatalogMessage(null);
          await onRefresh();
          toast.success(`Đã xóa catalog '${targetName}'.`);
        } catch (err: any) {
          toast.error(`Lỗi xóa catalog: ${err.message}`);
        } finally {
          setIsDeletingCatalog(false);
        }
      },
    });
  };

  const filteredRules = (rulesData?.rules || []).filter((rule) => {
    const query = search.trim().toLowerCase();
    const matchesSearch = !query || rule.id.toLowerCase().includes(query) || rule.description.toLowerCase().includes(query);
    const matchesPriority = priorityFilter === 'all' || rule.priority === priorityFilter;
    return matchesSearch && matchesPriority;
  });

  const handleOpenRaw = async () => {
    if (viewMode === 'raw') return;
    const openAction = async () => {
      try {
        const data = await api.getRawRules(activeProfile);
        setRawContent(data.raw_content);
        setRawSavedContent(data.raw_content);
        setViewMode('raw');
        setRawMessage(null);
      } catch (err: any) {
        toast.error(`Không thể tải file TOML: ${err.message}`);
      }
    };
    if (isCatalogDirty) {
      setPendingConfirm({
        title: 'Chuyển chế độ khi chưa lưu?',
        message: `Catalog '${selectedCatalog}' đang có thay đổi chưa lưu. Chuyển sang trình sửa TOML sẽ bỏ các thay đổi đó.`,
        confirmText: 'Chuyển và bỏ thay đổi',
        confirmVariant: 'warning',
        action: openAction,
      });
      return;
    }
    await openAction();
  };

  const handleSwitchViewMode = (target: 'structured' | 'catalogs') => {
    if (viewMode === target) return;
    if (isRawDirty || isCatalogDirty) {
      setPendingConfirm({
        title: 'Chuyển chế độ xem khi chưa lưu?',
        message: 'Thay đổi chưa lưu ở tab hiện tại sẽ bị bỏ nếu chuyển chế độ xem.',
        confirmText: 'Chuyển và bỏ thay đổi',
        confirmVariant: 'warning',
        action: () => setViewMode(target),
      });
      return;
    }
    setViewMode(target);
  };

  const handleSaveRaw = useCallback(async () => {
    try {
      setIsSavingRaw(true);
      setRawMessage(null);
      await api.saveRawRules(activeProfile, rawContent);
      setRawSavedContent(rawContent);
      setRawMessage({ text: 'Lưu ruleset TOML thành công!', isError: false });
      toast.success('Đã lưu file rules.toml.');
      await onRefresh();
    } catch (err: any) {
      setRawMessage({ text: `Lỗi lưu TOML: ${err.message}`, isError: true });
      toast.error(`Lỗi lưu TOML: ${err.message}`);
    } finally {
      setIsSavingRaw(false);
    }
  }, [activeProfile, rawContent, onRefresh, toast]);

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 's') {
        if (ruleEditorMode && ruleDraft) {
          e.preventDefault();
          void saveCurrentRule();
        } else if (viewMode === 'raw') {
          e.preventDefault();
          void handleSaveRaw();
        } else if (viewMode === 'catalogs' && selectedCatalog) {
          e.preventDefault();
          void handleSaveCatalog();
        }
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [ruleEditorMode, ruleDraft, viewMode, selectedCatalog, saveCurrentRule, handleSaveRaw, handleSaveCatalog]);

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

  if (!rulesData) {
    return (
      <div className="space-y-6 animate-pulse">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
          <div className="space-y-2">
            <div className="h-6 w-64 rounded bg-slate-800" />
            <div className="h-3 w-48 rounded bg-slate-800/70" />
          </div>
          <div className="h-9 w-72 rounded-lg bg-slate-800" />
        </div>
        <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4 space-y-3">
          <div className="h-10 rounded-lg bg-slate-800/80" />
          <div className="h-12 rounded-lg bg-slate-800/50" />
          <div className="h-12 rounded-lg bg-slate-800/50" />
          <div className="h-12 rounded-lg bg-slate-800/50" />
          <div className="h-12 rounded-lg bg-slate-800/50" />
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="text-xl font-bold text-white tracking-wide">
              Quản Lý Bộ Luật An Toàn (Security Ruleset)
            </h2>
            <span className="px-2 py-0.5 rounded text-xs font-semibold uppercase bg-sky-500/20 text-sky-400 border border-sky-500/30">
              {activeProfile.toUpperCase()}
            </span>
            {isAnyDirty && (
              <span className="px-2 py-0.5 rounded text-[11px] font-medium bg-amber-500/15 text-amber-300 border border-amber-500/30">
                Có thay đổi chưa lưu
              </span>
            )}
          </div>
          <p className="text-xs text-slate-400 mt-1">
            File rules: <code className="text-slate-300 font-mono">{rulesData?.file_path || 'rules.toml'}</code>
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-3">
          <div className="flex items-center bg-slate-900 border border-slate-800 rounded-lg p-1">
            <button
              type="button"
              onClick={() => handleSwitchViewMode('structured')}
              className={`flex items-center space-x-1.5 px-3 py-1.5 rounded-md text-xs font-medium transition focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-500 ${
                viewMode === 'structured'
                  ? 'bg-sky-600 text-white shadow-sm'
                  : 'text-slate-400 hover:text-slate-200'
              }`}
            >
              <TableIcon className="w-3.5 h-3.5" />
              <span>Dạng bảng</span>
            </button>
            <button
              type="button"
              onClick={() => handleSwitchViewMode('catalogs')}
              className={`flex items-center space-x-1.5 px-3 py-1.5 rounded-md text-xs font-medium transition focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-500 ${
                viewMode === 'catalogs'
                  ? 'bg-sky-600 text-white shadow-sm'
                  : 'text-slate-400 hover:text-slate-200'
              }`}
            >
              <Sliders className="w-3.5 h-3.5" />
              <span>Catalogs</span>
            </button>
            <button
              type="button"
              onClick={handleOpenRaw}
              className={`flex items-center space-x-1.5 px-3 py-1.5 rounded-md text-xs font-medium transition focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-500 ${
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
              type="button"
              onClick={openCreateRule}
              className="px-3.5 py-2 rounded-lg text-xs font-semibold bg-sky-600 hover:bg-sky-500 text-white transition shadow-sm flex items-center space-x-1.5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-500"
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
                      <div className="flex items-center gap-2">
                        <button
                          type="button"
                          onClick={() => handleOpenEdit(rule)}
                          className="p-1.5 rounded text-slate-400 hover:text-sky-400 hover:bg-sky-500/10 transition focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-500"
                          title="Chỉnh sửa luật này"
                          aria-label={`Chỉnh sửa quy tắc ${rule.id}`}
                        >
                          <Edit3 className="w-4 h-4" />
                        </button>
                        <button
                          type="button"
                          role="switch"
                          aria-checked={rule.enabled}
                          aria-label={`${rule.enabled ? 'Tắt' : 'Bật'} quy tắc ${rule.id}`}
                          disabled={togglingRuleId === rule.id}
                          onClick={() => handleToggle(rule)}
                          className={`w-9 h-5 rounded-full transition-colors relative flex items-center p-0.5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-500 disabled:opacity-50 ${
                            rule.enabled ? 'bg-sky-600' : 'bg-slate-700'
                          }`}
                        >
                          {togglingRuleId === rule.id ? (
                            <Loader2 className="w-3.5 h-3.5 text-white animate-spin mx-auto" />
                          ) : (
                            <span
                              className={`w-4 h-4 rounded-full bg-white transition-transform ${
                                rule.enabled ? 'translate-x-4' : 'translate-x-0'
                              }`}
                            />
                          )}
                        </button>
                      </div>
                    </td>
                    <td className="px-5 py-4 font-mono font-bold text-slate-200">
                      {rule.id}
                    </td>
                    <td className="px-5 py-4">{getPriorityBadge(rule.priority)}</td>
                    <td className="px-5 py-4 text-xs font-mono whitespace-nowrap">
                      {rule.dedup?.enabled ? (
                        <span className="inline-flex items-center gap-1 rounded bg-sky-950/60 border border-sky-800/50 px-2 py-0.5 text-[11px] text-sky-400 tabular-nums">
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
                        type="button"
                        onClick={() => handleDelete(rule.id)}
                        className="p-1.5 rounded text-slate-400 hover:text-rose-400 hover:bg-rose-500/10 transition focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-rose-500"
                        title="Xóa luật này"
                        aria-label={`Xóa quy tắc ${rule.id}`}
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

      <Modal
        isOpen={Boolean(ruleEditorMode && ruleDraft)}
        onClose={requestCloseRuleEditor}
        title={ruleEditorMode === 'create' ? 'Thêm quy tắc cảnh báo' : `Chỉnh sửa quy tắc: ${ruleDraft?.id || ''}`}
        subtitle={
          <span>
            Các trường có <span className="text-rose-300">*</span> là bắt buộc. Profile:{' '}
            <span className="font-mono text-sky-300 uppercase">{activeProfile}</span>
          </span>
        }
        maxWidthClass="max-w-2xl"
        disableClose={isSavingRule}
        footer={
          <div className="flex items-center justify-end gap-2">
            <button
              type="button"
              onClick={requestCloseRuleEditor}
              disabled={isSavingRule}
              className="rounded-lg border border-slate-700 px-3 py-2 text-xs font-medium text-slate-300 hover:bg-slate-800 transition focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-500"
            >
              Hủy
            </button>
            <button
              type="submit"
              form="mbi-rule-editor-form"
              disabled={isSavingRule || Boolean(ruleDraft?.dedup.enabled && ruleDraft?.dedup.identity_fields.length === 0)}
              className="inline-flex items-center gap-1.5 rounded-lg bg-sky-600 hover:bg-sky-500 px-4 py-2 text-xs font-semibold text-white transition disabled:opacity-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-500"
            >
              {isSavingRule ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Save className="w-3.5 h-3.5" />}
              <span>{isSavingRule ? 'Đang lưu...' : ruleEditorMode === 'create' ? 'Tạo quy tắc' : 'Lưu thay đổi'}</span>
            </button>
          </div>
        }
      >
        {ruleDraft && (
          <>
            {ruleEditorError && (
              <div className="mb-4 rounded-lg border border-rose-500/30 bg-rose-500/10 p-3 text-xs text-rose-300 flex items-start gap-2">
                <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" />
                <span>{ruleEditorError}</span>
              </div>
            )}
            {ruleDraft.enabled && ruleDraft.dedup.enabled && (ruleDraft.dedup.identity_fields.length === 0 || !ruleDraft.dedup.material_fact_types.length) && (
              <div role="status" className="mb-4 rounded-lg border border-amber-700/70 bg-amber-950/20 p-3 text-xs text-amber-200 space-y-1">
                {ruleDraft.dedup.identity_fields.length === 0 && (
                  <p>• Bắt buộc chọn ít nhất 1 trường định danh (identity field) khi bật chống trùng lặp.</p>
                )}
                {!ruleDraft.dedup.material_fact_types.length && (
                  <p>• Chưa chọn sự kiện trọng yếu (material facts): tin cập nhật mới về cùng sự việc có thể bị bỏ qua.</p>
                )}
              </div>
            )}
            <form id="mbi-rule-editor-form" onSubmit={handleSaveRule} className="space-y-5">
              {ruleEditorMode === 'create' && (
                <section className="rounded-lg border border-sky-500/30 bg-sky-950/15 p-3.5 space-y-2.5">
                  <div className="flex items-center gap-1.5 text-xs font-semibold text-sky-300">
                    <Sparkles className="w-3.5 h-3.5" />
                    <span>Chọn mẫu nhanh (tự điền sẵn cấu hình chống trùng lặp phù hợp)</span>
                  </div>
                  <div className="grid gap-2 sm:grid-cols-2">
                    {RULE_PRESETS.map((preset) => {
                      const active = selectedPresetKey === preset.key;
                      return (
                        <button
                          key={preset.key}
                          type="button"
                          onClick={() => applyPresetToDraft(preset)}
                          className={`text-left p-2.5 rounded-lg border transition ${
                            active
                              ? 'bg-sky-500/20 border-sky-400 text-white'
                              : 'bg-slate-950/60 border-slate-800 text-slate-300 hover:border-slate-700'
                          }`}
                        >
                          <div className="text-xs font-semibold">{preset.label}</div>
                          <div className="text-[11px] text-slate-400 mt-0.5">{preset.hint}</div>
                        </button>
                      );
                    })}
                  </div>
                </section>
              )}

              <section className="grid gap-4 rounded-lg border border-slate-800 bg-slate-950/40 p-4 md:grid-cols-2">
                <label className="text-xs text-slate-300">Mã quy tắc <span className="text-rose-300">*</span><input required pattern="[A-Za-z0-9_-]+" disabled={ruleEditorMode === 'edit'} value={ruleDraft.id} onChange={(event) => updateDraft({ id: event.target.value })} placeholder="rule-critical-cve" className="mt-1 w-full rounded-lg border border-slate-800 bg-slate-950 p-2.5 font-mono text-xs text-slate-200 outline-none focus:border-sky-500 disabled:opacity-60" /><span className="mt-1 block text-[10px] text-slate-500">Chỉ dùng chữ, số, dấu gạch ngang hoặc gạch dưới.</span></label>
                <label className="text-xs text-slate-300">Mức độ ưu tiên <span className="text-rose-300">*</span><select required value={ruleDraft.priority} onChange={(event) => updateDraft({ priority: event.target.value })} className="mt-1 w-full rounded-lg border border-slate-800 bg-slate-950 p-2.5 text-xs text-slate-200 outline-none focus:border-sky-500">{(rulesData?.priorities || []).map((priority) => <option key={priority} value={priority}>{priority}</option>)}</select><span className="mt-1 block text-[10px] text-slate-500">Profile này cho phép: {(rulesData?.priorities || []).join(', ')}.</span></label>
                <label className="text-xs text-slate-300 md:col-span-2">Mô tả quy tắc (AI đọc trực tiếp để phân loại tin) <span className="text-rose-300">*</span><textarea required rows={3} value={ruleDraft.description} onChange={(event) => updateDraft({ description: event.target.value })} placeholder="Ví dụ: Cảnh báo lỗ hổng RCE hoặc rò rỉ dữ liệu ảnh hưởng trực tiếp đến hệ thống thanh toán..." className="mt-1 w-full rounded-lg border border-slate-800 bg-slate-950 p-2.5 text-xs text-slate-200 outline-none focus:border-sky-500" /></label>
                <label className="flex items-center gap-2 text-xs text-slate-300 md:col-span-2"><input type="checkbox" checked={ruleDraft.enabled} onChange={(event) => updateDraft({ enabled: event.target.checked })} /> Kích hoạt ngay sau khi lưu <span className="text-slate-500">(tùy chọn)</span></label>
              </section>

              <section className="rounded-lg border border-slate-800 bg-slate-950/40 p-4 space-y-3">
                <button
                  type="button"
                  onClick={() => setShowAdvancedRuleConfig((v) => !v)}
                  className="w-full flex items-center justify-between text-left"
                >
                  <div>
                    <h4 className="text-xs font-bold uppercase tracking-wider text-slate-300">
                      Cài đặt nâng cao: Chống trùng lặp (Dedup/TTL) &amp; Điều kiện thu nhận
                    </h4>
                    <p className="text-[11px] text-slate-400 mt-0.5 font-mono">
                      {ruleDraft.dedup.enabled
                        ? `Bật · TTL: ${ruleDraft.dedup.ttl_hours === 'unlimited' ? 'Vô hạn' : `${ruleDraft.dedup.ttl_hours}h`} · Định danh: ${ruleDraft.dedup.identity_fields.join(', ') || 'chưa chọn'}`
                        : 'Đang tắt chống trùng lặp'}
                    </p>
                  </div>
                  {showAdvancedRuleConfig ? (
                    <ChevronUp className="w-4 h-4 text-slate-400 shrink-0" />
                  ) : (
                    <ChevronDown className="w-4 h-4 text-slate-400 shrink-0" />
                  )}
                </button>
                {showAdvancedRuleConfig && (
                  <div className="pt-3 border-t border-slate-800 space-y-3">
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
                  </div>
                )}
              </section>

              {showAdvancedRuleConfig && admissionFieldOptions.length > 0 && (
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
                      onClick={() => {
                        setNewCatalogName('');
                        setNewCatalogItems('');
                        setAddCatalogError(null);
                        setShowAddCatalogModal(true);
                      }}
                      className="rounded-lg border border-sky-700/60 bg-sky-950/40 hover:bg-sky-900/50 px-2.5 py-1.5 text-xs font-medium text-sky-300 transition"
                      title="Tạo danh mục sản phẩm/từ khóa mới mà không cần thoát form"
                    >
                      + Tạo Catalog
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
            </form>
          </>
        )}
      </Modal>

      {/* Modal: Thêm catalog mới */}
      <Modal
        isOpen={showAddCatalogModal}
        onClose={() => !isAddingCatalog && setShowAddCatalogModal(false)}
        title="Thêm catalog mới"
        subtitle="Tạo catalog mới để tái sử dụng trong các quy tắc lọc."
        maxWidthClass="max-w-md"
        disableClose={isAddingCatalog}
        footer={
          <div className="flex justify-end gap-2">
            <button
              type="button"
              onClick={() => setShowAddCatalogModal(false)}
              disabled={isAddingCatalog}
              className="px-3 py-1.5 rounded-lg border border-slate-700 hover:bg-slate-800 text-xs font-semibold text-slate-300 transition"
            >
              Hủy
            </button>
            <button
              type="submit"
              form="mbi-add-catalog-form"
              disabled={isAddingCatalog}
              className="px-4 py-1.5 rounded-lg bg-sky-600 hover:bg-sky-500 text-xs font-semibold text-white transition flex items-center space-x-1.5 shadow-sm disabled:opacity-50"
            >
              {isAddingCatalog ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Plus className="w-3.5 h-3.5" />}
              <span>{isAddingCatalog ? 'Đang tạo...' : 'Tạo catalog'}</span>
            </button>
          </div>
        }
      >
        <div className="space-y-4">
          {addCatalogError && (
            <div className="rounded border border-rose-500/30 bg-rose-500/10 p-2.5 text-xs text-rose-300">
              {addCatalogError}
            </div>
          )}

          <form id="mbi-add-catalog-form" onSubmit={handleCreateCatalog} className="space-y-4">
            <div>
              <label htmlFor="mbi-new-catalog-name" className="text-xs text-slate-300 block mb-1">
                Tên catalog <span className="text-rose-300">*</span>
              </label>
              <input
                id="mbi-new-catalog-name"
                required
                pattern="[A-Za-z0-9_-]+"
                value={newCatalogName}
                onChange={(e) => setNewCatalogName(e.target.value)}
                placeholder="ví dụ: cloud_services"
                className="w-full rounded-lg border border-slate-800 bg-slate-950 p-2.5 font-mono text-xs text-slate-200 outline-none focus:border-sky-500"
              />
              <span className="mt-1 block text-[10px] text-slate-400">
                Chỉ dùng chữ cái, số, dấu gạch ngang (-) hoặc gạch dưới (_).
              </span>
            </div>

            <div>
              <label htmlFor="mbi-new-catalog-items" className="text-xs text-slate-300 block mb-1">
                Các phần tử ban đầu (mỗi dòng một giá trị)
              </label>
              <textarea
                id="mbi-new-catalog-items"
                rows={5}
                value={newCatalogItems}
                onChange={(e) => setNewCatalogItems(e.target.value)}
                placeholder="AWS&#10;Azure&#10;GCP"
                className="w-full rounded-lg border border-slate-800 bg-slate-950 p-2.5 font-mono text-xs text-slate-200 outline-none focus:border-sky-500"
              />
            </div>
          </form>
        </div>
      </Modal>

      {/* Modal: Đổi tên catalog */}
      <Modal
        isOpen={showRenameModal}
        onClose={() => !isRenaming && setShowRenameModal(false)}
        title="Đổi tên catalog"
        subtitle={
          <span>
            Đổi tên catalog <span className="font-mono text-sky-300">{selectedCatalog}</span>.
          </span>
        }
        maxWidthClass="max-w-md"
        disableClose={isRenaming}
        footer={
          <div className="flex justify-end gap-2">
            <button
              type="button"
              onClick={() => setShowRenameModal(false)}
              disabled={isRenaming}
              className="px-3 py-1.5 rounded-lg border border-slate-700 hover:bg-slate-800 text-xs font-semibold text-slate-300 transition"
            >
              Hủy
            </button>
            <button
              type="submit"
              form="mbi-rename-catalog-form"
              disabled={isRenaming}
              className="px-4 py-1.5 rounded-lg bg-sky-600 hover:bg-sky-500 text-xs font-semibold text-white transition flex items-center space-x-1.5 shadow-sm disabled:opacity-50"
            >
              {isRenaming ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Save className="w-3.5 h-3.5" />}
              <span>{isRenaming ? 'Đang lưu...' : 'Lưu tên mới'}</span>
            </button>
          </div>
        }
      >
        <div className="space-y-4">
          {renameCatalogError && (
            <div className="rounded border border-rose-500/30 bg-rose-500/10 p-2.5 text-xs text-rose-300">
              {renameCatalogError}
            </div>
          )}

          <form id="mbi-rename-catalog-form" onSubmit={handleRenameCatalog} className="space-y-4">
            <div>
              <label htmlFor="mbi-rename-catalog-input" className="text-xs text-slate-300 block mb-1">
                Tên mới <span className="text-rose-300">*</span>
              </label>
              <input
                id="mbi-rename-catalog-input"
                required
                pattern="[A-Za-z0-9_-]+"
                value={renameCatalogName}
                onChange={(e) => setRenameCatalogName(e.target.value)}
                className="w-full rounded-lg border border-slate-800 bg-slate-950 p-2.5 font-mono text-xs text-slate-200 outline-none focus:border-sky-500"
              />
              <span className="mt-1 block text-[10px] text-slate-400">
                Chỉ dùng chữ cái, số, dấu gạch ngang (-) hoặc gạch dưới (_).
              </span>
            </div>
          </form>
        </div>
      </Modal>

      {/* Modal: Thêm điều kiện tùy chỉnh */}
      <Modal
        isOpen={showCustomCriterionModal}
        onClose={() => setShowCustomCriterionModal(false)}
        title="Thêm điều kiện tùy chỉnh"
        subtitle="Tạo khóa điều kiện lọc tùy ý cho quy tắc này."
        maxWidthClass="max-w-md"
        footer={
          <div className="flex justify-end gap-2">
            <button
              type="button"
              onClick={() => setShowCustomCriterionModal(false)}
              className="px-3 py-1.5 rounded-lg border border-slate-700 hover:bg-slate-800 text-xs font-semibold text-slate-300 transition"
            >
              Hủy
            </button>
            <button
              type="submit"
              form="mbi-custom-criterion-form"
              className="px-4 py-1.5 rounded-lg bg-sky-600 hover:bg-sky-500 text-xs font-semibold text-white transition flex items-center space-x-1.5 shadow-sm"
            >
              <Plus className="w-3.5 h-3.5" />
              <span>Thêm điều kiện</span>
            </button>
          </div>
        }
      >
        <form id="mbi-custom-criterion-form" onSubmit={handleAddCustomCriterion} className="space-y-4">
          <div>
            <label htmlFor="mbi-custom-criterion-key" className="text-xs text-slate-300 block mb-1">
              Tên khóa điều kiện (Field Key) <span className="text-rose-300">*</span>
            </label>
            <input
              id="mbi-custom-criterion-key"
              required
              pattern="[a-zA-Z0-9_-]+"
              value={customCriterionKey}
              onChange={(e) => setCustomCriterionKey(e.target.value)}
              placeholder="ví dụ: target_industries, cvss_max"
              className="w-full rounded-lg border border-slate-800 bg-slate-950 p-2.5 font-mono text-xs text-slate-200 outline-none focus:border-sky-500"
            />
            <span className="mt-1 block text-[10px] text-slate-400">
              Chỉ dùng chữ cái, số, dấu gạch ngang (-) hoặc gạch dưới (_).
            </span>
          </div>

          <div>
            <label htmlFor="mbi-custom-criterion-kind" className="text-xs text-slate-300 block mb-1">
              Kiểu dữ liệu <span className="text-rose-300">*</span>
            </label>
            <select
              id="mbi-custom-criterion-kind"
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
        </form>
      </Modal>

      <ConfirmModal
        isOpen={Boolean(pendingConfirm)}
        onClose={() => !isConfirmExecuting && setPendingConfirm(null)}
        onConfirm={async () => {
          if (!pendingConfirm) return;
          setIsConfirmExecuting(true);
          try {
            await pendingConfirm.action();
          } finally {
            setIsConfirmExecuting(false);
            setPendingConfirm(null);
          }
        }}
        title={pendingConfirm?.title || ''}
        message={pendingConfirm?.message || ''}
        profileId={activeProfile}
        targetUnit={pendingConfirm?.targetUnit}
        sideEffects={pendingConfirm?.sideEffects}
        confirmText={pendingConfirm?.confirmText}
        confirmVariant={pendingConfirm?.confirmVariant}
        isLoading={isConfirmExecuting}
      />
    </div>
  );
};
