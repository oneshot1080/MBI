import React, { useState, useMemo } from 'react';
import {
  ChevronDown,
  ChevronUp,
  Layers,
  Sliders,
  Settings,
  Cpu,
  CheckCircle2,
  XCircle,
  FolderTree,
} from 'lucide-react';
import { ConfigFormSchema, ConfigParameter } from '../types';

interface ConfigFieldEditorProps {
  schema: ConfigFormSchema;
  values: Record<string, unknown>;
  disabled: boolean;
  onChange: (key: string, value: unknown) => void;
}

const inputClass =
  'mt-1 w-full rounded-lg border border-slate-800 bg-slate-950 p-2.5 text-xs text-slate-200 focus:outline-none focus:ring-2 focus:ring-sky-500 focus:border-sky-500 disabled:opacity-50 transition-colors';

function valueFor(field: ConfigParameter, values: Record<string, unknown>): unknown {
  return Object.prototype.hasOwnProperty.call(values, field.key) ? values[field.key] : field.value;
}

function renderInput(
  fieldId: string,
  field: ConfigParameter,
  value: unknown,
  disabled: boolean,
  onChange: (value: unknown) => void
) {
  if (field.control_type === 'boolean') {
    return (
      <label htmlFor={fieldId} className="mt-2 inline-flex items-center gap-2 text-xs text-slate-300 cursor-pointer select-none">
        <input
          id={fieldId}
          type="checkbox"
          checked={Boolean(value)}
          disabled={disabled}
          onChange={(event) => onChange(event.target.checked)}
          className="rounded border-slate-700 bg-slate-900 text-sky-500 focus:ring-2 focus:ring-sky-500 h-4 w-4"
        />
        <span>{Boolean(value) ? 'Bật (Enabled)' : 'Tắt (Disabled)'}</span>
      </label>
    );
  }
  if (field.control_type === 'select') {
    return (
      <select
        id={fieldId}
        value={String(value ?? '')}
        disabled={disabled}
        onChange={(event) => onChange(event.target.value)}
        className={inputClass}
      >
        {field.options.map((option) => (
          <option key={option} value={option}>
            {option}
          </option>
        ))}
      </select>
    );
  }
  if (field.control_type === 'string_list' || field.control_type === 'number_list') {
    const lines = Array.isArray(value) ? value.join('\n') : String(value ?? '');
    return (
      <textarea
        id={fieldId}
        rows={3}
        value={lines}
        disabled={disabled}
        onChange={(event) => {
          const items = event.target.value
            .split(/\r?\n/)
            .map((item) => item.trim())
            .filter(Boolean);
          onChange(
            field.control_type === 'number_list'
              ? items.map(Number).filter((n) => !Number.isNaN(n))
              : items
          );
        }}
        className={inputClass}
        placeholder="Mỗi dòng một giá trị"
      />
    );
  }
  const type =
    field.control_type === 'integer' || field.control_type === 'number'
      ? 'number'
      : field.control_type === 'time'
      ? 'time'
      : 'text';

  return (
    <input
      id={fieldId}
      type={type}
      step={field.control_type === 'number' ? '0.01' : undefined}
      value={value === undefined || value === null ? '' : String(value)}
      disabled={disabled}
      onChange={(event) =>
        onChange(
          type === 'number'
            ? event.target.value === ''
              ? ''
              : Number(event.target.value)
            : event.target.value
        )
      }
      className={inputClass}
    />
  );
}

interface ArrayItem {
  index: number;
  itemKey: string; // e.g. "models[0]"
  fields: ConfigParameter[];
}

interface ArrayGroup {
  kind: 'array';
  root: string; // e.g. "models"
  title: string;
  items: ArrayItem[];
}

interface SectionGroup {
  kind: 'section';
  section: string; // e.g. "provider" or "general"
  title: string;
  fields: ConfigParameter[];
}

type Group = ArrayGroup | SectionGroup;

export const ConfigFieldEditor: React.FC<ConfigFieldEditorProps> = ({
  schema,
  values,
  disabled,
  onChange,
}) => {
  // Parse and group parameters hierarchically
  const groups: Group[] = useMemo(() => {
    const groupList: Group[] = [];
    const groupMap = new Map<string, Group>();

    for (const field of schema.parameters) {
      // Check for array syntax: e.g. models[0].name or rules.entries[1].priority
      const arrayMatch = field.key.match(/^([A-Za-z0-9_.\-]+)\[(\d+)\](?:\.(.*))?$/);

      if (arrayMatch) {
        const root = arrayMatch[1];
        const index = parseInt(arrayMatch[2], 10);
        const itemKey = `${root}[${index}]`;
        const groupKey = `array:${root}`;

        let arrayGrp = groupMap.get(groupKey) as ArrayGroup | undefined;
        if (!arrayGrp) {
          arrayGrp = {
            kind: 'array',
            root,
            title: `[[${root}]]`,
            items: [],
          };
          groupMap.set(groupKey, arrayGrp);
          groupList.push(arrayGrp);
        }

        let item = arrayGrp.items.find((i) => i.index === index);
        if (!item) {
          item = { index, itemKey, fields: [] };
          arrayGrp.items.push(item);
        }
        item.fields.push(field);
      } else {
        // Plain section: e.g. provider.base_url or service.trigger.every_minutes or title
        const lastDot = field.key.lastIndexOf('.');
        const section = lastDot > 0 ? field.key.slice(0, lastDot) : 'general';
        const groupKey = `section:${section}`;

        let secGrp = groupMap.get(groupKey) as SectionGroup | undefined;
        if (!secGrp) {
          secGrp = {
            kind: 'section',
            section,
            title: section === 'general' ? 'Cấu hình chung' : `[${section}]`,
            fields: [],
          };
          groupMap.set(groupKey, secGrp);
          groupList.push(secGrp);
        }
        secGrp.fields.push(field);
      }
    }

    return groupList;
  }, [schema.parameters]);

  // Track expanded state for array items (default: all expanded)
  const [collapsedItems, setCollapsedItems] = useState<Record<string, boolean>>({});

  const toggleItem = (itemKey: string) => {
    setCollapsedItems((prev) => ({ ...prev, [itemKey]: !prev[itemKey] }));
  };

  const setAllItemsInGroup = (group: ArrayGroup, collapse: boolean) => {
    setCollapsedItems((prev) => {
      const next = { ...prev };
      for (const item of group.items) {
        next[item.itemKey] = collapse;
      }
      return next;
    });
  };

  // Helper to render a single parameter field
  const renderField = (field: ConfigParameter) => {
    const value = valueFor(field, values);
    const missing =
      field.required &&
      (value === '' ||
        value === null ||
        value === undefined ||
        (Array.isArray(value) && value.length === 0));

    // Display a cleaner label: if key is models[0].endpoint, show "Endpoint"
    const cleanLabel = field.label || field.key.split('.').pop() || field.key;
    const fieldId = `cfg-field-${field.key.replace(/[^a-zA-Z0-9_-]/g, '-')}`;

    return (
      <div
        key={field.key}
        className="rounded-lg border border-slate-800/80 bg-slate-950/60 p-3.5 text-xs text-slate-300 transition-all hover:border-slate-700/80"
      >
        <div className="flex items-center justify-between gap-2">
          <label htmlFor={fieldId} className="font-semibold text-slate-200 cursor-pointer">
            {cleanLabel} {field.required && <span className="text-rose-400">*</span>}
          </label>
          <span className="font-mono text-[11px] text-slate-400 truncate max-w-[160px]">
            {field.key.includes('.') ? field.key.split('.').pop() : field.key}
          </span>
        </div>
        {field.description && (
          <span className="mt-1 block text-[11px] leading-relaxed text-slate-400">
            {field.description}
          </span>
        )}
        {renderInput(fieldId, field, value, disabled, (next) => onChange(field.key, next))}
        {missing && (
          <span className="mt-1 block text-[10px] font-medium text-rose-400">
            Trường này bắt buộc.
          </span>
        )}
      </div>
    );
  };

  // If there's only 1 group with only "general" fields, render simple flat list
  if (groups.length === 1 && groups[0].kind === 'section' && groups[0].section === 'general') {
    return (
      <div className="grid grid-cols-1 gap-4 p-5 xl:grid-cols-2">
        {groups[0].fields.map(renderField)}
      </div>
    );
  }

  return (
    <div className="p-5 space-y-6">
      {groups.map((group) => {
        if (group.kind === 'section') {
          return (
            <section
              key={group.section}
              className="rounded-xl border border-slate-800 bg-slate-900/30 p-4 space-y-3 shadow-sm"
            >
              <div className="flex items-center gap-2 text-xs font-semibold text-sky-400 border-b border-slate-800/70 pb-2.5">
                <Sliders className="h-4 w-4 text-sky-500" />
                <span className="font-mono text-sm tracking-wide text-slate-200">
                  {group.title}
                </span>
                <span className="text-[11px] text-slate-500 font-normal ml-auto">
                  {group.fields.length} tham số
                </span>
              </div>
              <div className="grid grid-cols-1 gap-3.5 xl:grid-cols-2 pt-1">
                {group.fields.map(renderField)}
              </div>
            </section>
          );
        }

        // Array Group (e.g. [[models]])
        const isAllCollapsed = group.items.every((i) => collapsedItems[i.itemKey]);

        return (
          <section
            key={group.root}
            className="rounded-xl border border-sky-500/20 bg-sky-950/10 p-4 space-y-4 shadow-sm"
          >
            {/* Array Section Header */}
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 border-b border-sky-500/20 pb-3">
              <div className="flex items-center gap-2">
                <Cpu className="h-4 w-4 text-sky-400" />
                <span className="font-mono text-sm font-bold text-white tracking-wide">
                  {group.title}
                </span>
                <span className="rounded-full bg-sky-500/20 px-2 py-0.5 text-[11px] font-semibold text-sky-300">
                  {group.items.length} phần tử
                </span>
              </div>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => setAllItemsInGroup(group, !isAllCollapsed)}
                  className="text-[11px] font-medium text-slate-400 hover:text-sky-300 transition-colors"
                >
                  {isAllCollapsed ? 'Mở rộng tất cả' : 'Thu gọn tất cả'}
                </button>
              </div>
            </div>

            {/* List of Array Items (Cards) */}
            <div className="space-y-3">
              {group.items.map((item) => {
                const isCollapsed = Boolean(collapsedItems[item.itemKey]);

                // Extract summary info from item's fields
                const nameField = item.fields.find(
                  (f) => f.key.endsWith('.name') || f.label.toLowerCase() === 'name'
                );
                const idField = item.fields.find(
                  (f) => f.key.endsWith('.id') || f.label.toLowerCase() === 'id'
                );
                const enabledField = item.fields.find(
                  (f) => f.key.endsWith('.enabled') || f.key.endsWith('.active')
                );

                const nameVal = nameField ? valueFor(nameField, values) : undefined;
                const idVal = idField ? valueFor(idField, values) : undefined;
                const enabledVal = enabledField ? valueFor(enabledField, values) : undefined;

                const itemTitle = nameVal
                  ? String(nameVal)
                  : idVal
                  ? String(idVal)
                  : `Phần tử #${item.index + 1}`;
                const itemSubtitle =
                  nameVal && idVal && nameVal !== idVal ? String(idVal) : undefined;

                return (
                  <div
                    key={item.itemKey}
                    className={`rounded-xl border transition-all ${
                      isCollapsed
                        ? 'border-slate-800 bg-slate-900/40 hover:border-slate-700'
                        : 'border-slate-700/80 bg-slate-900/70 shadow-sm'
                    }`}
                  >
                    {/* Item Header */}
                    <div className="flex items-center justify-between gap-3 p-3.5">
                      <button
                        type="button"
                        aria-expanded={!isCollapsed}
                        onClick={() => toggleItem(item.itemKey)}
                        className="flex-1 flex items-center justify-between gap-2.5 min-w-0 text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-500 rounded-lg"
                      >
                        <div className="flex items-center gap-2.5 min-w-0">
                          <span className="flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-slate-800 text-[11px] font-mono font-bold text-slate-300">
                            {item.index + 1}
                          </span>
                          <div className="min-w-0">
                            <div className="flex items-center gap-2">
                              <span className="text-xs font-semibold text-white truncate">
                                {itemTitle}
                              </span>
                              {itemSubtitle && (
                                <span className="font-mono text-[11px] text-slate-400 hidden sm:inline">
                                  ({itemSubtitle})
                                </span>
                              )}
                            </div>
                            <span className="font-mono text-[11px] text-slate-400 block truncate">
                              {item.itemKey}
                            </span>
                          </div>
                        </div>
                        <span className="text-slate-400 hover:text-white p-1 shrink-0">
                          {isCollapsed ? (
                            <ChevronDown className="h-4 w-4" />
                          ) : (
                            <ChevronUp className="h-4 w-4" />
                          )}
                        </span>
                      </button>

                      {enabledField && typeof enabledVal === 'boolean' && (
                        <button
                          type="button"
                          role="switch"
                          aria-checked={enabledVal}
                          aria-label={`Bật/tắt ${itemTitle}`}
                          disabled={disabled}
                          onClick={() => onChange(enabledField.key, !enabledVal)}
                          className={`flex items-center gap-1 rounded-full px-2.5 py-1 text-[11px] font-medium focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-500 transition-colors shrink-0 ${
                            enabledVal
                              ? 'bg-emerald-500/10 text-emerald-300 border border-emerald-500/30 hover:bg-emerald-500/20'
                              : 'bg-slate-800 text-slate-300 border border-slate-700 hover:bg-slate-700'
                          }`}
                        >
                          {enabledVal ? (
                            <>
                              <CheckCircle2 className="h-3 w-3 text-emerald-400" />
                              <span>Bật</span>
                            </>
                          ) : (
                            <>
                              <XCircle className="h-3 w-3 text-slate-400" />
                              <span>Tắt</span>
                            </>
                          )}
                        </button>
                      )}
                    </div>

                    {/* Item Body (Fields) */}
                    {!isCollapsed && (
                      <div className="border-t border-slate-800/80 p-4 pt-3">
                        <div className="grid grid-cols-1 gap-3.5 xl:grid-cols-2">
                          {item.fields.map(renderField)}
                        </div>
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          </section>
        );
      })}
    </div>
  );
};
