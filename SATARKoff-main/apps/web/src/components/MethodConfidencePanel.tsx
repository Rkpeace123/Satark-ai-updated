import React from 'react';
import { ValidationMethod } from '../types';

function confColor(c: number): string {
  if (c >= 80) return 'bg-emerald-500';
  if (c >= 50) return 'bg-amber-500';
  return 'bg-rose-500';
}

/**
 * Per-method validation confidence with proof — shows which method ran, the
 * confidence score it produced for THIS answer, and whether it flagged.
 * The overall decision is driven by these scores.
 */
export const MethodConfidencePanel: React.FC<{ methods?: ValidationMethod[]; title?: string }> = ({ methods, title }) => {
  if (!methods || !methods.length) {
    return <p className="text-xs text-slate-400">No validation methods ran for this response yet.</p>;
  }
  const flagged = methods.filter((m) => m.flagged).map((m) => m.name);
  return (
    <div className="space-y-2">
      {title && <p className="text-[11px] font-semibold text-slate-500">{title}</p>}
      {flagged.length > 0 && (
        <p className="text-[11px] text-rose-600 font-semibold">Flagged by: {flagged.join(', ')}</p>
      )}
      {methods.map((m) => {
        const c = Math.round(m.confidence ?? (m.status === 'pass' ? 100 : m.status === 'warn' ? 55 : 10));
        return (
          <div key={m.name} className={`rounded-lg border p-2 ${m.flagged ? 'border-rose-200 bg-rose-50' : 'border-slate-200 bg-white'}`}>
            <div className="flex items-center justify-between">
              <span className="text-xs font-bold text-slate-700">{m.name}</span>
              <span className={`text-[10px] font-bold ${m.flagged ? 'text-rose-600' : c >= 80 ? 'text-emerald-600' : 'text-amber-600'}`}>
                {m.flagged ? `FLAGGED · ${c}%` : `${c}%`}
              </span>
            </div>
            <div className="h-1.5 bg-slate-100 rounded mt-1 overflow-hidden">
              <div className={`h-full ${confColor(c)}`} style={{ width: `${c}%` }} />
            </div>
            {m.method && <p className="text-[10px] text-slate-500 mt-1">{m.method}</p>}
            <p className="text-[10px] text-slate-600 mt-0.5 italic">"{m.reason}"</p>
          </div>
        );
      })}
    </div>
  );
};

export default MethodConfidencePanel;
