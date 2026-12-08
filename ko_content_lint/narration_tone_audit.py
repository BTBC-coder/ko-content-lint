# -*- coding: utf-8 -*-
"""narration_tone_audit.py — 내레이션 대본의 «AI 티»를 셀 수 있는 규칙으로 잰다.

입력: 대본 파일. `[멘트 N — 제목]` 블록의 본문만 뽑는다(원음 컷 줄·표·메모는 무시).
      [멘트] 블록이 없으면 파일 전체를 멘트 1 하나로 본다.
출력: 규칙마다 통과/경고/실패 + 걸린 문장 인용(멘트 번호). 실패가 하나라도 있으면 종료코드 1.

    python narration_tone_audit.py 대본.txt            # 사람이 읽는 보고
    python narration_tone_audit.py 대본.txt --json     # 기계용
    python narration_tone_audit.py 대본.txt --합성용   # 합성용 사본: 영문 약어·가운뎃점·따옴표도 실패
    python narration_tone_audit.py --자가검사          # 규칙마다 무는 예·안 무는 예
    python narration_tone_audit.py --자가검사 --변이   # 규칙을 하나씩 꺼서 해당 시험이 깨지는지

근거: 실제 유튜브 내레이션 대본의 AI 티 진단 목록과 노하우 조사(R1~R26)에서 뽑은 규칙.
문턱은 «원본 script.txt 는 실패, 고친 판은 통과»가 되도록 맞췄다. 통과가 «자연스럽다»는 뜻은 아니다
(청취·사실 대조는 사람 몫). 표준 라이브러리만 쓴다.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter

# ─────────────────────────── 문턱 (경고, 실패) ───────────────────────────
# 값 n 이 «경고 문턱 이상이면 경고, 실패 문턱 이상이면 실패». None 은 그 단계 없음.
TH = {
    "끝맺음연속": (3, 4),          # 같은 끝맺음 갈래(요·죠·다·체언·질문·인용) 최장 연속
    "비슷한문장연속": (1, 3),      # 길이 ±20% · 같은 끝맺음 3연속 묶음 수
    "좁은해요비율": (0.40, 0.55),  # «~어요/에요/예요» 등 좁은 해요 끝 비율
    "해요전체비율": (0.55, 0.70),  # «~요» 끝 전체 비율
    "해요하한": 0.25,              # 이보다 낮으면 경고(채널 해요체 정체성)
    "긴문장40": (2, 3),            # 40자(공백 제외) 초과 문장 수
    "30자초과비율": (0.20, 0.25),
    "짧은문장비율": (0.10, 0.05),  # 12자 이하 비율이 «미만»이면 경고/실패(낮을수록 나쁨)
    "문두접속어합계": (7, 10),
    "문두접속어같은낱말": (3, 4),
    "번역투강": (None, 1),         # 강한 번역투 1건이면 실패
    "번역투약": (2, None),
    "정형문장": (1, 2),
    "진행안내": (2, 4),
    "빈과장어": (2, 3),
    "한자문서어": (1, 2),
    "설명꼬리": (5, 7),
    "고요꼬리": (3, 5),
    "대조프레임": (3, 5),
    "삼항나열": (4, 6),            # 조사 §4: 편당 3 초과 경고
    "숫자과밀": (1, 3),
    "쉼표과다": (2, 3),            # 쉼표 3개 이상 문장 수
    "주어쉼표": (1, 2),
    "멘트반복": (1, 2),
    "위험기호": (None, 1),
    "재진술": (1, None),           # 경고만
    "약어휘": (5, None),           # 경고만(상한은 시험 후 보정)
    "메타낱말": (1, 3),
    "거였죠꼬리": (1, None),        # 경고만
    "금지호칭": (1, None),         # 경고만
    "예고약속": (1, 2),            # 2026-12-05 사장님: «숫자로 가려 드릴게요» 같은 예고·약속 멘트 — 1건 경고, 2건 실패
}
SHORT_LEN = 12
LONG_LEN = 40
MID_LEN = 30
MAX_QUOTES = 6

DISABLED: set[str] = set()  # 변이 확인용: 여기 든 규칙은 늘 통과

# ─────────────────────────── 사전 ───────────────────────────
CONJ = ["그리고", "그러나", "하지만", "또한", "따라서", "이처럼", "한편", "게다가", "더욱이", "나아가",
        "결론적으로", "정리하면", "요약하면", "이어서", "그래서", "그런데", "그러면서", "그러고는",
        "곧이어", "즉", "결국", "특히"]
TRANS_HARD = ["에 의해", "에 의하여", "에 있어서", "에 있어", "의 경우", "함으로써", "되어지", "보여지",
              "로 사료", "으로 사료", "에 관하여", "을 가지고 있", "를 가지고 있", "로 인하여"]
TRANS_SOFT = ["에 대한", "에 대해", "을 통해", "를 통해", "의 소통", "에 관한"]
STOCK = ["알아보겠습니다", "살펴보겠습니다", "알아볼게요", "살펴볼게요", "알아보도록", "결론적으로",
         "라고 할 수 있", "시사하는 바", "가 중요합니다", "이 중요합니다", "기대됩니다", "시대에",
         "정리하면", "요약하면", "끝까지 보시면", "도움이 되셨다면", "다음 편에서 뵐", "구독 부탁",
         "좋아요와 구독", "오늘은 여러분", "함께 알아", "정리해 볼게요", "정리해 보면", "정리해 보겠습니다"]
PROG_PAT = [r"이렇게 [가-힣]+(?:했|았|었|웠|겼|렸)어요[.]?$", r"한 가지를 더", r"짚어 ?볼", r"다음 차례",
            r"순서로 (?:갑니다|가겠|가 볼게|볼게)", r"끝부분이에요", r"바로 이어서", r"^다음은 ",
            r"^이번에는 ", r"살펴볼 대목", r"먼저 볼 것"]
HYPE = ["매우", "혁신적", "획기적", "놀라운", "충격적", "역대급", "결정타", "엄청난", "엄청", "굉장히",
        "대단히", "핵심적인", "어마어마"]
SINO = ["사료", "도모", "제반", "상기", "대목", "조치를 취하", "해당", "금번", "귀추", "주목된다"]
EXPLAIN_TAIL = [r"거예요$", r"거죠$", r"겁니다$", r"셈이에요$", r"셈이죠$", r"셈입니다$", r"말이에요$",
                r"뜻이에요$", r"뜻이죠$", r"얘기죠$", r"얘기예요$", r"이야기예요$"]
CONTRAST = [r"[가-힣]+(?:이|가) 아니라", r"뿐(?:만)? 아니라", r"단순(?:한|히) ", r"라기보다", r"[가-힣]+(?:이|가) 아닌 ",
            r"(?:[가-힣]+ ?)?(?:게|건) 아니라"]
CONTRAST_FIRST_END = re.compile(r"(?:아니었습니다|아니었어요|아니에요|아닙니다|아니었죠)$")
CONTRAST_SECOND_END = re.compile(r"(?:였죠|이었죠|였습니다|이었습니다|였어요|이었어요)$")
META_PAT = [
    (r"(?<![가-힣])(한 )?문장(이|을|은|의|도|만|로|에|엔|하나|이에요|입니다|이었|들)?(?![가-힣])|한 ?줄(로|을|만|이|엔|은)?(?![가-힣])",
     r"한 줄로 세운 표|한 줄이 통째로 이름"),
    (r"숫자(가|는|를|로|예요|였|입니다|이에요|인지|라기|도|의|가 바뀌| 두 개| 뒤| 안| 앞)",
     r"숫자 ?표기"),
    (r"(성적표|실적표|점수표에서|표로 보면|표 하나|장면이? 하나|장면들이에요|그림이 (달라|바뀌|떠오)|이 그림을|단어 하나|질문 하나|키워드|포인트는)",
     ""),
    (r"(정리해 ?볼게요|정리하면|요약하면|줄이면 이렇|한마디로 (말하면|하면)|핵심은)",
     ""),
]
# 2026-12-05 사장님 지적 «숫자로 가려 드린다 이런 거 AI 티 나는 멘트» — 우리 대본 377편에서 모은 예고·약속형 멘트.
# 내용 대신 «무엇을 해 드리겠다»고 약속하는 말. 진짜로 보여 주면 된다(약속 대신 첫 사실을 바로 말한다).
PROMISE_PAT = [
    r"(?:가려|짚어|풀어|따져|파헤쳐|알려|보여|정리해|설명해) ?(?:드릴게요|드릴께요|드리겠습니다|드릴까요)",
    r"(?:가려|짚어|풀어|따져|파헤쳐) ?(?:볼게요|볼께요|보겠습니다|보죠|봅시다|보도록)",
    r"어디까지(?:가)? [가-힣]+(?:고|이고|인지),? 어디부터",
    r"숫자로 (?:가려|짚어|따져|풀어|확인|보여|증명)",
    r"(?:끝까지|마지막까지) (?:보시면|보셔야|들으시면|보세요)",
    r"진짜 (?:이유|반전|문제|핵심|정체|속사정)",
    r"(?:^|[.!?] )과연 ",
    r"지금부터 [가-힣 ,]{0,20}(?:펼쳐|알아|살펴|짚어|풀어|가려|따져) ?(?:보겠|볼게|드릴|드리겠)",
    r"(?:숨은|숨겨진) (?:이야기|진실|비밀)",
    r"놓치지 마세요",
    r"파헤칠",
    r"하나(?:씩|하나) (?:짚어|따져|풀어|가려) ?(?:드릴|볼게|보겠)",
]
GEOYEOT_TAIL = [r"(?:다는 거였죠|다는 거였어요|다는 거였습니다|라는 거였죠)$"]
WEAKWORDS = ["다양한", "중요한", "통해", "고려", "제공", "관련", "기반", "이러한", "효과적", "해당"]
HARD_SYM = re.compile(r"[%~/()&+#=<>]|\.\.\.")
SOFT_SYM = re.compile(r"[·“”‘’\"'—–]|[A-Z]{2,}")
CONNECTIVE_END = re.compile(r"(?:고|며|서|면|데|지만|니|도|든지|거나|려고|면서)$")
TITLE_END = re.compile(r"(?:최고위원|대표|의원|위원장|장관|대통령|총리|원내대표)$")


# ─────────────────────────── 파싱 ───────────────────────────
HEADER = re.compile(r"^\[멘트\s*(\d+)\s*(?:[—\-–]\s*(.*?))?\]\s*$")


def parse_ments(text: str) -> list[dict]:
    lines = text.splitlines()
    ments, cur = [], None
    for ln in lines:
        m = HEADER.match(ln.strip())
        if m:
            cur = {"no": int(m.group(1)), "title": (m.group(2) or "").strip(), "lines": []}
            ments.append(cur)
            continue
        if cur is None:
            continue
        if not ln.strip() or ln.startswith((" ", "\t", "[", "#", "|")):
            if cur["lines"]:
                cur = None
            continue
        cur["lines"].append(ln.strip())
    out = [{"no": c["no"], "title": c["title"], "text": " ".join(c["lines"])} for c in ments if c["lines"]]
    if not out and text.strip():
        out = [{"no": 1, "title": "(전체)", "text": " ".join(l.strip() for l in lines if l.strip())}]
    return out


def split_sentences(text: str) -> list[str]:
    out, buf, i, n = [], [], 0, len(text)
    while i < n:
        ch = text[i]
        buf.append(ch)
        if ch in ".?!" and not (ch == "." and i + 1 < n and text[i + 1].isdigit()) \
                and not (ch == "." and i + 1 < n and text[i + 1] == "."):
            j = i + 1
            while j < n and text[j] in "”’\"'」』)":
                buf.append(text[j])
                j += 1
            s = "".join(buf).strip()
            if s:
                out.append(s)
            buf, i = [], j
            continue
        i += 1
    s = "".join(buf).strip()
    if s:
        out.append(s)
    return out


def nchar(s: str) -> int:
    return len(re.sub(r"\s", "", s))


def strip_quotes(s: str) -> str:
    """따옴표·겹낫표 안(원문 인용)은 사전 검사에서 뺀다."""
    return re.sub(r"“[^”]*”|‘[^’]*’|«[^»]*»|\"[^\"]*\"", " ", s)


def core(s: str) -> str:
    return re.sub(r"[.?!”’\"'」』)\s]+$", "", s)


def ending_class(s: str) -> str:
    st = s.rstrip()
    if st.endswith("?"):
        return "질문"
    if re.search(r"[”’\"]$", st):
        return "인용"
    c = core(st)
    if not c:
        return "체언"
    if c.endswith("요"):
        return "요"
    if c.endswith(("죠", "지요")):
        return "죠"
    if c.endswith("다"):
        return "다"
    return "체언"


NARROW_EXCL = ("고요", "거든요", "세요", "네요", "군요", "데요", "지요", "까요", "나요", "가요")


def is_narrow_haeyo(s: str) -> bool:
    c = core(s)
    return c.endswith("요") and not s.rstrip().endswith("?") and not c.endswith(NARROW_EXCL)


# ─────────────────────────── 문서 모형 ───────────────────────────
class Doc:
    def __init__(self, ments: list[dict]):
        self.ments = ments
        self.sents: list[tuple[int, str]] = []
        for m in ments:
            m["sents"] = split_sentences(m["text"])
            for s in m["sents"]:
                self.sents.append((m["no"], s))


def grade(value, key, lower_is_bad=False):
    w, f = TH[key]
    if lower_is_bad:
        if f is not None and value < f:
            return "실패"
        if w is not None and value < w:
            return "경고"
        return "통과"
    if f is not None and value >= f:
        return "실패"
    if w is not None and value >= w:
        return "경고"
    return "통과"


def worst(*st):
    order = {"통과": 0, "경고": 1, "실패": 2}
    return max(st, key=lambda x: order[x])


def q(no, s):
    s = s.strip()
    return {"멘트": no, "문장": s if len(s) <= 70 else s[:68] + "…"}


# ─────────────────────────── 규칙 ───────────────────────────
RULES: list[tuple[str, str, callable]] = []


def rule(rid, name):
    def deco(fn):
        RULES.append((rid, name, fn))
        return fn
    return deco


@rule("R01", "같은 끝맺음 연속")
def r_ending_run(d: Doc, opt):
    best, run, start, prev, hits = 0, 0, 0, None, []
    cls = [ending_class(s) for _, s in d.sents]
    best_start = 0
    for i, c in enumerate(cls):
        if c == prev:
            run += 1
        else:
            run, start, prev = 1, i, c
        if run > best:
            best, best_start = run, start
    if best >= TH["끝맺음연속"][0]:
        for k in range(best_start, min(best_start + best, best_start + MAX_QUOTES)):
            hits.append(q(*d.sents[k]))
    kind = cls[best_start] if cls else "-"
    return grade(best, "끝맺음연속"), f"최장 {best}연속({kind})", hits


@rule("R02", "길이·끝맺음이 비슷한 문장 3연속")
def r_similar_run(d: Doc, opt):
    hits, cnt, i = [], 0, 0
    S = d.sents
    while i + 2 < len(S):
        tri = S[i:i + 3]
        cl = {ending_class(s) for _, s in tri}
        ln = [nchar(s) for _, s in tri]
        mean = sum(ln) / 3
        if len(cl) == 1 and mean > 0 and all(abs(x - mean) <= 0.2 * mean for x in ln):
            cnt += 1
            if len(hits) < MAX_QUOTES:
                hits.append(q(*tri[0]))
            i += 3
        else:
            i += 1
    return grade(cnt, "비슷한문장연속"), f"{cnt}묶음", hits


@rule("R03", "해요 끝맺음 비율")
def r_haeyo_ratio(d: Doc, opt):
    n = len(d.sents) or 1
    narrow = sum(is_narrow_haeyo(s) for _, s in d.sents)
    broad = sum(ending_class(s) == "요" for _, s in d.sents)
    rn, rb = narrow / n, broad / n
    st = worst(grade(rn, "좁은해요비율"), grade(rb, "해요전체비율"),
               "경고" if rb < TH["해요하한"] else "통과")
    return st, f"좁은 해요 {narrow}/{n}({rn:.0%}) · 해요 전체 {broad}/{n}({rb:.0%})", []


@rule("R04", "40자 초과 문장")
def r_long40(d: Doc, opt):
    hits = [q(no, s) for no, s in d.sents if nchar(s) > LONG_LEN]
    mx = max((nchar(s) for _, s in d.sents), default=0)
    return grade(len(hits), "긴문장40"), f"{len(hits)}문장(최대 {mx}자)", hits[:MAX_QUOTES]


@rule("R05", "30자 초과 문장 비율")
def r_mid30(d: Doc, opt):
    n = len(d.sents) or 1
    hits = [q(no, s) for no, s in d.sents if nchar(s) > MID_LEN]
    r = len(hits) / n
    return grade(r, "30자초과비율"), f"{len(hits)}/{n}({r:.0%})", hits[:MAX_QUOTES]


@rule("R06", "짧은 문장(12자 이하) 비율")
def r_short(d: Doc, opt):
    n = len(d.sents) or 1
    k = sum(nchar(s) <= SHORT_LEN for _, s in d.sents)
    r = k / n
    return grade(r, "짧은문장비율", lower_is_bad=True), f"{k}/{n}({r:.0%})", []


@rule("R07", "문두 접속어")
def r_conj(d: Doc, opt):
    c, hits = Counter(), []
    for no, s in d.sents:
        first = re.sub(r"[,.\s]+$", "", s.split()[0]) if s.split() else ""
        two = " ".join(s.split()[:2]).rstrip(",")
        w = first if first in CONJ else ("바로 이어서" if two == "바로 이어서" else None)
        if w:
            c[w] += 1
            hits.append(q(no, s))
    tot = sum(c.values())
    same = max(c.values(), default=0)
    st = worst(grade(tot, "문두접속어합계"), grade(same, "문두접속어같은낱말"))
    detail = f"합계 {tot}" + (f" · " + ", ".join(f"{k} {v}" for k, v in c.most_common()) if c else "")
    return st, detail, hits[:MAX_QUOTES]


def _dict_hits(d: Doc, words, regex=False):
    hits, cnt = [], 0
    for no, s in d.sents:
        body = strip_quotes(s)
        for w in words:
            found = re.findall(w, core(body) if w.endswith("$") else body) if regex else \
                [1] * body.count(w)
            if found:
                cnt += len(found)
                hits.append(q(no, s) | {"낱말": w.rstrip("$").replace("[.]?", "")})
    return cnt, hits


@rule("R08", "번역투·피동")
def r_trans(d: Doc, opt):
    hard, h1 = _dict_hits(d, TRANS_HARD)
    soft, h2 = _dict_hits(d, TRANS_SOFT)
    st = worst(grade(hard, "번역투강"), grade(soft, "번역투약"))
    return st, f"강 {hard} · 약 {soft}", (h1 + h2)[:MAX_QUOTES]


@rule("R09", "정형 여닫이 문장")
def r_stock(d: Doc, opt):
    n, h = _dict_hits(d, STOCK)
    return grade(n, "정형문장"), f"{n}건", h[:MAX_QUOTES]


@rule("R10", "진행 안내문(이어서·다음 차례·이렇게 ~했어요·목차 읽기)")
def r_prog(d: Doc, opt):
    n, h = _dict_hits(d, PROG_PAT, regex=True)
    return grade(n, "진행안내"), f"{n}건", h[:MAX_QUOTES]


@rule("R11", "빈 과장어")
def r_hype(d: Doc, opt):
    n, h = _dict_hits(d, HYPE)
    return grade(n, "빈과장어"), f"{n}건", h[:MAX_QUOTES]


@rule("R12", "한자 문서어(대목·해당·사료 등)")
def r_sino(d: Doc, opt):
    n, h = _dict_hits(d, SINO)
    return grade(n, "한자문서어"), f"{n}건", h[:MAX_QUOTES]


@rule("R13", "설명 꼬리(~거예요·~거죠·~라는 말/뜻이에요)")
def r_explain(d: Doc, opt):
    n, h = _dict_hits(d, EXPLAIN_TAIL, regex=True)
    return grade(n, "설명꼬리"), f"{n}건", h[:MAX_QUOTES]


@rule("R14", "«~고요» 덧붙이기 꼬리")
def r_goyo(d: Doc, opt):
    h = [q(no, s) for no, s in d.sents if core(s).endswith("고요")]
    return grade(len(h), "고요꼬리"), f"{len(h)}건", h[:MAX_QUOTES]


@rule("R15", "대조 프레임(~가 아니라·~뿐 아니라)")
def r_contrast(d: Doc, opt):
    n, h = _dict_hits(d, CONTRAST, regex=True)
    for m in d.ments:
        for first, second in zip(m["sents"], m["sents"][1:]):
            if CONTRAST_FIRST_END.search(core(first)) and CONTRAST_SECOND_END.search(core(second)):
                n += 1
                h.append(q(m["no"], first + " " + second))
    return grade(n, "대조프레임"), f"{n}건", h[:MAX_QUOTES]


def is_triad(s: str) -> bool:
    segs = [x.strip() for x in strip_quotes(s).split(",")]
    if len(segs) < 3:
        return False
    mids = segs[1:-1]
    for m in mids:
        m2 = core(m)
        if not m2 or nchar(m2) > 14 or CONNECTIVE_END.search(m2):
            return False
    if all(TITLE_END.search(core(x).split()[-1] if core(x).split() else "") for x in mids):
        return False  # 인명·직함 나열은 사실 전달이라 뺀다
    return True


@rule("R16", "3항 나열(A, B, C)")
def r_triad(d: Doc, opt):
    h = [q(no, s) for no, s in d.sents if is_triad(s)]
    return grade(len(h), "삼항나열"), f"{len(h)}문장", h[:MAX_QUOTES]


DATE_SPAN = re.compile(r"(?:\d+월 ?)?\d+일(?:과 \d+일|~\d+일|·\d+일)?")


def number_items(s: str) -> tuple[int, int]:
    dates = DATE_SPAN.findall(s)
    rest = DATE_SPAN.sub(" ", s)
    nums = re.findall(r"\d+(?:\.\d+)?", rest)
    return len(dates), len(dates) + len(nums)


@rule("R17", "한 문장 숫자·날짜 과밀")
def r_numbers(d: Doc, opt):
    h = []
    for no, s in d.sents:
        dt, tot = number_items(s)
        if dt >= 2 or tot >= 3:
            h.append(q(no, s) | {"날짜": dt, "숫자항목": tot})
    return grade(len(h), "숫자과밀"), f"{len(h)}문장", h[:MAX_QUOTES]


@rule("R18", "쉼표 과다(한 문장 3개 이상)")
def r_commas(d: Doc, opt):
    h = [q(no, s) for no, s in d.sents if strip_quotes(s).count(",") >= 3]
    return grade(len(h), "쉼표과다"), f"{len(h)}문장", h[:MAX_QUOTES]


SUBJ_COMMA = re.compile(r"^(?:\S+\s){0,2}\S*(?<!에)(?<!에서)(?:은|는|이|가),")


@rule("R19", "주어 직후 쉼표")
def r_subj_comma(d: Doc, opt):
    h = [q(no, s) for no, s in d.sents if SUBJ_COMMA.search(strip_quotes(s).strip())]
    return grade(len(h), "주어쉼표"), f"{len(h)}문장", h[:MAX_QUOTES]


def _words(s):
    return [re.sub(r"[^\w가-힣]", "", w) for w in s.split() if re.sub(r"[^\w가-힣]", "", w)]


@rule("R20", "앞뒤 멘트 첫·끝 2어절 반복")
def r_ment_repeat(d: Doc, opt):
    h, M = [], d.ments
    for a, b in zip(M, M[1:]):
        wa, wb = _words(a["text"]), _words(b["text"])
        if len(wa) >= 2 and len(wb) >= 2:
            if wa[:2] == wb[:2]:
                h.append({"멘트": b["no"], "문장": f"첫 2어절 «{' '.join(wb[:2])}»이 멘트 {a['no']}와 같음"})
            if wa[-2:] == wb[-2:]:
                h.append({"멘트": b["no"], "문장": f"끝 2어절 «{' '.join(wb[-2:])}»이 멘트 {a['no']}와 같음"})
    return grade(len(h), "멘트반복"), f"{len(h)}쌍", h[:MAX_QUOTES]


@rule("R21", "TTS 위험 기호(% ~ / 괄호 등)")
def r_symbols(d: Doc, opt):
    hard, soft = [], []
    for no, s in d.sents:
        if HARD_SYM.search(s):
            hard.append(q(no, s) | {"기호": "".join(sorted(set(HARD_SYM.findall(s))))})
        if SOFT_SYM.search(s):
            soft.append(q(no, s) | {"기호": " ".join(sorted(set(SOFT_SYM.findall(s))))})
    n = len(hard) + (len(soft) if opt.get("synth") else 0)
    st = grade(n, "위험기호")
    note = f"강 {len(hard)}문장" + (f" · 합성용 정규화 대상(약어·가운뎃점·따옴표) {len(soft)}문장"
                                    + ("" if opt.get("synth") else "(표시용이라 참고만)"))
    return st, note, (hard + (soft if opt.get("synth") else []))[:MAX_QUOTES]


def _stems(s):
    return {w[:2] for w in _words(strip_quotes(s)) if len(w) >= 2 and not w.isdigit()}


@rule("R22", "멘트 끝 재진술(앞 문장 낱말 재사용 70%↑)")
def r_restate(d: Doc, opt):
    h = []
    for m in d.ments:
        ss = m["sents"]
        if len(ss) < 3:
            continue
        last = _stems(ss[-1])
        if len(last) < 3:
            continue
        before = set().union(*[_stems(x) for x in ss[:-1]])
        if len(last & before) / len(last) >= 0.7:
            h.append(q(m["no"], ss[-1]))
    return grade(len(h), "재진술"), f"{len(h)}멘트(경고만)", h[:MAX_QUOTES]


@rule("R23", "빈출 약어휘(다양한·통해·관련 등)")
def r_weak(d: Doc, opt):
    n, h = _dict_hits(d, WEAKWORDS)
    return grade(n, "약어휘"), f"{n}건(경고만)", h[:MAX_QUOTES]


@rule("R24", "메타 낱말")
def r_meta(d: Doc, opt):
    n, h = 0, []
    for no, s in d.sents:
        body = strip_quotes(s)
        for pat, exception in META_PAT:
            if exception and re.search(exception, body):
                continue
            found = list(re.finditer(pat, body))
            n += len(found)
            h.extend(q(no, s) | {"낱말": match.group()} for match in found)
    return grade(n, "메타낱말"), f"{n}건", h[:MAX_QUOTES]


@rule("R25", "~다는 거였죠 꼬리")
def r_geoyeot(d: Doc, opt):
    n, h = _dict_hits(d, GEOYEOT_TAIL, regex=True)
    return grade(n, "거였죠꼬리"), f"{n}건(경고만)", h[:MAX_QUOTES]


@rule("R26", "금지 호칭")
def r_address(d: Doc, opt):
    n, h = _dict_hits(d, ["여러분"])
    return grade(n, "금지호칭"), f"{n}건(경고만)", h[:MAX_QUOTES]


@rule("R27", "예고·약속 멘트(가려/짚어/따져 드릴게요·어디까지 맞고 어디부터·진짜 이유)")
def r_promise(d: Doc, opt):
    n, h = _dict_hits(d, PROMISE_PAT, regex=True)
    return grade(n, "예고약속"), f"{n}건", h[:MAX_QUOTES]


# ─────────────────────────── 실행 ───────────────────────────
def audit_text(text: str, synth=False) -> dict:
    d = Doc(parse_ments(text))
    res = []
    for rid, name, fn in RULES:
        if rid in DISABLED:
            res.append({"id": rid, "규칙": name, "판정": "통과", "값": "(꺼짐)", "인용": []})
            continue
        st, val, hits = fn(d, {"synth": synth})
        res.append({"id": rid, "규칙": name, "판정": st, "값": val, "인용": hits})
    cnt = Counter(r["판정"] for r in res)
    return {"멘트수": len(d.ments), "문장수": len(d.sents),
            "글자수": sum(nchar(m["text"]) for m in d.ments),
            "요약": {"통과": cnt["통과"], "경고": cnt["경고"], "실패": cnt["실패"]}, "규칙": res}


def print_report(path, r):
    print(f"대본: {path}")
    print(f"멘트 {r['멘트수']}개 · 문장 {r['문장수']}개 · 멘트 글자 {r['글자수']}자(공백 제외)")
    for x in r["규칙"]:
        print(f"[{x['판정']}] {x['id']} {x['규칙']} — {x['값']}")
        if x["판정"] != "통과":
            for h in x["인용"]:
                extra = f" ({h['낱말']})" if "낱말" in h else ""
                print(f"    멘트 {h['멘트']}: «{h['문장']}»{extra}")
    s = r["요약"]
    print(f"\n요약: 통과 {s['통과']} · 경고 {s['경고']} · 실패 {s['실패']}"
          + ("  → 실패가 있어 다시 써야 합니다" if s["실패"] else ""))


# ─────────────────────────── 자가검사 ───────────────────────────
def M(*texts):
    return "\n\n".join(f"[멘트 {i + 1} — 시험]\n{t}" for i, t in enumerate(texts))


BITE_SAFE = {
    "R01": (M("그가 말했어요. 그녀가 답했어요. 다들 웃었어요. 회의가 끝났어요."),
            M("그가 말했어요. 그녀는 답하지 않았죠. 회의는 끝났습니다. 남은 건 숫자.")),
    "R02": (M("오늘 회의는 길었어요. 내일 회의도 길어요. 모레 회의도 길어요. 짧다.", "끝입니다. 다음.", "아니죠?"),
            M("회의는 길었어요. 내일 회의는 오전 아홉 시에 시작하는데 아주 길어질 거예요. 짧죠.")),
    "R03": (M("말했어요. 답했어요. 웃었어요. 끝났습니다. 남았어요."),
            M("말했어요. 답했죠. 웃었어요. 끝났습니다. 남은 숫자. 그랬죠.")),
    "R04": (M("다음 날인 13일 금요일 최민희와 이성윤과 한민수 세 최고위원은 최고위원회의에 나오지 않고 대신 소통관에서 회견을 열었어요. "
              "그리고 같은 날 저녁에는 김민석 대표가 직접 윤리감찰을 지시하면서 당 안팎이 크게 술렁였다고 전해졌어요. "
              "이튿날 아침에도 최고위원회의 자리 셋은 비어 있었고 기자들은 그 빈자리를 계속 사진으로 찍어 보도했어요."),
            M("다음 날 자리 셋이 비었어요. 세 사람은 회견을 열었죠.")),
    "R05": (M("다음 날인 13일 금요일 세 최고위원은 최고위원회의에 나오지 않았어요. 짧죠."),
            M("자리 셋이 비었어요. 회견이 열렸죠. 짧습니다. 끝.")),
    "R06": (M("최민희 최고위원이 월요일 회의에서 먼저 마이크를 잡았어요. 서미화 최고위원은 녹취의 취지를 길게 정리했죠."),
            M("최민희 최고위원이 먼저 마이크를 잡았어요. 짧은 사과였죠. 그다음이 문제.")),
    "R07": (M("그리고 말했어요. 그리고 답했죠. 그리고 웃었습니다. 그리고 끝."),
            M("말했어요. 그러고는 답했죠. 다만 웃지는 않았습니다.")),
    "R08": (M("이 문제에 있어서 당은 침묵했어요."), M("당은 이 문제에 침묵했어요.")),
    "R09": (M("정리해 볼게요. 정리해 보면 사과는 없었어요. 정리해 보겠습니다. 결론적으로 시사하는 바가 커요."),
            M("사과는 없었어요. 일정은 다음 주로 밀렸죠.")),
    "R10": (M("서 최고위원은 이렇게 말했어요. 이어서 한 가지를 더 꺼냈어요. 다음 차례는 박 최고위원.", "발단, 사과, 충돌, 숫자 순서로 갑니다."),
            M("서 최고위원이 입을 엽니다. 하나를 더 요구합니다.")),
    "R11": (M("매우 충격적인 장면이에요. 역대급 반전이죠. 놀라운 숫자예요."), M("지지율은 34.6퍼센트였어요.")),
    "R12": (M("짚어 볼 대목은 이거예요. 해당 발언은 사과였죠."), M("여기서 걸리는 말이 있어요.")),
    "R13": (M("감찰하라고 한 거예요. 따지자고 한 거예요. 책임지라는 거죠. 묶은 사람이 풀라는 말이에요. "
              "들어가지 않았다는 뜻이에요. 다르게 들릴 거라는 얘기죠. 문제라는 거죠."),
            M("감찰하라고 했어요. 따지자고 나섰죠. 책임지라는 거죠.")),
    "R14": (M("최저였고요. 의혹이고요. 했고요. 꼽았고요. 남았고요."), M("최저였어요. 의혹이 남았죠.")),
    "R15": (M("실수가 아니라 계산이죠. 사라진 게 아니라 바뀌었어요. 그건 아니라는 말이 나왔죠. "
              "쥐여 준 건 돈이 아니었습니다. 문장 하나였죠. 단순한 사과가 아니라 반격이에요. 말뿐 아니라 행동도 있었어요. 개인이 아닌 당의 문제죠."),
            M("사과 뒤에 반격이 붙었어요. 돈은 아니었습니다. 책을 받았죠.")),
    "R16": (M("발단, 사과, 충돌, 숫자로 갑니다.", "분노, 실망, 체념이 남았어요.", "말, 글, 침묵이 이어졌죠.", "돈, 표, 자리가 걸렸어요."),
            M("최민희, 이성윤, 한민수 최고위원이 빠졌어요. 사과와 반격이 이어졌죠.")),
    "R17": (M("조사는 11월 12일과 13일 진행해 16일 발표했어요.", "3월 2일 시작해 4월 5일 끝났어요.", "1, 2, 3번이 남았죠."),
            M("조사는 11월 12일과 13일. 발표는 16일.")),
    "R18": (M("그는, 그날, 그 자리에서, 그렇게 말했어요.", "아침, 점심, 저녁, 밤까지 이어졌어요.", "하나, 둘, 셋, 넷."),
            M("그는 그날 그렇게 말했어요. 아침부터 밤까지, 이어졌죠.")),
    "R19": (M("녹취의 취지가, 대통령이 반대했다는 쪽이었어요.", "서 최고위원은, 두 겹으로 봤어요."),
            M("녹취의 취지는 대통령이 반대했다는 쪽이었어요. 주말에는, 글이 올라왔죠.")),
    "R20": (M("같은 회의에서 그가 말했어요.", "같은 회의에서 그녀가 답했어요.", "같은 회의에서 모두 웃었어요."),
            M("월요일 회의에서 그가 말했어요.", "금요일에는 자리가 비었죠.")),
    "R21": (M("지지율은 34.6%였어요."), M("지지율은 34.6퍼센트였어요.")),
    "R22": (M("서 최고위원은 대통령 명예를 말했어요. 정부 정당성도 말했죠. 서 최고위원은 대통령 명예와 정부 정당성을 말했어요."),
            M("서 최고위원은 대통령 명예를 말했어요. 정부 정당성도 말했죠. 그러고는 윤리심판원에 엄중한 판단을 주문합니다.")),
    "R23": (M("다양한 관련 기반을 통해 효과적인 제공을 고려했어요. 이러한 해당 사항이죠."), M("당은 일정을 미뤘어요.")),
    "R24": (M("쥐여 준 건 돈이 아니었습니다. 문장 하나였죠. 숫자는 달라졌어요. "
              "성적표를 펴 봅니다. 핵심은 순서예요."),
            M("말 한마디를 건넸어요. 숫자 3을 적었어요. 숫자 표기만 고쳤어요. 한 줄로 세운 표를 봤어요.")),
    "R25": (M("셋이 다 찬성해야 한다는 거였죠."), M("셋이 다 찬성해야 한다고 했어요.")),
    "R26": (M("여러분께 설명할게요."), M("시청자께 설명할게요.")),
    "R27": (M("어디까지 맞고 어디부터 부풀었는지 숫자로 가려 드릴게요.", "얼마나 믿어도 되는지 따져 볼게요."),
            M("얼음 하나 시원하게 띄워 드리겠습니다.", "한국 작품은 다섯 해 동안 세 배로 늘었어요.")),
}


NATURAL = M(
    "월요일 아침 회의. 첫 마이크는 최 최고위원이 잡았어요. 짧은 사과였죠.",
    "그런데 사과 뒤에 요구가 붙습니다. 녹취록을 전부 공개하겠다고 했어요. 앞뒤를 다 들으면 다르게 들린다는 주장이죠.",
    "맞은편의 답은 결자해지. 의혹을 꺼낸 대표가 풀라는 요구예요. 대표는 이 자리에서 답하지 않았습니다.",
    "그날 숫자도 나왔어요. B정당 34.6퍼센트. 출범 뒤 가장 낮았습니다.",
)


def selftest(verbose=True) -> list[str]:
    fails = []
    ids = [r[0] for r in RULES]
    for rid in ids:
        bite, safe = BITE_SAFE[rid]
        rb = next(x for x in audit_text(bite)["규칙"] if x["id"] == rid)
        rs = next(x for x in audit_text(safe)["규칙"] if x["id"] == rid)
        okb, oks = rb["판정"] != "통과", rs["판정"] == "통과"
        if not okb:
            fails.append(f"{rid} 무는 예가 통과함({rb['값']})")
        if not oks:
            fails.append(f"{rid} 안 무는 예가 {rs['판정']}({rs['값']})")
        if verbose:
            print(f"  {'OK ' if okb and oks else 'XX '}{rid} 무는 예 [{rb['판정']}] {rb['값']} / 안 무는 예 [{rs['판정']}] {rs['값']}")
    extra = [
        ("R09", "정리해 보면 지금은 달라요.", True),
        ("R09", "정리해 보겠습니다.", True),
        ("R15", "사라진 게 아니라 옮겨졌어요.", True),
        ("R15", "건 아니라는 설명이 나왔어요.", True),
        ("R15", "쥐여 준 건 돈이 아니었습니다. 문장 하나였죠.", True),
        ("R15", "돈이 아니었습니다. 그 뒤로 떠났어요.", False),
        ("R24", "문장 하나였죠.", True),
        ("R24", "숫자는 달라졌어요.", True),
        ("R24", "성적표를 펼쳤어요.", True),
        ("R24", "핵심은 순서예요.", True),
        ("R24", "숫자 3을 적었어요.", False),
        ("R24", "숫자 표기만 고쳤어요.", False),
        ("R24", "한 줄로 세운 표를 봤어요.", False),
        ("R24", "한 줄이 통째로 이름이 됐어요.", False),
        ("R25", "셋이 찬성한다는 거였어요.", True),
        ("R25", "셋이 찬성한다는 거였습니다.", True),
        ("R25", "답이라는 거였죠.", True),
        ("R25", "셋이 찬성한다고 했어요.", False),
        ("R26", "여러분께 드립니다.", True),
        ("R26", "시청자께 드립니다.", False),
        ("R27", "숫자로 가려 드릴게요.", True),
        ("R27", "여기서부터가 진짜 반전입니다.", True),
        ("R27", "그 이유를 하나씩 짚어 드릴게요.", True),
        ("R27", "끝까지 보시면 답이 나옵니다.", True),
        ("R27", "과연 그 돈은 어디로 갔을까요?", True),
        ("R27", "한씨 부인은 끝까지 들었습니다.", False),
        ("R27", "노인은 아이의 맥을 짚어보고는 눈을 크게 떴습니다.", False),
        ("R27", "얼음 하나 시원하게 띄워 드리겠습니다.", False),
    ]
    for rid, sentence, expected in extra:
        result = next(x for x in audit_text(M(sentence))["규칙"] if x["id"] == rid)
        # R15는 1건을 잡아도 문턱(3건) 전에는 통과이므로 실제 탐지 건수를 확인한다.
        bitten = (result["값"] != "(꺼짐)" and result["값"] != "0건") if rid == "R15" else result["판정"] != "통과"
        if bitten != expected:
            fails.append(f"{rid} 추가 예시 오판: {sentence} ({result['값']})")
    # 헛경보 검사: 사람이 다듬은 짧은 대본 한 편은 «실패» 0건이어야 한다
    nat = audit_text(NATURAL)
    bad = [x["id"] for x in nat["규칙"] if x["판정"] == "실패" and x["id"] not in DISABLED]
    if bad:
        fails.append(f"헛경보: 자연스러운 견본에서 실패 {bad}")
    if verbose:
        print(f"  {'OK ' if not bad else 'XX '}헛경보 견본 — 실패 {len(bad)}건 {bad}")
    missing = set(ids) - set(BITE_SAFE)
    if missing:
        fails.append(f"시험 없는 규칙: {sorted(missing)}")
    return fails


def mutation_check():
    print("\n변이 확인 — 규칙을 하나씩 꺼서 자가검사가 깨지는지 본다")
    caught = 0
    for rid, name, _ in RULES:
        DISABLED.clear()
        DISABLED.add(rid)
        f = selftest(verbose=False)
        DISABLED.clear()
        hit = any(x.startswith(rid) for x in f)
        caught += hit
        print(f"  {rid} 끔 → {'시험이 잡음' if hit else '안 잡힘(!)'}: {f[0] if f else '-'}")
    print(f"변이 {len(RULES)}개 중 {caught}개를 시험이 잡았다")
    return caught == len(RULES)


def _self_test():
    from contextlib import redirect_stdout
    from io import StringIO

    cases = (
        ("공백 대본", parse_ments, (" \n\t",), []),
        ("헤더 없는 대본", parse_ments, (" 첫 줄\n\n 둘째 줄 ",),
         [{"no": 1, "title": "(전체)", "text": "첫 줄 둘째 줄"}]),
        ("번호와 제목이 붙은 멘트", parse_ments, ("[멘트 7 — 도입]\n시작합니다.",),
         [{"no": 7, "title": "도입", "text": "시작합니다."}]),
        ("소수점과 문장 경계", split_sentences, ("3.5점입니다. 맞나요?",),
         ["3.5점입니다.", "맞나요?"]),
    )
    failures = []
    help_output = StringIO()
    try:
        with redirect_stdout(help_output):
            main(["--help"])
    except SystemExit as exc:
        if exc.code != 0 or f"규칙 {len(RULES)}개" not in help_output.getvalue():
            failures.append("도움말에 현재 규칙 수가 없음")
    else:
        failures.append("도움말이 종료되지 않음")
    for label, function, args, expected in cases:
        try:
            actual = function(*args)
        except Exception as exc:
            failures.append(f"{label}: {type(exc).__name__}: {exc}")
        else:
            if actual != expected:
                failures.append(f"{label}: 기대 {expected!r}, 실제 {actual!r}")
    try:
        failures.extend(selftest(verbose=False))
    except Exception as exc:
        failures.append(f"규칙 검사: {type(exc).__name__}: {exc}")
    if failures:
        for failure in failures:
            print(f"자가검사 실패: {failure}")
        return 1
    print(f"자가검사 통과 {len(cases) + 2 * len(RULES) + 2}건")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=f"내레이션 대본 AI 티 검사기 (규칙 {len(RULES)}개)")
    ap.add_argument("path", nargs="?")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--합성용", dest="synth", action="store_true", help="합성용 사본 모드(약어·가운뎃점·따옴표도 실패)")
    ap.add_argument("--자가검사", dest="selftest", action="store_true")
    ap.add_argument("--변이", dest="mutate", action="store_true")
    ap.add_argument("--self-test", dest="self_test", action="store_true")
    a = ap.parse_args(argv)
    if a.self_test:
        return _self_test()
    if a.selftest:
        print(f"자가검사 — 규칙 {len(RULES)}개")
        f = selftest()
        print(f"결과: {'통과' if not f else '실패 ' + str(len(f)) + '건'}")
        for x in f:
            print("  - " + x)
        ok = not f
        if a.mutate:
            ok = mutation_check() and ok
        return 0 if ok else 1
    if not a.path:
        ap.error("대본 경로를 주거나 --자가검사 를 쓰세요")
    with open(a.path, encoding="utf-8-sig") as fh:
        text = fh.read()
    r = audit_text(text, synth=a.synth)
    if a.json:
        print(json.dumps({"대본": a.path} | r, ensure_ascii=False, indent=1))
    else:
        print_report(a.path, r)
    return 1 if r["요약"]["실패"] else 0


if __name__ == "__main__":
    sys.exit(main())
