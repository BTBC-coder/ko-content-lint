# ko-content-lint

[![tests](https://github.com/BTBC-coder/ko-content-lint/actions/workflows/test.yml/badge.svg)](https://github.com/BTBC-coder/ko-content-lint/actions/workflows/test.yml)

한국어 유튜브·TTS 대본을 **녹음 전에** 기계로 검사하는 도구 모음입니다.
표준 라이브러리만 쓰고, 모델·API 키·요금이 필요 없습니다.

| 도구 | 하는 일 |
|---|---|
| `pronounce_ko.py` | TTS가 틀리게 읽을 자리(`3시`→`세 시`, `GDP`→`지디피`, `5%`→`5퍼센트`)를 찾아 한글 발음으로 바꿉니다. 애매한 것은 사람에게 묻습니다. |
| `script_clean.py` | 따옴표·이모지·URL·단어 뒤 괄호·온점 뒤 공백 누락처럼 TTS 길이와 자막 줄나눔을 망치는 자리를 잡아 고칩니다. |
| `narration_tone_audit.py` | 내레이션의 «AI 티»(R1~R26 규칙)를 셉니다. 실패가 있으면 종료코드 1. |
| `narration_structure_audit.py` | 대본의 «이야기 구조» AI 티 신호를 참고용으로 잽니다(StoryScope 착안). |
| `cite_exact.py` | 따옴표 안 인용문이 원문 기사에 정말 있는지 문자열로 대조합니다(있음/부분일치/없음). |

## 쓰는 법

```bash
python ko_content_lint/script_clean.py 대본.txt
python ko_content_lint/pronounce_ko.py 대본.txt
python ko_content_lint/narration_tone_audit.py 대본.txt
python ko_content_lint/narration_structure_audit.py 대본.txt
python ko_content_lint/cite_exact.py --인용 "“말”" --원문 기사.txt
```

파이썬에서:

```python
import ko_content_lint  # 같은 폴더 모듈 경로를 잡아 줍니다
import script_clean as SC, pronounce_ko as P
새대본 = SC.clean(대본)
읽을글 = P.apply(새대본, P.review(새대본))
```

발음 사전은 `~/.ko-content-lint/pronounce/{이름}.json` 에 쌓입니다(환경변수 `KO_LINT_DICT_DIR` 로 변경).

## 시험

```bash
python tests/test_selftests.py   # 또는 python -m pytest tests
```

## 한계
- «AI 티» 검사 통과가 «자연스럽다»는 뜻은 아닙니다. 듣고 확인하는 것은 사람 몫입니다.
- `cite_exact` 의 «있음»은 인용이 원문에 있다는 뜻이지, 주장이 사실이라는 뜻이 아닙니다.

## 기여
이슈·PR 환영합니다. 새 규칙은 «무는 예 / 안 무는 예»를 자가검사에 함께 넣어 주세요.

## 라이선스
MIT

## English

`ko-content-lint` checks Korean narration and subtitle scripts before recording. It uses only the Python standard library and needs no model or API key.

| Tool | What it does |
|---|---|
| `pronounce_ko.py` | Finds numbers, units, symbols, and abbreviations that text-to-speech may pronounce incorrectly. It suggests Korean readings and leaves uncertain words for human review. |
| `script_clean.py` | Finds and fixes script formatting that can disrupt speech or subtitles, such as quotes, symbols, missing spaces, and redundant glosses. It reports ambiguous URLs without silently replacing them. |
| `narration_tone_audit.py` | Checks narration against style rules R1–R26 and exits with code 1 if any rule fails. |
| `narration_structure_audit.py` | Reports advisory signals about story structure; its scores are not a publication gate. |
| `cite_exact.py` | Checks whether quoted text appears in a source, allowing for formatting differences. A match does not establish that the claim is true. |

Run the tools from the repository root:

```bash
python ko_content_lint/script_clean.py script.txt
python ko_content_lint/pronounce_ko.py script.txt
python ko_content_lint/narration_tone_audit.py script.txt
python ko_content_lint/narration_structure_audit.py script.txt
python ko_content_lint/cite_exact.py --인용 '“quoted text”' --원문 source.txt
```

Run all built-in self-tests:

```bash
python tests/test_selftests.py
```
