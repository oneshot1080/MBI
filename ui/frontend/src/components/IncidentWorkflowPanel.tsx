import React, { useEffect, useState } from 'react';
import { api } from '../api';
import { IncidentReviewItem } from '../types';

type Queue = { items: IncidentReviewItem[]; total: number; next_cursor: number | null };
type Operation = { operation_id: string; kind: string; reason: string; created_at: string; undone_at: string | null };

export function IncidentWorkflowPanel({ profile, onChanged }: { profile: string; onChanged: () => void }) {
  const [queue, setQueue] = useState<Queue>({ items: [], total: 0, next_cursor: null });
  const [operations, setOperations] = useState<Operation[]>([]);
  const [reason, setReason] = useState('');
  const [filter, setFilter] = useState('');
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState(false);
  const [undo, setUndo] = useState<Operation | null>(null);
  const load = async (cursor = 0) => {
    try {
      const data = await api.incidentWorkflow<Queue>(profile, `review?cursor=${cursor}&reason=${filter}`);
      setQueue(data);
      const history = await api.incidentWorkflow<{ operations: Operation[] }>(profile, 'operations');
      setOperations(history.operations); setError('');
    } catch (e) { setError(e instanceof Error ? e.message : String(e)); }
  };
  useEffect(() => { void load(); }, [profile, filter]);
  const act = async (suffix: string, payload: unknown) => {
    setBusy(true); setMessage('');
    try {
      await api.incidentWorkflow(profile, suffix, payload);
      setUndo(null); await load(); onChanged();
    } catch (e) { setError(e instanceof Error ? e.message : String(e)); }
    finally { setBusy(false); }
  };
  return <details className="rounded-xl border border-slate-700 bg-slate-900 p-4 space-y-3">
    <summary className="cursor-pointer font-semibold text-slate-200">Cần rà soát ({queue.total}) · Lịch sử thao tác · Backup</summary>
    {error && <p role="alert" className="text-amber-300 text-sm">{error}</p>}
    {message && <p role="status" className="text-emerald-300 text-sm break-all">{message}</p>}
    <div className="flex flex-wrap gap-3 text-sm text-slate-200">
      <label>Lý do lọc <select value={filter} onChange={e => setFilter(e.target.value)} className="bg-slate-800 rounded p-2 ml-2">
        <option value="">Tất cả</option><option value="uncertain">Mơ hồ</option><option value="multiple_candidates">Nhiều candidate</option>
        <option value="missing_identity">Thiếu identity</option><option value="unknown_fact">Fact chưa rõ</option><option value="invalid_audit">Audit lỗi</option>
      </select></label>
      <label>Lý do xác nhận <input value={reason} onChange={e => setReason(e.target.value)} className="bg-slate-800 rounded p-2 ml-2" /></label>
      <button disabled={busy} onClick={() => void load()} className="rounded border border-slate-600 px-3">Tải lại</button>
      <button disabled={busy} className="rounded border border-slate-600 px-3" onClick={async () => {
        setBusy(true); try {
          const result = await api.incidentWorkflow<{ path: string; restore_verified: boolean }>(profile, 'backup', {});
          setMessage(`Backup đã kiểm tra restore: ${result.path}`);
        } catch (e) { setError(e instanceof Error ? e.message : String(e)); } finally { setBusy(false); }
      }}>Backup state</button>
    </div>
    <p className="text-xs text-slate-400">Xác nhận chỉ thay đổi registry, không gửi tin. Actor “local” dùng truy vết phiên, không phải tài khoản đăng nhập.</p>
    {queue.items.map(item => <div key={item.message_id} className="border border-slate-700 rounded p-3 text-sm text-slate-200 space-y-2">
      <p>#{item.message_id} · {item.decision} · {item.reasons.join(', ')}</p>
      <p>{item.audit.canonical_summary || 'Không có tóm tắt'}</p>
      {item.audit.canonical_url && <a href={item.audit.canonical_url} target="_blank" rel="noopener noreferrer" className="text-sky-300 underline">Xem nguồn</a>}
      <div className="flex flex-wrap gap-2">
        {(['ignore', 'create'] as const).map(action => <button key={action} className="border border-slate-600 rounded px-3 py-1" disabled={busy || !reason.trim() || item.reasons.includes('invalid_audit')} onClick={() => void act(`review/${item.message_id}`, { action, reason, version: item.version })}>{action === 'ignore' ? 'Bỏ qua review' : 'Xác nhận tạo incident'}</button>)}
        {(item.audit.candidate_ids || []).map(id => <button key={id} disabled={busy || !reason.trim()} className="border border-sky-700 rounded px-3 py-1" onClick={() => void act(`review/${item.message_id}`, { action: 'link', reason, version: item.version, incident_id: id })}>Xác nhận liên kết {id}</button>)}
      </div>
    </div>)}
    {queue.next_cursor && <button disabled={busy} onClick={() => void load(queue.next_cursor!)} className="text-sky-300 underline">Trang review tiếp</button>}
    <h3 className="font-semibold text-slate-200">Thao tác gần đây</h3>
    {operations.map(op => <div key={op.operation_id} className="text-sm text-slate-300 flex flex-wrap gap-3">
      <span>{op.kind} · {op.reason} · {op.created_at}</span>
      {op.undone_at ? <span>Đã hoàn tác</span> : <button disabled={busy} onClick={() => setUndo(op)} className="text-sky-300 underline">Xem xác nhận hoàn tác</button>}
    </div>)}
    {undo && <div role="alert" className="border border-amber-700 p-3 rounded text-sm text-amber-200 space-y-2">
      <p>Hoàn tác {undo.kind}: {undo.reason}. Sẽ khôi phục các row bị tác động; nếu có cập nhật mới, hệ thống từ chối.</p>
      <button disabled={busy} className="border rounded p-2 mr-2" onClick={() => void act(`operations/${undo.operation_id}/undo`, {})}>Xác nhận hoàn tác</button>
      <button onClick={() => setUndo(null)}>Hủy</button>
    </div>}
  </details>;
}
