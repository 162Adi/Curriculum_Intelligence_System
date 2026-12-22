import React, { useEffect, useState } from 'react';
import { useCurriculumStore } from '../../stores/curriculumStore';
import { api } from '../../services/api';

export const AgentFindings: React.FC<{ title: string; agent: string }> = ({ title, agent }) => {
  const { currentCurriculum } = useCurriculumStore();
  const [result, setResult] = useState<any>(null);
  const [evidence, setEvidence] = useState<Record<string, any>>({});
  const [message, setMessage] = useState('');
  useEffect(() => {
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout>;
    setResult(null); setEvidence({});
    if (!currentCurriculum) { setMessage('Select a curriculum to view its analysis.'); return; }
    const refresh = async () => {
      try {
        const history = await api.getAnalysisHistory(currentCurriculum.id);
        if (cancelled) return;
        if (!history.length) { setMessage('Run curriculum analysis to generate evidence-backed findings.'); return; }
        const run = history[0];
        const results = await api.getAnalysisResults(run.execution_id || run.id);
        if (cancelled) return;
        setResult(results.agent_outputs?.[agent] || null);
        setEvidence(results.evidence || {});
        setMessage(run.status === 'FAILED' ? `Analysis failed: ${run.error_message || 'See the control room.'}`
          : run.status === 'RUNNING' ? 'Analysis is running. Findings shown so far are provisional.' : 'Findings from the latest completed analysis.');
        if (run.status === 'RUNNING') timer = setTimeout(refresh, 3000);
      } catch (e: any) { if (!cancelled) setMessage(e.message); }
    };
    refresh();
    return () => { cancelled = true; clearTimeout(timer); };
  }, [currentCurriculum?.id, agent]);
  return <div className="space-y-5">
    <h1 className="text-xl font-bold text-white">{title}</h1>
    <p className="text-sm text-slate-400">{message}</p>
    {result && <>
      <p className="text-slate-200">{result.summary}</p>
      {!!result.limitations?.length && <div className="p-4 border border-amber-800 rounded-lg text-sm text-amber-200">
        <p className="font-semibold mb-2">Evidence limitations</p>
        <ul className="list-disc pl-5">{result.limitations.map((s: string, i: number) => <li key={i}>{s}</li>)}</ul>
      </div>}
      {!result.findings?.length && <p className="text-slate-400">No supported findings were returned. Check the evidence limitations above.</p>}
      <div className="grid md:grid-cols-2 gap-4">{result.findings?.map((finding: any, i: number) => <article key={i} className="p-5 rounded-xl border border-slate-800 bg-slate-900 space-y-3">
        <h2 className="text-white font-semibold">{finding.title}</h2>
        <p className="text-sm text-slate-300">{finding.description}</p>
        <p className="text-xs text-slate-400">Estimated importance: {Math.round(finding.importance * 100)}% · Estimated coverage: {Math.round(finding.coverage * 100)}%</p>
        <div className="h-2 bg-slate-800 rounded-full"><div className="h-2 bg-blue-500 rounded-full" style={{ width: `${finding.coverage * 100}%` }} /></div>
        <p className="text-sm text-blue-300">{finding.recommended_action}</p>
        <details className="text-xs text-slate-400"><summary>Supporting evidence</summary>
          {finding.evidence_ids.map((id: string) => {
            const e = evidence[id];
            const url = e?.url && /^https?:\/\//i.test(e.url) ? e.url : null;
            return <div key={id} className="mt-2 p-2 border border-slate-800 rounded">
              <p>{e?.title || id}</p><p>{e?.source_type} {e?.retrieved_at}</p><p>{e?.provenance}</p>
              {url && <a className="text-blue-400" href={url} target="_blank" rel="noreferrer">Open source</a>}
            </div>;
          })}
        </details>
      </article>)}</div>
    </>}
  </div>;
};
