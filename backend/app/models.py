from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator


DEFAULT_RUBRIC = """本次作文满分60分，请按以下参考量表独立评阅（可由教师按实际考试调整）：
基础等级40分：内容20分（切合题意、中心突出、内容充实、感情真挚）；表达20分（文体明确、结构严谨、语言流畅、书写规范）。
发展等级20分：深刻、丰富、有文采、有创意，按文章实际表现综合评价。
一等参考54—60分，二等参考45—53分，三等参考36—44分，四等参考0—35分。不得机械套用档次。
作文原则上不少于800字；字数不足、缺少标题、错别字等按教师提供的具体扣分规则处理，没有具体规则时不得自行编造固定扣分。
仅依据可辨识文本评阅，不依据OCR文本推断卷面或书写优劣。参考立意不是唯一标准，应接受合理的其他立意。
最终只返回规定的JSON评分数据，不要解释、评语或修改建议。"""


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class ExamInput(StrictModel):
    title: str = Field(min_length=1, max_length=100)
    subject: str = Field(default="高中语文 · 材料作文", max_length=100)
    max_score: int = Field(default=60, ge=1, le=150)
    topic: str = Field(default="", max_length=30000)
    reference: str = Field(default="", max_length=30000)
    rubric: str = Field(default=DEFAULT_RUBRIC, min_length=1, max_length=30000)
    require_review: Literal[False] = False


class ProviderConfig(StrictModel):
    provider: Literal["deepseek", "compatible"] = "deepseek"
    base_url: str = "https://api.deepseek.com"
    model: str = Field(default="deepseek-flash", min_length=1, max_length=150)
    api_key: str | None = Field(default=None, max_length=500)
    clear_key: bool = False

    @field_validator("base_url")
    @classmethod
    def validate_url(cls, value: str) -> str:
        parsed = urlsplit(value)
        if parsed.scheme not in {"https", "http"} or not parsed.hostname:
            raise ValueError("请输入完整的 HTTP(S) API 地址")
        if parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise ValueError("API 地址不能包含账号、密码、查询参数或锚点")
        if parsed.scheme == "http" and parsed.hostname not in {"localhost", "127.0.0.1", "::1"}:
            raise ValueError("远程 API 必须使用 HTTPS；本地模型可以使用 HTTP")
        return value.rstrip("/")


class SettingsInput(StrictModel):
    mode: Literal["demo", "live"] = "demo"
    concurrency: int = Field(default=5, ge=1, le=32)
    timeout_seconds: int = Field(default=120, ge=10, le=600)
    retries: int = Field(default=2, ge=0, le=4)
    grading: ProviderConfig = Field(default_factory=ProviderConfig)
    ocr: ProviderConfig = Field(default_factory=ProviderConfig)


class TextInput(StrictModel):
    text: str = Field(min_length=1, max_length=30000)
    reviewed: bool = True


class RunInput(StrictModel):
    student_ids: list[str] = Field(default_factory=list, max_length=1000)
    action: Literal["ocr", "grade", "pipeline"] = "pipeline"
    force: bool = False
