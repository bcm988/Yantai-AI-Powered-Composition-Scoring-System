import hmac
import io
import os
import re
import tempfile
import zipfile
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import quote, urlsplit

import httpx
from dotenv import load_dotenv
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from filelock import FileLock, Timeout
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .jobs import ACTIVE, JobManager
from .models import ExamInput, RunInput, ScoreReviewInput, SettingsInput, TextInput
from .providers import ChatCompletionsProvider, ProviderError
from .store import ScoreLockedError, Store, identifier, now, safe_name
from .runtime import ASSET_ROOT, APP_ROOT
from .uploads import read_images, save_images


PROJECT_ROOT = ASSET_ROOT
load_dotenv(APP_ROOT / ".env")
STATUS_LABELS = {"uploaded": "待识别", "queued": "排队中", "ocr": "识别中", "review": "待核对", "ready": "待评分", "grading": "评分中", "scored": "已评分", "failed": "失败", "cancelled": "已取消"}


class BodyTooLarge(Exception):
    pass


class BodyLimitMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        consumed = 0

        async def limited_receive():
            nonlocal consumed
            message = await receive()
            consumed += len(message.get("body", b""))
            if consumed > 110 * 1024 * 1024:
                raise BodyTooLarge()
            return message

        try:
            await self.app(scope, limited_receive, send)
        except BodyTooLarge:
            await JSONResponse({"detail": "一次请求不能超过110MB"}, status_code=413)(scope, receive, send)


class LoginInput(BaseModel):
    token: str = Field(max_length=1000)


def create_app(data_dir: Path | None = None, access_token: str | None = None) -> FastAPI:
    root = data_dir or Path(os.getenv("APP_DATA_DIR", str(APP_ROOT / "data")))
    if not root.is_absolute():
        root = APP_ROOT / root
    token = access_token if access_token is not None else os.getenv("APP_ACCESS_TOKEN", "")

    @asynccontextmanager
    async def lifespan(application: FastAPI):
        root.mkdir(parents=True, exist_ok=True)
        lock = FileLock(str(root / "server.lock"))
        try:
            lock.acquire(timeout=0)
        except Timeout:
            raise RuntimeError("该数据目录已有服务运行。请使用单个 worker，或指定不同 APP_DATA_DIR。") from None
        try:
            store = Store(root)
            async with httpx.AsyncClient(limits=httpx.Limits(max_connections=40, max_keepalive_connections=32), follow_redirects=False) as client:
                manager = JobManager(store, client)
                application.state.store = store
                application.state.manager = manager
                manager.recover()
                yield
                await manager.cancel()
        finally:
            lock.release()

    application = FastAPI(title="砚台 · AI 作文评阅", version="1.1.0", lifespan=lifespan)
    application.add_middleware(BodyLimitMiddleware)
    application.add_middleware(TrustedHostMiddleware, allowed_hosts=os.getenv("APP_ALLOWED_HOSTS", "localhost,127.0.0.1,[::1],testserver").split(","))

    @application.middleware("http")
    async def access_control(request: Request, call_next):
        path = request.url.path
        if path.startswith("/api/"):
            origin = request.headers.get("origin")
            if request.method not in {"GET", "HEAD", "OPTIONS"} and origin and urlsplit(origin).netloc != request.headers.get("host"):
                return JSONResponse({"detail": "拒绝跨站请求"}, status_code=403)
            if token and path not in {"/api/auth", "/api/login", "/api/health"}:
                supplied = request.headers.get("authorization", "").removeprefix("Bearer ") or request.cookies.get("access_token", "")
                if not hmac.compare_digest(supplied.encode(), token.encode()):
                    return JSONResponse({"detail": "请先输入访问口令"}, status_code=401)
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "same-origin"
        response.headers["X-Frame-Options"] = "DENY"
        if path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    def store() -> Store:
        return application.state.store

    def manager() -> JobManager:
        return application.state.manager

    def require(table: str, record_id: str) -> dict:
        record = store().get(table, record_id)
        if record is None:
            raise HTTPException(404, "记录不存在")
        return record

    def idle(exam_id: str) -> None:
        if manager().busy(exam_id):
            raise HTTPException(409, "该记录仍有任务运行，请等待完成或取消任务后修改")

    def exam_summary(exam: dict) -> dict:
        students = [store().score_view(student) for student in store().list("students", exam["id"])]
        scores = [student["score"] for student in students if student["score"] is not None]
        return {**exam, "stats": {"total": len(students), "scored": len(scores), "active": sum(student["status"] in ACTIVE for student in students), "review": sum(student.get("remark") == "建议人工复核" or student["status"] == "review" for student in students), "failed": sum(student["status"] == "failed" for student in students), "average": round(sum(scores) / len(scores), 1) if scores else None}}

    def add_exam(payload: ExamInput) -> dict:
        exam_id = identifier()
        exam = {**payload.model_dump(), "id": exam_id, "created_at": now(), "revision": 1, "materials": [], "folder": f"records/{now()[:10]}_{safe_name(payload.title)}_{exam_id[:8]}"}
        store().save("exams", exam)
        store().archive_exam(exam)
        return exam

    def add_student(exam: dict, student_no: str, name: str, images: list[dict], text: str = "", source: str = "") -> dict:
        student_id = identifier()
        folder = f"{exam['folder']}/students/{safe_name(student_no)}_{safe_name(name)}_{student_id[:8]}"
        student = {"id": student_id, "exam_id": exam["id"], "student_no": student_no, "name": name, "folder": folder, "images": save_images(store().resolve(folder), images, store().root), "text": text, "text_source": source, "reviewed": bool(text), "status": "ready" if text else "uploaded", "score": None, "remark": None, "score_locked": False, "ocr_illegible": False, "max_score": exam["max_score"], "error": "", "created_at": now(), "mode": None, "model": None, "scored_at": None, "exam_revision": exam["revision"]}
        store().save("students", student)
        store().archive_student(student)
        return student

    @application.get("/api/health")
    async def health():
        return {"status": "ok", "version": "1.1.0"}

    @application.get("/api/auth")
    async def auth(request: Request):
        return {"required": bool(token), "authenticated": not token or hmac.compare_digest(request.cookies.get("access_token", "").encode(), token.encode())}

    @application.post("/api/login")
    async def login(payload: LoginInput, request: Request):
        if token and not hmac.compare_digest(payload.token.encode(), token.encode()):
            raise HTTPException(401, "访问口令不正确")
        response = JSONResponse({"ok": True})
        response.set_cookie("access_token", payload.token, httponly=True, secure=request.url.scheme == "https", samesite="strict", max_age=43200)
        return response

    @application.get("/api/settings")
    async def get_settings():
        return store().settings()

    @application.put("/api/settings")
    async def set_settings(payload: SettingsInput):
        if manager().busy() or manager().material_requests:
            raise HTTPException(409, "有任务运行时不能更换模型配置")
        result = store().save_settings(payload)
        import asyncio
        manager().semaphore = asyncio.Semaphore(payload.concurrency)
        return result

    @application.get("/api/exams")
    async def list_exams():
        return [exam_summary(exam) for exam in store().list("exams")]

    @application.post("/api/exams", status_code=201)
    async def create_exam(payload: ExamInput):
        return exam_summary(add_exam(payload))

    @application.get("/api/exams/{exam_id}")
    async def get_exam(exam_id: str):
        return exam_summary(require("exams", exam_id))

    @application.put("/api/exams/{exam_id}")
    async def update_exam(exam_id: str, payload: ExamInput):
        exam = require("exams", exam_id)
        idle(exam_id)
        changed = any(exam[key] != getattr(payload, key) for key in ("topic", "reference", "rubric", "max_score"))
        if changed and any(store().final_score(student["id"]) for student in store().list("students", exam_id)):
            raise HTTPException(409, "已有作文生成分数，评阅依据已锁定；请新建作文记录使用不同依据")
        exam.update(payload.model_dump())
        if changed:
            exam["revision"] += 1
        with store().connect() as connection:
            store().write(connection, "exams", exam)
            if changed:
                for student in store().list("students", exam_id):
                    student.update(max_score=exam["max_score"], error="", status="ready" if student["text"] else "uploaded")
                    store().write(connection, "students", student)
        store().archive_exam(exam)
        if changed:
            for student in store().list("students", exam_id):
                store().archive_student(student)
        return exam_summary(exam)

    @application.get("/api/exams/{exam_id}/students")
    async def students(exam_id: str):
        require("exams", exam_id)
        return [store().score_view(student) for student in sorted(store().list("students", exam_id), key=lambda student: student["student_no"])]

    @application.post("/api/students/{student_id}/score-reviews", status_code=201)
    async def review_score(student_id: str, payload: ScoreReviewInput):
        student = require("students", student_id)
        idle(student["exam_id"])
        try:
            store().review_score(student, payload)
        except ScoreLockedError as error:
            raise HTTPException(409, str(error)) from None
        try:
            store().archive_student(student)
        except OSError:
            pass
        return store().score_view(student)

    @application.post("/api/exams/{exam_id}/students", status_code=201)
    async def upload_student(exam_id: str, name: str = Form(min_length=1, max_length=60), student_no: str = Form(min_length=1, max_length=60), files: list[UploadFile] = File()):
        exam = require("exams", exam_id)
        prepared = await read_images(files)
        exam = require("exams", exam_id)
        name, student_no = name.strip(), student_no.strip()
        if not name or not student_no:
            raise HTTPException(400, "姓名和考号不能为空")
        if any(student["student_no"] == student_no for student in store().list("students", exam_id)):
            raise HTTPException(409, "该考号已存在，请勿重复上传")
        return add_student(exam, student_no, name, prepared)

    @application.post("/api/exams/{exam_id}/import", status_code=201)
    async def bulk_import(exam_id: str, files: list[UploadFile] = File()):
        exam = require("exams", exam_id)
        prepared = await read_images(files, maximum=100)
        exam = require("exams", exam_id)
        groups = {}
        for image in prepared:
            match = re.fullmatch(r"([^_]{1,60})_([^_]{1,60})_(\d{1,3})", Path(image["name"]).stem)
            if not match:
                raise HTTPException(400, "批量图片请命名为 考号_姓名_页码.jpg，例如 001_张三_1.jpg")
            student_no, name, page = match.groups()
            student_no, name = student_no.strip(), name.strip()
            if not student_no or not name or int(page) < 1:
                raise HTTPException(400, "考号、姓名不能为空，页码必须从1开始")
            group = groups.setdefault(student_no, {"name": name, "pages": {}})
            if group["name"] != name or int(page) in group["pages"]:
                raise HTTPException(400, f"考号 {student_no} 存在重名或重复页码")
            group["pages"][int(page)] = image
        existing = {student["student_no"] for student in store().list("students", exam_id)}
        for student_no, group in groups.items():
            if student_no in existing:
                raise HTTPException(409, f"考号 {student_no} 已存在，本次未导入")
            if len(group["pages"]) > 20 or sorted(group["pages"]) != list(range(1, len(group["pages"]) + 1)):
                raise HTTPException(400, f"考号 {student_no} 页码必须从1连续递增，且不超过20页")
        return [add_student(exam, student_no, group["name"], [image for _, image in sorted(group["pages"].items())]) for student_no, group in groups.items()]

    @application.put("/api/students/{student_id}/text")
    async def update_text(student_id: str, payload: TextInput):
        student = require("students", student_id)
        if store().final_score(student_id):
            raise HTTPException(409, "该作文已经生成分数，原文和成绩均已锁定")
        if student["status"] in ACTIVE:
            raise HTTPException(409, "任务运行中，不能修改作文")
        source = student.get("text_source", "") if payload.text == student["text"] else "manual"
        if source == "demo":
            raise HTTPException(409, "旧版演示文本不可确认，请重新识别真实图片")
        student.update(text=payload.text, reviewed=payload.reviewed, text_source=source, score=None, scored_at=None, error="", status="ready", review_reasons=[])
        store().save("students", student)
        store().archive_student(student)
        return student

    @application.get("/api/students/{student_id}/images/{page}")
    async def image(student_id: str, page: int):
        student = require("students", student_id)
        if not 1 <= page <= len(student["images"]):
            raise HTTPException(404, "图片不存在")
        return FileResponse(store().resolve(student["images"][page - 1]["path"]), media_type="image/jpeg")

    @application.post("/api/exams/{exam_id}/materials")
    async def material(exam_id: str, kind: str = Form(), files: list[UploadFile] = File()):
        exam = require("exams", exam_id)
        if kind not in {"topic", "reference"}:
            raise HTTPException(400, "材料类型不正确")
        prepared = await read_images(files, maximum=10)
        material_id = identifier()
        images = save_images(store().resolve(exam["folder"]) / "materials" / material_id, prepared, store().root)
        config = store().settings(secrets=True)
        manager().material_requests += 1
        try:
            async with manager().semaphore:
                recognized = await ChatCompletionsProvider(manager().client, config).ocr([store().resolve(image["path"]) for image in images], kind)
                text = recognized.text
        except ProviderError as error:
            raise HTTPException(502, str(error)) from None
        finally:
            manager().material_requests -= 1
        exam = require("exams", exam_id)
        result = {"id": material_id, "kind": kind, "images": images, "text": text, "mode": config["mode"], "created_at": now()}
        exam["materials"].append(result)
        store().save("exams", exam)
        store().archive_exam(exam)
        return result

    @application.post("/api/exams/{exam_id}/run", status_code=202)
    async def run(exam_id: str, payload: RunInput):
        exam = require("exams", exam_id)
        if exam["max_score"] != 60:
            raise HTTPException(409, "V1.1仅支持60分制，旧记录仅供查阅，请新建记录")
        if payload.action != "ocr" and not exam["topic"].strip():
            raise HTTPException(400, "请先填写并保存作文题目")
        candidates = store().list("students", exam_id)
        if payload.student_ids:
            selected = set(payload.student_ids)
            if selected - {student["id"] for student in candidates}:
                raise HTTPException(400, "所选考生不属于本作文记录")
            candidates = [student for student in candidates if student["id"] in selected]
        if len(candidates) > 1000:
            raise HTTPException(400, "单次最多处理1000份作文，请分批选择")
        config = store().settings(secrets=True)
        accepted, skipped = [], []
        for student in candidates:
            reason = ""
            if student["status"] in ACTIVE:
                reason = "任务已在运行"
            elif store().final_score(student["id"]) or student["score"] is not None:
                reason = "该作文已评分并锁定，不可再次评阅"
            elif payload.action == "grade" and not student["text"]:
                reason = "尚未识别文本"
            elif payload.action == "ocr" and not student["images"]:
                reason = "没有作文图片"
            elif payload.action != "ocr" and student["status"] == "review":
                reason = "请先打开作文详情，核对原图并确认文本"
            elif config["mode"] == "live" and payload.action != "ocr" and student.get("text_source") == "demo":
                reason = "请先重新识别，演示文本不能用于正式评分"
            if reason:
                skipped.append({"name": student["name"], "reason": reason})
            else:
                accepted.append(student)
        if not accepted:
            raise HTTPException(400, skipped[0]["reason"] if skipped else "请先上传作文")
        if config["mode"] == "live":
            needs_ocr = payload.action == "ocr" or any(not student["text"] for student in accepted)
            if needs_ocr and not config["ocr"].get("api_key"):
                raise HTTPException(400, "请先配置图像识别 API Key")
            if payload.action != "ocr" and not config["grading"].get("api_key"):
                raise HTTPException(400, "请先配置评分 API Key")
        try:
            return {"jobs": manager().enqueue(exam, accepted, payload.action, config), "skipped": skipped}
        except ScoreLockedError as error:
            raise HTTPException(409, str(error)) from None

    @application.get("/api/exams/{exam_id}/jobs")
    async def jobs(exam_id: str):
        require("exams", exam_id)
        return store().list("jobs", exam_id)[:200]

    @application.post("/api/exams/{exam_id}/cancel")
    async def cancel(exam_id: str):
        require("exams", exam_id)
        return {"cancelled": await manager().cancel(exam_id)}

    @application.get("/api/exams/{exam_id}/export.xlsx")
    def export_excel(exam_id: str):
        exam = require("exams", exam_id)
        students = [store().score_view(student) for student in sorted(store().list("students", exam_id), key=lambda student: student["student_no"])]
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = "作文成绩"
        sheet.append(["编号", "姓名", "得分", "备注", "成绩版本", "原始分", "复核人", "复核原因", "生效时间"])
        for student in students:
            latest = student["score_reviews"][-1] if student["score_reviews"] else {}
            sheet.append([student["student_no"], student["name"], student["score"], student.get("remark") if student["score"] is not None else None, f"复核v{student['score_version']}" if student["score_version"] else "原始" if student["score"] is not None else None, student["original_score"], latest.get("actor"), latest.get("reason"), latest.get("effective_at")])
        sheet.auto_filter.ref = sheet.dimensions
        sheet.freeze_panes = "C2"
        for column, width in zip("ABCD", [20, 16, 12, 24]):
            sheet.column_dimensions[column].width = width
        for page in workbook:
            for row in page:
                for cell in row:
                    if isinstance(cell.value, str):
                        cell.data_type = "s"
                    cell.alignment = Alignment(vertical="top", wrap_text=True)
                    cell.font = Font(name="Microsoft YaHei", size=11)
            for cell in page[1]:
                cell.fill = PatternFill("solid", fgColor="216B55")
                cell.font = Font(name="Microsoft YaHei", color="FFFFFF", bold=True)
            page.row_dimensions[1].height = 28
        output = io.BytesIO()
        workbook.save(output)
        return StreamingResponse(iter([output.getvalue()]), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(safe_name(exam['title']) + '_成绩.xlsx')}"})

    @application.get("/api/exams/{exam_id}/archive.zip")
    def archive(exam_id: str):
        exam = require("exams", exam_id)
        idle(exam_id)
        if manager().material_requests:
            raise HTTPException(409, "请等待材料识别结束后打包")
        buffer = tempfile.SpooledTemporaryFile(max_size=8 * 1024 * 1024)
        folder = store().resolve(exam["folder"])
        for student in store().list("students", exam_id):
            store().archive_student(student)
        with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive_file:
            for path in folder.rglob("*"):
                if path.is_file() and not path.name.endswith(".tmp"):
                    archive_file.write(path, path.relative_to(folder.parent))
        buffer.seek(0)

        def chunks():
            try:
                while chunk := buffer.read(1024 * 1024):
                    yield chunk
            finally:
                buffer.close()

        return StreamingResponse(chunks(), media_type="application/zip", headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(safe_name(exam['title']) + '_归档.zip')}"})

    dist = PROJECT_ROOT / "frontend" / "dist"
    if dist.exists():
        application.mount("/", StaticFiles(directory=dist, html=True), name="frontend")
    return application


app = create_app()
