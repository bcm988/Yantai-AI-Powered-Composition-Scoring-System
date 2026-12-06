import { useEffect, useState, type FormEvent } from 'react'
import { ArrowDown, ArrowUp, FileImage, ImagePlus, KeyRound, LoaderCircle, Save, ScanText, ShieldCheck, UploadCloud, X } from 'lucide-react'
import { api } from './api'
import { Badge, Modal } from './components'
import { type Exam, type ExamInput, type Provider, type Settings, type Student } from './types'

type Notify = (message: string, error?: boolean) => void

export function CreateExam({ close, created, notify }: { close: () => void; created: (exam: Exam) => void; notify: Notify }) {
  const [title, setTitle] = useState('')
  const [busy, setBusy] = useState(false)
  async function submit(event: FormEvent) {
    event.preventDefault(); setBusy(true)
    try { created(await api<Exam>('/exams', { method: 'POST', body: JSON.stringify({ title }) })); close() }
    catch (error) { notify((error as Error).message, true) } finally { setBusy(false) }
  }
  return <Modal title="新建作文记录" close={close}><form onSubmit={submit} className="modal-body stack">
    <p className="muted">每次考试独立管理题目、考生作文与评分结果。</p>
    <label>记录名称<input autoFocus required maxLength={100} placeholder="例如：高三年级十一月语文月考" value={title} onChange={event => setTitle(event.target.value)} /></label>
    <div className="note"><ShieldCheck size={18} /><span>创建后将自动建立归档文件夹，按考生分别保存原图、识别文本和分数。</span></div>
    <div className="form-actions"><button type="button" className="button" onClick={close}>取消</button><button className="button primary" disabled={busy || !title.trim()}>{busy && <LoaderCircle size={16} className="spin" />}创建记录</button></div>
  </form></Modal>
}

export function UploadModal({ exam, close, completed, notify }: { exam: Exam; close: () => void; completed: () => void; notify: Notify }) {
  const [mode, setMode] = useState<'single' | 'bulk'>('single')
  const [name, setName] = useState('')
  const [number, setNumber] = useState('')
  const [files, setFiles] = useState<File[]>([])
  const [busy, setBusy] = useState(false)
  function addFiles(incoming: FileList | null) {
    if (!incoming) return
    const next = [...files, ...Array.from(incoming)]
    if (next.length > (mode === 'single' ? 20 : 100)) { notify(mode === 'single' ? '单份作文最多20张图片' : '一次最多100张图片', true); return }
    if (next.some(file => file.size > 12 * 1024 * 1024)) { notify('单张图片不能超过12MB', true); return }
    setFiles(next)
  }
  function move(index: number, offset: number) {
    const next = [...files]
    ;[next[index], next[index + offset]] = [next[index + offset], next[index]]
    setFiles(next)
  }
  async function submit(event: FormEvent) {
    event.preventDefault(); setBusy(true)
    const data = new FormData()
    files.forEach(file => data.append('files', file))
    data.append('name', name); data.append('student_no', number)
    try {
      await api(`/exams/${exam.id}/${mode === 'bulk' ? 'import' : 'students'}`, { method: 'POST', body: data })
      notify('作文已上传并归档'); completed(); close()
    } catch (error) { notify((error as Error).message, true) } finally { setBusy(false) }
  }
  return <Modal title="上传考生作文" close={() => { if (!busy) close() }}><form onSubmit={submit} className="modal-body stack">
    <div className="segmented"><button type="button" className={mode === 'single' ? 'selected' : ''} onClick={() => { setMode('single'); setFiles([]) }}>单份作文 · 多页</button><button type="button" className={mode === 'bulk' ? 'selected' : ''} onClick={() => { setMode('bulk'); setFiles([]) }}>批量导入考生</button></div>
    {mode === 'single' ? <div className="form-grid"><label>编号<input required maxLength={60} placeholder="例如 20260001" value={number} onChange={event => setNumber(event.target.value)} /></label><label>考生姓名<input required maxLength={60} placeholder="请输入姓名" value={name} onChange={event => setName(event.target.value)} /></label></div> : <div className="note"><FileImage size={20} /><span>按 <strong>编号_姓名_页码.jpg</strong> 命名，例如 001_张三_1.jpg。同一编号将自动合并为一份作文，页码从1连续递增。</span></div>}
    <label className="drop-zone" onDragOver={event => event.preventDefault()} onDrop={event => { event.preventDefault(); addFiles(event.dataTransfer.files) }}><UploadCloud size={30} /><strong>点击选择图片，或拖拽到这里</strong><span>JPG / PNG / WebP · 单张 ≤ 12MB · 总计 ≤ 100MB</span><input type="file" accept="image/jpeg,image/png,image/webp" multiple onChange={event => { addFiles(event.target.files); event.target.value = '' }} /></label>
    {files.length > 0 && <div className="file-list">{files.map((file, index) => <div className="file-row" key={`${file.name}-${index}`}><FileImage size={16} /><span>{mode === 'single' ? `${index + 1}. ` : ''}{file.name}</span>{mode === 'single' && <><button type="button" aria-label="上移" className="icon-button" disabled={index === 0} onClick={() => move(index, -1)}><ArrowUp size={14} /></button><button type="button" aria-label="下移" className="icon-button" disabled={index === files.length - 1} onClick={() => move(index, 1)}><ArrowDown size={14} /></button></>}<button type="button" aria-label="移除图片" className="icon-button" onClick={() => setFiles(files.filter((_, position) => position !== index))}><X size={14} /></button></div>)}</div>}
    <div className="form-actions"><span className="muted">已选 {files.length} 张{mode === 'single' && ' · 请按作文阅读顺序排列'}</span><button className="button primary" disabled={busy || !files.length}>{busy ? <LoaderCircle size={16} className="spin" /> : <UploadCloud size={16} />}{busy ? '上传中…' : '上传并归档'}</button></div>
  </form></Modal>
}

export function ReviewModal({ student, close, saved, notify }: { student: Student; close: () => void; saved: () => void; notify: Notify }) {
  const [page, setPage] = useState(1)
  const [text, setText] = useState(student.text)
  const [busy, setBusy] = useState(false)
  const [actor, setActor] = useState('')
  const [reason, setReason] = useState('')
  const [score, setScore] = useState(student.score ?? 0)
  const [authorized, setAuthorized] = useState(false)
  const [expectedVersion] = useState(student.score_version ?? 0)
  useEffect(() => { setText(student.text) }, [student.text])
  useEffect(() => { setScore(student.score ?? 0) }, [student.score])
  const editable = student.score === null && !['queued', 'ocr', 'grading'].includes(student.status)
  async function confirmText() {
    setBusy(true)
    try {
      await api('/students/' + student.id + '/text', { method: 'PUT', body: JSON.stringify({ text, reviewed: true }) })
      notify('已核对文本，请点击开始评阅；原始逐页OCR仍保留在归档中'); saved(); close()
    } catch (error) { notify((error as Error).message, true) } finally { setBusy(false) }
  }
  async function submitReview(event: FormEvent) {
    event.preventDefault()
    if (!authorized) return
    setBusy(true)
    try {
      await api('/students/' + student.id + '/score-reviews', { method: 'POST', body: JSON.stringify({ score, actor, reason, authorized, expected_version: expectedVersion }) })
      notify('复核成绩已生效，原始成绩未覆盖'); saved(); close()
    } catch (error) { notify((error as Error).message, true); saved() } finally { setBusy(false) }
  }
  return <Modal title={student.name + ' · 作文详情'} close={() => { if (!busy) close() }} wide>
    <div className="review-meta"><span>编号 {student.student_no}</span><Badge status={student.status} /><span className="push">{student.score !== null ? student.score + ' / ' + student.max_score + ' 分 · ' + (student.score_version ? '复核v' + student.score_version : '原始成绩') : '等待评分'}</span></div>
    {!!student.review_reasons?.length && <div className="note">{student.review_reasons.join('；')}。请对照完整原图核对，不要补写学生未写的内容。</div>}
    {student.text_source === 'demo' && <div className="note">旧版演示文本仅供查阅，不可确认或评分；请重新识别真实图片。</div>}
    <div className="review-grid"><section className="image-review"><div className="panel-bar"><span>作文原图</span>{student.images.length > 0 && <select aria-label="选择作文页" value={page} onChange={event => setPage(Number(event.target.value))}>{student.images.map(image => <option key={image.page} value={image.page}>第 {image.page} 页 / 共 {student.images.length} 页</option>)}</select>}</div><div className="image-scroll">{student.images.length ? <img src={'/api/students/' + student.id + '/images/' + page} alt={student.name + '作文第' + page + '页'} /> : <p>未附原图</p>}</div></section>
    <section className="text-review"><div className="panel-bar"><span>作文文本</span><span className="muted">{text.replace(/\s/g, '').length} 字符</span></div><textarea aria-label="作文识别文本" value={text} readOnly={!editable} onChange={event => setText(event.target.value)} /><p className="muted small">{editable ? '仅校正识别错误；确认表示已核对原图、页序和完整性。真实短文也可核对后评分。' : '原始作文与模型成绩已锁定；教师复核只追加成绩版本。'}</p>{editable && <button className="button primary" disabled={busy || !text.trim() || student.text_source === 'demo'} onClick={() => void confirmText()}>核对完成并保存文本</button>}</section></div>
    {student.score !== null && student.mode !== 'demo' && student.max_score === 60 && <form className="card form-card stack" onSubmit={submitReview}><h3>教师复核改分</h3><p>原始分 {student.original_score ?? student.score}；当前有效分 {student.score}。不会重新调用模型或修改原始记录。</p><div className="form-grid triple"><label>复核人<input required maxLength={60} value={actor} onChange={event => setActor(event.target.value)} /></label><label>复核得分<input required type="number" min={0} max={60} step={1} value={score} onChange={event => setScore(Number(event.target.value))} /></label><label>复核原因<input required maxLength={2000} value={reason} onChange={event => setReason(event.target.value)} /></label></div><label className="check-label"><input required type="checkbox" checked={authorized} onChange={event => setAuthorized(event.target.checked)} />我确认有权复核该成绩，并对本次改分负责</label><button className="button primary" disabled={busy || !authorized}>保存复核版本</button></form>}
    {!!student.score_reviews?.length && <section className="card form-card"><h3>复核历史（按生效顺序）</h3>{student.score_reviews.map(item => <p key={item.version}>v{item.version} · {item.old_score} → {item.score} · {item.actor} · {item.reason} · {new Date(item.effective_at).toLocaleString('zh-CN')}</p>)}</section>}
    <div className="modal-footer"><span className="muted">原始成绩不可覆盖；复核记录追加保存，导出使用最新有效成绩。</span><button className="button" disabled={busy} onClick={close}>关闭</button></div>
  </Modal>
}

export function ExamEditor({ exam, saved, notify }: { exam: Exam; saved: () => void; notify: Notify }) {
  const [form, setForm] = useState<ExamInput>({ title: exam.title, subject: exam.subject, topic: exam.topic, reference: exam.reference, rubric: exam.rubric, max_score: 60, require_review: false })
  const [busy, setBusy] = useState(false)
  const [scanning, setScanning] = useState('')
  const [dirty, setDirty] = useState(false)
  function update<Key extends keyof ExamInput>(key: Key, value: ExamInput[Key]) { setForm(current => ({ ...current, [key]: value })); setDirty(true) }
  async function scan(kind: 'topic' | 'reference', files: FileList | null) {
    if (!files?.length) return
    setScanning(kind)
    const data = new FormData(); data.append('kind', kind); Array.from(files).forEach(file => data.append('files', file))
    try { const result = await api<{ text: string }>(`/exams/${exam.id}/materials`, { method: 'POST', body: data }); update(kind, form[kind] ? `${form[kind]}\n\n${result.text}` : result.text); notify('已识别材料，请核对后保存评阅依据') }
    catch (error) { notify((error as Error).message, true) } finally { setScanning('') }
  }
  async function save(event: FormEvent) {
    event.preventDefault(); setBusy(true)
    try { await api(`/exams/${exam.id}`, { method: 'PUT', body: JSON.stringify(form) }); setDirty(false); saved(); notify('评阅依据已保存') }
    catch (error) { notify((error as Error).message, true) } finally { setBusy(false) }
  }
  return <form onSubmit={save} className="editor-layout"><div className="stack">
    <section className="card form-card"><div className="section-heading"><h3>作文题目</h3><label className={`button small-button ${scanning ? 'disabled' : ''}`}>{scanning === 'topic' ? <LoaderCircle size={15} className="spin" /> : <ScanText size={15} />}图片识别<input className="hidden-input" type="file" accept="image/jpeg,image/png,image/webp" multiple disabled={!!scanning || busy || exam.stats.scored > 0} onChange={event => { void scan('topic', event.target.files); event.target.value = '' }} /></label></div><textarea aria-label="作文题目" rows={8} disabled={exam.stats.scored > 0} required placeholder="填写完整的材料、题目和写作要求，也可以上传题目图片识别。" value={form.topic} onChange={event => update('topic', event.target.value)} /></section>
    <section className="card form-card"><div className="section-heading"><h3>参考立意</h3><label className="button small-button">{scanning === 'reference' ? <LoaderCircle size={15} className="spin" /> : <ImagePlus size={15} />}图片识别<input className="hidden-input" type="file" accept="image/jpeg,image/png,image/webp" multiple disabled={!!scanning || busy || exam.stats.scored > 0} onChange={event => { void scan('reference', event.target.files); event.target.value = '' }} /></label></div><textarea aria-label="参考立意" disabled={exam.stats.scored > 0} rows={5} placeholder="可选。填写参考立意、审题提示与扣分细则。" value={form.reference} onChange={event => update('reference', event.target.value)} /></section>
    <section className="card form-card"><div className="section-heading"><h3>评分标准</h3><span className="muted small">由教师按本次考试要求确认</span></div><textarea aria-label="评分标准" disabled={exam.stats.scored > 0} rows={10} required value={form.rubric} onChange={event => update('rubric', event.target.value)} /></section>
  </div><aside className="stack"><section className="card form-card stack"><h3>评阅设置</h3><label>记录名称<input required maxLength={100} value={form.title} onChange={event => update('title', event.target.value)} /></label><label>考试说明<input maxLength={100} value={form.subject} onChange={event => update('subject', event.target.value)} /></label><label>作文满分<input type="number" value={60} readOnly /></label><div className="note"><ShieldCheck size={18} /><span>满分固定60分，高风险OCR先人工核对；原始成绩保留，教师复核另存版本。</span></div><button className="button primary" disabled={busy || !!scanning || exam.stats.active > 0}>{busy ? <LoaderCircle size={16} className="spin" /> : <Save size={16} />}保存评阅依据{dirty ? ' *' : ''}</button></section><div className="note vertical"><ShieldCheck size={20} /><strong>所有考生使用同一评阅依据</strong><p>本记录一旦产生分数，题目、立意、评分标准与满分即锁定。新加入的作文沿用同一依据，已评分作文自动跳过。</p><span>当前版本 v{exam.revision}</span></div></aside></form>
}

export function SettingsPage({ settings, saved, notify }: { settings: Settings; saved: (settings: Settings) => void; notify: Notify }) {
  const [form, setForm] = useState<Settings>(settings)
  const [busy, setBusy] = useState(false)
  function updateProvider(kind: 'grading' | 'ocr', patch: Partial<Provider>) { setForm(current => ({ ...current, [kind]: { ...current[kind], ...patch } })) }
  async function submit(event: FormEvent) {
    event.preventDefault(); setBusy(true)
    const cleanProvider = (provider: Provider) => ({ provider: provider.provider, base_url: provider.base_url, model: provider.model, api_key: provider.api_key || null, clear_key: provider.clear_key || false })
    try { const result = await api<Settings>('/settings', { method: 'PUT', body: JSON.stringify({ ...form, grading: cleanProvider(form.grading), ocr: cleanProvider(form.ocr) }) }); setForm(result); saved(result); notify('模型配置已保存') }
    catch (error) { notify((error as Error).message, true) } finally { setBusy(false) }
  }
  return <form className="settings-page stack" onSubmit={submit}><div className="page-title"><div><span className="eyebrow">MODEL CONNECTIONS</span><h1>模型与运行设置</h1><p>分别配置图像识别与作文评分，按需连接你的模型。</p></div><button className="button primary" disabled={busy}>{busy ? <LoaderCircle size={16} className="spin" /> : <Save size={16} />}保存配置</button></div>
    <section className="card form-card"><h3>正式评阅</h3><p>V1.1仅使用真实模型。请先配置识别和评分服务，费用由服务商收取；不提供模拟分数。</p></section>
    <div className="provider-grid">{(['grading', 'ocr'] as const).map(kind => <section className="card form-card stack" key={kind}><div className="provider-heading"><div className="colored-icon">{kind === 'grading' ? <ShieldCheck size={23} /> : <ScanText size={23} />}</div><div><h3>{kind === 'grading' ? '作文评分模型' : '图像识别模型'}</h3><p className="muted small">{kind === 'grading' ? '界面显示总分和备注，分项与扣分依据归档' : '需要支持图片输入的视觉模型'}</p></div></div><label>接口类型<select value={form[kind].provider} onChange={event => updateProvider(kind, event.target.value === 'deepseek' ? { provider: 'deepseek', base_url: 'https://api.deepseek.com', model: 'deepseek-flash' } : { provider: 'compatible' })}><option value="deepseek">DeepSeek</option><option value="compatible">其他兼容 Chat Completions 的服务</option></select></label><label>API 地址<input type="url" required value={form[kind].base_url} onChange={event => updateProvider(kind, { base_url: event.target.value })} placeholder="https://your-service.example/v1" /></label><label>模型名称<input required maxLength={150} value={form[kind].model} onChange={event => updateProvider(kind, { model: event.target.value })} /></label><label><span>API Key <span className="muted small">{form[kind].has_key ? '· 已配置，留空保留' : '· 尚未配置'}</span></span><div className="input-icon"><KeyRound size={16} /><input type="password" autoComplete="new-password" value={form[kind].api_key || ''} onChange={event => updateProvider(kind, { api_key: event.target.value, clear_key: false })} placeholder={form[kind].has_key ? '已安全隐藏' : '输入服务商 API Key'} /></div></label>{form[kind].has_key && <label className="check-label"><input type="checkbox" checked={form[kind].clear_key || false} onChange={event => updateProvider(kind, { clear_key: event.target.checked })} />清除界面保存的密钥（环境变量仍有效）</label>}</section>)}</div>
    <section className="card form-card"><h3>并发与重试</h3><div className="form-grid triple"><label>最大并发任务数<input type="number" min={1} max={32} required value={form.concurrency} onChange={event => setForm({ ...form, concurrency: Number(event.target.value) })} /><span className="field-hint">1—32，根据服务商速率限制调整</span></label><label>单次请求超时（秒）<input type="number" min={10} max={600} required value={form.timeout_seconds} onChange={event => setForm({ ...form, timeout_seconds: Number(event.target.value) })} /></label><label>网络与限流重试次数<input type="number" min={0} max={4} required value={form.retries} onChange={event => setForm({ ...form, retries: Number(event.target.value) })} /></label></div></section>
    <div className="note"><ShieldCheck size={20} /><span>密钥仅保存在后端本机数据目录，不会返回到浏览器。正式评阅会将图片发送到识别服务，将作文文本与评阅依据发送到评分服务。请使用你有权处理的考生资料。</span></div>
  </form>
}
