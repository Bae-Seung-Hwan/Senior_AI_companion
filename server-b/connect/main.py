"""B 서버 FastAPI 앱.

    CONNECT_ENV=dev DATABASE_URL=postgresql://… uvicorn connect.main:app --port 8100   (server-b/ 안에서)

엔드포인트 (할 일 mock과 같은 경로·모양, README 참고):
    POST   /todos                                          명세 1 할 일 등록 (A → B, 서버 키)
    GET    /senior/todos?user_id=…&date=…                  그날의 회차 목록 (T1, 앱)
    POST   /senior/todos                                   손으로 추가 (T3, 앱)
    GET    /senior/todos/{todo_id}?user_id=…               할 일 상세 (T2, 앱)
    PATCH  /senior/todos/{todo_id}                         고치기 (T3, 앱)
    DELETE /senior/todos/{todo_id}?user_id=…               지우기 (T4, 앱)
    POST   /senior/todos/{todo_id}/completions             오늘 회차 끝냄 (T1, 앱)
    POST   /senior/reminders/{reminder_id}/snooze          10분 뒤에 다시 알려 줘요 (T6, 앱)
    POST   /senior/reminders/{reminder_id}/ack             알겠어요 (T6 일정, 앱)
    DELETE /senior/todos/{todo_id}/completions/{날짜}?user_id=…   끝냄 되돌리기 (T2, 앱)
    POST   /alerts                                         명세 4-1 긴급 알림 (A → B, 서버 키)
    PATCH  /alerts/{alert_id}                              명세 4-2 어르신의 선택 (A → B, 서버 키)
    POST   /guardian-reports/daily                         명세 3 하루 요약 저장·예약 (A → B, 서버 키)
    GET    /senior/reports?user_id=…&limit=…&before=…     내 하루 요약 목록, 최근 날짜부터 (R2, 앱)
    GET    /senior/reports/{report_id}?user_id=…           내 하루 요약 상세와 칸별 공유 상태 (R1, 앱)
    GET    /guardian/seniors?user_id=…                     연결된 어르신의 호칭·번호 (G1, 앱)
    GET    /guardian/alerts?user_id=…                      연결된 어르신들의 알림, 최근 것부터 (G1 배너, 앱)
    GET    /guardian/seniors/{senior_id}/alerts?user_id=…  한 어르신의 알림 기록 (G4, 앱)
    GET    /guardian/alerts/{alert_id}?user_id=…           알림 상세 (G5, 앱). 아무것도 바꾸지 않음
    POST   /guardian/alerts/{alert_id}/opened              보호자가 G5를 봄 → 안 보낸 줄 취소, opened_at (앱)
    GET    /guardian/seniors/{senior_id}/reports?user_id=… 받은 하루 요약 목록, 최근 날짜부터 (G2, 앱)
    GET    /guardian/reports/{report_id}?user_id=…         요약 상세, 공유한 항목만 (G3, 앱). 아무것도 바꾸지 않음
    POST   /guardian/reports/{report_id}/opened            보호자가 G3을 봄 → 안 보낸 줄 취소, opened_at (앱)
    GET    /guardian/preferences?user_id=…                보호자 요약 수신 시각 (G6, 앱)
    PUT    /guardian/preferences                          보호자 요약 수신 시각 변경 (G6, 앱)
    GET    /usage/{user_id}/today                          명세 6-1 대화 시작 전 확인 (A → B, 서버 키)
    POST   /usage/conversations                            명세 6-2 대화 1회 기록 (A → B, 서버 키)
    GET    /users/{user_id}                                명세 7 사용자·공유 범위 (A → B, 서버 키)
    POST   /interests                                      명세 2 관심사 반영 (A → B, 서버 키)
    POST   /senior/signup                                  어르신 가입 (#39, 앱)
    GET    /senior/profile?user_id=…                       내 프로필: 이름·호칭·생년·동네 (#39, 앱)
    PUT    /senior/profile                                 프로필 고치기 (#39, 앱)
    GET    /regions?q=…                                    동네(행정동) 찾기 (#39, 앱)
    POST   /senior/guardian-invites                        보호자 초대 코드 만들기 (#40, 앱)
    DELETE /senior/guardians/{guardian_id}?user_id=…       보호자 연결 끊기 (#40, 앱)
    POST   /guardian/invites/accept                        초대 수락, 처음이면 보호자 가입 (#40, 앱)
    GET    /senior/interests?user_id=…                     내 관심사 (본인만, 앱)
    DELETE /senior/interests?user_id=…&name=…              관심사 지우기 (본인, 앱)
    GET    /meetups/recommendations?user_id=…              명세 5 모임 목록 조회 (A → B, 서버 키)
    GET    /senior/meetups?user_id=…                       내 동네·관심사 모임 (#54, 앱. 명세 5와 같은 모양)
    GET    /senior/meetups/joined?user_id=…                참여한 모임 (#55, 앱)
    GET    /senior/meetups/{meetup_id}?user_id=…           모임 상세 (#55, 앱)
    POST   /senior/meetups                                 모임 만들기 (#54, 앱)
    POST   /senior/meetups/{meetup_id}/join|leave          참여·나가기 (#54, 앱)
    GET    /health                                         살아 있는지

할 일 알림과 긴급 알림의 기다리던 줄은 서버 안 스레드가 보냄 (connect/notifier.py, B_NOTIFIER).
긴급 알림의 처음 푸시는 요청 안에서 바로 보냄 (connect/alerts.py).
"""

import hmac
import json
import logging
from collections.abc import Iterator
from contextlib import asynccontextmanager
from datetime import UTC, date, datetime
from typing import Annotated, Any

import psycopg
from fastapi import Depends, FastAPI, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from psycopg.rows import dict_row

from . import (
    alerts,
    auth,
    errors,
    expo_push,
    guardian_reports,
    guardians,
    interests,
    invites,
    meetups,
    profile,
    reminders,
    report_delivery,
    reports,
    senior_profile,
    senior_reports,
    sharing,
    todos,
    usage,
)
from .config import Settings, load_settings
from .errors import ApiError, invalid
from .ids import to_ref
from .notifier import Notifier
from .push import LogSender, Sender
from .users import User, load_user, require_senior


def get_settings(request: Request) -> Settings:
    return request.app.state.settings


Conf = Annotated[Settings, Depends(get_settings)]


def get_db(settings: Conf) -> Iterator[psycopg.Connection]:
    """요청마다 연결 하나. 끝까지 오류가 없으면 commit. (사용자가 늘면 연결 풀로 바꿈)"""
    with psycopg.connect(settings.database_url, row_factory=dict_row) as conn:
        yield conn  # with 블록이 오류 없으면 commit, 오류면 rollback


def get_now() -> datetime:
    return datetime.now(UTC)


# scope="function": 응답을 보내기 **전에** commit. 기본("request")은 응답을 보낸 뒤에 commit해서,
# 앱이 끝냄 응답을 받자마자 목록을 다시 받으면 아직 안 보일 수 있음
Db = Annotated[psycopg.Connection, Depends(get_db, scope="function")]
Now = Annotated[datetime, Depends(get_now)]


def require_server_key(request: Request, settings: Conf) -> None:
    """A → B 호출 (docs/tech-stack.md 2장: 서버끼리만 아는 키를 Authorization: Bearer로)."""
    if settings.server_key is None:  # CONNECT_ENV=dev에서만 가능 (config.Settings가 막음)
        return
    given = request.headers.get("authorization", "")
    if not hmac.compare_digest(given.encode(), f"Bearer {settings.server_key}".encode()):
        raise ApiError(401, "UNAUTHORIZED", "서버 키가 맞지 않습니다")


def app_subject(request: Request, settings: Conf) -> str | None:
    """Verify app credentials before opening a database connection."""
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() == "bearer" and token and (settings.auth_jwks_url or not settings.dev):
        return auth.verified_subject(token, settings)
    if not settings.dev:
        raise ApiError(401, "UNAUTHORIZED", "로그인이 필요합니다")
    return None


AppSubject = Annotated[str | None, Depends(app_subject)]


def app_user_ref(conn, subject: str | None, user_id: str | None) -> str | None:
    return to_ref("u", auth.user_id(conn, subject)) if subject is not None else user_id


async def json_body(request: Request):
    """요청 본문. 모든 API가 JSON 객체를 받으므로 배열·숫자 등은 여기서 400 (#87 A 재리뷰: 그대로 두면
    "user_id가 필요합니다"처럼 엉뚱한 말이 나옴). 글자에 NUL(\x00)이 있으면 PostgreSQL text에 못 넣어 500이
    나므로 여기서 400 (A는 5xx를 다시 보내서 같은 실패를 세 번 되풀이함)."""
    try:
        body = await request.json()
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise invalid("JSON 형식이 아닙니다") from None
    if not isinstance(body, dict):
        raise invalid("요청 본문은 JSON 객체여야 합니다")
    if _has_nul(body):
        raise invalid("글자에 쓸 수 없는 문자(NUL)가 있습니다")
    return body


def _has_nul(value) -> bool:
    if isinstance(value, str):
        return "\x00" in value
    if isinstance(value, dict):
        return any(_has_nul(k) or _has_nul(v) for k, v in value.items())
    if isinstance(value, list):
        return any(_has_nul(v) for v in value)
    return False


Body = Annotated[Any, Depends(json_body)]


def setup_logging() -> None:
    """connect.* 로그(알림 스레드 등)를 INFO부터 찍음. uvicorn은 자기 로거만 설정해서 그대로 두면 WARNING 아래는 안 보임."""
    logger = logging.getLogger("connect")
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(levelname)s %(name)s %(message)s"))
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)


def create_app(settings: Settings | None = None, *, sender: Sender | None = None) -> FastAPI:
    settings = settings or load_settings()
    setup_logging()
    if sender is None and settings.notifier == "log":
        sender = LogSender()
    if sender is None and settings.notifier == "expo":
        sender = expo_push.ExpoSender(settings.expo_access_token)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        notifier = Notifier(settings.database_url, sender) if settings.notifier != "off" and sender else None
        if notifier:
            notifier.start()
        try:
            yield
        finally:
            if notifier:
                notifier.stop()

    app = FastAPI(title="시니어 AI 동반자 B 서버", version="0.1.0", lifespan=lifespan)
    app.state.settings = settings
    errors.install(app)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(app.state.settings.cors_origins),
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Content-Type", "Authorization"],
    )

    @app.get("/health")
    def health():
        return {"ok": True}

    def delivers_todos(conn, user: User, settings: Settings) -> bool:
        if not settings.delivers:
            return False
        if sender is None or not sender.needs_tokens:
            return not isinstance(sender, LogSender)
        return conn.execute(
            "SELECT 1 FROM push_tokens WHERE user_id = %s AND revoked_at IS NULL LIMIT 1", (user.id,),
        ).fetchone() is not None

    @app.post("/todos", dependencies=[Depends(require_server_key)])
    def create_todo(body: Body, conn: Db, now: Now, settings: Conf):
        user = require_senior(load_user(conn, body.get("user_id")))
        status, resp = todos.create(conn, user, body, now, delivers=delivers_todos(conn, user, settings))
        return JSONResponse(resp, status_code=status)

    def senior(conn, ref, subject) -> User:
        return require_senior(load_user(conn, app_user_ref(conn, subject, ref)))

    @app.get("/senior/todos")
    def list_todos(subject: AppSubject, conn: Db, now: Now, settings: Conf, user_id: str | None = None, date: str | None = None):
        user = senior(conn, user_id, subject)
        the_date = todos.parse_date(date, "date") if date is not None else now.astimezone(user.tz).date()
        return {"date": the_date.isoformat(), "todos": todos.occurrences(conn, user, the_date)}

    @app.post("/senior/todos")
    def add_todo(body: Body, subject: AppSubject, conn: Db, now: Now, settings: Conf):
        # 검사·중복·request_id는 명세 1과 같고, 근거 발화·대화 출처만 없음 (source_type "manual")
        user = senior(conn, body.get("user_id"), subject)
        status, resp = todos.create(conn, user, body, now, source_type="manual",
                                    delivers=delivers_todos(conn, user, settings))
        return JSONResponse(resp, status_code=status)

    @app.get("/senior/todos/{todo_id}")
    def todo_detail(todo_id: str, subject: AppSubject, conn: Db, now: Now, settings: Conf, user_id: str | None = None):
        user = senior(conn, user_id, subject)
        return todos.detail(conn, user, todo_id, now, delivers_todos(conn, user, settings))

    @app.patch("/senior/todos/{todo_id}")
    def edit_todo(todo_id: str, body: Body, subject: AppSubject, conn: Db, now: Now, settings: Conf):
        user = senior(conn, body.get("user_id"), subject)
        return todos.update(conn, user, todo_id, body, now, delivers_todos(conn, user, settings))

    @app.delete("/senior/todos/{todo_id}")
    def delete_todo(todo_id: str, subject: AppSubject, conn: Db, now: Now, user_id: str | None = None):
        return todos.delete(conn, senior(conn, user_id, subject), todo_id, now)

    @app.post("/senior/todos/{todo_id}/completions")
    def complete_todo(todo_id: str, body: Body, subject: AppSubject, conn: Db, now: Now):
        user = senior(conn, body.get("user_id"), subject)
        status, resp = todos.complete(conn, user, todo_id, body, now)
        return JSONResponse(resp, status_code=status)

    @app.delete("/senior/todos/{todo_id}/completions/{occurrence_date}")
    def uncomplete_todo(todo_id: str, occurrence_date: str, subject: AppSubject, conn: Db, now: Now,
                        user_id: str | None = None):
        user = senior(conn, user_id, subject)
        status, resp = todos.uncomplete(conn, user, todo_id, occurrence_date, now)
        return JSONResponse(resp, status_code=status)

    @app.post("/senior/reminders/{reminder_id}/snooze")
    def snooze_reminder(reminder_id: str, body: Body, subject: AppSubject, conn: Db, now: Now, settings: Conf):
        user = senior(conn, body.get("user_id"), subject)
        return reminders.snooze(conn, user, reminder_id, now)

    @app.post("/senior/reminders/{reminder_id}/ack")
    def ack_reminder(reminder_id: str, body: Body, subject: AppSubject, conn: Db, now: Now):
        user = senior(conn, body.get("user_id"), subject)
        return reminders.acknowledge(conn, user, reminder_id, now)

    @app.get("/senior/guardians")
    def senior_guardians(subject: AppSubject, conn: Db, user_id: str | None = None):
        # 응급 때 앱이 "보호자분께 전화하기"로 여는 번호 (#103). 명세 7이 아니라 앱 API로만 줌
        user = require_senior(load_user(conn, app_user_ref(conn, subject, user_id)), "어르신 계정만 보호자 목록을 볼 수 있습니다")
        return guardians.for_senior(conn, user)

    # ─── 보호자 초대·연결 (#40) ───

    @app.post("/senior/guardian-invites")
    def create_invite(body: Body, subject: AppSubject, conn: Db, now: Now):
        user = require_senior(load_user(conn, app_user_ref(conn, subject, body.get("user_id"))),
                              "어르신 계정만 보호자를 초대할 수 있습니다")
        return JSONResponse(invites.create(conn, user, body, now), status_code=201)

    @app.delete("/senior/guardians/{guardian_id}")
    def disconnect_guardian(guardian_id: str, subject: AppSubject, conn: Db, now: Now, user_id: str | None = None):
        user = require_senior(load_user(conn, app_user_ref(conn, subject, user_id)),
                              "어르신 계정만 보호자 연결을 끊을 수 있습니다")
        return invites.disconnect(conn, user, guardian_id, now)

    @app.post("/guardian/invites/accept")
    def accept_invite(body: Body, subject: AppSubject, conn: Db, now: Now):
        # 연결할 어르신은 초대 코드로만 정함. 토큰이 있으면 본문의 user_id는 쓰지 않음
        return JSONResponse(invites.accept(conn, subject, body.get("user_id"), body, now), status_code=201)

    # ─── 가입·프로필 (#39) ───

    @app.post("/senior/signup")
    def senior_signup(body: Body, subject: AppSubject, conn: Db, now: Now):
        # 토큰이 없으면(dev) auth_identities 없이 users만 만듦. 본문의 user_id는 쓰지 않음
        return JSONResponse(senior_profile.signup(conn, subject, body, now), status_code=201)

    @app.get("/senior/profile")
    def get_senior_profile(subject: AppSubject, conn: Db, user_id: str | None = None):
        return senior_profile.get(conn, senior(conn, user_id, subject).id)

    @app.put("/senior/profile")
    def put_senior_profile(body: Body, subject: AppSubject, conn: Db, now: Now):
        return senior_profile.update(conn, senior(conn, body.get("user_id"), subject), body, now)

    @app.get("/regions")
    def search_regions(subject: AppSubject, conn: Db, q: str | None = None):
        return senior_profile.search_regions(conn, q)

    # ─── 관심사 (명세 2, #53) ───

    @app.post("/interests", dependencies=[Depends(require_server_key)])
    def add_interests(body: Body, conn: Db, now: Now):
        user = require_senior(load_user(conn, body.get("user_id")), "어르신 계정만 관심사를 저장할 수 있습니다")
        status, resp = interests.add(conn, user, body, now)
        return JSONResponse(resp, status_code=status)

    @app.get("/senior/interests")
    def list_interests(subject: AppSubject, conn: Db, user_id: str | None = None):
        user = senior(conn, user_id, subject)
        return {"user_id": user.ref, "interests": interests.current(conn, user, with_text=True)}

    @app.delete("/senior/interests")
    def remove_interest(subject: AppSubject, conn: Db, now: Now, user_id: str | None = None, name: str | None = None):
        return interests.remove(conn, senior(conn, user_id, subject), name, now)

    @app.get("/senior/sharing")
    def get_sharing(subject: AppSubject, conn: Db, user_id: str | None = None):
        # 공유 범위 (#41). 보호자는 보거나 바꿀 수 없음 (require_senior)
        return sharing.current(conn, senior(conn, user_id, subject))

    @app.patch("/senior/sharing")
    def set_sharing(body: Body, subject: AppSubject, conn: Db):
        return sharing.update(conn, senior(conn, body.get("user_id"), subject), body)

    # ─── 모임 (#54, 명세 5 #57) ───

    @app.get("/meetups/recommendations", dependencies=[Depends(require_server_key)])
    def meetup_recommendations(conn: Db, now: Now, user_id: str | None = None, limit: str | None = None,
                               hobby: str | None = None):
        user = require_senior(load_user(conn, user_id), "어르신 계정만 모임을 추천받을 수 있습니다")
        return meetups.recommend(conn, user, now, limit, hobby)

    @app.get("/senior/meetups")
    def senior_meetups(subject: AppSubject, conn: Db, now: Now, user_id: str | None = None, limit: str | None = None):
        return meetups.recommend(conn, senior(conn, user_id, subject), now, limit)

    @app.get("/senior/meetups/joined")
    def joined_meetups(subject: AppSubject, conn: Db, now: Now, user_id: str | None = None):
        return meetups.joined(conn, senior(conn, user_id, subject), now)

    @app.get("/senior/meetups/{meetup_id}")
    def meetup_detail(meetup_id: str, subject: AppSubject, conn: Db, now: Now, user_id: str | None = None):
        return meetups.detail(conn, senior(conn, user_id, subject), meetup_id, now)

    @app.post("/senior/meetups")
    def create_meetup(body: Body, subject: AppSubject, conn: Db, now: Now):
        return JSONResponse(meetups.create(conn, senior(conn, body.get("user_id"), subject), body, now), 201)

    @app.post("/senior/meetups/{meetup_id}/join")
    def join_meetup(meetup_id: str, body: Body, subject: AppSubject, conn: Db, now: Now):
        return meetups.join(conn, senior(conn, body.get("user_id"), subject), meetup_id, now)

    @app.post("/senior/meetups/{meetup_id}/leave")
    def leave_meetup(meetup_id: str, body: Body, subject: AppSubject, conn: Db, now: Now):
        return meetups.leave(conn, senior(conn, body.get("user_id"), subject), meetup_id, now)

    # ─── 긴급 알림 (명세 4, #49) ───

    def delivery(settings: Settings) -> alerts.Delivery:
        return alerts.Delivery(sender=sender, delivers=settings.delivers)

    @app.post("/alerts", dependencies=[Depends(require_server_key)])
    def create_alert(body: Body, conn: Db, now: Now, settings: Conf):
        # 공유 범위·사용량과 상관없이 항상 처리 (명세 4). 보호자 계정에는 긴급 알림을 만들지 않음 (403)
        user = require_senior(load_user(conn, body.get("user_id")))
        status, resp = alerts.create(conn, user, body, now, delivery(settings))
        return JSONResponse(resp, status_code=status)

    @app.patch("/alerts/{alert_id}", dependencies=[Depends(require_server_key)])
    def respond_alert(alert_id: str, body: Body, conn: Db, now: Now, settings: Conf):
        return alerts.respond(conn, alert_id, body, now, delivery(settings))

    @app.post("/guardian-reports/daily", dependencies=[Depends(require_server_key)])
    def daily_report(body: Body, conn: Db, now: Now):
        # 보호자 계정에는 요약을 만들지 않음 (403)
        user = reports.require_senior(load_user(conn, body.get("user_id")))
        status, resp = reports.submit(conn, user, body, now)
        return JSONResponse(resp, status_code=status)

    @app.get("/senior/reports")
    def list_senior_reports(
        subject: AppSubject,
        conn: Db,
        user_id: str | None = None,
        limit: Annotated[int, Query(ge=1, le=100)] = 60,
        before: date | None = None,
    ):
        user = reports.require_senior(load_user(conn, app_user_ref(conn, subject, user_id)))
        return senior_reports.senior_list(conn, user, limit=limit, before=before)

    @app.get("/senior/reports/{report_id}")
    def senior_report_detail(report_id: str, subject: AppSubject, conn: Db, user_id: str | None = None):
        user = reports.require_senior(load_user(conn, app_user_ref(conn, subject, user_id)))
        return senior_reports.senior_detail(conn, user, report_id)

    @app.get("/usage/{user_id}/today", dependencies=[Depends(require_server_key)])
    def usage_today(user_id: str, conn: Db, now: Now):
        return usage.today(conn, load_user(conn, user_id), now)

    @app.post("/usage/conversations", dependencies=[Depends(require_server_key)])
    def usage_record(body: Body, conn: Db, now: Now):
        status, resp = usage.record(conn, body, now)
        return JSONResponse(resp, status_code=status)

    @app.get("/users/{user_id}", dependencies=[Depends(require_server_key)])
    def get_user(user_id: str, conn: Db, now: Now):
        return profile.get(conn, load_user(conn, user_id), now)

    def guardian(conn, ref, subject) -> User:
        return alerts.require_guardian(load_user(conn, app_user_ref(conn, subject, ref)))

    @app.put("/guardian/push-token")
    def register_guardian_push(body: Body, subject: AppSubject, conn: Db):
        user = guardian(conn, body.get("user_id"), subject)
        expo_push.register(conn, user.id, body.get("platform"), body.get("token"))
        return {"registered": True}

    @app.get("/guardian/preferences")
    def guardian_preferences(subject: AppSubject, conn: Db, user_id: str | None = None):
        return report_delivery.preferences(conn, guardian(conn, user_id, subject))

    @app.put("/guardian/preferences")
    def save_guardian_preferences(body: Body, subject: AppSubject, conn: Db):
        return report_delivery.save_preferences(conn, guardian(conn, body.get("user_id"), subject), body)

    @app.get("/guardian/seniors")
    def guardian_seniors(subject: AppSubject, conn: Db, user_id: str | None = None):
        return guardians.for_guardian(conn, guardian(conn, user_id, subject))

    @app.get("/guardian/alerts")
    def guardian_alerts(subject: AppSubject, conn: Db, user_id: str | None = None):
        return alerts.guardian_list(conn, guardian(conn, user_id, subject))

    @app.get("/guardian/seniors/{senior_id}/alerts")
    def guardian_senior_alerts(senior_id: str, subject: AppSubject, conn: Db, user_id: str | None = None):
        return alerts.guardian_list(conn, guardian(conn, user_id, subject), senior_id)

    @app.get("/guardian/alerts/{alert_id}")
    def guardian_alert(alert_id: str, subject: AppSubject, conn: Db, user_id: str | None = None):
        return alerts.guardian_detail(conn, guardian(conn, user_id, subject), alert_id)

    @app.post("/guardian/alerts/{alert_id}/opened")
    def guardian_alert_opened(alert_id: str, body: Body, subject: AppSubject, conn: Db, now: Now):
        return alerts.guardian_opened(conn, guardian(conn, body.get("user_id"), subject), alert_id, now)

    @app.get("/guardian/seniors/{senior_id}/reports")
    def guardian_senior_reports(senior_id: str, subject: AppSubject, conn: Db, user_id: str | None = None):
        return guardian_reports.guardian_list(conn, guardian(conn, user_id, subject), senior_id)

    @app.get("/guardian/reports/{report_id}")
    def guardian_report(report_id: str, subject: AppSubject, conn: Db, user_id: str | None = None):
        return guardian_reports.guardian_detail(conn, guardian(conn, user_id, subject), report_id)

    @app.post("/guardian/reports/{report_id}/opened")
    def guardian_report_opened(report_id: str, body: Body, subject: AppSubject, conn: Db, now: Now):
        return guardian_reports.guardian_opened(conn, guardian(conn, body.get("user_id"), subject), report_id, now)

    return app


def __getattr__(name):
    # `uvicorn connect.main:app`일 때만 환경 변수를 읽어 만듦 (테스트는 create_app을 바로 부름)
    if name == "app":
        return create_app()
    raise AttributeError(name)
