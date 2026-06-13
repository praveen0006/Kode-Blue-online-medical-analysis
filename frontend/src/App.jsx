import { useState, useEffect, useRef, useCallback } from 'react'
import './App.css'
import { generateSummary, getSystemStatus, fileToBase64, getJobs, getJobById, deleteJob } from './api'

/* ── Helpers ─────────────────────────────────────────────────────── */
const fmt = (v) => (!v || v === 'NOT_FOUND' ? null : v)
const fmtSize = (b) =>
  b < 1024 ? `${b} B` : b < 1048576 ? `${(b / 1024).toFixed(1)} KB` : `${(b / 1048576).toFixed(2)} MB`
const getFileIcon = (name) => {
  const ext = name.split('.').pop().toLowerCase()
  if (ext === 'pdf') return '📄'
  if (['png','jpg','jpeg','tiff','bmp'].includes(ext)) return '🖼️'
  return '📎'
}
const scoreColor = (s) => {
  if (s >= 0.8) return 'var(--accent-green)'
  if (s >= 0.6) return 'var(--accent-amber)'
  return 'var(--accent-red)'
}
const fmtDate = (iso) => {
  if (!iso || iso === '—') return '—'
  try { return new Date(iso).toLocaleString('en-IN', { dateStyle:'medium', timeStyle:'short' }) }
  catch { return iso }
}

const DOC_TYPES = [
  { value: 'discharge_card',  label: '🏥 Discharge Card' },
  { value: 'admission_notes', label: '📋 Admission Notes' },
  { value: 'progress_notes',  label: '📝 Progress Notes' },
  { value: 'nursing_notes',   label: '🩺 Nursing Notes' },
  { value: 'alternative',     label: '📎 Other / Alternative' },
]

/* ── ScoreRing ───────────────────────────────────────────────────── */
function ScoreRing({ score }) {
  const r = 28, circ = 2 * Math.PI * r
  const color = scoreColor(score)
  return (
    <div className="score-ring-wrap">
      <div className="score-ring">
        <svg viewBox="0 0 64 64">
          <circle className="score-ring-bg" cx="32" cy="32" r={r} />
          <circle className="score-ring-fg" cx="32" cy="32" r={r}
            strokeDasharray={circ} strokeDashoffset={circ * (1 - score)} stroke={color} />
        </svg>
        <div className="score-text" style={{ color }}>{Math.round(score * 100)}%</div>
      </div>
      <div className="score-info">
        <div className="score-label">Confidence Score</div>
        <div className="score-value" style={{ color }}>{score.toFixed(2)}</div>
      </div>
    </div>
  )
}

/* ── AlertCard ───────────────────────────────────────────────────── */
function AlertCard({ item, type }) {
  const sev = (item.severity || 'MEDIUM').toLowerCase()
  const icons = { high: '🚨', medium: '⚠️', low: 'ℹ️' }
  return (
    <div className={`alert-card ${sev}`}>
      <span className="alert-icon">{icons[sev] || '⚠️'}</span>
      <div className="alert-body">
        <div className="alert-rule">{item.rule}</div>
        <div className="alert-msg">{item.message}</div>
        {item.source && <div className="alert-src">Source: {item.source}</div>}
        {type === 'conflict' && item.confidence_impact != null && (
          <div className="alert-src" style={{ color: 'var(--accent-red)' }}>
            Score impact: {item.confidence_impact}
          </div>
        )}
      </div>
    </div>
  )
}

/* ── FieldBlock ──────────────────────────────────────────────────── */
function FieldBlock({ label, value, icon }) {
  const display = fmt(value)
  return (
    <div className="field-block">
      <div className="field-label">{icon && `${icon} `}{label}</div>
      <div className={`field-value${!display ? ' not-found' : ''}`}>
        {display || 'Not found'}
      </div>
    </div>
  )
}

/* ── TokenUsageBar ───────────────────────────────────────────────── */
function TokenUsageBar({ tokens }) {
  if (!tokens) return null
  const total = (tokens.input || 0) + (tokens.output || 0)
  const pct = total > 0 ? ((tokens.input / total) * 100).toFixed(0) : 50
  return (
    <div className="token-bar-wrap">
      <div className="token-bar-label">
        <span>Tokens used</span>
        <span className="mono">{total.toLocaleString()} total</span>
      </div>
      <div className="progress-bar-track" style={{ height: 8 }}>
        <div className="progress-bar-fill" style={{ width:`${pct}%`, animation:'none', background:'var(--grad-brand)' }} />
      </div>
      <div className="token-bar-label">
        <span style={{ color:'var(--accent-blue)' }}>↑ {tokens.input?.toLocaleString()} in</span>
        <span style={{ color:'var(--accent-cyan)' }}>{tokens.output?.toLocaleString()} out ↓</span>
      </div>
    </div>
  )
}

/* ── ProcessingCard ──────────────────────────────────────────────── */
const CLOUD_STEPS = [
  { id:'gate',     label:'Compliance Gate Check' },
  { id:'ingest',   label:'Token Ingestion & Truncation' },
  { id:'prompt',   label:'Schema Injection & Prompt Build' },
  { id:'cloud',    label:'Cloud Model API Call' },
  { id:'validate', label:'Deterministic Validation' },
]
function ProcessingCard({ elapsed, provider }) {
  const activeIdx = Math.min(Math.floor(elapsed / 1.5), CLOUD_STEPS.length - 1)
  const prog = Math.min((elapsed / 10) * 100, 92)
  return (
    <div className="glass-card processing-card fade-in-up">
      <div className="spinner spinner-lg" />
      <div>
        <div className="processing-title">Calling Cloud AI…</div>
        <div className="processing-sub">
          Sending to {provider === 'groq' ? '⚡ Groq (llama-3.3-70b)' : '✨ Gemini 1.5 Pro'} · Target: ≤8s
        </div>
      </div>
      <div className="processing-progress">
        <div className="progress-bar-track">
          <div className="progress-bar-fill" style={{ width:`${prog}%` }} />
        </div>
      </div>
      <div className="processing-steps">
        {CLOUD_STEPS.map((s, i) => (
          <div key={s.id} className={`processing-step${i===activeIdx?' active':i<activeIdx?' done':''}`}>
            <span className="step-icon">{i < activeIdx ? '✓' : i === activeIdx ? '›' : '·'}</span>
            {s.label}
          </div>
        ))}
      </div>
      <div className="mono" style={{ color:'var(--text-muted)', fontSize:'0.75rem' }}>{elapsed}s elapsed</div>
    </div>
  )
}

/* ── ResultView ──────────────────────────────────────────────────── */
function ResultView({ result }) {
  const [tab, setTab] = useState('summary')
  const v        = result.validation || {}
  const meta     = result.meta || {}
  const conflicts = v.conflicts || []
  const warnings  = v.warnings  || []
  const meds      = result.medications || []
  const diags     = result.diagnosis   || []
  const procs     = result.procedures  || []
  const isMock    = meta.compliance_gate === 'mock'
  const providerLabel = meta.provider === 'groq' ? '⚡ Groq' : '✨ Google'

  return (
    <div className="result-panel fade-in-up">
      {/* Meta bar */}
      <div className="meta-bar">
        <div className="meta-item">⚡ <strong>{meta.processing_time_ms?.toLocaleString()} ms</strong></div>
        <span className="meta-sep">·</span>
        <div className="meta-item">🤖 <strong className="mono" style={{fontSize:'0.72rem'}}>{meta.model_used}</strong></div>
        <span className="meta-sep">·</span>
        <div className="meta-item">{providerLabel} <strong>{meta.provider}</strong></div>
        <span className="meta-sep">·</span>
        <div className="meta-item">🔄 <strong>{meta.retry_count} retries</strong></div>
        {isMock && (
          <>
            <span className="meta-sep">·</span>
            <span className="badge badge-amber">⚠ Mock Mode</span>
          </>
        )}
        <div style={{marginLeft:'auto'}}>
          {v.requires_review
            ? <span className="badge badge-red">⚠ Review Required</span>
            : <span className="badge badge-green">✓ Verified</span>}
        </div>
      </div>

      {/* Token usage */}
      {meta.tokens_used && !isMock && (
        <div className="glass-card" style={{ padding:'16px 20px' }}>
          <TokenUsageBar tokens={meta.tokens_used} />
        </div>
      )}

      {/* Score + alerts */}
      <div className="glass-card" style={{ padding:'24px 28px' }}>
        <div style={{ display:'flex', alignItems:'center', justifyContent:'space-between', flexWrap:'wrap', gap:16, marginBottom: conflicts.length||warnings.length ? 24 : 0 }}>
          <ScoreRing score={v.confidence_score ?? 0} />
          <div style={{ display:'flex', gap:10, flexWrap:'wrap' }}>
            {conflicts.length > 0 && <span className="badge badge-red">🚨 {conflicts.length} Conflict{conflicts.length>1?'s':''}</span>}
            {warnings.length  > 0 && <span className="badge badge-amber">⚠️ {warnings.length} Warning{warnings.length>1?'s':''}</span>}
            {conflicts.length===0 && warnings.length===0 && <span className="badge badge-green">✓ No Issues</span>}
          </div>
        </div>
        {(conflicts.length > 0 || warnings.length > 0) && (
          <div style={{ display:'flex', flexDirection:'column', gap:8 }}>
            {conflicts.map((c,i) => <AlertCard key={i} item={c} type="conflict" />)}
            {warnings.map((w,i)  => <AlertCard key={i} item={w} type="warning" />)}
          </div>
        )}
      </div>

      {/* Tabs */}
      <div className="tab-nav">
        {['summary','medications','clinical','meta','raw'].map(t => (
          <button key={t} className={`tab-btn${tab===t?' active':''}`} onClick={() => setTab(t)}>
            {t==='summary'     && '📋 Summary'}
            {t==='medications' && '💊 Medications'}
            {t==='clinical'    && '🔬 Clinical'}
            {t==='meta'        && '⚙ Meta'}
            {t==='raw'         && '{ } JSON'}
          </button>
        ))}
      </div>

      {/* Summary tab */}
      {tab === 'summary' && (
        <div className="glass-card summary-card fade-in-up">
          <div className="summary-header">
            <div className="summary-header-left">
              <div className="patient-name">{fmt(result.patient_name) || 'Unknown Patient'}</div>
              <div className="patient-meta">
                {fmt(result.patient_id)    && <div className="patient-meta-item">🪪 ID: <strong>{result.patient_id}</strong></div>}
                {fmt(result.doctor_name)   && <div className="patient-meta-item">👨‍⚕️ <strong>{result.doctor_name}</strong></div>}
                {fmt(result.hospital_name) && <div className="patient-meta-item">🏥 <strong>{result.hospital_name}</strong></div>}
              </div>
            </div>
            <div style={{ display:'flex', flexDirection:'column', gap:6, alignItems:'flex-end' }}>
              {fmt(result.admission_date) && <span className="badge badge-blue">Admitted: {result.admission_date}</span>}
              {fmt(result.discharge_date) && <span className="badge badge-purple">Discharged: {result.discharge_date}</span>}
            </div>
          </div>
          <div className="summary-fields">
            <FieldBlock label="Discharge Condition" value={result.discharge_condition}    icon="🩺" />
            <FieldBlock label="Follow-Up"            value={result.follow_up_instructions} icon="📅" />
          </div>
          {diags.length > 0 && (
            <div style={{ marginBottom:20 }}>
              <div className="section-label">Diagnoses</div>
              <div className="tag-list">{diags.map((d,i) => <span key={i} className="tag">{d}</span>)}</div>
            </div>
          )}
          {fmt(result.generated_discharge_summary) && (
            <>
              <div className="section-label">Discharge Narrative</div>
              <div className="narrative-box">{result.generated_discharge_summary}</div>
            </>
          )}
        </div>
      )}

      {/* Medications tab */}
      {tab === 'medications' && (
        <div className="glass-card fade-in-up" style={{ padding:28, overflowX:'auto' }}>
          <div className="section-label" style={{marginBottom:16}}>Active Medications ({meds.length})</div>
          {meds.length === 0 ? (
            <div style={{textAlign:'center', padding:'32px 0'}}>
              <div style={{fontSize:'2rem', marginBottom:12}}>💊</div>
              <div style={{color:'var(--text-secondary)', fontWeight:600}}>No Medications Found</div>
            </div>
          ) : (
            <table className="med-table">
              <thead><tr><th>Medication</th><th>Dosage</th><th>Frequency</th><th>Duration</th></tr></thead>
              <tbody>
                {meds.map((m,i) => {
                  const stopped = ['suspended','discontinued','stopped','halted'].some(w => (m.duration||'').toLowerCase().includes(w))
                  return (
                    <tr key={i}>
                      <td><span className="med-name">{m.medicine_name}</span></td>
                      <td><span className="med-dosage-badge">{m.dosage}</span></td>
                      <td>{m.frequency}</td>
                      <td>{stopped ? <span className="med-stop-badge">⛔ {m.duration}</span> : m.duration}</td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          )}
        </div>
      )}

      {/* Clinical tab */}
      {tab === 'clinical' && (
        <div className="glass-card fade-in-up" style={{ padding:28 }}>
          <div style={{ display:'flex', flexDirection:'column', gap:24 }}>
            {fmt(result.lab_summary)       && <div><div className="section-label">🧪 Lab Summary</div><div className="narrative-box">{result.lab_summary}</div></div>}
            {fmt(result.treatment_summary) && <div><div className="section-label">💉 Treatment Summary</div><div className="narrative-box">{result.treatment_summary}</div></div>}
            {fmt(result.hospital_course)   && <div><div className="section-label">🏥 Hospital Course</div><div className="narrative-box">{result.hospital_course}</div></div>}
            {procs.length > 0 && (
              <div>
                <div className="section-label">⚕️ Procedures</div>
                <div className="tag-list">{procs.map((p,i) => <span key={i} className="tag">{p}</span>)}</div>
              </div>
            )}
            {!fmt(result.lab_summary) && !fmt(result.treatment_summary) && !fmt(result.hospital_course) && procs.length===0 && (
              <div style={{color:'var(--text-muted)',textAlign:'center',padding:'32px 0'}}>No clinical detail extracted</div>
            )}
          </div>
        </div>
      )}

      {/* Meta tab */}
      {tab === 'meta' && (
        <div className="glass-card fade-in-up" style={{ padding:28 }}>
          <div className="section-label" style={{marginBottom:16}}>Job Metadata</div>
          <div className="summary-fields">
            <FieldBlock label="Job ID"     value={meta.job_id}                     icon="🔖" />
            <FieldBlock label="Provider"   value={meta.provider}                   icon="☁️" />
            <FieldBlock label="Model"      value={meta.model_used}                 icon="🤖" />
            <FieldBlock label="Processing" value={`${meta.processing_time_ms} ms`} icon="⚡" />
            <FieldBlock label="Retries"    value={String(meta.retry_count)}        icon="🔄" />
            <FieldBlock label="Compliance" value={meta.compliance_gate}            icon="🔒" />
          </div>
          {meta.tokens_used && (
            <div style={{ marginTop:8 }}>
              <div className="section-label">Token Breakdown</div>
              <TokenUsageBar tokens={meta.tokens_used} />
            </div>
          )}
        </div>
      )}

      {/* Raw JSON tab */}
      {tab === 'raw' && (
        <div className="glass-card fade-in-up" style={{ padding:28 }}>
          <div style={{ display:'flex', justifyContent:'space-between', alignItems:'center', marginBottom:12 }}>
            <div className="section-label">Raw JSON Response</div>
            <button className="btn btn-ghost" style={{ padding:'6px 12px', fontSize:'0.75rem' }}
              onClick={() => navigator.clipboard.writeText(JSON.stringify(result,null,2))}>
              📋 Copy
            </button>
          </div>
          <pre className="scroll-box mono" style={{
            background:'var(--bg-surface)', border:'1px solid var(--border-subtle)',
            borderRadius:'var(--radius-md)', padding:'16px', fontSize:'0.74rem',
            color:'var(--text-secondary)', overflowX:'auto', whiteSpace:'pre-wrap', wordBreak:'break-word',
          }}>
            {JSON.stringify(result,null,2)}
          </pre>
        </div>
      )}
    </div>
  )
}

/* ── StatusWidget ────────────────────────────────────────────────── */
function StatusWidget({ status }) {
  if (!status) return null
  const cb = status.circuit_breaker || {}
  const cbState = (cb.state || 'CLOSED').toLowerCase()
  return (
    <div style={{ display:'flex', alignItems:'center', gap:10, flexWrap:'wrap' }}>
      <div className="header-pill">
        <div className={`pulse-dot ${status.compliance_gate==='signed' ? 'pulse-dot-green' : 'pulse-dot-amber'}`} />
        {status.compliance_gate==='signed' ? 'Compliance Signed' : 'Mock Mode'}
      </div>
      <div className="header-pill">
        <div className={`pulse-dot ${cbState==='closed' ? 'pulse-dot-green' : cbState==='open' ? 'pulse-dot-red' : 'pulse-dot-amber'}`} />
        CB: {cb.state || '—'}
      </div>
      <div className="header-pill">☁️ {(status.target_provider||'').toUpperCase()}</div>
    </div>
  )
}

/* ── HistoryPanel ────────────────────────────────────────────────── */
function HistoryPanel({ onLoad }) {
  const [jobs, setJobs]           = useState([])
  const [total, setTotal]         = useState(0)
  const [loading, setLoading]     = useState(true)
  const [deleting, setDeleting]   = useState(null)
  const [loadingId, setLoadingId] = useState(null)

  const fetchJobs = useCallback(async () => {
    setLoading(true)
    const data = await getJobs(50)
    setJobs(data.jobs || [])
    setTotal(data.total || 0)
    setLoading(false)
  }, [])

  useEffect(() => { fetchJobs() }, [fetchJobs])

  const handleLoad = async (jobId) => {
    setLoadingId(jobId)
    try { onLoad(await getJobById(jobId)) }
    catch (e) { alert(`Failed to load job: ${e.message}`) }
    finally { setLoadingId(null) }
  }

  const handleDelete = async (e, jobId) => {
    e.stopPropagation()
    if (!confirm(`Delete job ${jobId}?`)) return
    setDeleting(jobId)
    try {
      await deleteJob(jobId)
      setJobs(prev => prev.filter(j => j.job_id !== jobId))
      setTotal(prev => prev - 1)
    } catch (err) { alert(`Delete failed: ${err.message}`) }
    finally { setDeleting(null) }
  }

  return (
    <div style={{ padding:'0 24px 80px', maxWidth:1280, margin:'0 auto' }}>
      <div style={{ display:'flex', alignItems:'center', justifyContent:'space-between', marginBottom:24 }}>
        <div>
          <h2 style={{ margin:0, fontSize:'1.4rem' }}>Saved Summaries</h2>
          <p style={{ margin:'4px 0 0', fontSize:'0.82rem' }}>
            {total} job{total!==1?'s':''} stored locally ·{' '}
            <span className="mono" style={{fontSize:'0.75rem',color:'var(--text-muted)'}}>jobs/*.json</span>
          </p>
        </div>
        <button className="btn btn-ghost" onClick={fetchJobs} style={{gap:6}}>
          {loading ? <div className="spinner" /> : '↻'} Refresh
        </button>
      </div>

      {loading && (
        <div className="glass-card empty-state">
          <div className="spinner spinner-lg" />
          <div className="empty-title">Loading saved jobs…</div>
        </div>
      )}

      {!loading && jobs.length === 0 && (
        <div className="glass-card empty-state fade-in-up">
          <div className="empty-icon">🗂️</div>
          <div className="empty-title">No Saved Jobs Yet</div>
          <div className="empty-desc">Generate a discharge summary and it will automatically be saved here.</div>
        </div>
      )}

      {!loading && jobs.length > 0 && (
        <div style={{ display:'flex', flexDirection:'column', gap:12 }}>
          {jobs.map((job, i) => {
            const score = job.confidence_score ?? 0
            const scoreCol = scoreColor(score)
            const isLoadingThis  = loadingId === job.job_id
            const isDeletingThis = deleting  === job.job_id
            return (
              <div key={job.job_id} className="glass-card fade-in-up"
                style={{ padding:'18px 22px', cursor:'pointer', animationDelay:`${i*0.04}s`, opacity:isDeletingThis?0.4:1, transition:'opacity 0.2s' }}
                onClick={() => !isLoadingThis && !isDeletingThis && handleLoad(job.job_id)}
              >
                <div style={{ display:'flex', alignItems:'flex-start', gap:16, flexWrap:'wrap' }}>
                  <div style={{ width:48, height:48, borderRadius:'50%', flexShrink:0, border:`2.5px solid ${scoreCol}`,
                    display:'flex', alignItems:'center', justifyContent:'center', fontSize:'0.78rem',
                    fontWeight:800, color:scoreCol, fontFamily:'var(--font-mono)', background:'var(--bg-elevated)' }}>
                    {Math.round(score*100)}%
                  </div>
                  <div style={{ flex:1, minWidth:0 }}>
                    <div style={{ display:'flex', alignItems:'center', gap:10, flexWrap:'wrap', marginBottom:6 }}>
                      <span style={{ fontWeight:700, fontSize:'1rem', color:'var(--text-primary)' }}>
                        {job.patient_name && job.patient_name !== 'MOCK_PATIENT' ? job.patient_name : 'Unknown Patient'}
                      </span>
                      {job.patient_id && job.patient_id !== '—' && <span className="badge badge-blue">🪪 {job.patient_id}</span>}
                      {job.requires_review ? <span className="badge badge-red">⚠ Review</span> : <span className="badge badge-green">✓ OK</span>}
                      {job.conflicts_count > 0 && <span className="badge badge-amber">🚨 {job.conflicts_count} conflict{job.conflicts_count>1?'s':''}</span>}
                    </div>
                    {job.diagnosis?.length > 0 && (
                      <div className="tag-list" style={{ marginBottom:8 }}>
                        {job.diagnosis.slice(0,3).map((d,di) => <span key={di} className="tag" style={{fontSize:'0.73rem'}}>{d}</span>)}
                        {job.diagnosis.length > 3 && <span className="tag" style={{fontSize:'0.73rem',color:'var(--text-muted)'}}>+{job.diagnosis.length-3} more</span>}
                      </div>
                    )}
                    <div style={{ display:'flex', gap:16, flexWrap:'wrap', fontSize:'0.75rem', color:'var(--text-muted)' }}>
                      <span>☁️ {job.provider} · <span className="mono">{job.model_used}</span></span>
                      <span>⚡ {job.processing_time_ms?.toLocaleString()} ms</span>
                      <span>🕒 {fmtDate(job.saved_at)}</span>
                      <span className="mono" style={{fontSize:'0.68rem'}}>#{job.job_id}</span>
                    </div>
                  </div>
                  <div style={{ display:'flex', gap:8, flexShrink:0 }}>
                    <button className="btn btn-ghost" style={{ padding:'7px 14px', fontSize:'0.78rem' }}
                      onClick={(e) => { e.stopPropagation(); handleLoad(job.job_id) }} disabled={isLoadingThis}>
                      {isLoadingThis ? <div className="spinner" /> : '↗ View'}
                    </button>
                    <button className="btn" style={{ padding:'7px 10px', fontSize:'0.78rem', background:'transparent', color:'var(--accent-red)', border:'1px solid rgba(248,113,113,0.25)' }}
                      onClick={(e) => handleDelete(e, job.job_id)} disabled={isDeletingThis} aria-label="Delete">
                      {isDeletingThis ? <div className="spinner" /> : '🗑'}
                    </button>
                  </div>
                </div>
              </div>
            )
          })}
        </div>
      )}
    </div>
  )
}

/* ── App ─────────────────────────────────────────────────────────── */
export default function App() {
  const [page, setPage]                 = useState('generate')
  const [fileEntries, setFileEntries]   = useState([])
  const [provider, setProvider]         = useState('groq')
  const [dragOver, setDragOver]         = useState(false)
  const [state, setState]               = useState('idle')
  const [result, setResult]             = useState(null)
  const [error, setError]               = useState('')
  const [elapsed, setElapsed]           = useState(0)
  const [sysStatus, setSysStatus]       = useState(null)
  const [historyTotal, setHistoryTotal] = useState(0)
  const timerRef    = useRef(null)
  const fileInputRef = useRef(null)

  useEffect(() => {
    const poll = async () => { const s = await getSystemStatus(); setSysStatus(s) }
    poll()
    const id = setInterval(poll, 8000)
    getJobs(1000).then(d => setHistoryTotal(d.total || 0))
    return () => clearInterval(id)
  }, [])

  useEffect(() => {
    if (state === 'processing') {
      setElapsed(0)
      timerRef.current = setInterval(() => setElapsed(e => e + 1), 1000)
    } else {
      clearInterval(timerRef.current)
    }
    return () => clearInterval(timerRef.current)
  }, [state])

  const handleDrop = (e) => {
    e.preventDefault(); setDragOver(false)
    const dropped = Array.from(e.dataTransfer.files).filter(f => /\.(pdf|png|jpg|jpeg|tiff|tif|bmp|txt)$/i.test(f.name))
    if (dropped.length) setFileEntries(prev => [...prev, ...dropped.map(f => ({ file:f, docType:'discharge_card' }))])
  }
  const handleFileInput = (e) => {
    setFileEntries(prev => [...prev, ...Array.from(e.target.files).map(f => ({ file:f, docType:'discharge_card' }))])
    e.target.value = ''
  }
  const removeFile    = (idx) => setFileEntries(prev => prev.filter((_,i) => i!==idx))
  const updateDocType = (idx, docType) => setFileEntries(prev => prev.map((e,i) => i===idx ? {...e, docType} : e))

  const handleSubmit = async () => {
    if (!fileEntries.length) return
    setState('processing'); setError(''); setResult(null)
    try {
      const documents = await Promise.all(fileEntries.map(async ({ file, docType }) => {
        const isText = file.type === 'text/plain' || file.name.endsWith('.txt')
        if (isText) return { doc_type:docType, content:await file.text(), mime_type:'text/plain', is_base64:false }
        return { doc_type:docType, content:await fileToBase64(file), mime_type:file.type||'application/octet-stream', is_base64:true }
      }))
      const data = await generateSummary(documents, provider)
      setResult(data); setState('done')
      getJobs(1000).then(d => setHistoryTotal(d.total || 0))
    } catch (err) {
      setError(err.message || 'An unexpected error occurred.')
      setState('error')
    }
  }

  const handleReset = () => {
    setFileEntries([])
    setState('idle')
    setResult(null)
    setError('')
    setElapsed(0)
    if (fileInputRef.current) {
      fileInputRef.current.value = ''
    }
  }
  const handleHistoryLoad = (fullResult) => { setResult(fullResult); setState('done'); setPage('generate') }

  const isGateSigned = sysStatus?.compliance_gate === 'signed'
  const isCBOpen     = sysStatus?.circuit_breaker?.state === 'OPEN'

  return (
    <div className="app-wrapper">

      {/* Header */}
      <header className="header">
        <div className="header-inner">
          <div className="header-brand">
            <div className="header-logo">BLU+</div>
            <div>
              <div className="header-title">Cloud Discharge AI</div>
              <div className="header-subtitle">Groq · Gemini · HIPAA-Compliant</div>
            </div>
          </div>
          <div style={{ display:'flex', alignItems:'center', gap:12 }}>
            <StatusWidget status={sysStatus} />
            <div style={{ display:'flex', gap:4, background:'var(--bg-elevated)', border:'1px solid var(--border-subtle)', borderRadius:'var(--radius-md)', padding:4 }}>
              <button id="nav-generate" onClick={() => setPage('generate')}
                style={{ padding:'5px 14px', borderRadius:8, border:'none', cursor:'pointer', fontFamily:'var(--font-sans)', fontSize:'0.78rem', fontWeight:600, transition:'all var(--transition-fast)',
                  background:page==='generate'?'var(--bg-glass)':'transparent', color:page==='generate'?'var(--text-primary)':'var(--text-muted)' }}>
                ✨ Generate
              </button>
              <button id="nav-history" onClick={() => setPage('history')}
                style={{ padding:'5px 14px', borderRadius:8, border:'none', cursor:'pointer', fontFamily:'var(--font-sans)', fontSize:'0.78rem', fontWeight:600, transition:'all var(--transition-fast)',
                  display:'flex', alignItems:'center', gap:6,
                  background:page==='history'?'var(--bg-glass)':'transparent', color:page==='history'?'var(--text-primary)':'var(--text-muted)' }}>
                🗂 History
                {historyTotal > 0 && (
                  <span style={{ background:'var(--accent-blue)', color:'#fff', borderRadius:'100px', padding:'1px 6px', fontSize:'0.65rem', fontWeight:700 }}>
                    {historyTotal}
                  </span>
                )}
              </button>
            </div>
          </div>
        </div>
      </header>

      {/* Generate page */}
      {page === 'generate' && (
        <div>
          {/* Hero */}
          <section className="hero">
            <div className="hero-eyebrow fade-in-up"><span>☁️</span> Cloud-Accelerated · HIPAA/DPDP Gated · ≤8s Latency</div>
            <h1 className="hero-title fade-in-up fade-in-up-delay-1">Discharge Summary AI<br />Powered by Cloud LLMs</h1>
            <p className="hero-desc fade-in-up fade-in-up-delay-2">
              Upload hospital documents and receive a structured, validated discharge summary generated by Groq or Gemini — in seconds.
            </p>
            <div className="hero-stats fade-in-up fade-in-up-delay-3">
              {[['≤ 8s','Target Latency'],['< 5%','Local CPU Usage'],['2 LLMs','Provider Options'],['100%','HIPAA Gated']].map(([val,label]) => (
                <div key={label} className="hero-stat">
                  <div className="hero-stat-val">{val}</div>
                  <div className="hero-stat-label">{label}</div>
                </div>
              ))}
            </div>
          </section>

          {/* Main grid */}
          <main className="main-grid">

            {/* LEFT: upload */}
            <aside>
              <div className="glass-card upload-panel fade-in-up fade-in-up-delay-1">

                <div className={`compliance-banner${!isGateSigned?' unsigned':''}`}>
                  {isGateSigned
                    ? <><span>🔒</span> Compliance gate signed — live cloud mode active</>
                    : <><span>⚠️</span> Compliance gate unsigned — running in Mock Mode</>}
                </div>

                <div className="upload-panel-title">
                  <div className="upload-panel-icon">📂</div>
                  <div>
                    <h3 style={{ margin:0 }}>Document Upload</h3>
                    <p style={{ fontSize:'0.75rem', margin:0 }}>PDF, PNG, JPG, TXT supported</p>
                  </div>
                </div>

                <label id="drop-zone" htmlFor="file-input" className={`drop-zone${dragOver?' drag-over':''}`}
                  onDragOver={(e) => { e.preventDefault(); setDragOver(true) }}
                  onDragEnter={(e) => { e.preventDefault(); setDragOver(true) }}
                  onDragLeave={() => setDragOver(false)}
                  onDrop={handleDrop}
                  style={{ display: 'block' }}>
                  <span className="drop-zone-icon">📋</span>
                  <div className="drop-zone-text">Drag &amp; drop files here</div>
                  <div className="drop-zone-hint">or click to browse — PDF, PNG, JPG, TXT</div>
                </label>
                <input id="file-input" ref={fileInputRef} type="file" multiple
                  accept=".pdf,.png,.jpg,.jpeg,.tiff,.tif,.bmp,.txt" onChange={handleFileInput}
                  style={{
                    position: 'absolute',
                    width: '0.1px',
                    height: '0.1px',
                    opacity: 0,
                    overflow: 'hidden',
                    zIndex: -1
                  }} />

                {fileEntries.length > 0 && (
                  <div className="file-list">
                    {fileEntries.map(({ file, docType }, i) => (
                      <div key={i}>
                        <div className="file-item">
                          <span className="file-icon">{getFileIcon(file.name)}</span>
                          <div className="file-info">
                            <div className="file-name" title={file.name}>{file.name}</div>
                            <div className="file-size">{fmtSize(file.size)}</div>
                          </div>
                          <button id={`remove-file-${i}`} className="file-remove"
                            onClick={() => removeFile(i)} aria-label="Remove file">✕</button>
                        </div>
                        <select className="doc-type-select" value={docType}
                          onChange={(e) => updateDocType(i, e.target.value)}>
                          {DOC_TYPES.map(dt => <option key={dt.value} value={dt.value}>{dt.label}</option>)}
                        </select>
                      </div>
                    ))}
                  </div>
                )}

                <div className="form-group">
                  <label className="form-label">☁️ Cloud Provider</label>
                  <div className="provider-toggle">
                    <button id="provider-groq" className={`provider-btn${provider==='groq'?' active':''}`} onClick={() => setProvider('groq')}>⚡ Groq</button>
                    <button id="provider-google" className={`provider-btn${provider==='google'?' active':''}`} onClick={() => setProvider('google')}>✨ Gemini</button>
                  </div>
                </div>

                {isCBOpen && (
                  <div className="cb-strip open" style={{ marginTop:16 }}>
                    <span>🔴</span> Circuit Breaker OPEN — cloud provider temporarily blocked. Wait 30s.
                  </div>
                )}

                <div className="submit-btn-wrap">
                  {(state === 'idle' || state === 'error') && (
                    <button id="generate-btn" className="btn btn-primary" onClick={handleSubmit}
                      disabled={fileEntries.length===0 || isCBOpen}>
                      {fileEntries.length===0 ? '📋 Add documents to begin'
                        : isCBOpen ? '🔴 Circuit Breaker Open'
                        : `✨ Generate Summary (${fileEntries.length} file${fileEntries.length>1?'s':''})`}
                    </button>
                  )}
                  {state === 'processing' && (
                    <button className="btn btn-ghost" disabled><div className="spinner" /> Processing…</button>
                  )}
                  {state === 'done' && (
                    <button id="reset-btn" className="btn btn-ghost" onClick={handleReset}>↺ New Analysis</button>
                  )}
                </div>

                {state === 'error' && error && (
                  <div className="alert-card high" style={{ marginTop:16 }}>
                    <span className="alert-icon">🚨</span>
                    <div className="alert-body"><div className="alert-rule">Error</div><div className="alert-msg">{error}</div></div>
                  </div>
                )}
              </div>
            </aside>

            {/* RIGHT: result */}
            <section>
              {state === 'idle' && (
                <div className="glass-card empty-state fade-in-up">
                  <div className="empty-icon">☁️</div>
                  <div className="empty-title">Ready to Analyse</div>
                  <div className="empty-desc">Upload clinical documents on the left, choose a cloud provider, and click Generate Summary.</div>
                </div>
              )}
              {state === 'processing' && <ProcessingCard elapsed={elapsed} provider={provider} />}
              {state === 'done' && result && <ResultView result={result} />}
              {state === 'error' && (
                <div className="glass-card empty-state fade-in-up">
                  <div className="empty-icon">❌</div>
                  <div className="empty-title">Processing Failed</div>
                  <div className="empty-desc">{error}</div>
                  <button className="btn btn-ghost" onClick={handleReset}>↺ Try Again</button>
                </div>
              )}
            </section>

          </main>
        </div>
      )}

      {/* History page */}
      {page === 'history' && (
        <div style={{ marginTop:8 }}>
          <HistoryPanel onLoad={handleHistoryLoad} />
        </div>
      )}

    </div>
  )
}
