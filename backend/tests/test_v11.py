import io
import json
import sqlite3

import pytest
from openpyxl import load_workbook

from backend.app.models import PREVIOUS_STARTING_RUBRIC, SIX_BAND_RUBRIC, SettingsInput
from backend.app.providers import ChatCompletionsProvider, OCRResult, ProviderError, parse_grade, parse_starting_grade
from backend.app.store import Store
from backend.tests.test_system import band_decision, client, grading_json, new_exam, picture, starting_decision, upload, wait_jobs


@pytest.mark.parametrize("maximum", [50, 80, 150])
def test_only_sixty_points(client, maximum):
    assert client.post("/api/exams", json={"title": "非60分", "max_score": maximum}).status_code == 422


@pytest.mark.parametrize("rubric,band,base,penalty", [
    pytest.param(None, 2, 48, 2, id="new-default-before-title-deduction"),
    pytest.param(None, 5, 32, 0, id="new-default-off-topic"),
    pytest.param(PREVIOUS_STARTING_RUBRIC, 2, 50, 0, id="previous-48-point-default"),
    pytest.param(SIX_BAND_RUBRIC, 3, 45, 0, id="previous-six-band"),
    pytest.param("根据题目规定的写作任务评分。", None, 40, 0, id="teacher-rubric"),
])
def test_starting_score_is_scoped_to_the_exam_rubric(client, monkeypatch, rubric, band, base, penalty):
    uses_starting_score = rubric in (None, PREVIOUS_STARTING_RUBRIC)
    exam = new_exam(client, **({"rubric": rubric} if rubric is not None else {}))
    student = upload(client, exam)
    response = client.put(f"/api/students/{student['id']}/text", json={"text": "教师已经核对过的考生正文。"})
    assert response.is_success
    requests = []

    async def complete(self, kind, messages, max_tokens, json_output=False):
        requests.append((max_tokens, messages[0]["content"]))
        if max_tokens == 1024:
            return starting_decision(base) if uses_starting_score else band_decision(band, base)
        reply = json.loads(grading_json(base, overall_band=band))
        if penalty:
            reply["deductions"] = [{"location": "标题", "reason": "未拟标题", "rule": "缺标题扣2分", "points": penalty}]
            del reply["score"]
        return json.dumps(reply, ensure_ascii=False)

    monkeypatch.setattr(ChatCompletionsProvider, "complete", complete)
    assert client.post(f"/api/exams/{exam['id']}/run", json={"action": "grade"}).status_code == 202
    job = wait_jobs(client, exam["id"])[0]
    assert job["status"] == "scored", job["error"]
    assert job["score"] == base - penalty
    assert [limit for limit, _ in requests] == ([1024, 4096] if band is not None else [4096])
    for _, prompt in requests:
        assert ("48分起评" in prompt) == uses_starting_score
        assert ("阅卷经验优先" in prompt) == (rubric is None)
        if uses_starting_score:
            assert "不围绕任何默认分数微调" not in prompt


@pytest.mark.parametrize("base,band", [(48, 2), (53, 2), (54, 1), (60, 1), (47, 3), (41, 4), (35, 5), (0, 6)])
def test_conditional_starting_score_and_band(base, band):
    grade = parse_starting_grade(starting_decision(base))
    assert (grade.base_score, grade.overall_band) == (base, band)


@pytest.mark.parametrize("fields", [
    {"eligible": True, "bonus": -1}, {"eligible": True, "bonus": 13},
    {"eligible": False, "below_score": -1}, {"eligible": False, "below_score": 48},
    {"eligible": True, "bonus": 0, "below_score": 47}, {"eligible": False, "below_score": 47, "bonus": 0},
    {"eligible": True, "below_score": 45}, {"eligible": False, "bonus": 0},
    {"eligible": "true", "bonus": 0}, {"eligible": 1, "bonus": 0}, {"eligible": 0, "below_score": 45},
    {"eligible": True, "bonus": True}, {"eligible": False, "below_score": False},
])
def test_invalid_starting_grade_is_rejected(fields):
    with pytest.raises(ProviderError):
        parse_starting_grade(json.dumps({**fields, "reason": "本篇转录完整。"}, ensure_ascii=False))


@pytest.mark.parametrize("poetry", [True, False])
def test_poetry_referral_and_prose_with_quotation(client, monkeypatch, poetry):
    exam = new_exam(client, rubric="写成诗歌的，一律提交专家组处理。")
    student = upload(client, exam)
    text = "雨落窗前\n风过竹林" if poetry else "李白写过“举头望明月”。这句诗让我想起父亲离家的那个秋天。"
    assert client.put(f"/api/students/{student['id']}/text", json={"text": text, "reviewed": True}).is_success
    calls = []

    async def complete(self, kind, messages, max_tokens, json_output=False):
        calls.append(kind)
        assert "poetry_expert_review" in messages[0]["content"]
        return '{"decision":"poetry_expert_review"}' if poetry else grading_json()

    monkeypatch.setattr(ChatCompletionsProvider, "complete", complete)
    assert client.post(f"/api/exams/{exam['id']}/run", json={"action": "grade"}).status_code == 202
    job = wait_jobs(client, exam["id"])[0]
    assert calls == ["grading"]
    store = client.app.state.store
    if poetry:
        assert job["status"] == "review"
        assert "提交专家组" in job["error"]
        assert store.get("students", student["id"])["review_reasons"] == [job["error"]]
        assert store.final_score(student["id"]) is None
    else:
        assert job["status"] == "scored"
        assert store.final_score(student["id"])["score"] == 52


def test_referral_signal_must_be_authorized_and_scoreless():
    with pytest.raises(ProviderError):
        parse_grade('{"decision":"poetry_expert_review"}', 60)
    with pytest.raises(ProviderError):
        parse_grade('{"decision":"poetry_expert_review","score":0}', 60, allow_poetry_referral=True)


def test_six_band_poetry_referral_has_no_marks():
    result = parse_grade('{"decision":"poetry_expert_review"}', 60, allow_poetry_referral=True, six_band=True)
    assert result.model_dump() == {"decision": "poetry_expert_review"}


@pytest.mark.parametrize("retries,decisions,details,expected_score", [
    (2, [band_decision(3, 41), band_decision(3, 45)], [grading_json(52, overall_band=2), grading_json(45, overall_band=3)], 45),
    (0, [band_decision(3, 41)], [], None),
    (3, [band_decision(3, 41), band_decision(3, 41)], [], None),
    (0, [band_decision(3, 45)], [grading_json(44, overall_band=3)], None),
    (3, [band_decision(3, 45)], [grading_json(44, overall_band=3), grading_json(44, overall_band=3)], None),
])
def test_six_band_decision_is_fixed_before_breakdown(client, monkeypatch, retries, decisions, details, expected_score):
    replies = [(1024, reply) for reply in decisions] + [(4096, reply) for reply in details]
    requested = []
    async def complete(self, kind, messages, max_tokens, json_output=False):
        assert kind == "grading" and json_output
        index = len(requested)
        requested.append(max_tokens)
        assert replies[index][0] == max_tokens
        return replies[index][1]

    monkeypatch.setattr(ChatCompletionsProvider, "complete", complete)
    assert client.put("/api/settings", json=SettingsInput(retries=retries).model_dump()).is_success
    exam = new_exam(client, rubric=SIX_BAND_RUBRIC)
    student = upload(client, exam)
    assert client.put(f"/api/students/{student['id']}/text", json={"text": "已核对的测试作文"}).is_success
    assert client.post(f"/api/exams/{exam['id']}/run", json={"action": "grade"}).status_code == 202
    job = wait_jobs(client, exam["id"])[0]
    assert requested == [limit for limit, _ in replies]
    final = client.app.state.store.final_score(student["id"])
    if expected_score is None:
        assert job["status"] == "failed" and final is None
        assert job["error"] and "处理或归档失败" not in job["error"]
    else:
        assert job["status"] == "scored" and final["score"] == expected_score
        assert final["grading_details"]["overall_band"] == 3
        assert final["grading_details"]["base_score"] == 45


def test_first_stage_refers_a_poem_without_requesting_marks(client, monkeypatch):
    calls = []
    async def complete(self, kind, messages, max_tokens, json_output=False):
        calls.append(max_tokens)
        return '{"decision":"poetry_expert_review"}'

    monkeypatch.setattr(ChatCompletionsProvider, "complete", complete)
    exam = new_exam(client)
    student = upload(client, exam)
    assert client.put(f"/api/students/{student['id']}/text", json={"text": "雨过园林\n枝头春深"}).is_success
    assert client.post(f"/api/exams/{exam['id']}/run", json={"action": "grade"}).status_code == 202
    job = wait_jobs(client, exam["id"])[0]
    assert calls == [1024] and job["status"] == "review"
    assert client.app.state.store.final_score(student["id"]) is None


@pytest.mark.parametrize("band,low,high", [(1, 54, 60), (2, 48, 53), (3, 42, 47), (4, 36, 41), (5, 30, 35), (6, 0, 29)])
def test_six_band_score_boundaries(band, low, high):
    for score in (low, high):
        result = parse_grade(grading_json(score, overall_band=band), 60, six_band=True)
        assert (result.overall_band, result.base_score, result.score) == (band, score, score)


def test_third_band_rejects_fourth_band_subtotal_and_false_base_score():
    reply = json.loads(grading_json(41, overall_band=3))
    reply.update(content=15, expression=13, development=13)
    for base_score in (41, 45):
        reply["base_score"] = base_score
        with pytest.raises(ProviderError):
            parse_grade(json.dumps(reply), 60, six_band=True)


def test_six_band_crossing_after_a_valid_deduction(grade_breakdown):
    grade_breakdown.update(overall_band=3, base_score=42)
    result = parse_grade(json.dumps(grade_breakdown), 60, six_band=True)
    assert result.overall_band == 3 and result.base_score == 42 and result.score == 39


@pytest.mark.parametrize("missing", ["overall_band", "base_score"])
def test_only_six_band_grading_requires_the_band_fields(missing):
    payload = json.loads(grading_json(overall_band=2))
    del payload[missing]
    with pytest.raises(ProviderError):
        parse_grade(json.dumps(payload), 60, six_band=True)
    assert parse_grade(grading_json(), 60).score == 52


@pytest.mark.parametrize("change", [
    {"score": 51}, {"content": 21}, {"development": -1},
    {"deductions": [{"location": "第二段", "reason": "错字", "rule": "教师规则", "points": 1}]},
    {"score": 50, "deductions": [{"location": "第二段", "reason": "错字", "rule": "教师规则", "points": 1}, {"location": "第二 段", "reason": "重复", "rule": "教师规则", "points": 1}]},
])
def test_invalid_breakdown(change):
    payload = {**json.loads(grading_json()), **change}
    with pytest.raises(ProviderError):
        parse_grade(json.dumps(payload, ensure_ascii=False), 60)


def test_valid_deduction_and_evidence():
    payload = json.loads(grading_json())
    payload.update(score=51, deductions=[{"location": "标题", "reason": "缺标题", "rule": "本次缺标题扣1分", "points": 1}])
    assert parse_grade(json.dumps(payload, ensure_ascii=False), 60).score == 51


@pytest.fixture
def grade_breakdown():
    payload = json.loads(grading_json())
    del payload["score"]
    payload.update(content=14, expression=13, development=15, deductions=[
        {"location": "标题", "reason": "缺标题", "rule": "缺标题扣2分", "points": 2},
        {"location": "第二段第一句", "reason": "错字", "rule": "错字扣1分", "points": 1},
    ])
    return payload


def test_calculated_grade_requires_complete_valid_breakdown(grade_breakdown):
    assert parse_grade(json.dumps(grade_breakdown), 60).model_dump()["score"] == 39
    del grade_breakdown["evidence"]["content"]
    with pytest.raises(ProviderError, match=r"evidence\.content.*缺少"):
        parse_grade(json.dumps(grade_breakdown), 60)


def test_calculated_grade_rejects_duplicate_and_excess_deductions(grade_breakdown):
    deductions = grade_breakdown["deductions"]
    deductions.append(dict(deductions[0]))
    with pytest.raises(ProviderError, match="同一位置"):
        parse_grade(json.dumps(grade_breakdown), 60)
    deductions.pop()
    deductions[0]["points"] = 42
    with pytest.raises(ProviderError, match="扣分合计超过"):
        parse_grade(json.dumps(grade_breakdown), 60)


def test_inconsistent_reported_grade_names_both_totals(grade_breakdown):
    grade_breakdown["score"] = 42
    with pytest.raises(ProviderError, match="总分42.*应为39"):
        parse_grade(json.dumps(grade_breakdown), 60)


def test_deduction_evidence_must_match_text_and_be_counted_once(grade_breakdown):
    text = "我们肩并肩修好花架。\n小苗渐渐慢慢长高了。"
    grade_breakdown["deductions"] = [{
        "location": "第二段第一句", "quote": "小苗渐渐慢慢长高了",
        "reason": "副词重复", "rule": "明确病句扣1分", "points": 1,
    }]
    grade_breakdown["evidence"]["expression"] = "结构清楚；失分依据「渐渐慢慢」用词重复。"
    with pytest.raises(ProviderError, match="重复归责"):
        parse_grade(json.dumps(grade_breakdown), 60, text=text)

    grade_breakdown["evidence"]["expression"] = "「小苗渐渐慢慢长高了」承接前一段修好花架的行动，段落衔接清楚。"
    assert parse_grade(json.dumps(grade_breakdown), 60, text=text).score == 41
    grade_breakdown["deductions"][0]["quote"] = "小苗正在渐渐慢慢长高"
    with pytest.raises(ProviderError, match="引文未出现"):
        parse_grade(json.dumps(grade_breakdown), 60, text=text)


@pytest.mark.parametrize("reviewed", [False, True])
def test_ocr_review_state_reaches_grading_and_archive(client, monkeypatch, reviewed):
    received = []

    async def capture_grade(self, text, exam, illegible=False, *, unreviewed_ocr):
        received.append(unreviewed_ocr)
        return parse_grade(grading_json(), exam["max_score"])

    monkeypatch.setattr(ChatCompletionsProvider, "grade", capture_grade)
    exam = new_exam(client)
    student = upload(client, exam)
    run_url = f"/api/exams/{exam['id']}/run"
    if reviewed:
        assert client.post(run_url, json={"action": "ocr"}).status_code == 202
        assert wait_jobs(client, exam["id"])[0]["status"] == "ready"
        ocr_text = client.app.state.store.get("students", student["id"])["text"]
        assert client.put(f"/api/students/{student['id']}/text", json={"text": ocr_text, "reviewed": True}).is_success
    response = client.post(run_url, json={"action": "grade" if reviewed else "pipeline"})
    assert response.status_code == 202
    job_id = response.json()["jobs"][0]["id"]
    jobs = wait_jobs(client, exam["id"])
    assert next(job for job in jobs if job["id"] == job_id)["status"] == "scored"
    assert received == [not reviewed]
    folder = client.app.state.store.resolve(student["folder"])
    archived = json.loads((folder / "attempts" / f"{job_id}_input.json").read_text("utf-8"))
    assert archived["unreviewed_ocr"] is (not reviewed)


@pytest.mark.parametrize("reread_status", ["agrees", "differs", "illegible", "unavailable"])
def test_verify_local_deductions_before_locking_unreviewed_ocr(client, monkeypatch, reread_status):
    exam = new_exam(client)
    student = client.post(f"/api/exams/{exam['id']}/students", data={"name": "测试", "student_no": "1"},
                          files=[picture("first.png"), picture("second.png")]).json()
    store = client.app.state.store
    paths = [store.resolve(image["path"]) for image in student["images"]]
    first_text = "大家一起栽下小树，记下四季的变化。" * 20
    second_text = "小苗渐渐慢慢长高了。最后枝头缀慢花朵。"
    verified_text = second_text.replace("渐渐慢慢", "渐渐")
    ocr_calls = []

    async def read_page(self, images):
        ocr_calls.extend(images)
        if len(ocr_calls) == 1:
            return OCRResult(text=first_text, illegible=False)
        if len(ocr_calls) == 2:
            return OCRResult(text=second_text, illegible=False)
        if reread_status == "unavailable":
            raise ProviderError("接口超时")
        return OCRResult(text=verified_text if reread_status == "differs" else second_text,
                         illegible=reread_status == "illegible")

    async def grade(self, text, exam, illegible=False, *, unreviewed_ocr=False):
        payload = json.loads(grading_json())
        del payload["score"]
        payload["deductions"] = [
            {"location": "第二页开头", "quote": "渐渐慢慢", "reason": "副词重复", "rule": "明确病句扣1分", "points": 1},
            {"location": "第二页末尾", "quote": "枝头缀慢花朵", "reason": "错字", "rule": "不同错字扣1分", "points": 1},
        ]
        payload["deductions"] = [item for item in payload["deductions"] if item["quote"] in text]
        return parse_grade(json.dumps(payload), 60, text=text)

    monkeypatch.setattr(ChatCompletionsProvider, "ocr", read_page)
    monkeypatch.setattr(ChatCompletionsProvider, "grade", grade)
    run_url = f"/api/exams/{exam['id']}/run"
    assert client.post(run_url, json={}).status_code == 202
    job = wait_jobs(client, exam["id"])[0]
    assert ocr_calls == [paths[0], paths[1], paths[1]]
    saved = store.get("students", student["id"])
    assert saved["text"] == first_text + "\n\n" + second_text
    if reread_status == "agrees":
        assert job["status"] == "scored"
        assert store.final_score(student["id"])["score"] == 50
        return
    assert job["status"] == "review"
    assert "第2页" in job["error"] and "渐渐慢慢" in job["error"]
    assert saved["score"] is None and store.final_score(student["id"]) is None
    assert client.post(run_url, json={"action": "grade"}).status_code == 400
    response = client.put(f"/api/students/{student['id']}/text",
                          json={"text": first_text + "\n\n" + verified_text, "reviewed": True})
    assert response.status_code == 200
    assert client.post(run_url, json={"action": "grade"}).status_code == 202
    assert wait_jobs(client, exam["id"])[0]["status"] == "scored"
    assert store.final_score(student["id"])["score"] == 51
    assert ocr_calls == [paths[0], paths[1], paths[1]]


@pytest.mark.parametrize("retries,corrected,expected_calls", [
    (2, True, 2), (4, False, 2), (0, False, 1),
])
def test_grade_correction_and_score_commit(client, monkeypatch, grade_breakdown, retries, corrected, expected_calls):
    settings = SettingsInput(retries=retries).model_dump()
    assert client.put("/api/settings", json=settings).status_code == 200
    exam = new_exam(client, rubric="三项各20分，按教师量表扣分。")
    student = upload(client, exam)
    response = client.put(f"/api/students/{student['id']}/text", json={"text": "教师核对的正文", "reviewed": True})
    assert response.status_code == 200
    requests = []

    async def complete(self, kind, messages, max_tokens, json_output=False):
        assert kind == "grading" and json_output
        requests.append(list(messages))
        if corrected and len(requests) == 2:
            return json.dumps(grade_breakdown)
        return json.dumps({**grade_breakdown, "score": 42})

    monkeypatch.setattr(ChatCompletionsProvider, "complete", complete)
    assert client.post(f"/api/exams/{exam['id']}/run", json={"action": "grade"}).status_code == 202
    job = wait_jobs(client, exam["id"])[0]
    assert len(requests) == expected_calls
    if expected_calls == 2:
        feedback = requests[1][-1]["content"]
        assert "42" in feedback and "39" in feedback
    final = client.app.state.store.final_score(student["id"])
    if corrected:
        assert job["status"] == "scored" and final["score"] == 39
        assert final["grading_details"]["deductions"] == grade_breakdown["deductions"]
    else:
        assert job["status"] == "failed" and "应为39" in job["error"]
        assert final is None


@pytest.mark.parametrize("text,illegible,missing", [("识别异常短文", False, False), ("完整文本。" * 100, True, False), ("完整文本。" * 100, False, True)])
def test_quality_gate_and_explicit_confirmation(client, monkeypatch, text, illegible, missing):
    calls = []
    async def complete(self, kind, messages, max_tokens, json_output=False):
        calls.append(kind)
        if max_tokens == 1024:
            return starting_decision(52)
        return json.dumps({"text": text, "illegible": illegible, "missing_pages": missing}, ensure_ascii=False) if kind == "ocr" else grading_json(overall_band=2)
    monkeypatch.setattr(ChatCompletionsProvider, "complete", complete)
    exam = new_exam(client)
    student = upload(client, exam)
    assert client.post(f"/api/exams/{exam['id']}/run", json={}).status_code == 202
    assert wait_jobs(client, exam["id"])[0]["status"] == "review"
    store = client.app.state.store
    assert store.final_score(student["id"]) is None and calls == ["ocr"]
    assert Store(store.root).get("students", student["id"])["status"] == "review"
    assert client.post(f"/api/exams/{exam['id']}/run", json={}).status_code == 400
    assert client.put(f"/api/students/{student['id']}/text", json={"text": text, "reviewed": True}).status_code == 200
    assert client.post(f"/api/exams/{exam['id']}/run", json={}).status_code == 202
    assert wait_jobs(client, exam["id"])[0]["status"] == "scored"
    assert calls == ["ocr", "grading", "grading"]
    assert store.final_score(student["id"]) is not None
    folder = store.resolve(student["folder"])
    assert list((folder / "attempts").glob("*_page_1.json"))


def test_review_versions_export_and_original_lock(client):
    exam = new_exam(client)
    student = upload(client, exam)
    url = f"/api/students/{student['id']}/score-reviews"
    payload = {"score": 56, "actor": "复核教师", "reason": "对照原文确认发展等级", "expected_version": 0, "authorized": True}
    assert client.post(url, json=payload).status_code == 409
    client.post(f"/api/exams/{exam['id']}/run", json={})
    wait_jobs(client, exam["id"])
    store = client.app.state.store
    original = store.final_score(student["id"])
    assert client.post(url, json={**payload, "authorized": False}).status_code == 422
    result = client.post(url, json=payload)
    assert result.status_code == 201 and result.json()["score"] == 56
    assert client.post(url, json=payload).status_code == 409
    assert client.post(url, json={**payload, "score": 0, "expected_version": 1}).status_code == 201
    assert store.final_score(student["id"]) == original
    restarted = Store(store.root)
    effective = restarted.score_view(restarted.get("students", student["id"]))
    assert effective["score"] == 0 and effective["original_score"] == 52 and effective["score_version"] == 2
    assert client.get(f"/api/exams/{exam['id']}").json()["stats"]["average"] == 0
    workbook = load_workbook(io.BytesIO(client.get(f"/api/exams/{exam['id']}/export.xlsx").content))
    assert workbook.active["C2"].value == 0
    assert workbook.active["E2"].value == "复核v2" and workbook.active["F2"].value == 52
    for statement in ("UPDATE score_reviews SET body='{}' WHERE student_id=?", "DELETE FROM score_reviews WHERE student_id=?"):
        with pytest.raises(sqlite3.IntegrityError, match="immutable"):
            with store.connect() as connection:
                connection.execute(statement, (student["id"],))


def test_legacy_config_is_live_without_altering_scores(client):
    store = client.app.state.store
    with store.connect() as connection:
        config = json.loads(connection.execute("SELECT body FROM config WHERE id=1").fetchone()["body"])
        config["mode"] = "demo"
        connection.execute("UPDATE config SET body=? WHERE id=1", (json.dumps(config),))
    assert store.settings()["mode"] == "live"


def test_offline_quality_metrics_and_pairing(tmp_path):
    from tools.evaluate_scores import evaluate, metrics
    result = metrics([40, 50, 60], [40, 50, 60])
    assert result["bias"] == result["mae"] == 0
    assert result["within_2"] == result["pearson"] == 1
    assert metrics([40, 50, 60], [48, 48, 48])["pearson"] is None
    path = tmp_path / "scores.csv"
    path.write_text("sample_id,teacher_score,baseline_score,v11_score\na,40,48,41\nb,60,48,59\n", encoding="utf-8")
    report = evaluate(path)
    assert report["v11_score"]["mae"] < report["baseline_score"]["mae"]
    path.write_text("sample_id,teacher_score,baseline_score,v11_score\na,40,48,41\na,60,48,59\n", encoding="utf-8")
    with pytest.raises(ValueError):
        evaluate(path)
    with pytest.raises(ValueError):
        metrics([50], [float("nan")])
