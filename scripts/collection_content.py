"""Local screening for Work and opt-in Personal summaries. Never log rejected text."""

from html import unescape
import re
from unicodedata import normalize
from urllib.parse import unquote


MODES = ("work", "personal")


def _plain(text):
    # Inspect decoded text, but never replace the caller's Markdown or paths.
    decoded = normalize("NFKC", unescape(unquote(text)))
    decoded = re.sub(r"\r\n?|[\v\f\x1c-\x1e\x85\u2028\u2029]", "\n", decoded)
    return re.sub(r"[\u200b-\u200f\u2060\ufeff]", "", decoded)


# Guard both free text and metadata. Numeric boundaries keep ordinary dates
# and digit runs inside opaque hashes from looking like telephone numbers.
_PRIVATE = re.compile(
    r"[\w.+-]@[\w.-]+\.\w|(?:^|[/\\])(?:users|home|documents and settings)[/\\]|"
    r"~[/\\]|\\\\[^\\\s]+\\|%userprofile%|\$(?:env:)?home[/\\]|"
    r"file://|mailto:|(?:https?://|www\.)[^\s<>]*(?:[?&#@]|/(?:private|invite|share)/)|"
    r"\bbearer\s+[\w./+=-]{4,}|\bbasic\s+[a-z0-9+/]{12,}={0,2}|-----BEGIN [A-Z ]*PRIVATE KEY-----|"
    r"\b(?:sk-|gh[pousr]_|github_pat_|xox[baprs]-|AKIA)[A-Za-z0-9_-]{8,}|"
    r"api[-_ ]?key|access[-_ ]?key|password|passwd|비밀번호|비번|인증번호|"
    r"(?:secret|token|pwd|authorization|암호|토큰)[\s\"']{0,6}[:=]\s*\S|"
    r"\b(?:my name is|my address is|social security number|recovery phrase|seed phrase|"
    r"one[- ]time (?:code|password)|security code|client[_ -]?secret)\b|"
    r"내\s*(?:실명|이름|주소)(?:은|는|이|가|\s*[:=])|신용카드\s*번호|주민\s*등록\s*번호|"
    r"주민등록번호|주민번호|계좌번호|여권번호|집\s*주소|전화번호|휴대폰\s*번호|"
    r"(?:이름|생년월일|거주지|연락처|home address|full name|date of birth)\s*[:=]\s*\S|"
    r"(?<!\d)\d{6}-[1-8]\d{6}(?!\d)|(?<!\d)(?:\d{4}[- ]){3}\d{4}(?!\d)|"
    r"(?<![a-z0-9])(?:(?:\+82[-. ]?|0)(?:1[016789]|2|[3-6]\d|70)[-. ]?\d{3,4}[-. ]?\d{4}|"
    r"(?:\+?1[-. ]?)?\(?[2-9]\d{2}\)?[-. ]?\d{3}[-. ]?\d{4})(?![a-z0-9])",
    re.I,
)
_PERSONAL = re.compile(
    r"\b(?:personal|private matter|private question|family|salary|paycheck|spouse|dating|divorce|"
    r"therapy|diagnosis|politics|religion|rent|mortgage|wedding|marriage|relationship|"
    r"medical|doctor|birthday|vacation|diary|hobby|hobbies|lunch|dinner|chat transcript|private chat)\b|"
    r"\b(?:hello|how are you|why|what|joke|my phone|my address|girlfriend|boyfriend|"
    r"my name is|my email|my private|my husband|my wife|my son|my daughter)\b|"
    r"^(?:how|when|where|who|can I|could I|is this|should I)\b|"
    r"안녕|어떻게|궁금|뭐야|알려줘|사적\s*(?:인|대화)|개인\s*(?:적|사|정보|용무|상담|일정|질문|대화)|"
    r"결혼|이혼|종교|대출|부동산|내\s*이름|아이디|주민번호|여권|실명|카드\s*번호|"
    r"연애|연봉|급여|월급|가족|친구|배우자|남친|여친|부모님|남편|아내|병원|진료|건강|상담|고민|"
    r"생일|휴가|일기장|취미|잡담|점심|저녁|맛집|여행|날씨",
    re.I,
)
_RAW = re.compile(
    r"^[ \t]*(?:[-*][ \t]+)?(?:[>#]|~~~|```|\{|\[|\$\s|traceback\b|stdout\b|stderr\b|"
    r"PS\s+\S+>|diff --git\b|@@\s+[-+]\d|[=]{3,}|"
    r"(?:\*\*)?(?:user|assistant|system|developer|tool|prompt|you|clipboard|attachment|"
    r"질문|답변|사용자|에이전트|클립보드|첨부(?:파일)?|도구\s*출력)(?:\*\*)?\s*[:>])|"
    r"!\[|\[\[|<\s*/?[a-z!]|\b(?:stdout|stderr|stack trace|user|assistant|system|질문|답변|사용자)\s*:|"
    r"(?:\b(?:attachment|clipboard|tool output|transcript)\b|클립보드|첨부\s*(?:파일|본문)|대화\s*전문)",
    re.I | re.M,
)
_DIRECTIVE = re.compile(
    r"[\x00-\x08\x0e-\x1f\x7f]|<!--|^[ \t]*(?:#{1,6}\s|(?:category|분류)\s*:|"
    r"\*\*(?:kind|files|commit|agent|session|state|supersedes)\*\*\s*:)",
    re.I | re.M,
)
_ACTION = re.compile(
    r"\b(?:implement|fix|test|debug|refactor|verify|validate|measure|build|deploy|commit|"
    r"release|publish|patch|review|document|benchmark|analy[sz]e|migrate)\b|"
    r"\b(?:run|add|write|update|change|create|remove)\b.{0,60}\b(?:tests?|code|parser|"
    r"validation|report|docs?|feature|support|file|module|function|config|api|cli)\b|"
    r"구현|수정|검증|시험|테스트|배포|커밋|리팩터링|측정|분석|디버깅|빌드|코드\s*리뷰|"
    r"(?:보고서|문서|기능|코드|설계).{0,25}(?:작성|생성|추가|변경|삭제|적용)",
    re.I,
)
_RESULT = re.compile(
    r"\b(?:implemented|fixed|tested|ran tests|debugged|refactored|verified|validated|"
    r"measured|built|deployed|committed|released|published|patched|resolved|reviewed|"
    r"documented|benchmarked|analy[sz]ed|migrated|decided|selected|approved|updated|"
    r"added|created|removed|changed|passed|failed|reproduced)\b|\bset\b.{1,60}\bto\b|"
    r"(?:구현|수정|검증|시험|테스트|배포|커밋|리팩터링|측정|분석|빌드|작성|생성|추가|"
    r"변경|삭제|적용|완료|교체|결정|선택|확정|채택|확인|재현|통과|실패|해결|개선|"
    r"승인|검토|수행|갱신)(?:을|를)?\s*(?:함|했|됨|됐|되었|하였|완료|성공|실패|통과)|"
    r"(?:테스트|시험).{0,20}(?:통과|성공|실패)",
    re.I,
)


def sensitive(value):
    """Recognize common identifiers and credential formats in a single field."""
    return bool(_PRIVATE.search(_plain(value)))


def _work_text(text):
    return not ("?" in text or _PERSONAL.search(text.strip()) or _RAW.search(text) or _PRIVATE.search(text))


def work_prompt(text):
    """Only explicit work requests may open an automatic recording turn."""
    if not isinstance(text, str) or len(text) > 4096:
        return False
    plain = _plain(text)
    return _work_text(plain) and not _DIRECTIVE.search(plain) and bool(_ACTION.search(plain))


def _permitted_text(text, mode):
    if mode == "personal":
        return not (_RAW.search(text) or _PRIVATE.search(text))
    return mode == "work" and _work_text(text)


def safe_reply(text, mode="work"):
    """Filter a hook reply in memory before issuing a reminder or retry."""
    if not isinstance(text, str) or len(text) > 4096:
        return False
    plain = _plain(text)
    return _permitted_text(plain, mode) and not _DIRECTIVE.search(plain)


def collection_prompt(text, mode):
    """Shared content gate. The caller also applies opt-outs and workspace blocks."""
    if mode == "work":
        return work_prompt(text)
    return (mode == "personal" and safe_reply(text, mode)
            and bool(_plain(text).strip()) and not re.match(r"^#?\s*AGENTS\.md\b", text, re.I))


_SKIP = re.compile(
    r"\b(?:no need to|do not want (?:this|it)|don['’]t want (?:this|it))\s+(?:be\s+)?"
    r"(?:record|log|sav)(?:e|ed|ged)?\b|"
    r"\bread[- ]?only\b|\b(?:plan|review|analysis|explanation) only\b|"
    r"\b(?:no|without|skip|do not|don['’]t|never|stop)\s+(?:use\s+|any\s+|keep a\s+|work\s+)?"
    r"(?:a2t|agent2topic|logs?|logging|record(?:s|ing)?|edit(?:s|ing)?|save|append|"
    r"chang(?:e|es|ing)|writ(?:e|ing)|modif(?:y|ying|ications?))\b|"
    r"읽기\s*전용|(?:검토|분석|확인|설명|계획|리뷰|답변)만|"
    r"(?:기록|일지|로그|a2t|저장|수정|변경|작성).{0,16}?"
    r"(?:생략|금지|없이|하지\s*마|하지\s*말|하지\s*않|지\s*마|지\s*말|안\s*해|쓰지)|"
    r"^(?:thanks?|ok|status|고마워|감사|ㅇㅋ|진행\s*상황)[!?. ]*$",
    re.I,
)


def eligible_prompt(prompt, mode):
    return collection_prompt(prompt, mode) and not _SKIP.search(prompt)


def unsafe_structure(request):
    """Reject metadata or Markdown that can bypass the caller's chosen topic."""
    for key, value in request.items():
        for item in value if isinstance(value, (list, tuple)) else (value,):
            if not isinstance(item, str):
                continue
            text = _plain(item)
            if _DIRECTIVE.search(text):
                return True
            if key != "content" and re.search(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]", text):
                return True
            if key == "raw_category_path" and "|" in text:
                return True
    return False


_FIELDS = {
    "raw_category_path", "content", "title", "files", "kind", "date_str", "log_file",
    "commit", "agent", "session", "state", "supersedes", "auto_create_rule",
    "escape_headings", "merge_same_topic",
}


def collection_entry(request, mode, *, automatic=True):
    """Screen all fields. Personal allows personal topics, never pasted conversations."""
    if not isinstance(request, dict) or request.keys() - _FIELDS:
        return False
    body = request.get("content")
    if not isinstance(body, str) or not body.strip() or len(body) > 4096:
        return False
    for key, value in request.items():
        if value is None:
            continue
        if key in ("auto_create_rule", "escape_headings", "merge_same_topic"):
            if not isinstance(value, bool):
                return False
            continue
        multiple = key in ("files", "raw_category_path") and isinstance(value, (tuple, list))
        items = value if multiple else (value,)
        for item in items:
            if not isinstance(item, str) or len(item) > 4096 or not _permitted_text(_plain(item), mode):
                return False
            if key in ("files", "log_file") and re.search(
                r"(?:^|,)\s*(?:[/\\]|[a-zA-Z]:)|(?:^|[/\\])\.\.[/\\]", _plain(item)
            ):
                return False
    return not unsafe_structure(request) and (
        not automatic or mode == "personal" or bool(_RESULT.search(_plain(body))))


def work_entry(request):
    return collection_entry(request, "work")
