import asyncio
import io
import json
import sqlite3
import time
import zipfile

import httpx
import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from PIL import Image

from backend.app.main import create_app
from backend.app.models import SettingsInput
from backend.app.store import ScoreLockedError, Store
from backend.app.providers import ChatCompletionsProvider, GradeResult, ProviderError, parse_grade


ORIGINAL_COMPLETE = ChatCompletionsProvider.complete


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.delenv("APP_ACCESS_TOKEN", raising=False)
    monkeypatch.delenv("GRADING_API_KEY", raising=False)
    monkeypatch.delenv("OCR_API_KEY", raising=False)
    async def fake_complete(self, kind, messages, max_tokens, json_output=False):
        await asyncio.sleep(0.06)
        if kind == "grading":
            if max_tokens == 1024:
                return starting_decision(52)
            return grading_json(overall_band=2)
        return json.dumps({"text": "测试转录原文。" * 100, "illegible": False, "missing_pages": False}, ensure_ascii=False) if json_output else "测试材料转录"
    monkeypatch.setattr(ChatCompletionsProvider, "complete", fake_complete)
    with TestClient(create_app(tmp_path)) as connection:
        config = SettingsInput().model_dump()
        for kind in ("grading", "ocr"):
            config[kind]["api_key"] = "test-key"
        connection.put("/api/settings", json=config)
        yield connection


def picture(name="essay.png"):
    output = io.BytesIO()
    Image.new("RGB", (100, 120), "white").save(output, "PNG")
    return ("files", (name, output.getvalue(), "image/png"))


def new_exam(client, **overrides):
    response = client.post("/api/exams", json={"title": "语文月考", "topic": "谈谈探索与成长", **overrides})
    assert response.status_code == 201, response.text
    return response.json()


def upload(client, exam, number="001", name="张三"):
    response = client.post(f"/api/exams/{exam['id']}/students", data={"name": name, "student_no": number}, files=[picture()])
    assert response.status_code == 201, response.text
    return response.json()



def seed_exam(client):
    exam = new_exam(client)
    for index in range(6):
        student = upload(client, exam, number=str(index), name="测试考生" + str(index))
        client.put(f"/api/students/{student['id']}/text", json={"text": "测试作文" + str(index) + "探索与成长。" * 100})
    return exam

def wait_jobs(client, exam_id):
    deadline = time.monotonic() + 8
    while time.monotonic() < deadline:
        result = client.get(f"/api/exams/{exam_id}/jobs").json()
        if result and all(job["status"] not in {"queued", "ocr", "grading"} for job in result):
            return result
        time.sleep(0.03)
    pytest.fail("Jobs did not finish")


def test_image_ocr_auto_score_export_and_archive(client):
    exam = new_exam(client)
    student = upload(client, exam)
    folder = client.app.state.store.root / student["folder"]
    assert (folder / "originals").is_dir()
    assert client.get(f"/api/students/{student['id']}/images/1").headers["content-type"] == "image/jpeg"
    assert client.post(f"/api/exams/{exam['id']}/run", json={}).status_code == 202
    assert wait_jobs(client, exam["id"])[0]["status"] == "scored"
    saved = json.loads((folder / "score.json").read_text("utf-8"))
    assert type(saved["score"]) is int and 0 <= saved["score"] <= 60
    assert saved["remark"] == "-" and saved["score_locked"] is True
    assert saved["mode"] == "live"
    assert "测试转录" in (folder / "essay.txt").read_text("utf-8")
    assert len(list((folder / "attempts").glob("*.json"))) >= 3
    workbook = load_workbook(io.BytesIO(client.get(f"/api/exams/{exam['id']}/export.xlsx").content))
    assert workbook.sheetnames == ["作文成绩"]
    assert [cell.value for cell in workbook.active[1]][:4] == ["编号", "姓名", "得分", "备注"]
    assert workbook.active.max_column == 9
    assert workbook.active["A2"].value == "001"
    assert workbook.active["C2"].value == saved["score"]
    assert workbook.active["D2"].value == "-"
    assert workbook.active.freeze_panes == "C2"
    archive = zipfile.ZipFile(io.BytesIO(client.get(f"/api/exams/{exam['id']}/archive.zip").content))
    assert any(path.endswith("score.json") for path in archive.namelist())
    assert any("originals" in path for path in archive.namelist())
    assert not any("secrets" in path for path in archive.namelist())


def test_bulk_import_groups_pages_and_is_validated_before_writing(client):
    exam = new_exam(client)
    response = client.post(f"/api/exams/{exam['id']}/import", files=[picture("002_李四_2.png"), picture("001_张三_1.png"), picture("002_李四_1.png")])
    assert response.status_code == 201
    student = next(student for student in response.json() if student["student_no"] == "002")
    assert [image["name"] for image in student["images"]] == ["002_李四_1.png", "002_李四_2.png"]
    invalid = client.post(f"/api/exams/{exam['id']}/import", files=[picture("003_王五_1.png"), picture("bad.png")])
    assert invalid.status_code == 400
    assert len(client.get(f"/api/exams/{exam['id']}/students").json()) == 2
    assert client.post(f"/api/exams/{exam['id']}/import", files=[picture("003_王五_2.png")]).status_code == 400


def test_corrupt_upload_and_duplicate_candidate(client):
    exam = new_exam(client)
    assert client.post(f"/api/exams/{exam['id']}/students", data={"name": "张三", "student_no": "001"}, files=[("files", ("fake.png", b"not an image", "image/png"))]).status_code == 400
    upload(client, exam)
    assert client.post(f"/api/exams/{exam['id']}/students", data={"name": "李四", "student_no": "001"}, files=[picture()]).status_code == 409


def test_scored_students_and_exam_criteria_are_permanently_locked(client):
    exam = seed_exam(client)
    client.post(f"/api/exams/{exam['id']}/run", json={})
    wait_jobs(client, exam["id"])
    before = client.get(f"/api/exams/{exam['id']}/students").json()
    payload = {key: exam[key] for key in ("title", "subject", "max_score", "topic", "reference", "rubric", "require_review")}
    payload["topic"] = "改变评分题目"
    assert client.put(f"/api/exams/{exam['id']}", json=payload).status_code == 409
    for action in ("ocr", "grade", "pipeline"):
        assert client.post(f"/api/exams/{exam['id']}/run", json={"action": action, "force": True}).status_code == 400
    assert client.put(f"/api/students/{before[0]['id']}/text", json={"text": "修改原文"}).status_code == 409
    after = client.get(f"/api/exams/{exam['id']}/students").json()
    assert before == after
    assert len(client.get(f"/api/exams/{exam['id']}/jobs").json()) == 6
    altered = dict(before[0], score=1)
    with pytest.raises(ScoreLockedError):
        client.app.state.store.save("students", altered)


def test_new_students_do_not_trigger_old_students_again(client):
    exam = new_exam(client)
    first = upload(client, exam)
    client.post(f"/api/exams/{exam['id']}/run", json={})
    wait_jobs(client, exam["id"])
    first_score = client.app.state.store.final_score(first["id"])
    second = upload(client, exam, number="002", name="李四")
    response = client.post(f"/api/exams/{exam['id']}/run", json={"force": True})
    assert response.status_code == 202
    assert [job["student_id"] for job in response.json()["jobs"]] == [second["id"]]
    assert len(response.json()["skipped"]) == 1
    wait_jobs(client, exam["id"])
    assert client.app.state.store.final_score(first["id"]) == first_score
    assert len(client.get(f"/api/exams/{exam['id']}/jobs").json()) == 2


def test_cancel_and_duplicate_requests(client, monkeypatch):
    async def blocked_grade(self, text, exam, illegible=False, *, unreviewed_ocr=False):
        await asyncio.sleep(30)
    monkeypatch.setattr(ChatCompletionsProvider, "grade", blocked_grade)
    exam = seed_exam(client)
    assert client.post(f"/api/exams/{exam['id']}/run", json={}).status_code == 202
    assert client.post(f"/api/exams/{exam['id']}/run", json={}).status_code == 400
    assert client.put("/api/settings", json=SettingsInput().model_dump()).status_code == 409
    assert client.post(f"/api/exams/{exam['id']}/cancel").status_code == 200
    assert all(job["status"] == "cancelled" for job in wait_jobs(client, exam["id"]))


def test_excel_formula_injection_and_missing_score(client):
    exam = new_exam(client, title="=HYPERLINK(1)")
    upload(client, exam, number="001", name="=1+1")
    workbook = load_workbook(io.BytesIO(client.get(f"/api/exams/{exam['id']}/export.xlsx").content))
    assert workbook.active["B2"].value == "=1+1"
    assert workbook.active["B2"].data_type == "s"
    assert workbook.active["C2"].value is None
    assert workbook.active["D2"].value is None


def test_settings_do_not_return_api_keys(client):
    config = SettingsInput().model_dump()
    config["grading"]["api_key"] = "secret-test-value"
    response = client.put("/api/settings", json=config)
    assert response.status_code == 200
    assert "secret-test-value" not in response.text
    assert response.json()["grading"]["has_key"] is True
    assert "secret-test-value" not in client.get("/api/settings").text
    config["grading"]["api_key"] = ""
    client.put("/api/settings", json=config)
    assert client.app.state.store.settings(secrets=True)["grading"]["api_key"] == "secret-test-value"
    config["grading"]["clear_key"] = True
    assert client.put("/api/settings", json=config).json()["grading"]["has_key"] is False


def test_token_auth_and_cross_site_protection(tmp_path, monkeypatch):
    monkeypatch.setenv("APP_ACCESS_TOKEN", "local-passphrase")
    with TestClient(create_app(tmp_path)) as client:
        assert client.get("/api/exams").status_code == 401
        assert client.post("/api/login", json={"token": "wrong"}).status_code == 401
        assert client.post("/api/login", json={"token": "local-passphrase"}).status_code == 200
        assert client.get("/api/exams").status_code == 200
        assert client.post("/api/demo", headers={"Origin": "https://untrusted.invalid"}).status_code == 403


def band_decision(band, score):
    return json.dumps({"overall_band": band, "base_score": score, "reason": "分层论证，前后呼应。"}, ensure_ascii=False)


def starting_decision(base):
    reply = {"eligible": base >= 48, "reason": "根据本文的审题和论证表现判定。"}
    if base >= 48:
        reply["bonus"] = base - 48
    else:
        reply["below_score"] = base
    return json.dumps(reply, ensure_ascii=False)


def grading_json(score=52, remark="-", language_unclear=False, punctuation_errors=0, *, overall_band=None):
    numeric = score if type(score) in (int, float) else 52
    content = min(20, max(0, numeric))
    expression = min(20, max(0, numeric - content))
    development = numeric - content - expression
    reply = {"score": score, "content": content, "expression": expression, "development": development, "evidence": {"content": "内容证据", "expression": "表达证据", "development": "发展证据"}, "deductions": [], "remark": remark, "language_unclear": language_unclear, "punctuation_errors": punctuation_errors}
    if overall_band is not None:
        reply.update(overall_band=overall_band, base_score=content + expression + development)
    return json.dumps(reply, ensure_ascii=False)

@pytest.mark.parametrize("content", ["52", "", "NaN", '{"score":52}', '```json\n{}\n```', grading_json(61), grading_json(-1), grading_json(52.5), grading_json(True), grading_json("52"), grading_json(remark="优秀"), grading_json(punctuation_errors=-1), grading_json(language_unclear="false")])
def test_invalid_results_never_silently_coerced(content):
    with pytest.raises(ProviderError):
        parse_grade(content, 60)


@pytest.mark.parametrize("errors,unclear,illegible,remark", [(5, False, False, "-"), (6, False, False, "建议人工复核"), (7, False, False, "建议人工复核"), (0, True, False, "建议人工复核"), (0, False, True, "建议人工复核")])
def test_remark_rules_and_six_error_boundary(errors, unclear, illegible, remark):
    result = parse_grade(grading_json(0, language_unclear=unclear, punctuation_errors=errors), 60, illegible)
    assert result.score == 0
    assert result.remark == remark


def test_compatible_provider_independent_messages_and_retries():
    requests = []
    async def execute():
        async def respond(request):
            requests.append(json.loads(request.content))
            if len(requests) == 1:
                return httpx.Response(429, headers={"Retry-After": "0"})
            return httpx.Response(200, json={"choices": [{"message": {"content": grading_json(51)}, "finish_reason": "stop"}]})
        config = SettingsInput(mode="live").model_dump()
        config["grading"].update(api_key="test-key", provider="compatible", base_url="https://mock.example/v1")
        exam = {"topic": "成长", "reference": "探索", "rubric": "按内容评分", "max_score": 60}
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            provider = ChatCompletionsProvider(client, config)
            assert (await provider.grade("第一位考生的文章", exam)).score == 51
            assert (await provider.grade("第二位考生的文章", exam)).score == 51
    asyncio.run(execute())
    assert len(requests) == 3
    assert all(len(payload["messages"]) == 2 for payload in requests)
    assert "第一位" not in json.dumps(requests[-1], ensure_ascii=False)
    assert "thinking" not in requests[-1]


def test_provider_rejects_truncated_output():
    async def execute():
        config = SettingsInput(mode="live").model_dump()
        config["grading"]["api_key"] = "test"
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda request: httpx.Response(200, json={"choices": [{"message": {"content": "5"}, "finish_reason": "length"}]}))) as client:
            with pytest.raises(ProviderError, match="不完整"):
                await ChatCompletionsProvider(client, config).complete("grading", [], 32)
    asyncio.run(execute())


def test_concurrency_is_bounded_and_contexts_are_independent(client, monkeypatch):
    exam = seed_exam(client)
    config = SettingsInput(concurrency=2)
    client.put("/api/settings", json=config.model_dump())
    in_flight = 0
    peak = 0
    seen = []
    async def fake_grade(self, text, rubric, illegible=False, *, unreviewed_ocr=False):
        nonlocal in_flight, peak
        in_flight += 1
        peak = max(peak, in_flight)
        seen.append(text)
        await asyncio.sleep(0.08)
        in_flight -= 1
        return parse_grade(grading_json(48), 60)
    monkeypatch.setattr(ChatCompletionsProvider, "grade", fake_grade)
    client.post(f"/api/exams/{exam['id']}/run", json={})
    wait_jobs(client, exam["id"])
    assert peak == 2
    assert len(set(seen)) == 6
    assert client.get(f"/api/exams/{exam['id']}").json()["stats"]["scored"] == 6


def test_restart_marks_interrupted_jobs_and_repairs_archive(client):
    exam = new_exam(client)
    student = upload(client, exam)
    store = client.app.state.store
    store.save("jobs", {"id": "interrupted-job", "exam_id": exam["id"], "student_id": student["id"], "status": "grading"})
    client.app.state.manager.recover()
    assert store.get("jobs", "interrupted-job")["status"] == "failed"
    assert store.get("students", student["id"])["score"] is None
    assert "服务曾中断" in store.get("students", student["id"])["error"]


def test_path_traversal_and_cross_exam_rejected(client):
    exam = new_exam(client, title="../../非法/名称")
    student = upload(client, exam, number="../001", name="../张三")
    assert client.app.state.store.resolve(student["folder"]).is_relative_to(client.app.state.store.root)
    with pytest.raises(ValueError):
        client.app.state.store.resolve("../../outside")
    other = new_exam(client)
    assert client.post(f"/api/exams/{other['id']}/run", json={"student_ids": [student["id"]]}).status_code == 400


def test_material_images_are_archived_and_do_not_overwrite_teacher_draft(client):
    exam = new_exam(client)
    result = client.post(f"/api/exams/{exam['id']}/materials", data={"kind": "reference"}, files=[picture()])
    assert result.status_code == 200
    assert "测试材料" in result.json()["text"]
    stored = client.get(f"/api/exams/{exam['id']}").json()
    assert stored["reference"] == ""
    assert len(stored["materials"]) == 1


def test_live_mode_rejects_demo_transcripts_and_missing_keys(client):
    assert client.post("/api/demo").status_code in (404, 405)
    assert client.put("/api/settings", json={**SettingsInput().model_dump(), "mode": "demo"}).status_code == 422
    exam = new_exam(client)
    student = upload(client, exam)
    store = client.app.state.store
    store.save("students", dict(student, text="旧版演示文本", text_source="demo"))
    result = client.post(f"/api/exams/{exam['id']}/run", json={})
    assert result.status_code == 400 and "演示文本" in result.json()["detail"]
    assert client.put(f"/api/students/{student['id']}/text", json={"text": "旧版演示文本"}).status_code == 409
    config = SettingsInput().model_dump()
    for kind in ("grading", "ocr"):
        config[kind]["clear_key"] = True
    client.put("/api/settings", json=config)
    other = new_exam(client)
    upload(client, other)
    result = client.post(f"/api/exams/{other['id']}/run", json={})
    assert result.status_code == 400 and "API Key" in result.json()["detail"]

def test_auto_pipeline_when_teacher_disables_review(client):
    exam = new_exam(client, require_review=False)
    upload(client, exam)
    client.post(f"/api/exams/{exam['id']}/run", json={})
    assert wait_jobs(client, exam["id"])[0]["status"] == "scored"


def test_live_vision_and_grading_use_separate_requests(client, monkeypatch):
    captured = []
    async def fake_post(self, url, **arguments):
        captured.append((url, arguments))
        content = arguments["json"]["messages"][1]["content"]
        if isinstance(content, list):
            reply = {"text": "逐页识别。" * 100, "illegible": False, "missing_pages": False}
        elif arguments["json"]["max_tokens"] == 1024:
            reply = json.loads(starting_decision(53))
        else:
            reply = json.loads(grading_json(53, overall_band=2))
        result = json.dumps({"type": "json_object", **reply}, ensure_ascii=False)
        return httpx.Response(200, json={"choices": [{"message": {"content": result}, "finish_reason": "stop"}]})
    monkeypatch.setattr(ChatCompletionsProvider, "complete", ORIGINAL_COMPLETE)
    monkeypatch.setattr(httpx.AsyncClient, "post", fake_post)
    config = SettingsInput().model_dump()
    config["grading"].update(api_key="grading-test-key", base_url="https://grading.example/v1", provider="compatible")
    config["ocr"].update(api_key="ocr-test-key", base_url="https://vision.example/v1", provider="compatible")
    client.put("/api/settings", json=config)
    exam = new_exam(client)
    student = client.post(f"/api/exams/{exam['id']}/students", data={"name": "张三", "student_no": "001"}, files=[picture("page1.png"), picture("page2.png")]).json()
    client.post(f"/api/exams/{exam['id']}/run", json={})
    assert wait_jobs(client, exam["id"])[0]["status"] == "scored"
    assert len(captured) == 4
    assert [request["json"]["temperature"] for _, request in captured] == [0, 0, 0.2, 0.2]
    assert captured[0][0] == captured[1][0] == "https://vision.example/v1/chat/completions"
    assert captured[2][0] == captured[3][0] == "https://grading.example/v1/chat/completions"
    for _, request in captured[:2]:
        images = [part for part in request["json"]["messages"][1]["content"] if part["type"] == "image_url"]
        assert len(images) == 1
        assert images[0]["image_url"]["url"].startswith("data:image/jpeg;base64,")
    assert "张三" not in json.dumps(captured[2:], ensure_ascii=False)
    prompt = captured[3][1]["json"]["messages"][0]["content"]
    assert '"score":48' not in prompt
    assert [request["json"]["max_tokens"] for _, request in captured[2:]] == [1024, 4096]
    saved = client.app.state.store.get("students", student["id"])
    assert saved["score"] == 53 and saved["mode"] == "live" and saved["text_source"] == "live"
    assert saved["grading_details"]["overall_band"] == 2 and saved["grading_details"]["base_score"] == 53
    assert len(saved["ocr_pages"]) == 2 and saved["grading_details"]["score"] == 53

def test_invalid_live_score_is_failed_without_fabrication(client, monkeypatch):
    async def fake_grade(self, text, exam, illegible=False, *, unreviewed_ocr=False):
        return parse_grade("52分，因为……", exam["max_score"])
    monkeypatch.setattr(ChatCompletionsProvider, "grade", fake_grade)
    exam = seed_exam(client)
    client.post(f"/api/exams/{exam['id']}/run", json={})
    assert all(job["status"] == "failed" for job in wait_jobs(client, exam["id"]))
    assert all(student["score"] is None for student in client.get(f"/api/exams/{exam['id']}/students").json())
    assert client.get(f"/api/exams/{exam['id']}").json()["stats"]["scored"] == 0


def test_legacy_scores_migrate_to_locks(client):
    exam = new_exam(client)
    student = upload(client, exam)
    student.update(score=45, status="scored", scored_at="2026-11-07T00:00:00Z")
    client.app.state.store.save("students", student)
    migrated = Store(client.app.state.store.root)
    result = migrated.get("students", student["id"])
    assert result["score"] == 45 and result["remark"] == "-" and result["score_locked"]
    assert migrated.final_score(student["id"])["score"] == 45
    assert Store(migrated.root).final_score(student["id"])["score"] == 45


def test_successful_score_survives_archive_failure(client, monkeypatch):
    exam = new_exam(client)
    student = upload(client, exam)
    original = client.app.state.store.archive_student
    def fail_after_score(record):
        if record.get("score") is not None:
            raise OSError("simulated full disk")
        return original(record)
    monkeypatch.setattr(client.app.state.store, "archive_student", fail_after_score)
    client.post(f"/api/exams/{exam['id']}/run", json={})
    assert wait_jobs(client, exam["id"])[0]["status"] == "scored"
    assert client.app.state.store.final_score(student["id"]) is not None
    assert client.post(f"/api/exams/{exam['id']}/run", json={"force": True}).status_code == 400
    monkeypatch.setattr(client.app.state.store, "archive_student", original)
    client.app.state.manager.recover()
    saved = json.loads((client.app.state.store.resolve(student["folder"]) / "score.json").read_text("utf-8"))
    assert saved["score_locked"] is True and saved["score"] is not None


def test_old_confirmation_flag_cannot_reenable_manual_gate(client):
    assert client.post("/api/exams", json={"title": "旧配置", "require_review": True}).status_code == 422


def test_zero_score_remains_locked_after_restart(client, monkeypatch):
    async def zero_grade(self, text, exam, illegible=False, *, unreviewed_ocr=False):
        return parse_grade(grading_json(score=0), exam["max_score"])
    monkeypatch.setattr(ChatCompletionsProvider, "grade", zero_grade)
    exam = new_exam(client)
    student = upload(client, exam)
    client.post(f"/api/exams/{exam['id']}/run", json={})
    assert wait_jobs(client, exam["id"])[0]["score"] == 0
    restarted = Store(client.app.state.store.root)
    assert restarted.final_score(student["id"])["score"] == 0
    assert restarted.get("students", student["id"])["score_locked"] is True
    assert client.post(f"/api/exams/{exam['id']}/run", json={"force": True}).status_code == 400
    workbook = load_workbook(io.BytesIO(client.get(f"/api/exams/{exam['id']}/export.xlsx").content))
    assert workbook.active["C2"].value == 0


@pytest.mark.parametrize("statement", ["UPDATE final_scores SET body='{}' WHERE student_id=?", "DELETE FROM final_scores WHERE student_id=?"])
def test_database_forbids_overwriting_or_removing_final_scores(client, statement):
    exam = new_exam(client)
    student = upload(client, exam)
    client.post(f"/api/exams/{exam['id']}/run", json={})
    wait_jobs(client, exam["id"])
    store = client.app.state.store
    original = store.final_score(student["id"])
    with pytest.raises(sqlite3.IntegrityError, match="immutable"):
        with store.connect() as connection:
            connection.execute(statement, (student["id"],))
    assert store.final_score(student["id"]) == original


def test_migration_restores_historical_score_and_preserves_pending_review(client):
    exam = new_exam(client)
    scored = upload(client, exam)
    pending = upload(client, exam, number="002", name="李四")
    store = client.app.state.store
    store.save("exams", dict(exam, require_review=True))
    store.save("students", dict(pending, text="待评分原文", status="review"))
    store.save("jobs", {"id": "legacy-job", "exam_id": exam["id"], "student_id": scored["id"], "status": "scored", "score": 0, "finished_at": "2026-11-07T00:00:00Z"})
    migrated = Store(store.root)
    assert migrated.get("exams", exam["id"])["require_review"] is False
    assert migrated.final_score(scored["id"])["score"] == 0
    assert migrated.get("students", scored["id"])["score_locked"] is True
    assert migrated.get("students", pending["id"])["status"] == "review"
    assert migrated.final_score(pending["id"]) is None
