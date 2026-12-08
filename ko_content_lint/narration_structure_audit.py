"""한국어 유튜브 대본의 이야기 구조 AI 티 신호를 측정한다.

근거: StoryScope (arXiv:2604.03136).
영어 소설 연구에서 착안한 약한 대리 지표이며 발행 관문에 걸지 않는 참고 출력이다.
표준 라이브러리와 같은 폴더의 narration_tone_audit.py만 사용한다.

    python narration_structure_audit.py 대본.txt [--json]
    python narration_structure_audit.py --분포 대본1 대본2 ...
    python narration_structure_audit.py --자가검사 [--변이]
종료코드: 0 통과/경고만 · 1 실패 1건 이상 · 2 입력 오류.
"""
from __future__ import annotations

import argparse
import json
import re
import statistics as st
import sys
from pathlib import Path


from narration_tone_audit import parse_ments, split_sentences, strip_quotes, _words

W = 6                 # 창 크기(문장). 멘트 길이와 무관하게 고정 — 멘트 단위로 재면 입력마다 값이 달라진다
MIN_SENTS = 30        # CTA 뺀 문장이 이보다 적으면 «측정 불가»(종료코드 0)
MAX_QUOTES = 6
DISABLED: set[str] = set()   # 변이 확인용

# ───────── 문턱: 표본(우리 대본 36편 + 비교 13편, 2026-12-01 실측) 분포에서 잡았다 ─────────
TH = {
    "S1_tail_warn": 2,        # 끝 8문장 중 주제문 수 ≥ 2 → 경고
    "S1_tail_fail": 3,        # ≥ 3 이고
    "S1_end_warn": 0.15,      # 창 끝 문장 중 주제문 비율 ≥ 0.15 → 경고 (표본 최대 0.14)
    "S1_end_fail": 0.25,      # ≥ 0.25 이면 실패(둘 다 충족)
    "S2_dig_warn": 0.05,      # 곁가지 표지가 든 창 비율 < 0.05 이고
    "S2_off_max": 0.10,       # 주제 키워드가 한 번도 없는 창 비율 ≤ 0.10 → 경고(= 곁가지 전무). 표본 최대 0.08
    "S3_open_warn": 0.5,      # 미해결 표지 문장 / 100문장 < 0.5 → 경고
    "S4_zero_warn": 0.80,     # 긴장 표지가 0 인 창 비율 ≥ 0.80 → 경고
}

CTA = re.compile(r"댓글|구독|좋아요|알림 ?설정|눌러 ?두|다음 (?:영상|편)|정리해 (?:드릴|볼)게요")

# S1 — 주제·교훈을 서술자가 직접 풀어 주는 문장
ABS = re.compile(
    r"(?:질문|이유|의미|핵심|기준|문제|본질|교훈|차이|뜻|몫|쟁점|메시지|관건|결론|답|정체|공통점|공통분모|열쇠)"
    r"(?:은|는|이|가|도|이야말로|이라면)\s*.{0,30}?"
    r"(?:입니다|이에요|예요|이죠|이었죠|이었어요|이었습니다|아니에요|아닙니다|아니죠|일지도 몰라요|일지 몰라요|겁니다|거예요|거죠)")
MORAL = re.compile(
    r"결국|돌아와요|돌아옵니다|말해 ?(?:줍니다|줘요|주죠|주는)|보여 ?(?:줍니다|줘요|주죠|주는)|시사|교훈|남긴 질문"
    r"|(?:이|가|은|는) 아니라 .{1,25}(?:입니다|이에요|예요|이죠|겁니다)|(?:이|가) 아니에요\.|(?:이|가) 아닙니다\.")
# S2 — 탈선·회상·비유·사례(곁가지) 표지
DIG = [r"예를 들(?:어|면)", r"비유(?:하면|로|해)", r"참고로", r"덧붙이면", r"여담", r"잠깐", r"그때", r"예전", r"과거",
       r"[0-9]+년 전", r"돌아가 ?(?:볼|보면)", r"한 가지 더", r"반대로", r"한편", r"같은 (?:시기|날|무렵)", r"비슷한", r"앞서"]
# S3 — 풀리지 않은 것·모르는 것·열어 둔 것
OPEN = [r"아직", r"남은 (?:질문|과제|숙제|의문|쟁점)", r"확인(?:되지|하지|할 수 없|이 안)", r"알 수 없", r"알려지지", r"미정",
        r"열려 있", r"갈릴", r"지켜봐야", r"두고 봐야", r"장담", r"불투명", r"단정", r"가늠", r"모르", r"분명하지",
        r"입증되지", r"찾지 못", r"밝히지", r"공개되지", r"답하지", r"해명하지", r"내놓지 않", r"아니었을지", r"일지도 모",
        r"수도 있", r"어디까지"]
# S4 — 긴장·반전·대립 표지(+ 의문문)
TENS = [r"그런데", r"하지만", r"그러나", r"문제는", r"반면", r"충돌", r"반발", r"논란", r"의혹", r"위기", r"갑자기",
        r"뜻밖", r"그럼에도", r"오히려", r"정작", r"반전", r"맞섰", r"공방", r"파장", r"격화", r"그러자", r"다만",
        r"그런데도", r"그 순간", r"그러다"]
DIG_RE = [re.compile(p) for p in DIG]
OPEN_RE = [re.compile(p) for p in OPEN]
TENS_RE = [re.compile(p) for p in TENS]


def _any(res, s: str) -> bool:
    t = strip_quotes(s)
    return any(r.search(t) for r in res)


def is_theme(s: str) -> bool:
    t = strip_quotes(s)
    return bool(ABS.search(t) or MORAL.search(t))


def tension_mark(s: str) -> int:
    return (1 if _any(TENS_RE, s) else 0) + (1 if s.rstrip().endswith("?") else 0)


HAS_HEADER = re.compile(r"^\[멘트\s*\d+", re.M)
NUMBERED_NOTE = re.compile(r"^\s*[0-9]+[.)][ \t]+")


def prepare(text: str):
    """(멘트번호, 문장) 목록 — CTA 문장 제외. 창 목록(고정 W).
    [멘트 N] 헤더가 없으면 parse_ments 가 «파일 전체를 멘트 1»로 보므로 메모·표·원음 줄(# | > [ 로 시작)이 섞인다.
    그 줄들과 번호 목록을 먼저 걷어 낸다(헤더 있는 대본은 parse_ments 가 이미 멘트 본문만 뽑는다)."""
    if not HAS_HEADER.search(text):
        text = "\n".join(line for line in text.splitlines()
                         if not line.lstrip().startswith(("#", "|", ">", "[")) and not NUMBERED_NOTE.match(line))
    ments = parse_ments(text)
    sents = [(m["no"], s) for m in ments for s in split_sentences(m["text"]) if not CTA.search(s)]
    wins = [sents[i:i + W] for i in range(0, len(sents) - W + 1, W)]
    return sents, wins


def q(no, s):
    s = s.strip()
    return {"멘트": no, "문장": s if len(s) <= 70 else s[:68] + "…"}


def measure(text: str) -> dict:
    sents, wins = prepare(text)
    m = {"문장수": len(sents), "창수": len(wins), "헤더없음": not HAS_HEADER.search(text)}
    if len(sents) < MIN_SENTS or len(wins) < 6:
        m["측정불가"] = True
        return m
    # S1
    tail = sents[-8:]
    tail_hits = [(no, s) for no, s in tail if is_theme(s)]
    ends = [w[-1] for w in wins[:-1]]
    end_hits = [e for e in ends if is_theme(e[1])]
    m["S1_tail_theme"] = len(tail_hits)
    m["S1_end_ratio"] = round(len(end_hits) / max(1, len(ends)), 2)
    m["_S1_hits"] = [q(no, s) for no, s in (tail_hits + end_hits)]
    # 정보용(등급 없음): 끝 8문장이 앞 내용 어간(앞 2글자)을 다시 쓰는 비율 — 클로징 규칙이 «내용 정리»를 요구해 항상 높다
    ts = {w[:2] for _, s in tail for w in _words(strip_quotes(s)) if len(w) >= 2}
    bs = {w[:2] for _, s in sents[:-8] for w in _words(strip_quotes(s)) if len(w) >= 2}
    m["정보_끝재진술비율"] = round(len(ts & bs) / max(1, len(ts)), 2)
    # S2
    per = [{x[:2] for x in _words(strip_quotes(" ".join(s for _, s in w))) if len(x) >= 2 and not x.isdigit()}
           for w in wins]
    df: dict[str, int] = {}
    for p in per:
        for x in p:
            df[x] = df.get(x, 0) + 1
    cand = sorted([(x, c) for x, c in df.items() if 3 <= c <= 0.6 * len(wins)], key=lambda z: (-z[1], z[0]))
    kw = {x for x, _ in cand[:12]}
    inner = per[1:-1]
    m["S2_off_win"] = round(sum(1 for p in inner if not (p & kw)) / max(1, len(inner)), 2)
    m["S2_dig_win"] = round(sum(1 for w in wins if any(_any(DIG_RE, s) for _, s in w)) / len(wins), 2)
    # S3
    n_open = sum(1 for _, s in sents if _any(OPEN_RE, s))
    m["S3_open_per100"] = round(100 * n_open / len(sents), 1)
    # S4
    tens = [sum(tension_mark(s) for _, s in w) / W for w in wins]
    m["S4_zero_win"] = round(sum(1 for t in tens if t == 0) / len(wins), 2)
    t3 = max(1, len(wins) // 3)
    m["정보_긴장후반-초반"] = round(st.mean(tens[-t3:]) - st.mean(tens[:t3]), 3)
    zero_run = [w[0] for w, t in zip(wins, tens) if t == 0]
    m["_S4_hits"] = [q(no, s) for no, s in zero_run[:MAX_QUOTES]]
    return m


# ───────── 신호(규칙) ─────────
SIGNALS: list[tuple[str, str]] = [
    ("B01-S1", "결말·창 끝 주제 해설 과잉"),
    ("B01-S2", "곁가지 전무(탈선·회상·비유 표지 없음)"),
    ("B01-S3", "미해결·열린 고리 전무"),
    ("B01-S4", "긴장 곡선 평탄(대립·반전 표지 없는 창이 대부분)"),
]


def judge(m: dict) -> list[dict]:
    out = []
    if m.get("측정불가"):
        return [{"id": i, "규칙": n, "판정": "측정불가", "값": f"문장 {m['문장수']}개 — {MIN_SENTS}문장·6창 미만", "인용": []}
                for i, n in SIGNALS]
    # S1
    t, e = m["S1_tail_theme"], m["S1_end_ratio"]
    if "B01-S1" in DISABLED:
        g = "통과"
    elif t >= TH["S1_tail_fail"] and e >= TH["S1_end_fail"]:
        g = "실패"
    elif t >= TH["S1_tail_warn"] or e >= TH["S1_end_warn"]:
        g = "경고"
    else:
        g = "통과"
    out.append({"id": "B01-S1", "규칙": SIGNALS[0][1], "판정": g, "값": f"끝8문장 주제문 {t}개 · 창끝 주제문 비율 {e}",
                "인용": m["_S1_hits"][:MAX_QUOTES]})
    # S2
    g = "경고" if ("B01-S2" not in DISABLED and m["S2_dig_win"] < TH["S2_dig_warn"]
                  and m["S2_off_win"] <= TH["S2_off_max"]) else "통과"
    out.append({"id": "B01-S2", "규칙": SIGNALS[1][1], "판정": g,
                "값": f"곁가지 표지 창 {m['S2_dig_win']} · 주제 이탈 창 {m['S2_off_win']}", "인용": []})
    # S3
    g = "경고" if ("B01-S3" not in DISABLED and m["S3_open_per100"] < TH["S3_open_warn"]) else "통과"
    out.append({"id": "B01-S3", "규칙": SIGNALS[2][1], "판정": g, "값": f"미해결 표지 {m['S3_open_per100']}문장/100문장", "인용": []})
    # S4
    g = "경고" if ("B01-S4" not in DISABLED and m["S4_zero_win"] >= TH["S4_zero_warn"]) else "통과"
    out.append({"id": "B01-S4", "규칙": SIGNALS[3][1], "판정": g, "값": f"긴장 표지 0 창 비율 {m['S4_zero_win']}",
                "인용": m["_S4_hits"] if g != "통과" else []})
    return out


def audit_text(text: str) -> dict:
    m = measure(text)
    res = judge(m)
    cnt = {k: sum(1 for r in res if r["판정"] == k) for k in ("통과", "경고", "실패", "측정불가")}
    info = {k: v for k, v in m.items() if k.startswith("정보_") or k in ("문장수", "창수", "헤더없음")}
    return {"요약": cnt, "정보": info, "신호": res}


def print_report(path, r):
    print(f"대본: {path}  (문장 {r['정보'].get('문장수')} · 창 {r['정보'].get('창수')} · 창 크기 {W}문장)")
    for x in r["신호"]:
        print(f"[{x['판정']}] {x['id']} {x['규칙']} — {x['값']}")
        if x["판정"] in ("경고", "실패"):
            for h in x["인용"]:
                print(f"    멘트 {h['멘트']}: «{h['문장']}»")
    for k, v in r["정보"].items():
        if k.startswith("정보_"):
            print(f"(정보) {k[3:]} = {v}  — 등급 없음")
    s = r["요약"]
    print(f"\n요약: 통과 {s['통과']} · 경고 {s['경고']} · 실패 {s['실패']} · 측정불가 {s['측정불가']}"
          + ("  → 실패가 있어 다시 써야 합니다" if s["실패"] else ""))


# ───────── 자가검사: 신호마다 «무는 예 / 안 무는 예» 를 합성 대본으로 ─────────
_PLAIN = [f"{i}번째 위원회 회의는 오전에 열렸어요." for i in range(1, 7)] + [
    "위원회는 안건을 순서대로 읽었어요.", "참석자는 열두 명이었어요.", "의장은 시간을 알렸어요.",
    "회의록은 그날 저녁에 올라왔습니다.", "위원회 홈페이지에 공지가 붙었어요.", "다음 안건은 예산 항목이었어요.",
    "위원회 사무국이 자료를 나눠 줬어요.", "표결은 손을 드는 방식이었어요.", "위원회 간사가 결과를 읽었어요.",
    "회의는 점심 전에 끝났어요.", "위원회는 기록을 공개했어요.", "예산 항목은 세 줄이었어요.",
    "위원회 의장이 인사를 했어요.", "참석 명단이 먼저 낭독됐어요.", "안건 번호는 순서대로 붙어 있었어요.",
    "위원회 회의실은 본관 삼 층이에요.", "회의 자료는 쪽수가 적었어요.", "위원회는 속기록도 남겼어요.",
    "위원회 사무국이 일정을 안내했어요.", "의사봉이 한 번 울렸습니다.", "위원회 회의는 정시에 시작했어요.",
    "안건은 모두 순서대로 처리됐어요.", "위원회 의장은 마지막에 폐회를 선언했어요.", "회의장 문이 열렸어요.",
    "위원회 직원이 의자를 정리했어요.", "다음 회의 날짜가 칠판에 적혔어요.", "위원회 표지는 파란색이에요.",
]


def _doc(n_sent: int, *, theme_end=False, tail_theme=0, dig_every=0, open_every=0, tens_every=0) -> str:
    """멘트 헤더를 단 합성 대본. 문장은 위원회 이야기만 반복한다(주제 이탈 없음)."""
    sents = []
    for i in range(n_sent):
        s = _PLAIN[i % len(_PLAIN)]
        sents.append(s)
    if dig_every:
        for k in range(1, n_sent, W * dig_every):
            sents[k] = "예를 들어 지난해 회의도 비슷했어요."
    if open_every:
        for k in range(2, n_sent, open_every):
            sents[k] = "위원회가 언제 답할지는 아직 알 수 없어요."
    if tens_every:
        for k in range(3, n_sent, W * tens_every):
            sents[k] = "그런데 표결 직전에 반발이 터졌어요."
    # 주제문은 마지막에 덮어쓴다(앞의 주입이 지우지 않게)
    for k in range(5, n_sent, W):                       # 6문장 창의 끝 문장
        if theme_end:
            sents[k] = "결국 이 일의 핵심은 책임입니다."
    for j in range(tail_theme):
        sents[n_sent - 1 - j] = "이 사건이 남긴 질문은 속도가 아니라 책임입니다."
    # 멘트 4문장씩
    ments = ["\n".join(f"[멘트 {i // 4 + 1} — 시험]\n" + " ".join(sents[i:i + 4]) for i in [0])]
    ments = [f"[멘트 {i // 4 + 1} — 시험]\n" + " ".join(sents[i:i + 4]) for i in range(0, n_sent, 4)]
    return "\n\n".join(ments)


def _fires(text: str, sid: str, at_least="경고") -> bool:
    r = next(x for x in audit_text(text)["신호"] if x["id"] == sid)
    return r["판정"] in (("경고", "실패") if at_least == "경고" else ("실패",))


# (신호, 무는 예, 안 무는 예, 등급 기준)
def _cases():
    base = dict(dig_every=3, open_every=17, tens_every=1)          # «사람 같은» 바탕: 곁가지·미해결·긴장 모두 적당히
    return [
        ("B01-S1", _doc(72, theme_end=True, tail_theme=3, **base), _doc(72, **base), "실패"),
        ("B01-S1", _doc(72, tail_theme=2, **base), _doc(72, tail_theme=1, **base), "경고"),
        ("B01-S2", _doc(72, dig_every=0, open_every=17, tens_every=1), _doc(72, **base), "경고"),
        ("B01-S3", _doc(72, dig_every=3, open_every=0, tens_every=1), _doc(72, **base), "경고"),
        ("B01-S4", _doc(72, dig_every=3, open_every=17, tens_every=0), _doc(72, **base), "경고"),
    ]


def selftest(verbose=True) -> list[str]:
    fails = []
    for sid, bite, safe, level in _cases():
        okb, oks = _fires(bite, sid, level), not _fires(safe, sid)
        if not okb:
            fails.append(f"{sid} 무는 예가 {level} 미만")
        if not oks:
            fails.append(f"{sid} 안 무는 예가 걸림")
        if verbose:
            print(f"  {'OK ' if okb and oks else 'XX '}{sid} 무는 예 → {'걸림' if okb else '안 걸림'} / 안 무는 예 → {'통과' if oks else '걸림'}")
    # 측정불가: 너무 짧은 대본은 판정하지 않는다
    decimal = "1.5% 올랐어요."
    notes = f"1. 준비물\n  2) 참고 자료\n{decimal}"
    if prepare(notes)[0] != [(1, decimal)] or measure(notes)["문장수"] != 1:
        fails.append("번호 목록 제외 또는 소수점 문장 보존 실패")
    short = audit_text(_doc(12))
    if short["요약"]["측정불가"] != 4:
        fails.append("짧은 대본이 측정불가가 아님")
    # 헛경보 견본: «바탕» 합성본은 경고 0
    nat = audit_text(_doc(72, dig_every=3, open_every=17, tens_every=1))
    if nat["요약"]["경고"] or nat["요약"]["실패"]:
        fails.append(f"헛경보: 바탕 견본에서 {nat['요약']}")
    return fails


def mutation_check() -> bool:
    print("\n변이 확인 — 신호를 하나씩 꺼서 자가검사가 깨지는지 본다")
    caught = 0
    for sid, name in SIGNALS:
        DISABLED.clear()
        DISABLED.add(sid)
        f = selftest(verbose=False)
        DISABLED.clear()
        hit = any(x.startswith(sid) for x in f)
        caught += hit
        print(f"  {sid} 끔 → {'시험이 잡음' if hit else '안 잡힘(!)'}: {f[0] if f else '-'}")
    print(f"변이 {len(SIGNALS)}개 중 {caught}개를 시험이 잡았다")
    return caught == len(SIGNALS)


def distribution(paths: list[str]) -> int:
    rows = []
    for p in paths:
        try:
            m = measure(Path(p).read_text(encoding="utf-8-sig", errors="replace"))
        except (OSError, UnicodeError) as e:
            print(f"읽을 수 없음: {p} ({e})", file=sys.stderr)
            return 2
        if not m.get("측정불가"):
            rows.append({k: v for k, v in m.items() if not k.startswith("_")} | {"경로": p})
    keys = [k for k in rows[0] if k not in ("경로", "문장수", "창수")] if rows else []
    print(json.dumps({"평가대상": len(rows), "전체": len(paths), "분포": {
        k: {"min": min(r[k] for r in rows), "med": st.median(r[k] for r in rows), "max": max(r[k] for r in rows)}
        for k in keys}, "행": rows}, ensure_ascii=False, indent=1))
    return 0


def main(argv=None) -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="대본 «이야기 구조» AI 티 검사(참고 출력)")
    ap.add_argument("paths", nargs="*")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--분포", dest="dist", action="store_true")
    ap.add_argument("--자가검사", dest="selftest", action="store_true")
    ap.add_argument("--변이", dest="mutate", action="store_true")
    a = ap.parse_args(argv)
    if a.selftest:
        print(f"자가검사 — 신호 {len(SIGNALS)}개")
        f = selftest()
        print(f"결과: {'통과' if not f else '실패 ' + str(len(f)) + '건'}")
        for x in f:
            print("  - " + x)
        ok = not f
        if a.mutate:
            ok = mutation_check() and ok
        return 0 if ok else 1
    if not a.paths:
        ap.error("대본 경로를 주거나 --자가검사 를 쓰세요")
    if a.dist:
        return distribution(a.paths)
    p = a.paths[0]
    try:
        text = Path(p).read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError) as e:
        print(f"읽을 수 없음: {p} ({e})", file=sys.stderr)
        return 2
    r = audit_text(text)
    if a.json:
        print(json.dumps({"대본": p} | r, ensure_ascii=False, indent=1))
    else:
        print_report(p, r)
    return 1 if r["요약"]["실패"] else 0


if __name__ == "__main__":
    sys.exit(main())
