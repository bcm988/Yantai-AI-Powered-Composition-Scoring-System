import { useCallback, useEffect, useMemo, useState, type FormEvent } from 'react'
import { Activity, Archive, ArrowDownToLine, ArrowRight, BookOpen, Check, CheckCircle2, ChevronDown, ChevronRight, CircleHelp, ClipboardList, FileImage, FileText, FolderOpen, LayoutDashboard, LoaderCircle, LockKeyhole, PenLine, Play, Plus, ScanText, Search, Settings2, ShieldCheck, Sparkles, Square, Upload } from 'lucide-react'
import { api, download } from './api'
import { Badge, Empty, formatTime, Toast } from './components'
import { CreateExam, ExamEditor, ReviewModal, SettingsPage, UploadModal } from './Forms'
import { isActive, statusLabels, type Exam, type Job, type Settings, type Student } from './types'

export default function App() {
  const [authenticated, setAuthenticated] = useState<boolean | null>(null)
  const [loginToken, setLoginToken] = useState('')
  const [exams, setExams] = useState<Exam[]>([])
  const [selectedId, setSelectedId] = useState(localStorage.getItem('yantai-exam') || '')
  const [students, setStudents] = useState<Student[]>([])
  const [jobs, setJobs] = useState<Job[]>([])
  const [settings, setSettings] = useState<Settings | null>(null)
  const [page, setPage] = useState<'workspace' | 'records' | 'settings'>('workspace')
  const [tab, setTab] = useState<'essays' | 'rubric' | 'jobs'>('essays')
  const [search, setSearch] = useState('')
  const [status, setStatus] = useState('all')
  const [selected, setSelected] = useState<string[]>([])
  const [modal, setModal] = useState<'create' | 'upload' | null>(null)
  const [review, setReview] = useState<Student | null>(null)
  const [busy, setBusy] = useState(false)
  const [loading, setLoading] = useState(true)
  const [connection, setConnection] = useState('')
  const [refreshKey, setRefreshKey] = useState(0)
  const [toast, setToast] = useState<{ text: string; error: boolean } | null>(null)
  const notify = useCallback((text: string, error = false) => setToast({ text, error }), [])
  const refresh = useCallback(() => setRefreshKey(value => value + 1), [])
  const exam = exams.find(item => item.id === selectedId)

  useEffect(() => { if (toast) { const timer = setTimeout(() => setToast(null), 6500); return () => clearTimeout(timer) } }, [toast])
  useEffect(() => {
    void api<{ authenticated: boolean }>('/auth').then(result => setAuthenticated(result.authenticated)).catch(error => { setConnection(error.message); setAuthenticated(true) })
    const listener = () => setAuthenticated(false)
    window.addEventListener('auth-required', listener)
    return () => window.removeEventListener('auth-required', listener)
  }, [])
  useEffect(() => {
    if (!authenticated) return
    void api<Settings>('/settings').then(setSettings).catch(error => notify(error.message, true))
  }, [authenticated, notify])
  useEffect(() => {
    if (!authenticated) return
    let disposed = false
    let running = false
    async function load() {
      if (running) return
      running = true
      try {
        const records = await api<Exam[]>('/exams')
        if (disposed) return
        setExams(records)
        const currentId = records.some(item => item.id === selectedId) ? selectedId : records[0]?.id || ''
        if (currentId !== selectedId) { setSelectedId(currentId); return }
        const results = await Promise.all([currentId ? api<Student[]>(`/exams/${currentId}/students`) : Promise.resolve([]), currentId ? api<Job[]>(`/exams/${currentId}/jobs`) : Promise.resolve([])])
        if (disposed) return
        setStudents(results[0]); setJobs(results[1]); setConnection('')
      } catch (error) { if (!disposed) setConnection((error as Error).message) }
      finally { running = false; if (!disposed) setLoading(false) }
    }
    void load()
    const timer = setInterval(() => { void load() }, 2500)
    return () => { disposed = true; clearInterval(timer) }
  }, [authenticated, selectedId, refreshKey])
  useEffect(() => { localStorage.setItem('yantai-exam', selectedId); setSelected([]); setSearch(''); setStatus('all'); setStudents([]); setJobs([]) }, [selectedId])

  function choose(examId: string) { setSelectedId(examId); setPage('workspace'); setTab('essays') }
  async function action(work: () => Promise<void>) {
    setBusy(true)
    try { await work(); refresh() } catch (error) { notify((error as Error).message, true) } finally { setBusy(false) }
  }
  async function createDemo() { await action(async () => { const result = await api<Exam>('/demo', { method: 'POST' }); choose(result.id); notify('示例已创建，点击「开始评阅」体验完整流程') }) }
  async function run(kind: 'ocr' | 'grade' | 'pipeline', ids = selected) {
    if (!exam) return
    await action(async () => {
      const result = await api<{ jobs: Job[]; skipped: { name: string; reason: string }[] }>(`/exams/${exam.id}/run`, { method: 'POST', body: JSON.stringify({ action: kind, student_ids: ids }) })
      notify(`已提交 ${result.jobs.length} 份作文${result.skipped.length ? `，跳过 ${result.skipped.length} 份（${result.skipped[0].reason}）` : ''}`)
      setSelected([])
    })
  }
  async function login(event: FormEvent) { event.preventDefault(); await action(async () => { await api('/login', { method: 'POST', body: JSON.stringify({ token: loginToken }) }); setAuthenticated(true); setLoginToken('') }) }
  const filtered = useMemo(() => students.filter(student => (status === 'all' || student.status === status) && `${student.name} ${student.student_no}`.toLowerCase().includes(search.toLowerCase())), [students, search, status])
  const scoreBins = useMemo(() => [0, 1, 2, 3].map(bin => students.filter(student => student.score !== null && Math.min(3, Math.floor(student.score / student.max_score * 4)) === bin).length), [students])
  const eligible = filtered.filter(student => !student.score_locked && student.score === null && !isActive(student.status))
  const pending = students.filter(student => !student.score_locked && student.score === null && !isActive(student.status))
  const active = exam?.stats.active || 0
  const hasDemo = students.some(student => student.mode === 'demo' || student.text_source === 'demo')

  if (authenticated === false) return <div className="login-screen"><form onSubmit={login} className="card login-card stack"><div className="brand-mark"><PenLine size={27} /></div><span className="eyebrow">YANTAI STUDIO</span><h1>欢迎回到砚台</h1><p className="muted">输入服务端设置的访问口令，进入评阅工作台。</p><label>访问口令<input type="password" required autoFocus autoComplete="current-password" value={loginToken} onChange={event => setLoginToken(event.target.value)} /></label><button className="button primary" disabled={busy}><LockKeyhole size={16} />进入工作台</button>{toast && <p className="error-text" role="alert">{toast.text}</p>}</form></div>

  return <div className="app-shell">
    <aside className="sidebar"><a className="brand" href="#" onClick={event => { event.preventDefault(); setPage('workspace') }}><span className="brand-mark"><PenLine size={24} /></span><span><strong>砚台<span className="brand-dot">.</span></strong><small>2402<br />AI 作文评阅系统</small></span></a>
      <div className="sidebar-label">工作空间</div><nav aria-label="主导航"><button className={page === 'workspace' ? 'nav-item active' : 'nav-item'} onClick={() => setPage('workspace')}><LayoutDashboard size={19} />评阅工作台<ChevronRight size={15} className="push" /></button><button className={page === 'records' ? 'nav-item active' : 'nav-item'} onClick={() => setPage('records')}><Archive size={19} />作文记录<span className="nav-count">{exams.length}</span></button><button className={page === 'settings' ? 'nav-item active' : 'nav-item'} onClick={() => setPage('settings')}><Settings2 size={19} />模型设置</button></nav>
      <div className="sidebar-label recent-label">最近记录<button className="icon-button" aria-label="新建作文记录" onClick={() => setModal('create')}><Plus size={16} /></button></div><div className="recent-list">{exams.slice(0, 6).map(item => <button title={item.title} key={item.id} className={`recent-item ${selectedId === item.id && page === 'workspace' ? 'selected' : ''}`} onClick={() => choose(item.id)}><span className="record-dot" /><span>{item.title}</span></button>)}{!exams.length && <span className="muted small">还没有作文记录</span>}</div>
      <div className="sidebar-bottom"><div className="sidebar-note"><ShieldCheck size={21} /><strong>每一份，都独立评阅</strong><p>独立上下文 · 统一评分标准<br />原始资料与成绩自动留档</p></div><div className="profile"><div className="avatar">师</div><div><strong>小二</strong><span>本地归档 · v1.0</span></div><CircleHelp size={17} className="push" /></div></div>
    </aside>
    <div className="main-shell"><header className="topbar"><div className="breadcrumb"><span>工作空间</span><ChevronRight size={14} /><strong>{page === 'settings' ? '模型设置' : page === 'records' ? '作文记录' : '评阅工作台'}</strong></div><div className="topbar-right"><span className={`connection-dot ${connection ? 'offline' : ''}`} />{connection ? '连接异常' : '服务已连接'}<span className="topbar-divider" /><span className={`mode-pill ${settings?.mode === 'live' ? 'live' : ''}`}>{settings?.mode === 'live' ? '正式评阅' : '演示模式'}</span></div></header>
    <main>{connection && <div className="error-banner" role="alert">{connection}<button className="text-button" onClick={refresh}>重新连接</button></div>}
      {page === 'settings' && settings ? <SettingsPage key={`${settings.mode}-${settings.grading.model}`} settings={settings} saved={setSettings} notify={notify} /> : page === 'records' ? <><div className="page-title"><div><span className="eyebrow">YOUR ARCHIVE</span><h1>作文记录</h1><p>将每一次评阅，整理成可追溯的记录。</p></div><button className="button primary" onClick={() => setModal('create')}><Plus size={17} />新建记录</button></div><div className="records-grid">{exams.map(item => <button className="card record-card" key={item.id} onClick={() => choose(item.id)}><div className="record-card-top"><div className="colored-icon"><FolderOpen size={25} /></div><span>{new Date(item.created_at).toLocaleDateString('zh-CN')}</span></div><h3>{item.title}</h3><p>{item.subject}</p><div className="record-card-bottom"><span>{item.stats.total} 份作文</span><span>{item.stats.scored} 份已评分</span><ArrowRight size={17} /></div></button>)}</div>{!exams.length && <Empty icon={<Archive size={32} />} title="给第一次评阅建个档" description="新建作文记录后，题目、原图和分数都会保存在一起。" />}</> : !exam ? <div className="welcome"><span className="eyebrow">A QUIETER WAY TO REVIEW</span><h1>让每一份思考，<br />得到认真评阅。</h1><p>从手写作文到评分归档，<br />把重复的工作交给 AI，把判断留给你。</p><div className="welcome-actions"><button className="button primary" disabled={loading} onClick={() => setModal('create')}><Plus size={18} />新建作文记录</button><button className="button" disabled={busy || settings?.mode !== 'demo'} onClick={() => void createDemo()}><Sparkles size={17} />体验演示数据</button></div><div className="welcome-features"><span><ScanText size={20} />手写图片识别</span><span><ShieldCheck size={20} />独立并发评阅</span><span><Archive size={20} />完整资料归档</span></div>{loading && <p><LoaderCircle className="spin" size={20} /></p>}</div> : <>
      <div className="page-title"><div><span className="eyebrow">ESSAY REVIEW STUDIO</span><h1>评阅工作台<span className="title-spark">✦</span></h1><p>从文字识别到分数归档，让评阅更专注。</p></div><div className="title-actions"><button className="button" onClick={() => setModal('create')}><Plus size={16} />新建记录</button><button className="button primary" disabled={busy} onClick={() => void action(async () => { if (await download(`/exams/${exam.id}/export.xlsx`, `${exam.title}_成绩.xlsx`)) notify('成绩表已导出') })}><ArrowDownToLine size={16} />导出成绩</button></div></div>
      <section className="exam-banner"><div className="exam-banner-icon"><BookOpen size={29} strokeWidth={1.5} /></div><div className="exam-banner-content"><div className="exam-banner-kicker">当前作文记录<span>满分 {exam.max_score} 分</span></div><div className="exam-title-row"><h2>{exam.title}</h2><label className="exam-picker"><ChevronDown size={18} /><select aria-label="切换作文记录" value={exam.id} onChange={event => choose(event.target.value)}>{exams.map(item => <option key={item.id} value={item.id}>{item.title}</option>)}</select></label></div><p>{exam.subject}<span>·</span>{new Date(exam.created_at).toLocaleDateString('zh-CN')}<span>·</span>评分标准 v{exam.revision}</p></div><button className="banner-link" onClick={() => setTab('rubric')}>设置评阅依据<ArrowRight size={16} /></button><div className="banner-decoration" aria-hidden="true"><PenLine size={118} strokeWidth={0.7} /></div></section>
      {settings?.mode === 'demo' && <div className="demo-banner"><Sparkles size={15} /><span>当前为演示模式：识别文本与分数均为模拟数据，不调用真实模型。</span><button className="text-button" onClick={() => setPage('settings')}>配置正式模型<ArrowRight size={13} /></button></div>}
      <div className="stats-grid"><Stat icon={<FileText size={21} />} label="作文总数" value={exam.stats.total} suffix="份" note="本次记录全部考生" /><Stat icon={<CheckCircle2 size={21} />} label="已完成评分" value={exam.stats.scored} suffix="份" note={`${exam.stats.total ? Math.round(exam.stats.scored / exam.stats.total * 100) : 0}% 评阅进度`} green /><Stat icon={<ScanText size={21} />} label="建议人工复核" value={exam.stats.review} suffix="份" note="字迹、语言或标点存在明显问题" /><Stat icon={<Activity size={21} />} label="平均得分" value={exam.stats.average ?? '—'} suffix="分" note={hasDemo ? '包含演示数据 · 仅供体验' : '统计已完成评分的作文'} /></div>
      <div className="workspace-tabs" role="tablist" aria-label="评阅内容"><button role="tab" aria-selected={tab === 'essays'} className={tab === 'essays' ? 'active' : ''} onClick={() => setTab('essays')}><ClipboardList size={17} />考生作文<span>{exam.stats.total}</span></button><button role="tab" aria-selected={tab === 'rubric'} className={tab === 'rubric' ? 'active' : ''} onClick={() => setTab('rubric')}><BookOpen size={17} />评阅依据{!exam.topic && <span className="attention-dot" />}</button><button role="tab" aria-selected={tab === 'jobs'} className={tab === 'jobs' ? 'active' : ''} onClick={() => setTab('jobs')}><Activity size={17} />任务记录{active > 0 && <span>{active}</span>}</button><div className="workspace-tabs-end"><span className="connection-dot" />{active ? `${active} 份处理中` : '准备就绪'}</div></div>
      {tab === 'rubric' ? <ExamEditor key={exam.id} exam={exam} saved={refresh} notify={notify} /> : tab === 'jobs' ? <section className="card jobs-panel"><div className="section-heading"><h3>最近任务</h3><span className="muted small">保留最近200条展示，完整历史存于考生归档</span></div>{jobs.length ? <div className="table-scroll"><table><thead><tr><th>考生</th><th>任务类型</th><th>状态</th><th>提交时间</th><th>完成时间</th><th>运行提示</th></tr></thead><tbody>{jobs.map(job => <tr key={job.id}><td>{job.student_name}</td><td>{{ ocr: '文字识别', grade: '作文评分', pipeline: '识别并评阅' }[job.action]}</td><td><Badge status={job.status} /></td><td>{formatTime(job.created_at)}</td><td>{formatTime(job.finished_at)}</td><td className="job-error">{job.error || '—'}</td></tr>)}</tbody></table></div> : <Empty icon={<Activity size={30} />} title="尚无评阅任务" description="上传作文并开始评阅后，可以在这里查看每份作文的处理状态。" />}</section> : <div className="workspace-grid"><div className="workspace-content">
        <button className="upload-strip" onClick={() => setModal('upload')}><div className="upload-icon"><Upload size={25} /></div><div><strong>上传作文，开始本次评阅</strong><p>支持单份多页与批量导入，原始图片自动归档</p></div><span>选择图片<Plus size={15} /></span></button>
        <section className="card students-card"><div className="table-toolbar"><div><h3>考生列表 <span>{students.length}</span></h3><p>识别后自动评分，已评分作文永久锁定。</p></div><div className="toolbar-buttons"><button className="button small-button" disabled={busy || !pending.length} onClick={() => void run('ocr')}><ScanText size={15} />识别文本</button><button className="button primary small-button" disabled={busy || !pending.length} onClick={() => void run('pipeline')}><Play size={14} fill="currentColor" />{selected.length ? `评阅所选 ${selected.length} 份` : '开始评阅'}</button></div></div>
          {active > 0 && <div className="task-progress"><LoaderCircle size={15} className="spin" /><span>{active} 份作文正在排队或处理 · 最大并发 {settings?.concurrency}</span><button className="text-button" disabled={busy} onClick={() => void action(async () => { await api(`/exams/${exam.id}/cancel`, { method: 'POST' }); notify('任务已取消，已完成的评分保留') })}><Square size={12} />取消待完成任务</button></div>}
          <div className="table-filters"><div className="search-field"><Search size={16} /><input aria-label="搜索考生" placeholder="搜索姓名或编号" value={search} onChange={event => setSearch(event.target.value)} /></div><select aria-label="按状态筛选" value={status} onChange={event => setStatus(event.target.value)}><option value="all">全部状态</option>{Object.entries(statusLabels).map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select></div>
          {filtered.length ? <div className="table-scroll"><table className="student-table"><thead><tr><th className="checkbox-cell"><input type="checkbox" aria-label="选择当前列表全部考生" disabled={!eligible.length} checked={eligible.length > 0 && eligible.every(student => selected.includes(student.id))} onChange={event => setSelected(event.target.checked ? eligible.map(student => student.id) : [])} /></th><th>考生</th><th>页数</th><th>评阅状态</th><th>得分</th><th>备注</th><th className="align-right">操作</th></tr></thead><tbody>{filtered.map((student, index) => <tr key={student.id} className={selected.includes(student.id) ? 'row-selected' : ''}><td className="checkbox-cell"><input type="checkbox" aria-label={`选择${student.name}`} disabled={student.score_locked || student.score !== null || isActive(student.status)} checked={selected.includes(student.id)} onChange={event => setSelected(current => event.target.checked ? [...current, student.id] : current.filter(id => id !== student.id))} /></td><td><div className="student-name"><span className={`student-avatar tone-${index % 4}`}>{student.name.slice(-2)}</span><span><button className="name-button" onClick={() => setReview(student)}>{student.name}</button><small>{student.student_no}</small></span></div></td><td className="muted">{student.images.length || '—'}</td><td><Badge status={student.status} />{student.error && <div className="error-detail" title={student.error}>{student.error}</div>}</td><td><div className="score-cell">{student.score !== null ? <><strong>{student.score}</strong><span>/{exam.max_score}</span>{student.mode === 'demo' && <small>演示</small>}</> : <span className="score-empty">—</span>}</div></td><td><span className={student.remark === '建议人工复核' ? 'remark review-required' : 'remark'}>{student.remark ?? '—'}</span></td><td><div className="row-actions"><button className="text-button" onClick={() => setReview(student)}>查看</button>{student.score_locked || student.score !== null ? <span className="locked-score" title="已评分，禁止重复评阅"><LockKeyhole size={13} /></span> : <button className="icon-button" aria-label={`评阅${student.name}`} title="评阅此作文" disabled={busy || isActive(student.status)} onClick={() => void run('pipeline', [student.id])}><Play size={15} /></button>}</div></td></tr>)}</tbody></table></div> : <Empty icon={students.length ? <Search size={30} /> : <FileImage size={30} />} title={students.length ? '没有匹配的考生' : '等待第一份作文'} description={students.length ? '尝试调整搜索词或筛选条件。' : '上传考生的作文图片，或先用演示数据熟悉评阅流程。'}>{!students.length && <button className="button small-button" onClick={() => setModal('upload')}><Plus size={15} />上传作文</button>}</Empty>}
          <div className="table-footer"><span>共 {students.length} 位考生{selected.length > 0 && ` · 已选 ${selected.length} 位`}</span><span><LockKeyhole size={12} />独立会话评阅</span></div>
        </section>
      </div><aside className="workspace-aside"><section className="card workflow-card"><h3>本次评阅流程<span>WORKFLOW</span></h3><WorkflowStep number="01" title="设置评阅依据" detail="题目、参考立意与评分标准" done={!!exam.topic} active={!exam.topic} /><WorkflowStep number="02" title="上传与识别" detail="保留原文与标点，识别后直接评分" done={students.length > 0 && students.every(student => !!student.text)} active={students.length > 0 && students.some(student => !student.text)} /><WorkflowStep number="03" title="自动独立评分" detail="直接使用 OCR 原文，每份至多评分一次" done={exam.stats.total > 0 && exam.stats.scored === exam.stats.total} active={active > 0} /><WorkflowStep number="04" title="导出与归档" detail="成绩表与原始资料随时可取" done={false} active={false} last /></section>
        <section className="card distribution-card"><div className="section-heading"><h3>分数分布</h3><span className="muted small">{hasDemo ? '含演示' : '已评分'}</span></div><div className="distribution-chart">{scoreBins.map((count, index) => <div className="chart-column" key={index}><span>{count || ''}</span><div style={{ height: `${Math.max(4, count / Math.max(1, ...scoreBins) * 82)}px` }} className={count ? 'has-score' : ''} /><small>{Math.ceil(exam.max_score * index / 4)}–{index === 3 ? exam.max_score : Math.ceil(exam.max_score * (index + 1) / 4) - 1}</small></div>)}</div><p className="muted small">仅统计本次记录的有效分数</p></section>
        <button className="archive-download" disabled={busy || active > 0} onClick={() => void action(async () => { if (await download(`/exams/${exam.id}/archive.zip`, `${exam.title}_归档.zip`)) notify('归档文件已下载') })}><div className="colored-icon"><FolderOpen size={21} /></div><span><strong>下载完整归档</strong><small>原图、文本与评分历史</small></span><ArrowDownToLine size={16} /></button>
      </aside></div>}
      <footer className="workspace-footer"><span>砚台 · 让技术服务于每一次认真表达</span><span>迎难而上 战至终章 二班锋芒 势不可挡</span></footer>
    </>}</main></div>
    {modal === 'create' && <CreateExam close={() => setModal(null)} notify={notify} created={result => { setExams(current => [result, ...current]); choose(result.id); setTab('rubric'); refresh() }} />}
    {modal === 'upload' && exam && <UploadModal exam={exam} close={() => setModal(null)} notify={notify} completed={refresh} />}
    {review && <ReviewModal key={review.id} student={students.find(student => student.id === review.id) || review} close={() => setReview(null)} />}
    {toast && <Toast message={toast} close={() => setToast(null)} />}
  </div>
}

function Stat({ icon, label, value, suffix, note, green = false }: { icon: React.ReactNode; label: string; value: number | string; suffix: string; note: string; green?: boolean }) {
  return <section className={`card stat-card ${green ? 'stat-green' : ''}`}><div className="stat-top"><span>{label}</span><div className="stat-icon">{icon}</div></div><div className="stat-value">{value}<span>{suffix}</span></div><p>{note}</p></section>
}

function WorkflowStep({ number, title, detail, done, active, last = false }: { number: string; title: string; detail: string; done: boolean; active: boolean; last?: boolean }) {
  return <div className={`workflow-step ${done ? 'done' : ''} ${active ? 'current' : ''} ${last ? 'last' : ''}`}><div className="step-number">{done ? <Check size={14} /> : number}</div><div><strong>{title}</strong><p>{detail}</p></div></div>
}
