from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator


SIX_BAND_RUBRIC = """高中材料作文评分细则（六类卷，满分60分）

一、判分原则
从本篇试卷的实际表现出发，对同场考生始终使用同一尺度。把内容和形式结合起来，从审题立意、结构、文体、语言和综合语文素养判断文章写得怎样。先按整篇表现定类，再用原文证据确定档内分数。同一立意可以写出不同水平；参考立意和例文允许有不同的实现方式。

二、整卷判类与文体依据
一类卷（54～60分）：切题，立意独到、深刻，结构精巧、严谨。记叙文与材料主旨神似而有个性，构思巧妙，细节生动传神，文采清新，有真实感和亲近感。议论文能深入剖析材料的一层含义，追问多个“为什么”，揭示内在联系。
二类卷（48～53分）：切题，立意准确、正确，结构完整、有特点。记叙文与材料主旨相通，有构思、细节和文采，故事真实，有生活气息。议论文能分解或剖析材料的某一含义，能追问原因并展开分析。
三类卷（42～47分）：基本切题，立意基本正确，结构基本完整。记叙文的人和事与材料相似，主题接近材料的某一含义，故事较平淡，叙写能力一般。议论文观点来自材料，有一些分析和层次，但论证不够充分，内在逻辑不够严谨。
四类卷（36～41分）：文章与材料的联系略显牵强。结合所选文体看其展开程度；典型表现是停留在对材料的简单解读，或用大同小异的事例反复证明同一观点，缺少进一步分析。
五类卷（30～35分）：不切题，立意与材料牵强拼接，逻辑层次不清。记叙文机械扩写、简单续写，或故事失真、描写薄弱。议论文貌似从材料引出观点，论证整体已超出材料含义，主要是观点加材料。
六类卷（0～29分）：立意不正确，行文无章法。记叙文另起炉灶，情节胡编、格调低俗，表达能力很差。议论文的观点完全脱离材料，缺乏论证、条理与逻辑。

三、降档与文体限制
兼顾语文素养。词汇贫乏且语言整体无味、前言不搭后语且逻辑混乱，或原卷书写潦草、错别字病句较多等，整体下浮一个档次；严重者列入六类。以影响全文的实际表现为据，区分偶发瑕疵与整体性问题。文体模糊不明，最高35分；文体不伦不类且语文素养较差，列入六类。
先判断是否适用整体降档，再按本场规则处理专项扣分和限分。同一失误只处理一次。三项各20分用于说明扣分前卷面赋分，三项合计应落在整体判定（含下浮）后的档内。另列的专项扣分由系统计算；如仍超过适用上限，只把超出部分计为限分调整。多项上限取最低值，总分最低0分。

四、个案处理
1. 抄袭：须有原作比对或经核实的证据。确认抄袭且三分之二以上篇幅与原作相同，最高20分；内容基本相同，最高10分。
2. 写成诗歌的，一律提交专家组处理。区分整篇写成诗歌和在记叙文、议论文中引用诗句。
3. 字数与完篇：按题目规定字数（通常800字）。已完篇者先正常评分，每少满50字扣1分，累计最多扣3分。明显未完篇者按实际篇幅、内容及完成度给分，最高40分，不再扣字数不足分。不满100字为0～5分；200字左右6～10分；300字左右11～18分；400字左右19～26分；500字左右27～34分；600字左右按35～40分掌握。核实原卷完整后再认定残篇。
4. 问题卷：经认定为“游戏高考、游戏人生”等问题卷，最高36分。原细则所述“语言格调很高”须结合问题卷的具体语境判断。思想感情庸俗低下，即使切题也最高20分；内容恶俗不堪，最高10分。认定时结合全文及作者立场。
5. 卷面与错别字：依据原卷判断书写情况；每个可确认的错（别）字扣1分，最多扣5分。转录疑字须核对原图。记录扣分位置和原因。
6. 无标题：确认缺标题扣2分。"""


PREVIOUS_STARTING_RUBRIC = SIX_BAND_RUBRIC + """

五、本场起评分与亮点赋分
先判断整篇是否达到起评条件：切合题意、写作任务完成、中心明确，结构与表达能支撑全篇。议论文的论点完备，正文能用事例、理由或辨析支撑主要论点；记叙文有完整叙事，人物、事件和细节能传达与材料相合的主旨。达到这些要求且没有影响全篇的明显问题，扣分前从二类下沿48分起评。
以原文中实际产生效果的亮点决定档内提升，如解释了因果、辨明了观点的适用条件，或用有表现力的细节写活了人物。根据亮点的质量和贯穿全文的程度在48～53分内赋分；达到一类描述时给54～60分。一般润色建议、个别句子不够精彩、没有采用例文写法，都不能单独成为降到48分以下的依据。不能按亮点个数机械累加。
若主要论点缺乏支撑、全文仅基本切题、叙事不能传达主旨，或存在量表规定的其他实质性问题，直接依三至六类的实际表现判档。说明影响整篇判档的具体证据。48分是满足起评条件后的卷面赋分，专项扣分、降档、限分和诗歌转专家仍按前述规则执行，同一表现只处理一次。"""


DEFAULT_RUBRIC = """本场主评口径：阅卷经验优先
先通读全文，按考生实际完成的写作任务赋分。经验口径决定是否达到48分起评线、哪些亮点值得加分；以下六类卷描述用于解释分数和复核边界。同类描述中的各项表现是观察角度，不是必须逐项满足的清单。
议论文切题、论点完备，读者能从正文看出作者为什么这样主张；记叙文切题、叙事完整，人物行动或细节能传达主旨。整篇成立，又没有足以改变整体判断的明显问题，就从48分起评。一个例子贴合得不够紧、一句不够顺畅、某层含义还可以挖得更深，通常只表示该处没有额外亮点。
从48分往上给分，要指出考生多做到了什么，以及它让读者看明白或感受到了什么。如分析能辨清观点适用的条件，叙事的一处细节能带出人物的变化，都可以凭实际效果赋分。只有主要论点搭不起来、材料与正文主题实质脱节、叙事残缺等影响全篇的问题，才离开这个起点，依相应档次给分。论证其他主题再流畅，也不能替代完成本题。
字数、标题等明示专项及限分按各自适用条件执行一次；明显残篇、抄袭和整篇诗歌按个案规则处理。

""" + PREVIOUS_STARTING_RUBRIC


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class ExamInput(StrictModel):
    title: str = Field(min_length=1, max_length=100)
    subject: str = Field(default="高中语文 · 材料作文", max_length=100)
    max_score: Literal[60] = 60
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
    mode: Literal["live"] = "live"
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


class ScoreReviewInput(StrictModel):
    authorized: Literal[True]
    score: int = Field(ge=0, le=60, strict=True)
    actor: str = Field(min_length=1, max_length=60)
    reason: str = Field(min_length=1, max_length=2000)
    expected_version: int = Field(ge=0, strict=True)
