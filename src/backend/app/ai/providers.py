"""视觉解析 Provider 实现：内置无 Key 的 `mock` 与可配置 OpenAI 兼容实现。

`AI_PROVIDER` 只决定“用哪个 Provider”，模型名、Base URL 与 Key 全部来自
`Settings`（`AI_VISION_MODEL` / `AI_BASE_URL` / `AI_API_KEY`），代码内不出现任何
真实模型名或密钥常量。
"""

from __future__ import annotations

import base64
import json
import mimetypes
import re
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import httpx

from app.ai.base import (
    ParsedHomeworkItem,
    VisionHomeworkParser,
    VisionParserError,
    VisionParserTimeoutError,
)
from app.config import Settings

# --------------------------------------------------------------------------- #
# 通用常量（与具体厂商无关）
# --------------------------------------------------------------------------- #
DEFAULT_SUBJECT = "其他"
KNOWN_SUBJECTS: tuple[str, ...] = ("语文", "数学", "英语", "体育", "美术", "科学", "音乐")
MAX_PARSED_ITEMS = 20
WEEKLY_DUE_OFFSET_DAYS = 3  # 周作业未写截止日时按“今天 + 3 天”兜底
REQUEST_TIMEOUT_SECONDS = 60.0
MAX_RAW_TEXT_CHARS_FOR_PROMPT = 8000

#: mock 模式专用测试关键词（仅用于自动化验收兜底，不属于产品逻辑）
MOCK_EMPTY_KEYWORD = "__MOCK_EMPTY__"
MOCK_FAIL_KEYWORD = "__MOCK_FAIL__"

#: 关键词 → 科目（按顺序匹配，长词优先）
SUBJECT_KEYWORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("语文", ("语文", "朗读", "背诵", "生字", "古诗", "课文", "写字", "拼音")),
    ("数学", ("数学", "口算", "计算", "竖式", "应用题", "算术")),
    ("英语", ("英语", "单词", "跟读", "拼写", "unit", "english")),
    ("体育", ("体育", "跳绳", "跑步", "运动", "仰卧起坐", "拍球")),
    ("美术", ("美术", "画画", "绘画", "手工", "涂色")),
    ("科学", ("科学", "实验", "观察记录")),
    ("音乐", ("音乐", "唱歌", "儿歌", "练琴")),
)

_DATE_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_LEADING_BULLET_PATTERN = re.compile(r"^[\s\-–—*•·●○\d]+[.、)）]?\s*")
_IMAGE_MIME_BY_SUFFIX: dict[str, str] = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
    ".gif": "image/gif",
}


# --------------------------------------------------------------------------- #
# 公共工具：日期、科目与结构化结果规整
# --------------------------------------------------------------------------- #
def _parse_iso_date(value: str) -> date | None:
    if not value or not _DATE_PATTERN.match(value):
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def default_due_date(homework_type: str, today_date: str) -> str:
    """按作业类型给出合法兜底截止日（保证 `due_date >= assigned_date`）。"""
    today = _parse_iso_date(today_date) or date.today()
    if homework_type == "weekly":
        return (today + timedelta(days=WEEKLY_DUE_OFFSET_DAYS)).isoformat()
    return today.isoformat()


def detect_subject(text: str) -> str:
    """按关键词把一行文本归类到标准科目，无法识别时归入 `其他`。"""
    lowered = text.lower()
    for subject, keywords in SUBJECT_KEYWORDS:
        for keyword in keywords:
            if keyword.lower() in lowered:
                return subject
    return DEFAULT_SUBJECT


def _strip_subject_prefix(line: str, subject: str) -> str:
    """去掉“数学：”这类科目前缀，让 content 只保留具体作业要求。"""
    for separator in ("：", ":"):
        head, found, tail = line.partition(separator)
        if not found or not tail.strip():
            continue
        if len(head.strip()) <= 10 and detect_subject(head) == subject:
            return tail.strip()
    return line.strip()


def _extract_candidate_lines(raw_text: str) -> list[str]:
    """把整段微信群文本拆成候选作业行，过滤空行与“今日作业：”这类标题。"""
    lines: list[str] = []
    for raw_line in raw_text.splitlines():
        line = raw_line.strip().replace("\u3000", " ").strip()
        line = _LEADING_BULLET_PATTERN.sub("", line).strip()
        if not line:
            continue
        if line.endswith(("：", ":")):  # “今日作业：”之类的分组标题
            continue
        lines.append(line)
    return lines


def _build_item(
    *,
    subject: str,
    content: str,
    homework_type: str,
    due_date: str,
    image_indices: list[int] | None = None,
) -> ParsedHomeworkItem:
    return {
        "subject": subject,
        "content": content,
        "homework_type": "weekly" if homework_type == "weekly" else "daily",
        "due_date": due_date,
        "image_indices": list(image_indices or []),
    }


def _normalize_model_items(
    payload: Any,
    *,
    today_date: str,
    image_count: int,
) -> list[ParsedHomeworkItem]:
    """对模型返回的结构做容错规整：丢坏项、补默认值、夹紧日期与图片下标。"""
    if isinstance(payload, dict):
        for key in ("items", "homeworks", "data", "result"):
            if isinstance(payload.get(key), list):
                payload = payload[key]
                break
        else:
            payload = [payload]
    if not isinstance(payload, list):
        return []

    today = _parse_iso_date(today_date) or date.today()
    normalized: list[ParsedHomeworkItem] = []
    for entry in payload:
        if not isinstance(entry, dict) or len(normalized) >= MAX_PARSED_ITEMS:
            continue

        content = str(entry.get("content") or entry.get("text") or "").strip()
        if not content:
            continue

        raw_subject = str(entry.get("subject") or "").strip()
        subject = raw_subject if raw_subject in KNOWN_SUBJECTS else detect_subject(
            f"{raw_subject} {content}"
        )

        homework_type = "weekly" if str(entry.get("homework_type") or "").strip() == "weekly" else "daily"

        due_date = str(entry.get("due_date") or "").strip()
        parsed_due = _parse_iso_date(due_date)
        if parsed_due is None or parsed_due < today:
            due_date = default_due_date(homework_type, today.isoformat())

        raw_indices = entry.get("image_indices") or []
        indices: list[int] = []
        if isinstance(raw_indices, list):
            for value in raw_indices:
                if isinstance(value, bool):
                    continue
                if isinstance(value, int) and 0 <= value < image_count:
                    indices.append(value)
                elif isinstance(value, str) and value.isdigit():
                    candidate = int(value)
                    if candidate < image_count:
                        indices.append(candidate)
        normalized.append(
            _build_item(
                subject=subject,
                content=content,
                homework_type=homework_type,
                due_date=due_date,
                image_indices=list(dict.fromkeys(indices)),
            )
        )
    return normalized


# --------------------------------------------------------------------------- #
# Provider 1：mock（无 Key 本地开发 / 自动化验收）
# --------------------------------------------------------------------------- #
class MockVisionParser(VisionHomeworkParser):
    """稳定可复现的本地解析器。

    - 文本包含 `__MOCK_FAIL__` → 首次解析抛出超时异常（验证 failed 落库）；
      重试时视为“一次性瞬时故障”已恢复，剔除该关键词后正常解析；
    - 文本包含 `__MOCK_EMPTY__` → 返回空列表（验证 empty 落库）；
    - 其余情况按行拆出 1～2 条作业；含“周”字的行按周作业处理；
    - 纯图片投喂返回一条占位作业，保证图片关联链路可被自检覆盖。
    """

    name = "mock"

    async def parse(
        self,
        raw_text: str | None,
        image_paths: list[Path],
        today_date: str,
        *,
        is_retry: bool = False,
    ) -> list[ParsedHomeworkItem]:
        text = raw_text or ""
        if MOCK_FAIL_KEYWORD in text:
            if not is_retry:
                raise VisionParserTimeoutError("视觉解析服务超时（mock 关键词触发）")
            # 重试时模拟瞬时故障恢复：去掉测试关键词后按正常文本解析
            text = text.replace(MOCK_FAIL_KEYWORD, " ").strip()
        if MOCK_EMPTY_KEYWORD in text:
            return []

        today = _parse_iso_date(today_date) or date.today()
        today_iso = today.isoformat()
        image_count = len(image_paths)

        items: list[ParsedHomeworkItem] = []
        for line in _extract_candidate_lines(text):
            if len(items) >= 2:
                break
            subject = detect_subject(line)
            is_weekly = "周" in line
            content = _strip_subject_prefix(line, subject)
            if not content:
                continue
            items.append(
                _build_item(
                    subject=subject,
                    content=content,
                    homework_type="weekly" if is_weekly else "daily",
                    due_date=default_due_date(
                        "weekly" if is_weekly else "daily", today_iso
                    ),
                )
            )

        if not items and image_count:
            items.append(
                _build_item(
                    subject=DEFAULT_SUBJECT,
                    content="请查看上传的作业图片，按老师要求完成",
                    homework_type="daily",
                    due_date=today_iso,
                )
            )

        if items and image_count:
            # mock 无法真正“看图定位”，统一把本次图片挂到首条作业，保证关联可验证
            items[0]["image_indices"] = list(range(image_count))
        return items


# --------------------------------------------------------------------------- #
# Provider 2：OpenAI 兼容接口（dashscope / openai_compatible）
# --------------------------------------------------------------------------- #
class OpenAICompatibleVisionParser(VisionHomeworkParser):
    """通过 `{AI_BASE_URL}/chat/completions` 调用多模态大模型。

    所有连接参数来自 `Settings`，本类不含任何硬编码的模型名、地址或密钥。
    """

    name = "openai_compatible"

    def __init__(self, settings: Settings) -> None:
        self._api_key = (settings.ai_api_key or "").strip()
        self._base_url = (settings.ai_base_url or "").strip().rstrip("/")
        self._model = (settings.ai_vision_model or "").strip()
        provider = (settings.ai_provider or "").strip()
        if provider and provider != "mock":
            self.name = provider

    # -- 请求构造 ---------------------------------------------------------- #
    def _endpoint(self) -> str:
        return f"{self._base_url}/chat/completions"

    def _system_prompt(self, today_date: str) -> str:
        return (
            "你是一名小学作业整理助手。请从家长提供的微信群作业文本与图片中，"
            "提取出明确的作业条目。严格只输出 JSON 数组，不要输出 Markdown 代码块、"
            "不要输出任何解释文字。数组元素结构为："
            '{"subject": "科目", "content": "具体作业要求", '
            '"homework_type": "daily 或 weekly", "due_date": "YYYY-MM-DD", '
            '"image_indices": [该作业对应的图片下标]}。'
            f"今天是 {today_date}。subject 只能取 {'、'.join(KNOWN_SUBJECTS)}、{DEFAULT_SUBJECT} 之一；"
            "due_date 必须大于或等于今天，未提及截止日期时 daily 用今天、weekly 用今天后 "
            f"{WEEKLY_DUE_OFFSET_DAYS} 天；没有把握时输出空数组 []。"
        )

    def _user_content(
        self, raw_text: str | None, image_paths: list[Path]
    ) -> list[dict[str, Any]]:
        text = (raw_text or "").strip()[:MAX_RAW_TEXT_CHARS_FOR_PROMPT]
        parts: list[dict[str, Any]] = [
            {
                "type": "text",
                "text": f"家长提供的作业文本如下：\n{text}" if text else "家长只提供了作业图片，请从图片中提取作业。",
            }
        ]
        for index, path in enumerate(image_paths):
            parts.append(
                {
                    "type": "text",
                    "text": f"第 {index} 张图片（image_indices 请填 {index}）：",
                }
            )
            parts.append(
                {"type": "image_url", "image_url": {"url": _image_to_data_url(path)}}
            )
        return parts

    def _payload(
        self, raw_text: str | None, image_paths: list[Path], today_date: str
    ) -> dict[str, Any]:
        return {
            "model": self._model,
            "messages": [
                {"role": "system", "content": self._system_prompt(today_date)},
                {"role": "user", "content": self._user_content(raw_text, image_paths)},
            ],
            "temperature": 0,
        }

    # -- 主流程 ------------------------------------------------------------ #
    async def parse(
        self,
        raw_text: str | None,
        image_paths: list[Path],
        today_date: str,
        *,
        is_retry: bool = False,
    ) -> list[ParsedHomeworkItem]:
        del is_retry  # 真实服务每次调用均为无状态推理，无需区分首次与重试
        if not self._api_key:
            raise VisionParserError("未配置 AI_API_KEY，无法调用视觉解析服务")
        if not self._base_url:
            raise VisionParserError("未配置 AI_BASE_URL，无法调用视觉解析服务")
        if not self._model:
            raise VisionParserError("未配置 AI_VISION_MODEL，无法调用视觉解析服务")

        try:
            payload = self._payload(raw_text, image_paths, today_date)
        except OSError as exc:
            raise VisionParserError("读取上传图片失败，请重新上传") from exc

        try:
            async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT_SECONDS) as client:
                response = await client.post(
                    self._endpoint(),
                    headers={
                        "Authorization": f"Bearer {self._api_key}",
                        "Content-Type": "application/json",
                    },
                    json=payload,
                )
        except httpx.TimeoutException as exc:
            raise VisionParserTimeoutError("视觉解析服务响应超时，请稍后重试") from exc
        except httpx.HTTPError as exc:
            raise VisionParserError("视觉解析服务连接失败，请稍后重试") from exc

        if response.status_code >= 400:
            raise VisionParserError(
                f"视觉解析服务返回错误状态 {response.status_code}，请稍后重试"
            )

        try:
            body = response.json()
        except ValueError as exc:
            raise VisionParserError("视觉解析服务返回了非 JSON 响应") from exc

        content = _extract_message_text(body)
        if content is None:
            raise VisionParserError("视觉解析服务未返回有效内容")
        return _normalize_model_items(
            _load_json_payload(content),
            today_date=today_date,
            image_count=len(image_paths),
        )


# --------------------------------------------------------------------------- #
# 辅助函数：图片编码与模型返回解析
# --------------------------------------------------------------------------- #
def _image_to_data_url(path: Path) -> str:
    mime = _IMAGE_MIME_BY_SUFFIX.get(path.suffix.lower())
    if mime is None:
        guessed, _encoding = mimetypes.guess_type(path.name)
        mime = guessed or "application/octet-stream"
    encoded = base64.b64encode(path.read_bytes()).decode("ascii")
    return f"data:{mime};base64,{encoded}"


def _extract_message_text(body: Any) -> str | None:
    """从 OpenAI 兼容响应里取出 `choices[0].message.content` 的纯文本。"""
    if not isinstance(body, dict):
        return None
    choices = body.get("choices")
    if not isinstance(choices, list) or not choices:
        return None
    message = choices[0].get("message") if isinstance(choices[0], dict) else None
    if not isinstance(message, dict):
        return None
    content = message.get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        texts = [
            part.get("text", "")
            for part in content
            if isinstance(part, dict) and isinstance(part.get("text"), str)
        ]
        joined = "".join(texts).strip()
        return joined or None
    return None


def _load_json_payload(text: str) -> Any:
    """容错解析模型输出：剥离 ```json 代码块、截取首个 JSON 数组/对象。"""
    cleaned = text.strip()
    if "```" in cleaned:
        blocks = re.findall(r"```(?:json)?\s*(.*?)```", cleaned, flags=re.DOTALL)
        if blocks:
            cleaned = blocks[0].strip()

    for opener, closer in (("[", "]"), ("{", "}")):
        start = cleaned.find(opener)
        end = cleaned.rfind(closer)
        if start != -1 and end > start:
            candidate = cleaned[start : end + 1]
            try:
                return json.loads(candidate)
            except ValueError:
                continue
    try:
        return json.loads(cleaned)
    except ValueError:
        return []


# --------------------------------------------------------------------------- #
# 工厂：按 `AI_PROVIDER` 装配 Provider
# --------------------------------------------------------------------------- #
def build_vision_parser(settings: Settings) -> VisionHomeworkParser:
    """按配置装配视觉解析 Provider（`mock` / `dashscope` / `openai_compatible`）。"""
    provider = (settings.ai_provider or "mock").strip().lower()
    if provider == "mock":
        return MockVisionParser()
    if provider in {"dashscope", "openai_compatible"}:
        return OpenAICompatibleVisionParser(settings)
    raise VisionParserError(f"不支持的 AI_PROVIDER 配置：{provider}")


__all__ = [
    "MOCK_EMPTY_KEYWORD",
    "MOCK_FAIL_KEYWORD",
    "MockVisionParser",
    "OpenAICompatibleVisionParser",
    "build_vision_parser",
    "default_due_date",
    "detect_subject",
]
