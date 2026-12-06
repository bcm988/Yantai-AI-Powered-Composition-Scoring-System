import os
import json
import tempfile
from pathlib import Path

import uvicorn

from backend.app.main import create_app
from backend.app.models import SettingsInput
from backend.app.providers import ChatCompletionsProvider
from backend.app.store import Store


async def test_complete(self, kind, messages, max_tokens, json_output=False):
    if kind == "ocr":
        return json.dumps({"text": "浏览器测试短文，请核对原图。", "illegible": False, "missing_pages": False}, ensure_ascii=False)
    if max_tokens == 1024:
        if "eligible" in messages[0]["content"]:
            return json.dumps({"eligible": True, "bonus": 4, "reason": "结构完整，论证有层次。"}, ensure_ascii=False)
        return json.dumps({"overall_band": 2, "base_score": 52, "reason": "结构完整，论证有层次。"}, ensure_ascii=False)
    result = {"score": 52, "content": 18, "expression": 18, "development": 16, "evidence": {"content": "测试内容证据", "expression": "测试表达证据", "development": "测试发展证据"}, "deductions": [], "remark": "-", "language_unclear": False, "punctuation_errors": 0}
    if "overall_band" in messages[0]["content"]:
        result.update(overall_band=2, base_score=52)
    return json.dumps(result, ensure_ascii=False)


if __name__ == "__main__":
    os.environ.pop("APP_ACCESS_TOKEN", None)
    with tempfile.TemporaryDirectory(prefix="yantai-browser-test-") as directory:
        config = SettingsInput()
        config.grading.api_key = "browser-test-only"
        config.ocr.api_key = "browser-test-only"
        Store(Path(directory)).save_settings(config)
        ChatCompletionsProvider.complete = test_complete
        uvicorn.run(create_app(Path(directory)), host="127.0.0.1", port=8765, log_level="warning")
