export type Status = 'uploaded' | 'queued' | 'ocr' | 'review' | 'ready' | 'grading' | 'scored' | 'failed' | 'cancelled'
export const statusLabels: Record<Status, string> = { uploaded: '待识别', queued: '排队中', ocr: '识别中', review: '待人工核对', ready: '待评分', grading: '评分中', scored: '已评分', failed: '失败', cancelled: '已取消' }
export const isActive = (status: Status) => ['queued', 'ocr', 'grading'].includes(status)
export interface ExamInput { title: string; subject: string; max_score: number; topic: string; reference: string; rubric: string; require_review: boolean }
export interface Exam extends ExamInput { id: string; created_at: string; revision: number; folder: string; stats: { total: number; scored: number; active: number; review: number; failed: number; average: number | null } }
export interface Student { id: string; exam_id: string; student_no: string; name: string; folder: string; images: { page: number; name: string }[]; text: string; reviewed: boolean; text_source: string; status: Status; score: number | null; remark: "-" | "建议人工复核" | null; score_locked: boolean; max_score: number; error: string; mode: string | null; model: string | null; scored_at: string | null }
export interface Job { id: string; student_name: string; action: string; status: Status; error: string; created_at: string; finished_at: string | null }
export interface Provider { provider: 'deepseek' | 'compatible'; base_url: string; model: string; has_key?: boolean; api_key?: string; clear_key?: boolean }
export interface Settings { mode: 'live'; concurrency: number; timeout_seconds: number; retries: number; grading: Provider; ocr: Provider }
export interface ScoreReview { version: number; old_score: number; score: number; actor: string; reason: string; effective_at: string }
export interface Student { original_score?: number | null; score_version?: number; score_reviews?: ScoreReview[]; review_reasons?: string[] }
