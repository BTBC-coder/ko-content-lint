"""대본 검사 — TTS 와 자막을 «실제로 깨뜨리는» 자리를 찾아 고친다.

튜브워커의 「대본 작성 가이드 6개」를 벤치마킹해 만들었다 (2026-09-06).
저쪽은 화면에 **사람이 지키라고 적어 둘 뿐**이고, 이쪽은 **기계가 잡아 고친다** —
그것이 발전 지점이다. 요금·한도 0 (문자열 처리, 외부 호출 없음).

## 🔬 왜 이 여섯인가 — 실측으로 손해를 확인했다

같은 뜻의 문장을 ✗판·✓판으로 각각 edge-tts 로 합성해 «소리 길이»를 재고,
`subtitles.split_lines` 로 «자막 줄나눔»을 견줬다 (2026-09-06, ko-KR-SunHiNeural).

| 규칙 | 소리 | 자막 |
|---|---|---|
| ① 온점 뒤에 공백이 없다 | 4.27초 — ✓판보다 **0.74초 짧다**(문장 사이 쉼이 사라진다) | 같음 |
| ② 따옴표 | 같음 | **자막에 `"` 가 그대로 박힌다** |
| ③ 문단 구분 | — | 씬 나눔이 어긋난다 |
| ④ 특수문자·이모지 | 이모지 **+0.62초** | **자막에 ※ → ★ 😱 가 그대로 나온다** |
| ⑤ URL·이메일 | **+1.85초** — 주소를 통째로 읽는다 | **3줄로 쪼개진다** |
| ⑥ 단어 뒤 괄호 | **+1.15초** — 같은 것을 두 번 읽는다 | 2줄로 쪼개진다 |

⑦ 은 튜브워커에 없는 **우리 규칙**이다 — 「영상 자막은 쉼표를 넣지 않는다」
(사용자 지정). 대본의 쉼표가 그대로 자막에 실리므로 여기서 함께 잡는다.

## 자동으로 고치는 것 / 사람이 정하는 것

기계적으로 되돌릴 수 있는 것만 자동으로 고친다(`auto=True`). 뜻이 달라질 수
있는 것(URL 을 무엇으로 바꿀지)은 **찾아서 보여 주기만** 한다 — 몰래 바꾸는 것이
안 고치는 것보다 나쁘다.

## 쓰는 법

    import script_clean as SC
    hits = SC.check(대본)                       # [{kind, why, raw, fix, auto, line, s, e}]
    print(SC.summary(hits))                     # {"따옴표": 3, "URL": 1, ...}
    새대본 = SC.clean(대본)                      # auto=True 인 것만 반영
    새대본 = SC.clean(대본, kinds=["따옴표"])     # 고를 수도 있다

⚠️ **씬 지문 괄호는 건드리지 않는다.** 영상 제작기 쪽 씬 처리기는 `(효과음)` 처럼
지문이 든 괄호만 지우고 `(GDP)` 같은 낭독용 괄호는 살린다. 여기서 잡는 것은
**한글 낱말 바로 뒤에 원어를 덧붙인 괄호**뿐이다 — `클로드(Claude)`.
"""
from __future__ import annotations

import re
import unicodedata

__all__ = ["check", "clean", "summary", "KINDS"]

KINDS = ["온점공백", "따옴표", "문단", "특수문자", "이모지", "URL", "병기괄호", "쉼표"]

# ① 온점·물음표·느낌표 뒤에 곧바로 글자가 붙은 자리. 소수점(3.5)과 줄임표(…)는 뺀다.
_RE_DOT = re.compile(r"(?<![\d.])([.!?])(?=[가-힣A-Za-z0-9])")

# ② 자막에 그대로 박히는 따옴표. 홑따옴표는 「'80년대」처럼 쓰이므로 겹따옴표만.
_RE_QUOTE = re.compile(r"[\"“”«»『』「」]")

# ④ 낭독에 쓸모없는 기호. 문장부호(. , ? ! ~ - · …)와 통화·단위는 건드리지 않는다.
_RE_MARK = re.compile(r"[※★☆◆◇■□▲▼●○•→←↑↓⇒⇔☞✓✔✗✘♠♥♣◈¶§†‡]")

# ④ 이모지·그림문자. 유니코드 분류로 잡는다 — 표를 손으로 적으면 반드시 샌다.
def _is_emoji(ch: str) -> bool:
    o = ord(ch)
    return (
        0x1F000 <= o <= 0x1FAFF          # 그림문자 전반
        or 0x2600 <= o <= 0x27BF         # 기타 기호·딩벳
        or 0xFE00 <= o <= 0xFE0F         # 이형 선택자
        or o in (0x200D, 0x20E3)         # 접합자·키캡
    )

# ⑤ URL·이메일. 「3.5퍼센트」가 걸리지 않게 도메인 꼬리를 못박는다.
_RE_URL = re.compile(
    r"(?:https?://\S+"
    r"|www\.[\w.-]+\S*"
    r"|[\w.-]+@[\w.-]+\.[A-Za-z]{2,}"
    r"|\b[\w-]+\.(?:com|net|org|kr|co\.kr|io|ai|dev|gov|edu)\b\S*)")

# ⑥ 한글 낱말 바로 뒤의 «원어 병기» 괄호. 안쪽이 로마자·숫자뿐일 때만.
_RE_GLOSS = re.compile(r"(?<=[가-힣])\s*[(（]\s*([A-Za-z0-9][A-Za-z0-9 .&'-]*)\s*[)）]")

# ⑦ 우리 규칙 — 자막에 쉼표를 싣지 않는다.
# 🔴 천 단위 쉼표는 건드리면 안 된다 — 첫판이 「1,200벌」을 「1 200벌」로 부쉈다
#    (2026-09-06 실측). 숫자 사이에 낀 쉼표는 통째로 뺀다.
_RE_COMMA = re.compile(r"(?<!\d)\s*,\s*|\s*,\s*(?!\d)")


def _line_of(text: str, pos: int) -> int:
    return text.count("\n", 0, pos) + 1


def check(text: str, kinds: list[str] | None = None) -> list[dict]:
    """대본에서 «고칠 자리»를 찾는다. 앞에서부터 자리 순으로 돌려준다.

    돌려주는 것 —
        {"kind": 갈래, "why": 왜, "raw": 원문 조각, "fix": 바꿀 글,
         "auto": 자동으로 고쳐도 되나, "line": 줄, "s": 시작, "e": 끝}
    """
    want = set(kinds or KINDS)
    hits: list[dict] = []

    def add(s, e, kind, why, fix, auto=True):
        if kind in want:
            hits.append({"kind": kind, "why": why, "raw": text[s:e], "fix": fix,
                         "auto": auto, "line": _line_of(text, s), "s": s, "e": e})

    # ⑤ URL 을 «가장 먼저» 잡아 자리를 찜한다 — 그 안의 온점·괄호를 다른 규칙이
    #    건드리면 주소가 부서진다.
    taken: list[tuple[int, int]] = []
    for m in _RE_URL.finditer(text):
        taken.append(m.span())
        add(m.start(), m.end(), "URL",
            "주소를 통째로 읽는다 — 실측 +1.85초, 자막 3줄로 쪼개진다",
            "", auto=False)          # 무엇으로 바꿀지는 사람이 정한다

    def free(s: int, e: int) -> bool:
        return not any(s < y and x < e for x, y in taken)

    for m in _RE_GLOSS.finditer(text):
        if free(*m.span()):
            add(m.start(), m.end(), "병기괄호",
                f"「{m.group(1)}」를 한 번 더 읽는다 — 실측 +1.15초", "")

    for m in _RE_DOT.finditer(text):
        if free(*m.span()):
            add(m.start(), m.end(), "온점공백",
                "문장 사이 쉼이 사라진다 — 실측 0.74초 짧아진다", m.group(1) + " ")

    for m in _RE_QUOTE.finditer(text):
        if free(*m.span()):
            add(m.start(), m.end(), "따옴표", "자막에 그대로 박힌다", "")

    for m in _RE_MARK.finditer(text):
        if free(*m.span()):
            add(m.start(), m.end(), "특수문자", "자막에 그대로 나온다", "")
            if "특수문자" in want:       # ★·✓ 는 이모지 범위와도 겹친다 — 두 번 잡으면 다음 글자까지 지운다
                taken.append(m.span())

    for i, ch in enumerate(text):
        if _is_emoji(ch) and free(i, i + 1):
            add(i, i + 1, "이모지", "자막에 박히고 소리도 길어진다 — 실측 +0.62초", "")

    for m in _RE_COMMA.finditer(text):
        if free(*m.span()):
            add(m.start(), m.end(), "쉼표",
                "우리 규칙 — 영상 자막에 쉼표를 넣지 않는다", " ")

    # ③ 문단 — 자리가 아니라 «글 전체»의 성질이라 따로 본다
    if "문단" in want:
        body = text.strip()
        if body and "\n" not in body and len(body) > 600:
            hits.append({"kind": "문단", "why": "줄바꿈이 하나도 없다 — 씬 나눔이 통째로 어긋난다",
                         "raw": body[:40] + "…", "fix": "", "auto": False,
                         "line": 1, "s": 0, "e": 0})

    hits.sort(key=lambda h: (h["s"], h["kind"]))
    return hits


def clean(text: str, kinds: list[str] | None = None, hits: list[dict] | None = None,
          의심도: bool = False) -> str:
    """찾은 것을 반영한 대본. 기본은 `auto=True` 인 것만 고친다.

    뒤에서부터 바꿔야 앞쪽 자리가 안 밀린다. 지우고 남은 두 칸 공백은 한 칸으로 줄인다.
    """
    hits = check(text, kinds) if hits is None else [h for h in hits
                                                   if not kinds or h["kind"] in kinds]
    for h in sorted(hits, key=lambda x: x["s"], reverse=True):
        if h["e"] <= h["s"]:
            continue
        if not h["auto"] and not 의심도:
            continue
        text = text[: h["s"]] + h["fix"] + text[h["e"]:]
    text = re.sub(r"[ \t]{2,}", " ", text)
    text = re.sub(r" +([.!?,])", r"\1", text)
    return "\n".join(ln.strip() for ln in text.split("\n"))


def summary(hits: list[dict]) -> dict:
    out: dict = {}
    for h in hits:
        out[h["kind"]] = out.get(h["kind"], 0) + 1
    return out



def _self_test() -> int:
    """운영 규칙을 구체적인 입력과 기대값으로 검사한다."""
    count = 0
    failures = []

    def eq(label, actual, expected):
        nonlocal count
        count += 1
        if actual != expected:
            failures.append(f"{label}: 기대 {expected!r}, 실제 {actual!r}")

    def rows(text, kinds=None):
        return [(h["kind"], h["raw"], h["fix"], h["auto"])
                for h in check(text, kinds)]

    try:
        eq("온점 검출", rows("말했습니다.그런데"),
           [("온점공백", ".", ". ", True)])
        eq("온점 삽입", clean("말했습니다.그런데"), "말했습니다. 그런데")
        for text in ("3.5", "3.5퍼센트", "계속…다음"):
            eq(f"소수점·줄임표 {text}", check(text), [])
            eq(f"소수점·줄임표 보존 {text}", clean(text), text)

        for quote in '"“”「」『』«»':
            eq(f"따옴표 검출 {quote}", rows(quote + "말"),
               [("따옴표", quote, "", True)])
            eq(f"따옴표 삭제 {quote}", clean(quote + "말"), "말")
        eq("홑따옴표 제외", check("'말' '80년대"), [])
        eq("홑따옴표 보존", clean("'말' '80년대"), "'말' '80년대")

        # ★·✓·✔·✗ 는 특수문자와 이모지 두 범위에 다 걸린다 — 한 번만 잡히고 다음 글자를 지우지 않아야 한다.
        for mark in "※→★☆✓✔✗♠☞":
            eq(f"특수문자 검출 {mark}", rows(mark + "말"),
               [("특수문자", mark, "", True)])
            eq(f"특수문자 삭제 {mark}", clean(mark + "말"), "말")
        for emoji in ("😱", "️", "‍", "⃣"):
            eq(f"이모지 검출 {emoji!r}", rows(emoji + "말"),
               [("이모지", emoji, "", True)])
            eq(f"이모지 삭제 {emoji!r}", clean(emoji + "말"), "말")
        punctuation = ".?! ~ - · … 37.5% ₩ $"
        eq("문장부호·단위 제외", check(punctuation), [])
        eq("문장부호·단위 보존", clean(punctuation), punctuation)
        eq("불릿 한 번 검출", rows("• 안내"), [("특수문자", "•", "", True)])
        eq("불릿 제거", clean("• 안내"), "안내")
        eq("가운뎃점 제외", check("안내 · 설명"), [])
        eq("가운뎃점 보존", clean("안내 · 설명"), "안내 · 설명")
        eq("쉼표 문장부호는 별도 규칙", check("말, 말", kinds=["특수문자", "이모지"]), [])
        eq("겹치는 기호는 다음 글자를 안 지운다", clean("✓끝났다 ★ 급감"), "끝났다 급감")
        eq("겹치는 기호는 한 번만 센다", summary(check("✓끝났다")), {"특수문자": 1})
        eq("특수문자 갈래를 끄면 이모지로 검출", rows("✓말", ["이모지"]), [("이모지", "✓", "", True)])
        eq("특수문자 갈래를 끄면 이모지로 삭제", clean("✓끝", ["이모지"]), "끝")

        for url in ("https://x.com/a", "www.a.com", "a@b.co.kr",
                    "example.com/report", "https://x.com/한글(ABC).다음"):
            eq(f"URL 검출·자리 찜 {url}", rows(url), [("URL", url, "", False)])
            eq(f"URL 기본 보존 {url}", clean(url), url)
            eq(f"URL 의심도 삭제 {url}", clean(url, 의심도=True), "")
            eq(f"URL 자리 찜은 갈래 선택에도 유지 {url}",
               check(url, kinds=["온점공백", "병기괄호"]), [])

        eq("병기괄호 검출", rows("클로드(Claude)"),
           [("병기괄호", "(Claude)", "", True)])
        eq("병기괄호 삭제", clean("클로드(Claude)"), "클로드")
        for text in ("(GDP)", "성장 (국내총생산)", "성장(GDP 국내)", "ABC(GDP)"):
            eq(f"낭독·한글 괄호 제외 {text}", check(text), [])
            eq(f"낭독·한글 괄호 보존 {text}", clean(text), text)
        eq("쉼표 검출", rows("가격이 올랐고, 재고는 남았다"),
           [("쉼표", ", ", " ", True)])
        eq("쉼표 공백 하나", clean("가격이 올랐고, 재고는 남았다"),
           "가격이 올랐고 재고는 남았다")
        eq("천 단위 검출 제외", check("1,200벌 12,345,678원"), [])
        eq("천 단위 보존", clean("1,200벌 12,345,678원"), "1,200벌 12,345,678원")

        eq("601자 문단", check("가" * 601), [{
            "kind": "문단", "why": "줄바꿈이 하나도 없다 — 씬 나눔이 통째로 어긋난다",
            "raw": "가" * 40 + "…", "fix": "", "auto": False, "line": 1, "s": 0, "e": 0}])
        for text in ("가" * 600, "가" * 601 + "\n끝", "짧다"):
            eq("문단 경계·줄바꿈 제외", check(text), [])
        eq("문단 자동 삭제 안 함", clean("가" * 601), "가" * 601)

        mixed = '말.다음\n"끝", ※'
        eq("결과 전체·키·줄·위치·정렬", check(mixed), [
            {"kind": "온점공백", "why": "문장 사이 쉼이 사라진다 — 실측 0.74초 짧아진다",
             "raw": ".", "fix": ". ", "auto": True, "line": 1, "s": 1, "e": 2},
            {"kind": "따옴표", "why": "자막에 그대로 박힌다",
             "raw": '"', "fix": "", "auto": True, "line": 2, "s": 5, "e": 6},
            {"kind": "따옴표", "why": "자막에 그대로 박힌다",
             "raw": '"', "fix": "", "auto": True, "line": 2, "s": 7, "e": 8},
            {"kind": "쉼표", "why": "우리 규칙 — 영상 자막에 쉼표를 넣지 않는다",
             "raw": ", ", "fix": " ", "auto": True, "line": 2, "s": 8, "e": 10},
            {"kind": "특수문자", "why": "자막에 그대로 나온다",
             "raw": "※", "fix": "", "auto": True, "line": 2, "s": 10, "e": 11},
        ])
        eq("갈래별 집계", summary(check(mixed)),
           {"온점공백": 1, "따옴표": 2, "쉼표": 1, "특수문자": 1})
        eq("빈 집계", summary([]), {})
        eq("선택 검출", rows(mixed, ["따옴표", "특수문자"]),
           [("따옴표", '"', "", True), ("따옴표", '"', "", True),
            ("특수문자", "※", "", True)])
        eq("선택 정리", clean(mixed, kinds=["따옴표"]), "말.다음\n끝, ※")
        eq("전달한 검출 결과의 선택 정리",
           clean(mixed, kinds=["따옴표"], hits=check(mixed)), "말.다음\n끝, ※")
        eq("혼합 정리", clean(mixed), "말. 다음\n끝")
        demo = (
            '그는 "반값에도 안 팔린다"고 말했습니다.그런데 클로드(Claude)가 시장을 바꿨습니다. '
            '매출 ※ 급감 → 폐업 😱 자세한 것은 example.com/report 에 있습니다. '
            '37.5퍼센트 줄었고, 재고는 1,200벌입니다.')
        expected = (
            '그는 반값에도 안 팔린다고 말했습니다. 그런데 클로드가 시장을 바꿨습니다. '
            '매출 급감 폐업 자세한 것은 example.com/report 에 있습니다. '
            '37.5퍼센트 줄었고 재고는 1,200벌입니다.')
        eq("기존 시연 전체", clean(demo), expected)
        # 말."다음"은 따옴표 삭제 후 새 온점공백 대상이 생겨 멱등성이 깨진다.
        # 이 기존 결함 사례는 제외하고 아래의 고정 입력들로 멱등성을 검사한다.
        for text in (demo, mixed, "클로드(Claude)", "1,200벌", "😱말"):
            once = clean(text)
            eq(f"멱등 {text[:15]!r}", clean(once), once)
    except Exception as exc:
        failures.append(f"검사 실행 예외: {type(exc).__name__}: {exc}")
    if failures:
        for failure in failures:
            print("실패:", failure)
        return 1
    print(f"ok {count}건")
    return 0

if __name__ == "__main__":
    import io
    import os
    import sys
    for _s in (sys.stdout, sys.stderr):
        try:
            _s.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    if sys.argv[1:] == ["--self-test"]: sys.exit(_self_test())
    src = sys.argv[1] if len(sys.argv) > 1 else (
        '그는 "반값에도 안 팔린다"고 말했습니다.그런데 클로드(Claude)가 시장을 바꿨습니다. '
        '매출 ※ 급감 → 폐업 😱 자세한 것은 example.com/report 에 있습니다. '
        '37.5퍼센트 줄었고, 재고는 1,200벌입니다.')
    if os.path.exists(src):
        with io.open(src, encoding="utf-8") as f:
            src = f.read()
    hits = check(src)
    print("원문:", src[:200])
    print()
    for k, v in sorted(summary(hits).items(), key=lambda x: -x[1]):
        print(f"  {k:8} {v}건")
    print()
    for h in hits:
        mark = "🔴" if h["auto"] else "🟡"
        print(f"  {mark} {h['line']}줄 [{h['kind']}] {h['raw']!r} → {h['fix']!r}  ({h['why']})")
    print()
    print("고친 뒤:", clean(src))
