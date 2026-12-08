# -*- coding: utf-8 -*-
"""인용 검증 1단계 — 「따옴표 안 문장이 원문 소스에 실제로 있나」를 문자열로만 판정한다.

모델·키·요금 0. TypeSafe 「Double-checking citations」 쿡북 1단계의 한국어 내재화.
  없음      원문에 없다 -> 날조 의심 (모델 없이 확정)
  있음      원문에 있다 (공백·따옴표·문장부호 차이는 무시. 소수점·부호는 유지)
  부분일치  조각만 있다 / 살짝 고쳐 쓴 것 (수치가 바뀌었을 수 있다 -> 사람이 본다)
  판정불가  글자가 너무 짧아 부분문자열이 우연히 맞는다 (정규화 후 4자 미만)

한계: 「있음」은 인용이 원문에 «있다»는 뜻이지 주장이 «맞다»는 뜻이 아니다(2단계 몫, 미구현).

  python cite_exact.py --인용 "“말”" --원문 기사.txt [기사2.txt ...] [--json]
  python cite_exact.py --self-test
"""
import argparse, io, json, os, re, sys, unicodedata
from difflib import SequenceMatcher

MIN_LEN = 4          # 정규화 후 이보다 짧으면 판정불가
FUZZY = 0.7          # (최장일치 둘레 창의 3자 이상 일치조각 합) / 인용길이 >= 이면 부분일치
FUZZY_MIN = 6        # 최장공통부분 절대 길이 하한
_MAP = str.maketrans({"−": "-", "–": "-", "—": "-", "‐": "-", "～": "~", "〜": "~"})
_ELLIPSIS = re.compile(r"\[\s*\.{2,}\s*\]|\.{2,}|…|⋯|\(중략\)|\[중략\]|\(생략\)|\[생략\]")
_QUOTES = [r"“([^”]+)”", r'"([^"]+)"', r"「([^」]+)」", r"『([^』]+)』",
           r"‘([^’]+)’"]


def normalize(text):
    """비교용 열쇠. NFKC·소문자·공백 전부 제거·문장부호 제거.
    숫자 사이 . , ~ 와 숫자 앞 - + 와 % 는 의미가 있어 남긴다."""
    t = unicodedata.normalize("NFKC", text).translate(_MAP).casefold()
    out, n = [], len(t)
    for i, c in enumerate(t):
        cat = unicodedata.category(c)
        if cat[0] in "LN":
            out.append(c)
            continue
        prev = t[i - 1] if i else ""
        nxt = t[i + 1] if i + 1 < n else ""
        if c == "%" or (c in "-+" and nxt.isdigit()) or \
                (c in ".,~" and prev.isdigit() and nxt.isdigit()):
            out.append(c)
    return "".join(out)


def _nums(key):
    return set(re.findall(r"[-+]?\d+(?:[.,~]\d+)*%?", key))


def _조각(quote):
    return [f for f in (normalize(p) for p in _ELLIPSIS.split(quote)) if len(f) >= 2]


def 판정(quote, source):
    """quote·source(원문 문자열) -> dict"""
    frags = _조각(quote)
    key = "".join(frags)
    r = {"인용": quote, "상태": "없음", "조각": [0, len(frags)], "최장일치비율": 0.0, "숫자불일치": []}
    if len(key) < MIN_LEN:
        r["상태"] = "판정불가"
        return r
    hay = normalize(source)
    pos, hit = 0, 0
    for f in frags:                       # 순서대로 원문에서 찾는다
        j = hay.find(f, pos)
        if j >= 0:
            hit, pos = hit + 1, j + len(f)
    r["조각"][0] = hit
    if hit == len(frags):
        r["상태"], r["최장일치비율"] = "있음", 1.0
        return r
    m = None
    if hay:
        sm = SequenceMatcher(None, key, hay, autojunk=False)
        m = sm.find_longest_match(0, len(key), 0, len(hay))
        if m.size >= FUZZY_MIN:            # 최장일치 둘레 창 안에서만 «3자 이상 조각»의 합을 잰다
            off = m.b - m.a
            lo, hi = max(0, off - 5), min(len(hay), off + len(key) + 5)
            blocks = SequenceMatcher(None, key, hay[lo:hi], autojunk=False).get_matching_blocks()
            r["최장일치비율"] = round(sum(b.size for b in blocks if b.size >= 3) / len(key), 3)
    if hit > 0 or r["최장일치비율"] >= FUZZY:
        r["상태"] = "부분일치"
        r["숫자불일치"] = sorted(_nums(key) - _nums(hay))
    return r


def 인용추출(text):
    """줄마다: 따옴표 안 문장들, 없으면 줄 전체."""
    out = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        qs = [q for pat in _QUOTES for q in re.findall(pat, line)]
        out.extend(qs if qs else [line])
    return out


def _읽기(p):
    b = open(p, "rb").read()
    for enc in ("utf-8-sig", "cp949"):
        try:
            return b.decode(enc)
        except UnicodeDecodeError:
            pass
    return b.decode("utf-8", "replace")


def 검사(인용들, 원문들):
    """원문들: {이름: 문자열}. 원문 여럿이면 가장 좋은 상태를 취한다."""
    rank = {"있음": 3, "부분일치": 2, "판정불가": 1, "없음": 0}
    res = []
    for q in 인용들:
        best = None
        for name, src in 원문들.items():
            r = 판정(q, src)
            r["원문"] = name
            if best is None or (rank[r["상태"]], r["최장일치비율"]) > (rank[best["상태"]], best["최장일치비율"]):
                best = r
        res.append(best or 판정(q, ""))
    return res


# ---------------------------------------------------------------- 자가검사
def _self_test():
    ok = bad = 0

    def chk(name, cond):
        nonlocal ok, bad
        if cond:
            ok += 1
        else:
            bad += 1
            print("실패:", name)

    S = ("최근길에 늘 지나던 그 가게. 소상공인 1073명에게 직접 물었더니 2026년 가장 부담되는 비용 1위는 "
         "이자였습니다. 리얼미터 조사에서 A정당 지지율은 40.2%로 나타났다. 오차범위는 ±3.1%p다. "
         "정부는 “연구개발 예산을 29조 6천억원으로 편성했다”고 밝혔다. 수익률은 -3.1% 였다. 기준금리는 3.25%로 동결.")
    st = lambda q, s=S: 판정(q, s)["상태"]
    cases = [
        ("정확", "소상공인 1073명에게 직접 물었더니", "있음"),
        ("공백차", "소상공인1073명에게   직접물었더니", "있음"),
        ("문장부호차", "가장 부담되는 비용, 1위는 이자였습니다!", "있음"),
        ("곡선따옴표", "“연구개발 예산을 29조 6천억원으로 편성했다”", "있음"),
        ("전각숫자", "A정당 지지율은 ４０．２％로 나타났다", "있음"),
        ("수치변조", "A정당 지지율은 41.2%로 나타났다", "부분일치"),
        ("소수점삭제", "A정당 지지율은 402%로 나타났다", "부분일치"),
        ("부호삭제", "수익률은 3.1% 였다", "부분일치"),
        ("날조", "한국은행 총재는 부동산 가격이 과열이라고 진단했다", "없음"),
        ("어순바꿈", "앞섰다 A정당이 지지율은", "없음"),
        ("너무짧음", "이자", "판정불가"),
        ("말줄임_순서맞음", "소상공인 1073명에게 … 비용 1위는 이자였습니다", "있음"),
        ("말줄임_순서틀림", "이자였습니다 ... 소상공인 1073명에게", "부분일치"),
        ("말줄임_한조각없음", "소상공인 1073명에게 (중략) 총재가 사임했다", "부분일치"),
        ("기준금리", "기준금리는 3.25%로 동결", "있음"),
        ("기준금리변조", "기준금리는 3.5%로 동결", "부분일치"),
    ]
    for n, q, want in cases:
        chk(n, st(q) == want)
    chk("수치불일치목록", "41.2%" in 판정("A정당 지지율은 41.2%로 나타났다", S)["숫자불일치"])
    chk("빈원문", st("소상공인 1073명에게", "") == "없음")
    chk("여럿중최선", 검사(["소상공인 1073명에게"], {"a": "다른글", "b": S})[0]["원문"] == "b")
    # 인용 추출
    chk("추출_곡선", 인용추출("그는 “물가가 잡혔다고 본다”고 말했다") == ["물가가 잡혔다고 본다"])
    chk("추출_직선", 인용추출('말했다 "금리를 동결한다" 끝') == ["금리를 동결한다"])
    chk("추출_낫표", 인용추출("「이번 주 발표」와 『다음 주 발표』") == ["이번 주 발표", "다음 주 발표"])
    chk("추출_작은따옴표", 인용추출("‘예산은 늘어난다’는 말") == ["예산은 늘어난다"])
    chk("추출_없으면줄", 인용추출("첫줄\n\n둘째줄") == ["첫줄", "둘째줄"])
    short = 인용추출("그는 “네”라고 했다")
    chk("추출_짧은인용", short == ["네"] and st(short[0]) == "판정불가")
    chk("추출_따옴표없는문장", 인용추출("따옴표 없는 문장") == ["따옴표 없는 문장"])
    chk("아포스트로피무시", 인용추출("it's a dog's day") == ["it's a dog's day"])
    # CLI/JSON
    import tempfile
    d = tempfile.mkdtemp()
    fs, fq = os.path.join(d, "s.txt"), os.path.join(d, "q.txt")
    open(fs, "w", encoding="cp949").write(S)          # cp949 원문도 읽는다
    open(fq, "w", encoding="utf-8").write("“소상공인 1073명에게”\n“없는 문장을 지어냈다”\n")
    buf, so = io.StringIO(), sys.stdout
    sys.stdout = buf
    try:
        rc = main(["--인용", fq, "--원문", fs, "--json"])
    finally:
        sys.stdout = so
    j = json.loads(buf.getvalue())
    chk("CLI_json", [x["상태"] for x in j] == ["있음", "없음"] and rc == 1)
    # 변이 시험 — 규칙을 망가뜨리면 시험이 빨개지는지
    global normalize
    real = normalize

    def 통과(): return sum(st(q) == w for _, q, w in cases)
    base = 통과()
    chk("기준_전부통과", base == len(cases))
    normalize = lambda t: re.sub(r"\s+", " ", t)                       # M1: 공백만 정리
    m1 = 통과(); normalize = real
    chk("변이1_문장부호무시를_끄면_빨개진다", m1 < base)
    normalize = lambda t: re.sub(r"[^\w]", "", t)                      # M2: 소수점·부호까지 전부 제거
    m2 = 통과(); normalize = real
    chk("변이2_숫자기호까지_지우면_빨개진다", m2 < base)
    normalize = lambda t: real(t) + "x"                                # M3: 열쇠 오염
    m3 = 통과(); normalize = real
    chk("변이3_열쇠오염_빨개진다", m3 < base)
    global _ELLIPSIS
    keep = _ELLIPSIS; _ELLIPSIS = re.compile(r"(?!x)x")                # M4: 말줄임 분할 끄기
    m4 = 통과(); _ELLIPSIS = keep
    chk("변이4_말줄임분할_끄면_빨개진다", m4 < base)
    print(f"cite_exact 자가검사: {ok}건 통과 / {bad}건 실패")
    return 0 if bad == 0 else 1


def main(argv=None):
    ap = argparse.ArgumentParser(description="인용 검증 1단계 (문자열 정확매칭, 모델 0)")
    ap.add_argument("--인용", help="인용 파일 경로 또는 문자열(따옴표 안 문장을 뽑는다)")
    ap.add_argument("--원문", nargs="+", help="원문 파일(여럿 가능)")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--self-test", "--자가검사", dest="st", action="store_true")
    a = ap.parse_args(argv)
    if a.st:
        return _self_test()
    if not (a.인용 and a.원문):
        ap.error("--인용 과 --원문 이 필요하다")
    q = _읽기(a.인용) if os.path.isfile(a.인용) else a.인용
    res = 검사(인용추출(q), {os.path.basename(p): _읽기(p) for p in a.원문})
    if a.json:
        print(json.dumps(res, ensure_ascii=False, indent=1))
    else:
        for r in res:
            extra = f" 숫자불일치={r['숫자불일치']}" if r["숫자불일치"] else ""
            print(f"[{r['상태']}] 조각 {r['조각'][0]}/{r['조각'][1]} 일치 {r['최장일치비율']:.2f}{extra} — {r['인용'][:60]}")
        print("※ 「있음」은 원문에 인용이 있다는 뜻이지 주장이 맞다는 뜻이 아니다.")
    return 0 if all(r["상태"] == "있음" for r in res) else 1


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
