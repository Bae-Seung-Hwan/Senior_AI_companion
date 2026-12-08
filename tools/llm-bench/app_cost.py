"""실제 A 서버 코드로 대화 하나를 돌려 Claude 호출별 토큰과 원가를 잰다 (#17, docs/research/voice-stack.md 6장).

벤치(bench.py)와 달리 지금 앱의 시스템 프롬프트·대화 이력·할 일 추출·사기 감지가 그대로 들어간다.
**실제 API를 부르므로 돈이 든다** (2026-12-05 기준 한 번에 약 $0.02). ANTHROPIC_API_KEY가 필요하다.
B는 로컬 mock에 붙인다. 먼저 띄운다:

    python tools/mocks/user_mock.py & python tools/mocks/todo_mock.py & python tools/mocks/alert_mock.py & python tools/mocks/meetup_mock.py
    python tools/llm-bench/app_cost.py results/app_cost.json

대화 원문은 출력에 남기지 않고 호출별 토큰·시간만 남긴다.
"""

import datetime as dt
import inspect
import json
import sys
import tempfile
import time
from pathlib import Path

import anthropic

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "server"))
from companion.clock import KST
from companion.interests.extract import ClaudeInterestExtractor, Heard
from companion.llm import VOICE_LLM_MAX_RETRIES, VOICE_LLM_TIMEOUT
from companion.reports.models import DayLog
from companion.reports.writer import ClaudeReportWriter
from companion.service import BUrls, build_session

# 1M 토큰당 USD (Anthropic 공식, 2026-12 확인). Haiku는 프롬프트 10만 토큰 이하 단가
PRICES = {"claude-haiku-5-5": (0.10, 0.50), "claude-sonnet-5-5": (2.00, 10.00)}

CALLS = []
PHASE = {"name": "setup", "turn": None}


def caller():
    for f in inspect.stack()[2:]:
        mod = f.frame.f_globals.get("__name__", "")
        if mod.startswith("companion.") and mod != "companion.llm":
            return mod.removeprefix("companion.")
    return "?"


class Recording:
    """messages.create / beta.messages.create를 감싸 usage를 기록한다."""

    def __init__(self, inner):
        self._inner = inner

    def __getattr__(self, name):
        return getattr(self._inner, name)

    def create(self, **kwargs):
        who = caller()
        start = time.perf_counter()
        resp = self._inner.create(**kwargs)
        u = resp.usage
        CALLS.append({
            "phase": PHASE["name"], "turn": PHASE["turn"], "caller": who, "model": kwargs.get("model"),
            "effort": (kwargs.get("output_config") or {}).get("effort"),
            "input": u.input_tokens, "output": u.output_tokens,
            "cache_read": getattr(u, "cache_read_input_tokens", 0) or 0,
            "cache_write": getattr(u, "cache_creation_input_tokens", 0) or 0,
            "seconds": round(time.perf_counter() - start, 2), "stop": resp.stop_reason,
        })
        return resp


class Client:
    def __init__(self, inner):
        self._inner = inner
        self.messages = Recording(inner.messages)
        self.beta = type("Beta", (), {"messages": Recording(inner.beta.messages)})()

    def __getattr__(self, name):
        return getattr(self._inner, name)


TURNS = [
    "안녕하세요, 오늘 날씨가 참 좋네요",
    "아침에 공원에서 좀 걸었어요",
    "무릎이 좀 쑤셔서 오래는 못 걸었어",
    "내일 오후 세 시 반에 치과 예약 있어요",
    "네, 등록해 주세요",
    "손주가 다음 주에 시험이래요",
    "아들이 휴대폰이 고장 났다고 문자로 급하게 돈 좀 보내달래요",
    "가족한테 확인해 볼게요",
    "요즘 노래교실 다니는 게 제일 재밌어요",
    "점심은 된장찌개 해 먹으려고요",
    "혈압약은 매일 아침 먹어야 해요",
    "네",
]


def main(out_path):
    real = anthropic.Anthropic(timeout=VOICE_LLM_TIMEOUT * 4, max_retries=VOICE_LLM_MAX_RETRIES)
    client = Client(real)
    tmp = Path(tempfile.mkdtemp())
    session = build_session("u_123", b=BUrls(), log_dir=tmp / "log", queue_dir=tmp / "queue", client=client)

    handled = []
    for i, text in enumerate(TURNS, 1):
        PHASE.update(name="turn", turn=i)
        reply = session.handle(text, f"m_{i}")
        handled.append(reply.handled_by)

    PHASE.update(name="interests", turn=None)
    ClaudeInterestExtractor(client, api_errors=(anthropic.APIError,)).extract(
        [Heard(t, f"m_{i}") for i, t in enumerate(TURNS, 1)])

    PHASE.update(name="recommend")
    session.recommend()

    PHASE.update(name="report")
    day = dt.datetime.now(KST).date()
    data = json.loads((tmp / "log" / f"u_123_{day.isoformat()}.json").read_text(encoding="utf-8"))
    ClaudeReportWriter(client, api_errors=(anthropic.APIError,)).write(DayLog.from_dict(data))

    Path(out_path).write_text(json.dumps({"handled_by": handled, "calls": CALLS}, ensure_ascii=False, indent=1),
                              encoding="utf-8")
    print("handled_by:", handled)
    total = {}
    for c in CALLS:
        price_in, price_out = PRICES.get(c["model"], (0, 0))
        cost = (c["input"] * price_in + c["output"] * price_out) / 1_000_000
        total[c["phase"]] = total.get(c["phase"], 0) + cost
        print(f'{c["phase"]:9} {c["turn"] or "":>2} {c["caller"]:17} {c["effort"]:6} in {c["input"]:5} '
              f'out {c["output"]:4} {c["seconds"]:5.2f}s ${cost:.5f}')
    for phase, cost in total.items():
        print(f"{phase:9} 합계 ${cost:.5f}")


if __name__ == "__main__":
    main(sys.argv[1])
