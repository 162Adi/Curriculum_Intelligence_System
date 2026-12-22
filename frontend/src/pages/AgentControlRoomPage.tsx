import React, { useEffect, useMemo, useState } from 'react';
import { ReactFlow, Background, Controls, MarkerType, Node, Edge } from '@xyflow/react';
import '@xyflow/react/dist/style.css';
import { Play, Activity, Cpu } from 'lucide-react';
import { useCurriculumStore } from '../stores/curriculumStore';
import { api } from '../services/api';
import { AgentExecution } from '../types';

const definitions = [
  ['plan', 'Coordinator Agent', 0, 150], ['mapping', 'Curriculum Mapping Agent', 260, 150],
  ['industry', 'Industry Skills Agent', 530, 0], ['benchmarking', 'Academic Benchmarking Agent', 530, 150],
  ['prerequisites', 'Prerequisite Analysis Agent', 530, 300], ['gaps', 'Gap Analysis Agent', 820, 150],
  ['recommendations', 'Recommendation Agent', 1090, 150], ['quality', 'Quality Evaluator', 1360, 150],
] as const;
const links = [['plan', 'mapping'], ['mapping', 'industry'], ['mapping', 'benchmarking'],
  ['mapping', 'prerequisites'], ['industry', 'gaps'], ['benchmarking', 'gaps'],
  ['prerequisites', 'gaps'], ['gaps', 'recommendations'], ['recommendations', 'quality'], ['quality', 'recommendations']];
const colors: Record<string, string> = { RUNNING: '#3b82f6', COMPLETED: '#10b981', FAILED: '#f43f5e', WAITING: '#475569' };

export const AgentControlRoomPage: React.FC = () => {
  const { currentCurriculum, activeExecution, setActiveExecution } = useCurriculumStore();
  const [events, setEvents] = useState<any[]>([]);
  const [error, setError] = useState('');
  const [starting, setStarting] = useState(false);
  const [selected, setSelected] = useState<string | null>(null);
  const [historyLoading, setHistoryLoading] = useState(false);
  const running = starting || activeExecution?.status === 'RUNNING';

  useEffect(() => {
    let cancelled = false;
    setActiveExecution(null); setEvents([]); setError('');
    if (!currentCurriculum) return;
    setHistoryLoading(true);
    api.getAnalysisHistory(currentCurriculum.id).then(history => {
      if (!cancelled) setActiveExecution(history[0] || null);
    }).catch(e => { if (!cancelled) setError(e.message); })
      .finally(() => { if (!cancelled) setHistoryLoading(false); });
    return () => { cancelled = true; };
  }, [currentCurriculum?.id, setActiveExecution]);

  const executionId = activeExecution?.execution_id || activeExecution?.id;
  useEffect(() => {
    if (!executionId) return;
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout>;
    const refresh = async () => {
      try {
        const [status, log] = await Promise.all([api.getExecutionStatus(executionId), api.getExecutionEvents(executionId)]);
        if (cancelled) return;
        setActiveExecution(status); setEvents(log); setError(status.error_message || '');
        if (status.status === 'RUNNING') timer = setTimeout(refresh, 1500);
      } catch (e: any) {
        if (!cancelled) { setError(e.message); timer = setTimeout(refresh, 4000); }
      }
    };
    refresh();
    return () => { cancelled = true; clearTimeout(timer); };
  }, [executionId, setActiveExecution]);

  const latest = useMemo(() => {
    const result: Record<string, NonNullable<AgentExecution['agents']>[number]> = {};
    for (const agent of activeExecution?.agents || []) result[agent.agent_name] = agent;
    return result;
  }, [activeExecution]);
  const nodes: Node[] = definitions.map(([id, name, x, y]) => {
    const status = latest[name]?.status || 'WAITING';
    return { id, position: { x, y }, data: { label: `${name}\n${status}` },
      style: { width: 225, background: '#0f172a', color: '#f8fafc', border: `2px solid ${colors[status] || colors.WAITING}`,
        borderRadius: 10, padding: 14, whiteSpace: 'pre-line', fontSize: 12 } };
  });
  const edges: Edge[] = links.map(([source, target], i) => ({ id: `edge-${i}`, source, target,
    animated: running, markerEnd: { type: MarkerType.ArrowClosed }, label: source === 'quality' ? 'Revise if needed' : undefined }));
  const selectedAgent = selected ? latest[selected] : null;
  const start = async () => {
    if (!currentCurriculum) return;
    setStarting(true); setError(''); setEvents([]);
    try { setActiveExecution(await api.startAnalysis(currentCurriculum.id)); }
    catch (e: any) { setError(e.message); }
    finally { setStarting(false); }
  };

  return <div className="space-y-5">
    <div className="flex items-center justify-between gap-4">
      <div>
        <h1 className="text-xl font-bold text-white flex items-center gap-2"><Cpu className="w-5 h-5" />Agent Control Room</h1>
        <p className="text-sm text-slate-400 mt-1">Eight model-powered agents. Three parallel specialists. Automatic evidence gathering and revision.</p>
      </div>
      <button onClick={start} disabled={running || historyLoading || !currentCurriculum}
        className="px-4 py-2 bg-blue-600 rounded-lg text-white disabled:opacity-40 flex items-center gap-2">
        {running ? <Activity className="w-4 h-4 animate-pulse" /> : <Play className="w-4 h-4" />}
        {running ? 'Analysis running' : 'Run analysis'}
      </button>
    </div>
    {!currentCurriculum && <p className="text-amber-300">Select or upload a curriculum to begin.</p>}
    {error && <div role="alert" className="p-3 rounded-lg border border-rose-700 text-rose-300">{error}</div>}
    <div className="text-sm text-slate-300">
      {activeExecution ? `${activeExecution.status} · ${activeExecution.current_stage || 'QUEUED'} · ${executionId}` : 'Ready to analyze the selected curriculum.'}
      {activeExecution?.status === 'COMPLETED' && <p className="text-emerald-400 mt-1">Quality review passed. Recommendations are drafts awaiting faculty review.</p>}
    </div>
    <div className="h-[420px] border border-slate-800 rounded-xl bg-slate-950">
      <ReactFlow nodes={nodes} edges={edges} fitView onNodeClick={(_, node) => {
        setSelected(definitions.find(d => d[0] === node.id)?.[1] || null);
      }}><Background color="#334155" /><Controls /></ReactFlow>
    </div>
    {selected && <div className="p-4 border border-slate-800 rounded-lg space-y-2">
      <h2 className="font-semibold text-white">{selected}</h2>
      <p className="text-sm text-slate-400">{selectedAgent ? `${selectedAgent.status} · ${selectedAgent.model_used || ''} · ${((selectedAgent.duration_ms || 0)/1000).toFixed(1)}s` : 'Waiting to run'}</p>
      {selectedAgent?.output && <><p className="text-sm text-slate-300">{selectedAgent.output.summary || selectedAgent.output.objective}</p>
        <details className="text-sm text-slate-400"><summary>Validated output and evidence references</summary>
          <pre className="overflow-auto max-h-80 text-xs mt-2 whitespace-pre-wrap">{JSON.stringify(selectedAgent.output, null, 2)}</pre>
        </details></>}
    </div>}
    <div className="p-4 border border-slate-800 rounded-xl bg-slate-950">
      <h2 className="font-semibold text-slate-200 mb-3">Execution events</h2>
      <div className="max-h-80 overflow-auto space-y-2 text-xs font-mono" aria-live="polite">
        {!events.length && <p className="text-slate-500">No events yet.</p>}
        {events.map(event => <div key={event.id} className={event.event_type.includes('FAILED') || event.event_type === 'ERROR' ? 'text-rose-400' : 'text-slate-300'}>
          {event.timestamp} · {event.agent_name} · {event.message}
        </div>)}
      </div>
    </div>
  </div>;
};
