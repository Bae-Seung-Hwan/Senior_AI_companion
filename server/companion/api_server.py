"""대화 API 엔드포인트 (#21): 텍스트 한 마디 → 답 한 마디. FastAPI + uvicorn (기술 스택 docs/tech-stack.md 2장).

요청·응답 모양은 표준 라이브러리 HTTP 서버 때와 같다. 음성(#20)은 앞뒤에 STT·TTS를 붙인다.
API 문서는 --docs(또는 COMPANION_DOCS=1)로 켠 뒤 /docs 에서 본다.

    python tools/mocks/user_mock.py    # 명세 6·7 (8042)
    python tools/mocks/todo_mock.py    # 명세 1 (8045)
    python tools/mocks/alert_mock.py   # 명세 4 (8049)
    python tools/mocks/meetup_mock.py  # 명세 2 관심사·5 모임 목록 (8057)
    cd server
    python -m companion.api_server --docs   # http://127.0.0.1:8040 (/docs 에 API 문서)

    GET /health → 200 {"status": "ok"}   (Render 상태 확인용)

    POST /conversation/turns
    {"user_id": "u_123", "text": "오늘 손주가 다녀갔어요", "message_id": "m_1"}
    → 200 {"reply": "...", "handled_by": "chat", "conversation_id": "c_...", "action": null, "warning": null}

- handled_by: safety(사기·응급 경고) / usage(오늘 대화 마무리) / todos(할 일 확인) / chat(말벗)
- action: 앱이 걸어야 할 전화 (call_119 / call_guardian / call_109), 없으면 null
- warning: 대답을 기다리는 사기·응급 경고 {"type": "fraud" | "emergency", "choices": [명세 4 user_response, ...]},
  없으면 null. 앱은 이것이 있는 동안 경고 화면(#27)을 띄우고 choices를 버튼으로 보여 준다

- 요청의 card_id(선택): 앱이 이 말을 들을 때 보여 주던 할 일 카드 (없으면 null). 대답을 기다리는 카드와 다르면
  그 말을 카드의 대답으로 읽지 않고 지금 카드를 다시 여쭌다 (handled_by todos)

- todo_card: 대답을 기다리는 할 일 확인 카드 (앱 T5, docs/screens/senior-todos.md). 없으면 null
  {"card_id": "tc_…", "stage": "confirm" | "ask_time", "title": "치과 예약", "date": "2026-11-29" | null,
   "date_phrase": "내일" | null, "time_phrase": "오후 3시 반" | "아침" | null, "repeat_phrase": "매일" | null,
   "more": false}  (more: 이 카드 뒤에 물어볼 할 일이 더 있음)
- todo_result: 이번에 끝난 카드 {"card_id", "result": "registered" | "already" | "declined" | "not_registered" | "failed",
  registered면 "todo_id", "next_at", "reminder", already면 "existing_todo_id"}. 없으면 null

    POST /conversation/todo-answer
    {"user_id": "u_123", "card_id": "tc_…", "answer": "yes", "message_id": "m_3"}
    → 200 (turns와 같은 모양) / 409 CARD_GONE (지금 카드가 아님: 이미 말로 대답했거나 대화가 끝남. 한 일 없음)

- 할 일 카드 버튼. answer: confirm이면 yes / no, ask_time이면 morning / noon / evening / bedtime / unknown.
  말로 "네"·"아침"이라고 한 것과 같이 처리한다. message_id 규칙은 turns와 같다

    POST /conversation/safety-choice
    {"user_id": "u_123", "choice": "call_119_requested", "message_id": "m_2"}
    → 200 (turns와 같은 모양) / 409 NO_WARNING (기다리는 경고가 없음: 이미 말로 골랐거나 대화가 끝남)
      / 409 CHOICE_NOT_OFFERED (지금 경고의 choices에 없는 값. B에 보내지 않음)

- 경고 화면 버튼. 말로 고른 것과 같이 B에 4-2를 보낸다. message_id 규칙은 turns와 같다 (다시 보내도 한 번만)
- message_id: 앱이 말 한 마디마다 새로 만드는 값 (필수, 영문·숫자·_·- 64자까지). 응답을 못 받아 같은 요청을
  다시 보내면 처리하지 않고 같은 답을 돌려준다 (공통 규칙의 request_id와 같은 생각)

    GET /recommendations?user_id=u_123
    → 200 {"recommendations": [{"activity": "수중 걷기", "kind": "health", "say": "...", "meetup": {...} | null,
                                "meetup_say": "..." | null, "notice": "..." | null, "speech": "..."}]}

- 추천(#33)은 홈 카드(#34)용. speech는 소리 내어 읽을 전체 문장. 참여 신청은 앱 화면에서 직접 (명세 5)
- B에 못 보낸 긴급 알림·선택(명세 4)과 사용량 기록(6-2)은 FLUSH_EVERY마다 다시 보낸다. 어르신이 다시 말하지
  않으셔도 보호자에게 알림이 가야 해서다. 서버가 켜져 있는 동안 도는 스레드다 (FastAPI lifespan)
- 설정은 명령줄 인자나 환경 변수로 준다 (Render는 환경 변수와 PORT를 씀). main()의 인자 도움말 참고
- B를 부를 때 쓰는 서버 키는 환경 변수 B_SERVER_KEY로만 준다 (명령줄에 두면 프로세스 목록에 보여서)
- 인증은 아직 없다 (#39 회원 가입과 함께). 그래서 기본으로 이 컴퓨터(127.0.0.1)에서만 받는다
- 요청·응답 본문(대화 원문)은 로그에 남기지 않는다
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import re
import threading
import traceback
from contextlib import asynccontextmanager
from pathlib import Path

import anyio.to_thread
from fastapi import FastAPI, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, ValidationError, field_validator
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException as StarletteHTTPException

from .safety.flow import BUTTON_CHOICES, NOT_OFFERED
from .service import BUrls, CompanionSession
from .todos.flow import BUTTON_SAID as TODO_BUTTONS

log = logging.getLogger(__name__)

MAX_TEXT = 1000  # 한 마디로 보기엔 너무 긴 입력은 받지 않음
MAX_BODY = 16 * 1024  # 요청 본문 (바이트)
FLUSH_EVERY = 30.0  # 초. 못 보낸 것을 다시 보내는 간격 (임시)
# 동시에 처리하는 말의 수. 말 한 마디가 Claude·B를 기다리며 몇 초씩 스레드를 잡는다. 기본 40개가 차면
# /health까지 줄을 서서 Render가 서버를 다시 띄울 수 있어 넉넉히 둔다 (예전 서버는 요청마다 스레드, 상한 없음)
WORKER_THREADS = 200
# fullmatch로 검사한다 (match와 $로는 끝에 줄바꿈이 붙은 값도 통과해서 파일 이름에 들어감)
_USER_ID = re.compile(r"u_[A-Za-z0-9_-]{1,64}")
_MESSAGE_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")

_FIELD_ERRORS = {
    "user_id": "user_id가 없거나 형식이 다릅니다",
    "text": "text가 없거나 너무 깁니다",
    "message_id": "message_id가 없거나 형식이 다릅니다",
    "choice": "choice가 없거나 고를 수 없는 값입니다",
    "card_id": "card_id가 없거나 형식이 다릅니다",
    "answer": "answer가 없거나 고를 수 없는 값입니다",
}
_TURN_PATHS = ("/conversation/turns", "/conversation/safety-choice", "/conversation/todo-answer")


class Sessions:
    """어르신마다 세션 하나 (흐름마다 상태가 있어서). 서버를 다시 켜면 새로 만든다.

    background: 어르신 세션과 상관없이 flush()마다 같이 부르는 것들 (각각 아직 못 보낸 수를 돌려줌).
    DB를 쓰면: 꺼진 서버가 남긴 긴급 알림(safety/outbox.py RecoveredAlerts), DB 큐의 6-2(usage/queue.py PendingRecords)
    """

    def __init__(self, factory, *, background=()):
        self.factory = factory
        self.background = list(background)
        self.lock = threading.Lock()
        self.by_user: dict[str, CompanionSession] = {}

    def get(self, user_id: str) -> CompanionSession:
        with self.lock:
            if user_id not in self.by_user:
                self.by_user[user_id] = self.factory(user_id)
            return self.by_user[user_id]

    def flush(self) -> int:
        """모든 세션에서 B에 못 보낸 것을 다시 보낸다. 아직 못 보낸 수."""
        with self.lock:
            sessions = list(self.by_user.values())  # 보내는 동안 새 어르신 세션을 막지 않게
        left = 0
        for job in self.background:
            try:
                left += job()
            except Exception as e:  # noqa: BLE001 - 하나가 실패해도 나머지는 보낸다
                log.error("다시 보내기 실패 (%s)\n%s", type(e).__name__, "".join(traceback.format_tb(e.__traceback__)))
        for session in sessions:
            try:
                left += session.flush()
            except Exception as e:  # noqa: BLE001 - 한 분이 실패해도 다른 분 것은 보낸다
                log.error("다시 보내기 실패 (%s)\n%s", type(e).__name__,
                          "".join(traceback.format_tb(e.__traceback__)))
        return left


def flush_forever(sessions: Sessions, stop: threading.Event, every: float = FLUSH_EVERY):
    """stop이 켜질 때까지 every초마다 sessions.flush()."""
    while not stop.wait(every):
        left = sessions.flush()
        if left:
            log.warning("B에 아직 못 보낸 것 %d개, %d초 뒤 다시 보냄", left, every)


# --- 요청·응답 모양 (/docs 에 그대로 보임) ---

class TurnRequest(BaseModel):
    model_config = ConfigDict(strict=True, extra="ignore")

    user_id: str
    text: str
    message_id: str
    # 앱이 이 말을 들을 때 보여 주던 할 일 카드 (없으면 null). 보내지 않으면 확인하지 않음
    card_id: str | None = None

    @field_validator("user_id")
    @classmethod
    def _user_id(cls, v: str) -> str:
        if not _USER_ID.fullmatch(v):
            raise ValueError("format")
        return v

    @field_validator("card_id")
    @classmethod
    def _card_id(cls, v: str | None) -> str | None:
        if v is not None and not _MESSAGE_ID.fullmatch(v):
            raise ValueError("format")
        return v

    @field_validator("text")
    @classmethod
    def _text(cls, v: str) -> str:
        if not v.strip() or len(v) > MAX_TEXT:
            raise ValueError("length")
        return v.strip()

    @field_validator("message_id")
    @classmethod
    def _message_id(cls, v: str) -> str:
        if not _MESSAGE_ID.fullmatch(v):
            raise ValueError("format")
        return v


class SafetyWarning(BaseModel):
    type: str           # fraud / emergency
    choices: list[str]  # 경고 화면 버튼 (명세 4 user_response, 안전한 쪽이 앞)


class TodoCard(BaseModel):
    card_id: str
    stage: str                 # confirm / ask_time
    title: str
    date: str | None           # 실제 날짜 (반복이면 null)
    date_phrase: str | None    # 소리로 읽은 날짜 ("내일", "12월 3일 목요일")
    time_phrase: str | None    # "오후 3시 반" / "아침"
    repeat_phrase: str | None  # "매일" / "매주 월·목요일"
    more: bool                 # 뒤에 물어볼 할 일이 더 있음


class TodoResult(BaseModel):
    card_id: str
    result: str  # registered / already / declined / not_registered / failed
    todo_id: str | None = None
    next_at: str | None = None
    reminder: bool | None = None
    existing_todo_id: str | None = None


class TurnResponse(BaseModel):
    reply: str
    handled_by: str
    conversation_id: str
    action: str | None
    warning: SafetyWarning | None
    todo_card: TodoCard | None = None
    todo_result: TodoResult | None = None


class TodoAnswerRequest(BaseModel):
    model_config = ConfigDict(strict=True, extra="ignore")

    user_id: str
    card_id: str
    answer: str
    message_id: str

    @field_validator("user_id")
    @classmethod
    def _user_id(cls, v: str) -> str:
        if not _USER_ID.fullmatch(v):
            raise ValueError("format")
        return v

    @field_validator("card_id", "message_id")
    @classmethod
    def _ids(cls, v: str) -> str:
        if not _MESSAGE_ID.fullmatch(v):
            raise ValueError("format")
        return v

    @field_validator("answer")
    @classmethod
    def _answer(cls, v: str) -> str:
        if v not in TODO_BUTTONS:
            raise ValueError("answer")
        return v


class ChoiceRequest(BaseModel):
    model_config = ConfigDict(strict=True, extra="ignore")

    user_id: str
    choice: str
    message_id: str

    @field_validator("user_id")
    @classmethod
    def _user_id(cls, v: str) -> str:
        if not _USER_ID.fullmatch(v):
            raise ValueError("format")
        return v

    @field_validator("choice")
    @classmethod
    def _choice(cls, v: str) -> str:
        if v not in BUTTON_CHOICES:
            raise ValueError("choice")
        return v

    @field_validator("message_id")
    @classmethod
    def _message_id(cls, v: str) -> str:
        if not _MESSAGE_ID.fullmatch(v):
            raise ValueError("format")
        return v


def _error(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse({"error": {"code": code, "message": message}}, status_code=status)


def _invalid(message: str) -> JSONResponse:
    return _error(400, "INVALID_REQUEST", message)


def _log_failure(what: str, e: Exception):
    # 예외 메시지에는 원문이 섞일 수 있어서 종류와 위치만 남긴다
    log.error("%s (%s)\n%s", what, type(e).__name__, "".join(traceback.format_tb(e.__traceback__)))


def _turn_request(body: bytes, model=TurnRequest):
    """본문을 Content-Type과 상관없이 JSON으로 읽는다. 예전 서버처럼 curl -d(form 형식 헤더)로 보내도 받는다."""
    try:
        data = json.loads(body.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        data = None
    if not isinstance(data, dict):
        return _invalid("JSON 객체가 아닙니다")
    try:
        return model.model_validate(data)
    except ValidationError as e:
        return _validation_error(e.errors())


def _validation_error(errors) -> JSONResponse:
    for err in errors:
        loc = err.get("loc", ())
        field = next((x for x in loc if x in _FIELD_ERRORS), None)
        if field is not None:
            return _invalid(_FIELD_ERRORS[field])
    return _invalid("요청 형식이 다릅니다")


def _response(reply) -> TurnResponse:
    return TurnResponse(reply=reply.text, handled_by=reply.handled_by, conversation_id=reply.conversation_id,
                        action=reply.action, warning=reply.warning, todo_card=reply.todo_card,
                        todo_result=reply.todo_result)


def create_app(sessions: Sessions, *, flush_every: float | None = FLUSH_EVERY, docs: bool = False,
               cors_origins: tuple[str, ...] = ()) -> FastAPI:
    """sessions로 답하는 앱.

    flush_every: None이면 다시 보내기 스레드를 켜지 않는다 (테스트).
    docs: /docs·/openapi.json을 켤지. 인증(#39) 전에는 배포한 서버에서 API 목록이 누구에게나 보여서 기본은 끔.
    cors_origins: 브라우저에서 부를 수 있는 출처 (개발용. 앱을 `npm run web`으로 띄울 때 "http://localhost:8081").
        폰 앱은 CORS를 보지 않아서 배포 서버에는 필요 없다. 기본은 없음
    """

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        anyio.to_thread.current_default_thread_limiter().total_tokens = WORKER_THREADS
        stop = threading.Event()
        if flush_every is not None:
            threading.Thread(target=flush_forever, args=(sessions, stop, flush_every), name="flush-b",
                             daemon=True).start()
        try:
            yield
        finally:
            stop.set()

    app = FastAPI(title="A 대화 API", version="1", lifespan=lifespan,
                  docs_url="/docs" if docs else None, redoc_url=None, openapi_url="/openapi.json" if docs else None)

    @app.middleware("http")
    async def limit_body(request: Request, call_next):
        # 말 받는 주소만: 본문을 읽기 전에 길이부터 본다. 없거나 이상하거나 너무 크면 읽지 않고 거절
        if request.method == "POST" and request.url.path in _TURN_PATHS:
            try:
                length = int(request.headers.get("content-length") or 0)
            except ValueError:
                length = -1
            if not 0 < length <= MAX_BODY:
                return _invalid("본문이 없거나 너무 큽니다")
        try:
            return await call_next(request)
        except Exception as e:  # noqa: BLE001
            # 여기서 받아야 한다. 아래 Exception 핸들러까지 가면 Starlette가 예외를 다시 던져서
            # uvicorn이 예외 메시지(원문이 섞일 수 있음)를 그대로 로그에 남긴다
            _log_failure("처리 실패", e)
            return _error(500, "INTERNAL", "요청을 처리하지 못했습니다")

    if cors_origins:
        # limit_body 다음에 넣어야 가장 바깥이 됨 (Starlette는 나중에 넣은 미들웨어가 바깥).
        # 그래야 limit_body가 거절한 400·500에도 CORS 헤더가 붙어 브라우저가 연결 실패로 보지 않음
        app.add_middleware(CORSMiddleware, allow_origins=list(cors_origins), allow_methods=["GET", "POST"],
                           allow_headers=["Content-Type"])

    @app.exception_handler(RequestValidationError)
    async def on_invalid(_request: Request, exc: RequestValidationError):
        return _validation_error(exc.errors())

    @app.exception_handler(StarletteHTTPException)
    async def on_http_error(_request: Request, exc: StarletteHTTPException):
        if exc.status_code in (404, 405):
            # 명세 공통 오류 코드: 없는 경로는 ROUTE_NOT_FOUND (없는 대상의 NOT_FOUND와 구분, B와 같음).
            # 주소는 있는데 방법이 다른 경우도 포함
            return _error(404, "ROUTE_NOT_FOUND", "없는 주소입니다")
        return _error(exc.status_code, "HTTP_ERROR", str(exc.detail))

    @app.exception_handler(Exception)
    async def on_unexpected(_request: Request, exc: Exception):
        # 미들웨어 밖에서 난 경우의 마지막 처리. 앱이 읽을 수 있는 JSON으로. 예외 메시지(원문이 섞일 수 있음)는 남기지 않는다
        _log_failure("처리 실패", exc)
        return _error(500, "INTERNAL", "요청을 처리하지 못했습니다")

    def _handle(req: TurnRequest) -> JSONResponse:
        try:
            session = sessions.get(req.user_id)
            if "card_id" in req.model_fields_set:  # 앱이 보여 주던 카드를 알려 줌 (카드가 없었으면 null)
                reply = session.handle(req.text, req.message_id, seen_card=req.card_id)
            else:
                reply = session.handle(req.text, req.message_id)
            body = _response(reply)
        except Exception as e:  # noqa: BLE001 - 맨 바깥 처리. 앱이 "다시 말씀해 주세요"라도 들려 드릴 수 있게 JSON으로
            _log_failure("대화 처리 실패", e)
            return _error(500, "INTERNAL", "대화를 처리하지 못했습니다")
        return JSONResponse(body.model_dump())

    @app.post("/conversation/turns", response_model=TurnResponse, openapi_extra={"requestBody": {
        "required": True, "content": {"application/json": {"schema": TurnRequest.model_json_schema()}}}})
    async def turn(request: Request):
        parsed = _turn_request(await request.body())
        if isinstance(parsed, JSONResponse):
            return parsed
        # 말 처리는 Claude·B를 부르며 막히므로 스레드에서 돌린다
        return await run_in_threadpool(_handle, parsed)

    def _choose(req: ChoiceRequest) -> JSONResponse:
        try:
            result, reply = sessions.get(req.user_id).choose(req.choice, req.message_id)
        except Exception as e:  # noqa: BLE001 - 맨 바깥 처리
            _log_failure("경고 선택 처리 실패", e)
            return _error(500, "INTERNAL", "선택을 처리하지 못했습니다")
        if result == NOT_OFFERED:
            # 앱 화면이 지난 경고일 때. B에는 아무것도 보내지 않았다
            return _error(409, "CHOICE_NOT_OFFERED", "지금 경고에 없는 선택입니다")
        if reply is None:
            # 이미 말로 고르셨거나 대화가 끝나 마무리됨. 앱은 경고 화면을 닫는다
            return _error(409, "NO_WARNING", "대답을 기다리는 경고가 없습니다")
        return JSONResponse(_response(reply).model_dump())

    @app.post("/conversation/safety-choice", response_model=TurnResponse, openapi_extra={"requestBody": {
        "required": True, "content": {"application/json": {"schema": ChoiceRequest.model_json_schema()}}}})
    async def safety_choice(request: Request):
        parsed = _turn_request(await request.body(), ChoiceRequest)
        if isinstance(parsed, JSONResponse):
            return parsed
        return await run_in_threadpool(_choose, parsed)

    def _answer_todo(req: TodoAnswerRequest) -> JSONResponse:
        try:
            reply = sessions.get(req.user_id).answer_todo(req.card_id, req.answer, req.message_id)
        except Exception as e:  # noqa: BLE001 - 맨 바깥 처리
            _log_failure("할 일 카드 처리 실패", e)
            return _error(500, "INTERNAL", "대답을 처리하지 못했습니다")
        if reply is None:
            # 이미 말로 대답했거나 다음 카드로 넘어감, 또는 대화가 끝남. 아무것도 하지 않았다
            return _error(409, "CARD_GONE", "대답을 기다리는 카드가 아닙니다")
        return JSONResponse(_response(reply).model_dump())

    @app.post("/conversation/todo-answer", response_model=TurnResponse, openapi_extra={"requestBody": {
        "required": True, "content": {"application/json": {"schema": TodoAnswerRequest.model_json_schema()}}}})
    async def todo_answer(request: Request):
        parsed = _turn_request(await request.body(), TodoAnswerRequest)
        if isinstance(parsed, JSONResponse):
            return parsed
        return await run_in_threadpool(_answer_todo, parsed)

    @app.get("/recommendations")
    def recommendations(user_id: str | None = Query(default=None)):
        if user_id is None or not _USER_ID.fullmatch(user_id):
            return _invalid("user_id가 없거나 형식이 다릅니다")
        try:
            recs = sessions.get(user_id).recommend()
        except Exception as e:  # noqa: BLE001 - 맨 바깥 처리
            _log_failure("추천 실패", e)
            return _error(500, "INTERNAL", "추천을 만들지 못했습니다")
        return {"recommendations": [r.to_dict() for r in recs]}

    @app.get("/health")
    async def health():  # 스레드를 쓰지 않아서 말 처리가 몰려도 바로 답함
        return {"status": "ok"}

    return app


def _env(name: str, default: str) -> str:
    return os.environ.get(name) or default


def main():
    ap = argparse.ArgumentParser(description="대화 API (#21). 인자를 안 주면 환경 변수, 그것도 없으면 기본값")
    ap.add_argument("--host", default=_env("COMPANION_HOST", "127.0.0.1"),
                    help="Render 같은 서버에서는 0.0.0.0 (환경 변수 COMPANION_HOST)")
    ap.add_argument("--port", type=int, default=_env("PORT", "8040"), help="환경 변수 PORT (Render가 줌)")
    ap.add_argument("--database-url", default=_env("DATABASE_URL", ""),
                    help="PostgreSQL 주소 (환경 변수 DATABASE_URL). 주면 대화 기록·못 보낸 6-2·긴급 알림을 companion "
                         "스키마에 둠 (배포 서버는 필수: 디스크가 지워짐). 없으면 아래 폴더의 파일")
    ap.add_argument("--log-dir", type=Path, default=Path(_env("COMPANION_LOG_DIR", "../.conversations")),
                    help="대화 기록 폴더 (민감정보). DATABASE_URL이 없을 때만")
    ap.add_argument("--queue-dir", type=Path, default=Path(_env("COMPANION_QUEUE_DIR", "../.queue")),
                    help="못 보낸 6-2 기록 큐 (어르신마다 파일). DATABASE_URL이 없을 때만")
    ap.add_argument("--todos-url", default=_env("B_TODOS_URL", BUrls.todos))
    ap.add_argument("--alerts-url", default=_env("B_ALERTS_URL", BUrls.alerts))
    ap.add_argument("--users-url", default=_env("B_USERS_URL", BUrls.users), help="명세 6 사용량·명세 7 사용자 정보")
    ap.add_argument("--interests-url", default=_env("B_INTERESTS_URL", BUrls.interests), help="명세 2 관심사")
    ap.add_argument("--meetups-url", default=_env("B_MEETUPS_URL", BUrls.meetups), help="명세 5 모임 목록")
    ap.add_argument("--weather-url", default=_env("COMPANION_WEATHER_URL", "https://api.open-meteo.com"),
                    help="추천에 쓸 오늘 날씨 (Open-Meteo, #32). off면 날씨 없이")
    ap.add_argument("--docs", action=argparse.BooleanOptionalAction, default=_env("COMPANION_DOCS", "") == "1",
                    help="/docs API 문서 켜기 (개발용, 환경 변수 COMPANION_DOCS=1, --no-docs로 끔). "
                         "인증(#39) 전에는 배포 서버에서 끔")
    # default를 None으로: append에 목록 default를 주면 명령줄 값이 그 뒤에 붙어서, 명령줄이 환경 변수를 바꾸지 못함
    ap.add_argument("--cors-origin", action="append", default=None,
                    help="브라우저에서 부를 수 있는 출처. 앱을 웹으로 띄울 때 http://localhost:8081 (개발용, 여러 번 줄 수 있음. "
                         "주면 환경 변수 COMPANION_CORS_ORIGINS(쉼표로)는 쓰지 않음)")
    args = ap.parse_args()
    if args.cors_origin is None:
        args.cors_origin = [o for o in _env("COMPANION_CORS_ORIGINS", "").split(",") if o]
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")

    import uvicorn

    from .llm import voice_client
    from .service import build_session
    from .weather.client import WeatherApi

    weather = None if args.weather_url == "off" else WeatherApi(args.weather_url)  # 모든 세션이 같이 씀 (하루 한 번)
    urls = BUrls(todos=args.todos_url, alerts=args.alerts_url, users=args.users_url, interests=args.interests_url,
                 meetups=args.meetups_url)
    client = voice_client()[0]  # 모든 세션이 Claude client 하나(연결 풀)를 같이 씀
    db = outbox = None
    background = []
    if args.database_url:
        from .db import Db
        from .safety.b_client import AlertApi
        from .safety.outbox import AlertOutbox, RecoveredAlerts
        from .usage.b_client import UsageApi
        from .usage.queue import PendingRecords

        db = Db(args.database_url)
        db.ensure_schema()  # 못 하면 서버를 켜지 않음 (기록이 남지 않는 채로 돌지 않게)
        outbox = AlertOutbox(db)
        recovered = RecoveredAlerts(outbox, AlertApi(urls.alerts))
        recovered.adopt()
        background = [recovered.flush, PendingRecords(db, UsageApi(urls.users)).flush]
        print("저장: DB (companion 스키마)")
    else:
        print(f"저장: 파일 ({args.log_dir}, {args.queue_dir}). 배포 서버는 DATABASE_URL을 주세요")
    sessions = Sessions(lambda uid: build_session(uid, b=urls, log_dir=args.log_dir, queue_dir=args.queue_dir,
                                                  client=client, db=db, outbox=outbox, weather=weather),
                        background=background)
    docs = ", 문서 /docs" if args.docs else ""
    print(f"대화 API: http://{args.host}:{args.port}/conversation/turns{docs} (끝내려면 Ctrl+C)")
    # access_log: 경로만 남김 (본문은 남기지 않음)
    try:
        uvicorn.run(create_app(sessions, docs=args.docs, cors_origins=tuple(args.cors_origin)), host=args.host,
                    port=args.port, log_level="info")
    finally:
        if db is not None:
            db.close()


if __name__ == "__main__":
    main()
