import asyncio
import logging

import httpx

from .providers import ChatCompletionsProvider, Deduction, PoetryReferral, ProviderError
from .store import ScoreLockedError, Store, atomic_json, atomic_text, identifier, now


ACTIVE = {"queued", "ocr", "grading"}
logger = logging.getLogger(__name__)


class JobManager:
    def __init__(self, store: Store, client: httpx.AsyncClient):
        self.store = store
        self.client = client
        self.tasks: dict[str, asyncio.Task] = {}
        self.semaphore = asyncio.Semaphore(store.settings()["concurrency"])
        self.material_requests = 0

    def busy(self, exam_id: str | None = None) -> bool:
        return any(job["status"] in ACTIVE for job in self.store.list("jobs", exam_id))

    def recover(self) -> None:
        for job in self.store.list("jobs"):
            if job["status"] in ACTIVE:
                student = self.store.get("students", job["student_id"])
                self.finish(job, student, "failed", "服务曾中断，请手动重试；不会自动重复调用付费接口")
        for exam in self.store.list("exams"):
            self.store.archive_exam(exam)
        for student in self.store.list("students"):
            self.store.archive_student(student)

    def enqueue(self, exam: dict, students: list[dict], action: str, config: dict) -> list[dict]:
        jobs = []
        with self.store.connect() as connection:
            for student in students:
                if self.store.final_score(student["id"], connection):
                    raise ScoreLockedError("该作文已经生成分数，不可再次评阅")
                job = {"id": identifier(), "exam_id": exam["id"], "student_id": student["id"], "student_name": student["name"], "action": action, "status": "queued", "error": "", "created_at": now(), "finished_at": None}
                student.update(status="queued", error="", remark=None)
                self.store.write(connection, "students", student)
                self.store.write(connection, "jobs", job)
                jobs.append(job)
        for job, student in zip(jobs, students):
            self.store.archive_student(student)
            task = asyncio.create_task(self.run(job, student, exam.copy(), config))
            self.tasks[job["id"]] = task
            task.add_done_callback(lambda completed, job_id=job["id"]: self.tasks.pop(job_id, None))
        return jobs

    def save_state(self, job: dict, student: dict, status: str) -> None:
        job["status"] = status
        student["status"] = status
        with self.store.connect() as connection:
            self.store.write(connection, "jobs", job)
            self.store.write(connection, "students", student)

    def finish(self, job: dict, student: dict, status: str, error: str = "") -> None:
        final = self.store.final_score(student["id"])
        if final:
            student.update(final)
            student["error"] = error
            job.update(status="scored", score=final["score"], remark=final["remark"], error=error, finished_at=now())
            with self.store.connect() as connection:
                self.store.write(connection, "jobs", job)
                self.store.write(connection, "students", student)
            try:
                self.store.archive_student(student)
                atomic_json(self.store.resolve(student["folder"]) / "attempts" / f"{job['id']}.json", job)
            except OSError:
                logger.error("Score %s is locked in the database; archive will be repaired at restart", student["id"])
            return
        job.update(error=error, finished_at=now())
        student["error"] = error
        if status in {"failed", "cancelled"}:
            student.update(score=None, scored_at=None)
        self.save_state(job, student, status)
        self.store.archive_student(student)
        atomic_json(self.store.resolve(student["folder"]) / "attempts" / f"{job['id']}.json", job)

    async def check_deduction_quotes(self, provider: ChatCompletionsProvider, student: dict, deductions: list[Deduction]) -> list[str]:
        images = {image["page"]: image["path"] for image in student["images"]}
        pages = {page["page"]: page["text"] for page in student.get("ocr_pages", [])}
        if not pages and len(images) == 1:
            pages[next(iter(images))] = student["text"]
        reasons = []
        quotes_by_page: dict[int, list[str]] = {}
        for deduction in deductions:
            if not deduction.language_penalty:
                continue
            quote = deduction.source_quote
            if not quote:
                reasons.append(f"{deduction.location}：文字扣分缺少可核对的原文片段")
                continue
            matching = [number for number, text in pages.items() if quote in text]
            if len(matching) != 1 or matching[0] not in images:
                reasons.append(f"文字扣分引文「{quote}」无法定位到单一原图页")
                continue
            quotes_by_page.setdefault(matching[0], []).append(quote)

        for number, quotes in quotes_by_page.items():
            try:
                reread = await provider.ocr([self.store.resolve(images[number])])
            except (ProviderError, OSError, ValueError):
                reasons.append(f"第{number}页原图无法复读，请核实文字扣分引文：" + "、".join(f"「{quote}」" for quote in quotes))
                continue
            for quote in quotes:
                if reread.illegible or reread.missing_pages:
                    reasons.append(f"第{number}页复读字迹难辨或疑似缺页，请核实「{quote}」")
                elif reread.text.count(quote) != pages[number].count(quote):
                    reasons.append(f"第{number}页「{quote}」在两次识别中不一致，请对照原图核实")
        return reasons

    async def run(self, job: dict, student: dict, exam: dict, config: dict) -> None:
        try:
            async with self.semaphore:
                provider = ChatCompletionsProvider(self.client, config)
                folder = self.store.resolve(student["folder"])
                if job["action"] == "ocr" or (job["action"] == "pipeline" and not student["text"]):
                    if not student["images"]:
                        raise ProviderError("没有可识别的作文图片，请上传图片或手动录入文本")
                    self.save_state(job, student, "ocr")
                    pages = []
                    for image in student["images"]:
                        recognized = await provider.ocr([self.store.resolve(image["path"])])
                        page = {"page": image["page"], **recognized.model_dump()}
                        pages.append(page)
                        atomic_json(folder / "attempts" / f"{job['id']}_page_{image['page']}.json", page)
                    text = "\n\n".join(page["text"] for page in pages)
                    if len(text) > 30000:
                        raise ProviderError("合并识别文本超过30000字符，请核对图片")
                    student.update(text=text, reviewed=False, ocr_illegible=any(page["illegible"] for page in pages), ocr_missing_pages=any(page["missing_pages"] for page in pages), ocr_pages=pages, text_source="live", ocr_model=config["ocr"]["model"])
                    atomic_text(folder / "ocr.txt", text)
                    atomic_text(folder / "attempts" / f"{job['id']}_ocr.txt", text)
                    atomic_json(folder / "attempts" / f"{job['id']}_ocr_quality.json", {"illegible": student["ocr_illegible"], "missing_pages": student["ocr_missing_pages"]})
                    self.store.save("students", student)
                reasons = []
                if not student.get("reviewed"):
                    if student.get("ocr_illegible"):
                        reasons.append("字迹严重难辨")
                    if student.get("ocr_missing_pages"):
                        reasons.append("疑似缺页或正文中断")
                    if len("".join(student["text"].split())) < 200:
                        reasons.append("识别文本不足200字符，请排查漏识或缺页")
                if reasons:
                    student.update(review_reasons=reasons, remark="建议人工复核")
                    self.finish(job, student, "review", "；".join(reasons))
                    return
                student["review_reasons"] = []
                if job["action"] == "ocr":
                    self.finish(job, student, "ready")
                    return
                if config["mode"] == "live" and student.get("text_source") == "demo":
                    raise ProviderError("演示文本不能用于正式评分，请重新识别原图或替换为真实作文")
                self.save_state(job, student, "grading")
                job.update(max_score=exam["max_score"], mode=config["mode"], model=config["grading"]["model"], exam_revision=exam["revision"])
                unreviewed_ocr = bool(student.get("images")) and student.get("text_source") == "live" and not student.get("reviewed")
                atomic_json(folder / "attempts" / f"{job['id']}_input.json", {"exam": exam, "text": student["text"], "ocr_illegible": student.get("ocr_illegible", False), "unreviewed_ocr": unreviewed_ocr, "provider": config["grading"]["provider"], "base_url": config["grading"]["base_url"], "model": config["grading"]["model"], "mode": config["mode"]})
                result = await provider.grade(student["text"], exam, student.get("ocr_illegible", False), unreviewed_ocr=unreviewed_ocr)
                if isinstance(result, PoetryReferral):
                    reason = "本篇为诗歌，请教师提交专家组处理"
                    student.update(review_reasons=[reason], remark="建议人工复核")
                    self.finish(job, student, "review", reason)
                    return
                if unreviewed_ocr and result.deductions:
                    reasons = await self.check_deduction_quotes(provider, student, result.deductions)
                    if reasons:
                        student.update(review_reasons=reasons, remark="建议人工复核")
                        self.finish(job, student, "review", "；".join(reasons))
                        return
                grading_details = result.model_dump(exclude_none=True)
                student.update(grading_details=grading_details, grading_version="1.1.0")
                atomic_json(folder / "attempts" / f"{job['id']}_grading.json", grading_details)
                student.update(score=result.score, remark=result.remark, quality={"language_unclear": result.language_unclear, "punctuation_errors": result.punctuation_errors}, max_score=exam["max_score"], scored_at=now(), model=config["grading"]["model"], mode=config["mode"], exam_revision=exam["revision"])
                job.update(score=result.score, remark=result.remark, max_score=exam["max_score"], mode=config["mode"], model=config["grading"]["model"], exam_revision=exam["revision"])
                self.store.commit_score(student, job)
                self.finish(job, student, "scored")
        except asyncio.CancelledError:
            self.finish(job, student, "cancelled", "任务已取消")
        except ProviderError as error:
            self.finish(job, student, "failed", str(error))
        except Exception:
            logger.error("Task %s failed due to internal storage or processing error", job["id"])
            self.finish(job, student, "failed", "处理或归档失败，请检查数据目录权限与磁盘空间后重试")

    async def cancel(self, exam_id: str | None = None) -> int:
        tasks = []
        for job in self.store.list("jobs", exam_id):
            if job["status"] in ACTIVE and job["id"] in self.tasks:
                task = self.tasks[job["id"]]
                task.cancel()
                tasks.append(task)
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        for job in self.store.list("jobs", exam_id):
            if job["status"] in ACTIVE:
                self.finish(job, self.store.get("students", job["student_id"]), "cancelled", "任务已取消")
        return len(tasks)
