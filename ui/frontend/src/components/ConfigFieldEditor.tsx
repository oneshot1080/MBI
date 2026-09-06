import React from 'react';
import { ConfigFormSchema, ConfigParameter } from '../types';

interface ConfigFieldEditorProps {
  schema: ConfigFormSchema;
  values: Record<string, unknown>;
  disabled: boolean;
  onChange: (key: string, value: unknown) => void;
}

const inputClass = 'mt-1 w-full rounded-lg border border-slate-800 bg-slate-950 p-2.5 text-xs text-slate-200 outline-none focus:border-sky-500 disabled:opacity-50';

function valueFor(field: ConfigParameter, values: Record<string, unknown>): unknown {
  return Object.prototype.hasOwnProperty.call(values, field.key) ? values[field.key] : field.value;
}

function renderInput(field: ConfigParameter, value: unknown, disabled: boolean, onChange: (value: unknown) => void) {
  if (field.control_type === 'boolean') {
    return <label className="mt-2 flex items-center gap-2 text-xs text-slate-300"><input type="checkbox" checked={Boolean(value)} disabled={disabled} onChange={(event) => onChange(event.target.checked)} /> Bật tùy chọn này</label>;
  }
  if (field.control_type === 'select') {
    return <select value={String(value ?? '')} disabled={disabled} onChange={(event) => onChange(event.target.value)} className={inputClass}>{field.options.map((option) => <option key={option} value={option}>{option}</option>)}</select>;
  }
  if (field.control_type === 'string_list') {
    const lines = Array.isArray(value) ? value.join('\n') : String(value ?? '');
    return <textarea rows={3} value={lines} disabled={disabled} onChange={(event) => onChange(event.target.value.split(/\r?\n/).map((item) => item.trim()).filter(Boolean))} className={inputClass} placeholder="Mỗi dòng một giá trị" />;
  }
  const type = field.control_type === 'integer' || field.control_type === 'number' ? 'number' : field.control_type === 'time' ? 'time' : 'text';
  return <input type={type} step={field.control_type === 'number' ? '0.1' : undefined} value={String(value ?? '')} disabled={disabled} onChange={(event) => onChange(type === 'number' ? (event.target.value === '' ? '' : Number(event.target.value)) : event.target.value)} className={inputClass} />;
}

export const ConfigFieldEditor: React.FC<ConfigFieldEditorProps> = ({ schema, values, disabled, onChange }) => (
  <div className="grid grid-cols-1 gap-4 p-5 xl:grid-cols-2">
    {schema.parameters.map((field) => {
      const value = valueFor(field, values);
      const missing = field.required && (value === '' || value === null || value === undefined || (Array.isArray(value) && value.length === 0));
      return <label key={field.key} className="rounded-lg border border-slate-800 bg-slate-950/40 p-4 text-xs text-slate-300">
        <span className="font-semibold text-slate-200">{field.label} {field.required && <span className="text-rose-300">*</span>}</span>
        <span className="mt-1 block text-[11px] leading-relaxed text-slate-500">{field.description || field.key}</span>
        {renderInput(field, value, disabled, (next) => onChange(field.key, next))}
        {missing && <span className="mt-1 block text-[10px] text-rose-300">Trường này bắt buộc.</span>}
      </label>;
    })}
  </div>
);
