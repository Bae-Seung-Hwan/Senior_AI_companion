"""대화 API 엔드포인트 (#21): 텍스트 한 마디 → 답 한 마디.

서버 스택(#1)이 정해지기 전이라 표준 라이브러리 HTTP 서버로 만든 임시 엔드포인트다. 스택이 정해지면
요청·응답 모양은 그대로 두고 그 프레임워크로 옮긴다. 음성(#20)은 앞뒤에 STT·TTS를 붙인다.

    python tools/mocks/user_mock.py    # 명세 6·7 (8042)
    python tools/mocks/todo_mock.py    # 명세 1 (8045)
    python tools/mocks/alert_mock.py   # 명세 4 (8049)
    python tools/mocks/meetup_mock.py  # 명세 2 관심사·5 모임 목록 (8057)
    cd server
    python -m companion.api_server     # http://127.0.0.1:8040

    POST /conversation/turns
    {"user_id": "u_123", "text": "오늘 손주가 다녀갔어요", "message_id": "m_1"}
    → 200 {"reply": "...", "handled_by": "chat", "conversation_id": "c_...", "action": null}

- handled_by: safety(사기·응급 경고) / usage(오늘 대화 마무리) / todos(할 일 확인) / chat(말벗)
- action: 앱이 걸어야 할 전화 (call_119 / call_guardian / call_109), 없으면 null
- message_id: 앱이 말 한 마디마다 새로 만드는 값 (필수, 영문·숫자·_·- 64자까지). 응답을 못 받아 같은 요청을
  다시 보내면 처리하지 않고 같은 답을 돌려준다 (공통 규칙의 request_id와 같은 생각)

    GET /recommendations?user_id=u_123
    → 200 {"recommendations": [{"activity": "수중 걷기", "kind": "health", "say": "...", "meetup": {...} | null,
                                "meetup_say": "..." | null, "notice": "..." | null, "speech": "..."}]}

- 추천(#33)은 홈 카드(#34)용. speech는 소리 내어 읽을 전체 문장. 참여 신청은 앱 화면에서 직접 (명세 5)
- B에 못 보낸 긴급 알림·선택(명세 4)과 사용량 기록(6-2)은 FLUSH_EVERY마다 다시 보낸다. 어르신이 다시 말하지
  않으셔도 보호자에게 알림이 가야 해서다. 서버 스택(#1)이 정해지면 그 스택의 백그라운드 작업으로 옮긴다
- 인증은 아직 없다 (#39 회원 가입과 함께). 그래서 기본으로 이 컴퓨터(127.0.0.1)에서만 받는다
- 요청·응답 본문(대화 원문)은 로그에 남기지 않는다
"""

from __future__ import annotations

import argparse
import json
import logging
import re
import threading
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from .llm import voice_client
from .service import BUrls, CompanionSession, build_session

log = logging.getLogger(__name__)

MAX_TEXT = 1000  # 한 마디로 보기엔 너무 긴 입력은 받지 않음
MAX_BODY = 16 * 1024  # 요청 본문 (바이트)
FLUSH_EVERY = 30.0  # 초. 못 보낸 것을 다시 보내는 간격 (임시)
# fullmatch로 검사한다 (match와 $로는 끝에 줄바꿈이 붙은 값도 통과해서 파일 이름에 들어감)
_USER_ID = re.compile(r"u_[A-Za-z0-9_-]{1,64}")
_MESSAGE_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")


class Sessions:
    """어르신마다 세션 하나 (흐름마다 상태가 있어서). 서버를 다시 켜면 새로 만든다."""

    def __init__(self, factory):
        self.factory = factory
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


def make_handler(sessions: Sessions):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            url = urlsplit(self.path)
            if url.path != "/recommendations":
                return self._error(404, "NOT_FOUND", "없는 주소입니다")
            user_id = parse_qs(url.query).get("user_id", [None])[-1]
            if not isinstance(user_id, str) or not _USER_ID.fullmatch(user_id):
                return self._error(400, "INVALID_REQUEST", "user_id가 없거나 형식이 다릅니다")
            try:
                recs = sessions.get(user_id).recommend()
            except Exception as e:  # noqa: BLE001 - 맨 바깥 처리
                log.error("추천 실패 (%s)\n%s", type(e).__name__, "".join(traceback.format_tb(e.__traceback__)))
                return self._error(500, "INTERNAL", "추천을 만들지 못했습니다")
            self._send(200, {"recommendations": [r.to_dict() for r in recs]})

        def do_POST(self):
            if self.path != "/conversation/turns":
                return self._error(404, "NOT_FOUND", "없는 주소입니다")
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                length = -1
            if not 0 < length <= MAX_BODY:  # 음수면 끝까지 읽느라 멈추고, 너무 크면 메모리를 씀
                return self._error(400, "INVALID_REQUEST", "본문이 없거나 너무 큽니다")
            try:
                body = json.loads(self.rfile.read(length).decode("utf-8"))
            except (ValueError, UnicodeDecodeError):
                body = None
            if not isinstance(body, dict):
                return self._error(400, "INVALID_REQUEST", "JSON 객체가 아닙니다")
            user_id, text, message_id = body.get("user_id"), body.get("text"), body.get("message_id")
            if not isinstance(user_id, str) or not _USER_ID.fullmatch(user_id):
                return self._error(400, "INVALID_REQUEST", "user_id가 없거나 형식이 다릅니다")
            if not isinstance(text, str) or not text.strip() or len(text) > MAX_TEXT:
                return self._error(400, "INVALID_REQUEST", "text가 없거나 너무 깁니다")
            if not isinstance(message_id, str) or not _MESSAGE_ID.fullmatch(message_id):
                return self._error(400, "INVALID_REQUEST", "message_id가 없거나 형식이 다릅니다")
            try:
                reply = sessions.get(user_id).handle(text.strip(), message_id)
            except Exception as e:  # noqa: BLE001 - 맨 바깥 처리. 앱이 "다시 말씀해 주세요"라도 들려 드릴 수 있게 JSON으로
                # 예외 메시지에는 원문이 섞일 수 있어서 종류와 위치만 남긴다
                log.error("대화 처리 실패 (%s)\n%s", type(e).__name__,
                          "".join(traceback.format_tb(e.__traceback__)))
                return self._error(500, "INTERNAL", "대화를 처리하지 못했습니다")
            self._send(200, {"reply": reply.text, "handled_by": reply.handled_by,
                             "conversation_id": reply.conversation_id, "action": reply.action})

        def _error(self, status: int, code: str, message: str):
            self._send(status, {"error": {"code": code, "message": message}})

        def _send(self, status: int, payload: dict):
            data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, fmt, *args):
            log.info("%s %s", self.command, self.path)  # 본문은 남기지 않음

    return Handler


def main():
    ap = argparse.ArgumentParser(description="대화 API (#21)")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8040)
    ap.add_argument("--log-dir", type=Path, default=Path("../.conversations"), help="대화 기록 폴더 (민감정보)")
    ap.add_argument("--queue-dir", type=Path, default=Path("../.queue"), help="못 보낸 6-2 기록 큐 (어르신마다 파일)")
    ap.add_argument("--todos-url", default=BUrls.todos)
    ap.add_argument("--alerts-url", default=BUrls.alerts)
    ap.add_argument("--users-url", default=BUrls.users, help="명세 6 사용량·명세 7 사용자 정보")
    ap.add_argument("--interests-url", default=BUrls.interests, help="명세 2 관심사")
    ap.add_argument("--meetups-url", default=BUrls.meetups, help="명세 5 모임 목록")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")

    urls = BUrls(todos=args.todos_url, alerts=args.alerts_url, users=args.users_url, interests=args.interests_url,
                 meetups=args.meetups_url)
    client = voice_client()[0]  # 모든 세션이 Claude client 하나(연결 풀)를 같이 씀
    sessions = Sessions(lambda uid: build_session(uid, b=urls, log_dir=args.log_dir, queue_dir=args.queue_dir,
                                                  client=client))
    server = ThreadingHTTPServer((args.host, args.port), make_handler(sessions))
    stop = threading.Event()
    threading.Thread(target=flush_forever, args=(sessions, stop), name="flush-b", daemon=True).start()
    print(f"대화 API: http://{args.host}:{args.port}/conversation/turns (끝내려면 Ctrl+C)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        server.server_close()


if __name__ == "__main__":
    main()
