"""긴급 알림 (명세 4, #49). 사기·응급을 감지한 A가 부르면 연결된 보호자 모두에게 바로 푸시.

- 4-1 `POST /alerts`: 알림을 만들고 보호자마다 처음 알림(`alert`)을 보냄. 같은 `request_id`면 새로 만들지 않음
- 4-2 `PATCH /alerts/{alert_id}`: 어르신의 선택. severity 규칙(아래 adjusted_severity)을 B가 적용하고 필요하면 더 보냄
- 보호자 앱: 알림 목록·상세(G4·G5), 열어 봄 (docs/screens/guardian.md "열어 본 기록")
- 기다리는 줄(5분 뒤 재알림, 방해 금지로 미룬 medium 알림·후속 푸시)은 알림 스레드가 보냄 (run_due, notifier.py)

**발송 방식** (명세 4 "severity별 발송 방식"):
- `high`: 긴급 채널(`urgent`), 방해 금지 무시, 보내지면 5분 뒤 재알림(`re_alert`)을 `queued`로 걸어 둠.
  재알림은 보내기 단계 성공(Expo 티켓)만 보고 거므로, 첫 알림이 나중에 영수증에서 `failed`(`EXPO_RECEIPTS_FAILED`,
  최대 15분 뒤)로 바뀌어도 재알림은 그대로 `sent`일 수 있음. 의도한 동작: 재알림은 보호자를 한 번 더 깨우려는 것이고
  영수증을 기다리면 5분 재알림이 늦어짐. G4·G5에 실패한 첫 알림 옆에 보낸 재알림이 같이 보일 수 있음
- `medium`·후속 푸시: 일반(`normal`), 보호자의 방해 금지 시간이면 그 시간이 끝날 때까지 `queued`

**폰에 실제로 보내는 발송기가 없으면** 보내지 않고 줄을 `failed`
(`NO_PUSH_SENDER`)로 적음. A는 `kind: "alert"`가 전부 `failed`면 응급일 때 어르신께 119에 직접 전화하시라고
다시 안내하므로(명세 4-1), 보호자 폰이 안 울리는데 "보냈다"고 하면 그 안내가 빠짐 (#90 reminder와 같은 이유).

**요청 안에서 바로 보냄**: A의 safety 타임아웃(5초)보다 짧은 REQUEST_BUDGET 안에서 Expo를 기다립니다.
DB 작업에 걸린 시간만큼 남은 Expo 대기 시간은 줄지만 DB 자체에 별도 마감을 적용하지 않습니다. Expo 호출은
최대 1.5초만 기다립니다. 발송 전에 마감했거나 Expo가 429·5xx를 반환하면 알림 스레드가 다시 보내도록
`queued`로 남기고 A에 `retry_pending`을 알립니다. 이미 시작된 호출의 결과를 확인하지 못했으면
`EXPO_UNCONFIRMED`로 기록합니다. Expo가 이미 접수했을 수 있어 같은 줄을 다시 보내지 않습니다.
DB 커밋에 실패하면 A의 재요청으로 푸시가 중복될 수 있습니다.

푸시에는 감지 시각과 알림 유형 또는 후속 소식 안내를 넣음. 자세한 사유와 어르신 반응은 G5에 표시.
"""

import logging
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from psycopg import OperationalError
from psycopg import errors as pg_errors

from .errors import ApiError, invalid
from .expo_push import record_attempt, retry_later, send_push
from .ids import from_ref, to_ref
from .push import Push, Sender, SendResult
from .speech import korean_time
from .users import User, load_user

log = logging.getLogger(__name__)

TYPES = ("fraud", "emergency")
SEVERITIES = ("high", "medium")
# helpline_requested: 마음이 힘든 응급에서 109 상담 전화를 골랐음 (#109)
FINAL_RESPONSES = ("call_119_requested", "guardian_call_requested", "guardian_check_requested", "helpline_requested",
                   "dismissed", "no_response")
RESPONSES = ("pending", *FINAL_RESPONSES)
# 4-1 선택 필드 (A 제안, #68 안건. 아직 명세에 없음). 형식만 보고 저장하지 않음 (mock과 같은 검사)
STAGES = {"fraud": ("received", "about_to_act", "already_acted"), "emergency": ("acute", "mild", "recent")}

RE_ALERT_AFTER = timedelta(minutes=5)
REQUEST_BUDGET = 3.0  # 초. 요청 안 긴급 푸시 전체 마감 (A의 safety 타임아웃 5초보다 짧게)
# 기다리던 줄을 이보다 늦게 보내게 되면(서버가 꺼져 있었음) 버림. 보호자는 앱(G4·G5)에서 여전히 볼 수 있음
STALE_AFTER = timedelta(minutes=30)
SEOUL = ZoneInfo("Asia/Seoul")

TITLES = {"fraud": "사기 의심", "emergency": "응급"}

_COLUMNS = ("id", "user_id", "type", "severity", "requested_severity", "reason", "evidence_text", "conversation_id",
            "message_id", "user_response", "detected_at", "responded_at", "request_id", "response_request_id",
            "created_at")
_ALERT_COLUMNS = ", ".join(_COLUMNS)

_ACTIVE_ALERT_LINK = "l.status = 'active' AND a.created_at >= l.linked_at"
# 대기 중이거나 푸시가 실패했어도 발송 대상으로 기록된 보호자는 앱에서 볼 수 있음.
_ALERT_RECIPIENT = """
EXISTS (SELECT 1 FROM notification_deliveries d
         WHERE d.subject_type = 'alert' AND d.subject_id = a.id AND d.recipient_id = l.guardian_id AND d.kind = 'alert')
"""


def adjusted_severity(alert_type: str, severity: str, user_response: str) -> str:
    """명세 4 "severity 규칙" (B가 적용): 사기 + 괜찮아요 → medium, 응급 + 무응답 → high, 그 밖에는 그대로.
    응급에서 "괜찮아요"는 실수로 눌렀을 수 있어서 낮추지 않음."""
    if alert_type == "fraud" and user_response == "dismissed":
        return "medium"
    if alert_type == "emergency" and user_response == "no_response":
        return "high"
    return severity


@dataclass(frozen=True)
class Delivery:
    """보내는 쪽. delivers가 False면(폰에 보내는 발송기가 없음) 보내지 않고 failed로 적음."""

    sender: Sender | None
    delivers: bool


# ─── 검사 ────────────────────────────────


def _uuid(value, field="request_id") -> str:
    try:
        return str(uuid.UUID(str(value)))
    except (ValueError, TypeError, AttributeError):
        raise invalid(f"{field}는 UUID여야 합니다") from None


def _text(value, field) -> str:
    if not isinstance(value, str) or not value.strip():
        raise invalid(f"{field}가 필요합니다")
    return value.strip()


def _optional_text(value, field) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise invalid(f"{field}는 글자여야 합니다")
    return value


def _aware(value, field) -> datetime:
    if not isinstance(value, str):
        raise invalid(f"{field}가 필요합니다 (시간대가 있는 ISO 8601)")
    try:
        at = datetime.fromisoformat(value)
    except ValueError:
        raise invalid(f"{field}는 ISO 8601 시각이어야 합니다") from None
    if at.tzinfo is None:
        raise invalid(f"{field}에 시간대가 필요합니다")
    return at


def _one_of(value, choices, field) -> str:
    if not isinstance(value, str) or value not in choices:
        raise invalid(f"{field}는 {' / '.join(choices)} 중 하나여야 합니다")
    return value


def _validate_post(body: dict) -> dict:
    alert_type = _one_of(body.get("type"), TYPES, "type")
    evidence = body.get("evidence")
    if not isinstance(evidence, dict):
        raise invalid("evidence가 필요합니다")
    v = {
        "type": alert_type,
        "severity": _one_of(body.get("severity"), SEVERITIES, "severity"),
        "reason": _text(body.get("reason"), "reason"),
        "evidence_text": _text(evidence.get("text"), "evidence.text"),
        "conversation_id": _optional_text(evidence.get("conversation_id"), "evidence.conversation_id"),
        "message_id": _optional_text(evidence.get("message_id"), "evidence.message_id"),
        "user_response": _one_of(body.get("user_response"), RESPONSES, "user_response"),
        "detected_at": _aware(body.get("detected_at"), "detected_at"),
    }
    _optional_text(body.get("category"), "category")
    stage = body.get("stage")
    if stage is not None:
        _one_of(stage, STAGES[alert_type], f"{alert_type}의 stage")
    return v


# ─── 4-1 감지 즉시 ───────────────────────


def create(conn, senior: User, body: dict, now: datetime, delivery: Delivery) -> tuple[int, dict]:
    """POST /alerts. 202 + {alert_id, severity, deliveries}.

    같은 request_id면 새로 만들지도 보내지도 않고 그 알림의 **지금 상태**를 202로 돌려줌 (명세 공통 "재시도 안전성".
    발송 상태는 그 사이 바뀌었을 수 있음: 재알림 sent·canceled 등). 다른 사용자의 request_id면 400.
    """
    deadline = time.monotonic() + REQUEST_BUDGET
    rid = _uuid(body.get("request_id"))
    existing = _by_request_id(conn, rid)
    if existing is not None:
        return _same_request(conn, existing, senior)
    v = _validate_post(body)
    pending = v["user_response"] == "pending"
    severity = v["severity"] if pending else adjusted_severity(v["type"], v["severity"], v["user_response"])
    row = conn.execute(
        f"""
        INSERT INTO alerts (user_id, type, severity, requested_severity, reason, evidence_text, conversation_id,
                            message_id, user_response, detected_at, responded_at, request_id)
        VALUES (%(user_id)s, %(type)s, %(severity)s, %(requested)s, %(reason)s, %(evidence_text)s,
                %(conversation_id)s, %(message_id)s, %(user_response)s, %(detected_at)s, %(responded_at)s,
                %(request_id)s)
        ON CONFLICT (request_id) DO NOTHING
        RETURNING {_ALERT_COLUMNS}
        """,
        {**v, "user_id": senior.id, "severity": severity, "requested": v["severity"], "request_id": rid,
         # 처음부터 최종 선택을 알고 보냈으면 그 선택을 감지 시각에 한 것으로 봄 (4-2는 오지 않음, mock과 같음)
         "responded_at": None if pending else v["detected_at"]},
    ).fetchone()
    if row is None:  # 같은 request_id가 동시에 와서 다른 요청이 먼저 넣음 (그 요청이 커밋된 뒤라 보임)
        return _same_request(conn, _by_request_id(conn, rid), senior)
    for guardian in _alert_guardians(conn, row["id"], initial=True):
        _deliver(conn, delivery, row, guardian, "alert", _priority(severity), now, deadline=deadline)
    return 202, _response(conn, row, senior.tz)


def _by_request_id(conn, rid: str) -> dict | None:
    return conn.execute(f"SELECT {_ALERT_COLUMNS} FROM alerts WHERE request_id = %s", (rid,)).fetchone()


def _same_request(conn, existing: dict, senior: User) -> tuple[int, dict]:
    if existing["user_id"] != senior.id:
        # 처음 결과(남의 알림)를 돌려주지 않음. A의 재시도 버그일 가능성이 큼 (명세 1과 같은 규칙)
        raise invalid("request_id가 이미 다른 사용자의 알림에 쓰였습니다")
    return 202, _response(conn, existing, senior.tz)


# ─── 4-2 어르신의 선택 ───────────────────


def respond(conn, alert_ref: str, body: dict, now: datetime, delivery: Delivery) -> dict:
    """PATCH /alerts/{alert_id}. 200 + 4-1과 같은 모양.

    - 같은 request_id면 지금 상태를 그대로. 다른 알림에 쓴 request_id면 400 (mock과 같음)
    - 이미 최종 선택이 있으면 409 ALREADY_RESPONDED (선택은 한 번만)
    - severity를 올리면(medium → high) 아직 안 보낸 처음 알림을 취소하고 긴급 푸시를 다시 보냄. 그 보호자에게 처음
      알림을 이미 보냈을 때만 제목에 "다시 알림"을 붙임. 내리면(high → medium) 안 보낸 재알림만 취소
    - "괜찮아요"(dismissed)면 후속 푸시. 이미 보낸 알림은 취소하지 않음
    """
    deadline = time.monotonic() + REQUEST_BUDGET
    rid = _uuid(body.get("request_id"))
    alert = _alert_for_update(conn, alert_ref)
    if alert["response_request_id"] is not None and str(alert["response_request_id"]) == rid:
        return _response(conn, alert, _tz_of(conn, alert["user_id"]))
    other = conn.execute("SELECT id FROM alerts WHERE response_request_id = %s", (rid,)).fetchone()
    if other is not None:
        raise invalid(f"request_id가 이미 다른 알림({to_ref('al', other['id'])})에 쓰였습니다")
    choice = body.get("user_response")
    if choice == "pending":
        raise invalid("4-2의 user_response에는 pending을 쓸 수 없습니다")
    choice = _one_of(choice, FINAL_RESPONSES, "user_response")
    responded_at = _aware(body.get("responded_at"), "responded_at")
    if alert["user_response"] != "pending":
        raise ApiError(409, "ALREADY_RESPONDED", "이미 최종 선택이 기록된 알림입니다")

    before = alert["severity"]
    after = adjusted_severity(alert["type"], before, choice)
    try:
        with conn.transaction():
            alert = conn.execute(
                f"""
                UPDATE alerts SET user_response = %s, responded_at = %s, response_request_id = %s, severity = %s
                 WHERE id = %s
                RETURNING {_ALERT_COLUMNS}
                """,
                (choice, responded_at, rid, after, alert["id"]),
            ).fetchone()
    except pg_errors.UniqueViolation:  # 같은 request_id가 동시에 다른 알림에 쓰임
        raise invalid("request_id가 이미 다른 알림에 쓰였습니다") from None

    guardians = _alert_guardians(conn, alert["id"])
    if before == "medium" and after == "high":
        _cancel_unsent(conn, alert["id"], kinds=("alert",))
        for g in guardians:
            again = _sent_alerts(conn, alert["id"], g.id) > 0
            _deliver(conn, delivery, alert, g, "alert", "urgent", now, again=again, deadline=deadline)
    elif before == "high" and after == "medium":
        _cancel_unsent(conn, alert["id"], kinds=("re_alert",))
    if choice == "dismissed":
        for g in guardians:
            _deliver(conn, delivery, alert, g, "follow_up", "normal", now, deadline=deadline)
    return _response(conn, alert, _tz_of(conn, alert["user_id"]))


def _alert_for_update(conn, alert_ref: str) -> dict:
    aid = from_ref("al", alert_ref)
    row = None if aid is None else conn.execute(
        f"SELECT {_ALERT_COLUMNS} FROM alerts WHERE id = %s FOR UPDATE", (aid,)).fetchone()
    if row is None:
        raise ApiError(404, "NOT_FOUND", "없는 alert_id입니다")
    return row


# ─── 발송 ───────────────────────────────


def _priority(severity: str) -> str:
    return "urgent" if severity == "high" else "normal"


def _guardians(conn, senior_id: int) -> list[User]:
    """요약 발송에 쓰는 활성 보호자 목록을 연결한 순서로 반환."""
    rows = conn.execute(
        "SELECT guardian_id FROM guardian_links WHERE senior_id = %s AND status = 'active' ORDER BY linked_at, id",
        (senior_id,),
    ).fetchall()
    return _load_guardians(conn, rows)


def _alert_guardians(conn, alert_id: int, *, initial: bool = False) -> list[User]:
    """알림 생성 때부터 연결된 보호자. 후속 발송은 기존 발송 대상에게만 보냄."""
    rows = conn.execute(
        f"""
        SELECT l.guardian_id
          FROM alerts a JOIN guardian_links l ON l.senior_id = a.user_id AND {_ACTIVE_ALERT_LINK}
         WHERE a.id = %s AND (%s OR {_ALERT_RECIPIENT})
         ORDER BY l.linked_at, l.id
        """,
        (alert_id, initial),
    ).fetchall()
    return _load_guardians(conn, rows)


def _load_guardians(conn, rows: list[dict]) -> list[User]:
    out = []
    for r in rows:
        try:
            out.append(load_user(conn, to_ref("u", r["guardian_id"])))
        except ApiError:
            continue
    return out


def _senior_name(conn, senior_id: int) -> str:
    """푸시 제목의 어르신 호칭 (guardian.md "어르신 호칭"): display_name, 없으면 실명 + " 님"."""
    r = conn.execute("SELECT name, display_name FROM users WHERE id = %s", (senior_id,)).fetchone()
    if r is None:
        return "어르신"
    return r["display_name"] or f"{r['name']} 님"


def _tz_of(conn, user_id: int) -> ZoneInfo:
    r = conn.execute("SELECT timezone FROM users WHERE id = %s", (user_id,)).fetchone()
    try:
        return ZoneInfo(r["timezone"]) if r else SEOUL
    except (ValueError, KeyError):
        return SEOUL


def quiet_until(guardian: User, now: datetime) -> datetime | None:
    """보호자의 방해 금지 시간이면 그 시간이 끝나는 시각, 아니면 None."""
    local = now.astimezone(guardian.tz)
    if guardian.quiet_end is None or not guardian.is_quiet(local.time()):
        return None
    end = datetime.combine(local.date(), guardian.quiet_end, guardian.tz)
    return end if end > local else end + timedelta(days=1)


def _deliver(conn, delivery: Delivery, alert: dict, guardian: User, kind: str, priority: str,
             now: datetime, *, again: bool = False, deadline: float | None = None) -> None:
    if not delivery.delivers or delivery.sender is None:
        log.warning("긴급 알림을 폰에 보내는 발송기가 없음: alert=al_%s guardian=u_%s kind=%s", alert["id"],
                    guardian.id, kind)
        _insert(conn, guardian.id, alert["id"], kind, priority, "failed", error_code="NO_PUSH_SENDER")
        return
    if priority == "normal":
        wait = quiet_until(guardian, now)
        if wait is not None:  # medium 알림·후속 푸시는 받는 보호자의 방해 금지 시간이 끝날 때까지
            _insert(conn, guardian.id, alert["id"], kind, priority, "queued", scheduled_at=wait)
            return
    delivery_id = _insert(conn, guardian.id, alert["id"], kind, priority, "queued")
    result = _push(conn, delivery.sender, alert, guardian.id, kind, priority, again, deadline)
    if retry_later(result):  # 알림 스레드가 다시 보냄 (응답을 먼저 돌려주려고)
        record_attempt(conn, delivery_id, result)
        conn.execute("UPDATE notification_deliveries SET scheduled_at = %s, error_code = %s WHERE id = %s",
                     (now, result.error_code, delivery_id))
        return
    _finish(conn, delivery_id, result, now)
    if result.ok and kind == "alert" and priority == "urgent":
        _insert(conn, guardian.id, alert["id"], "re_alert", "urgent", "queued", scheduled_at=now + RE_ALERT_AFTER)


def _push(conn, sender: Sender, alert: dict, guardian_id: int, kind: str, priority: str, again: bool,
          deadline: float | None) -> SendResult:
    if deadline is not None and time.monotonic() >= deadline:
        return SendResult(ok=False, error_code="EXPO_DEADLINE")
    push = _build(conn, sender, alert, guardian_id, kind, priority, again)
    return _send(conn, sender, alert, guardian_id, push, deadline)


def _build(conn, sender: Sender, alert: dict, guardian_id: int, kind: str, priority: str, again: bool) -> Push | SendResult:
    """보낼 푸시를 DB에서 만듦. run_due는 준비 트랜잭션 안에서 불러 조회 오류가 `sent`로 남지 않게 함."""
    tokens = tuple(r["token"] for r in conn.execute(
        "SELECT token FROM push_tokens WHERE user_id = %s AND revoked_at IS NULL ORDER BY id", (guardian_id,)))
    if not tokens and sender.needs_tokens:
        return SendResult(ok=False, error_code="NO_PUSH_TOKEN")
    title = TITLES[alert["type"]]
    if kind == "follow_up":
        title = ("이전 알림에 어르신 응답이 있어요" if alert["type"] == "fraud"
                 else "이전 알림에 안심 소식이 있어요")
    elif again:
        title = f"{title} · 다시 알림"
    detected = alert["detected_at"].astimezone(_tz_of(conn, guardian_id))  # 받는 보호자의 현지 시각
    body = f"감지 시각 {detected.month}월 {detected.day}일 {korean_time(detected.time())}"
    return Push(guardian_id, tokens, f"{_senior_name(conn, alert['user_id'])} · {title}", body, {
        "type": "guardian_alert",  # 앱이 G5를 엶
        "alert_id": to_ref("al", alert["id"]),
        "senior_id": to_ref("u", alert["user_id"]),
        "kind": kind,
    }, urgent=priority == "urgent")


def _send(conn, sender: Sender, alert: dict, guardian_id: int, push: Push | SendResult,
          deadline: float | None = None) -> SendResult:
    if isinstance(push, SendResult):
        return push
    try:
        return send_push(conn, sender, push, deadline)
    except Exception as e:  # noqa: BLE001 - 보내는 쪽 오류는 그 줄만 실패로
        log.warning("긴급 알림 보내기 실패: alert=al_%s guardian=u_%s (%s)", alert["id"], guardian_id,
                    type(e).__name__)
        return SendResult(ok=False, error_code="SEND_ERROR")


def _insert(conn, recipient_id: int, alert_id: int, kind: str, priority: str, status: str, *,
            scheduled_at: datetime | None = None, error_code: str | None = None) -> int:
    return conn.execute(
        """
        INSERT INTO notification_deliveries (recipient_id, channel, subject_type, subject_id, kind, priority, status,
                                             scheduled_at, error_code)
        VALUES (%s, 'push', 'alert', %s, %s, %s, %s, %s, %s)
        RETURNING id
        """,
        (recipient_id, alert_id, kind, priority, status, scheduled_at, error_code),
    ).fetchone()["id"]


def _finish(conn, delivery_id: int, result: SendResult, now: datetime) -> None:
    record_attempt(conn, delivery_id, result)
    conn.execute(
        "UPDATE notification_deliveries SET status = %s, provider_message_id = %s, error_code = %s, sent_at = %s"
        " WHERE id = %s",
        ("sent" if result.ok else "failed", result.provider_message_id, result.error_code,
         now if result.ok else None, delivery_id),
    )


def _cancel_unsent(conn, alert_id: int, *, kinds: tuple[str, ...], recipient_id: int | None = None) -> int:
    """아직 안 보낸 줄(queued·scheduled)만 취소. 보낸 줄은 그대로 (명세 4)."""
    sql = ("UPDATE notification_deliveries SET status = 'canceled'"
           " WHERE subject_type = 'alert' AND subject_id = %s AND status IN ('queued', 'scheduled') AND kind = ANY(%s)")
    args: list = [alert_id, list(kinds)]
    if recipient_id is not None:
        sql += " AND recipient_id = %s"
        args.append(recipient_id)
    return conn.execute(sql, args).rowcount


def _sent_alerts(conn, alert_id: int, guardian_id: int, before_id: int | None = None) -> int:
    return conn.execute(
        "SELECT count(*) AS n FROM notification_deliveries"
        " WHERE subject_type = 'alert' AND subject_id = %s AND recipient_id = %s AND kind = 'alert'"
        " AND (status = 'sent' OR (%s::bigint IS NOT NULL AND error_code = 'EXPO_RECEIPTS_FAILED'))"
        " AND (%s::bigint IS NULL OR id < %s)",
        (alert_id, guardian_id, before_id, before_id, before_id),
    ).fetchone()["n"]


# ─── 응답 모양 ───────────────────────────


def _iso(at: datetime | None, tz: ZoneInfo) -> str | None:
    return at.astimezone(tz).replace(microsecond=0).isoformat() if at else None


def _deliveries(conn, alert_id: int, tz: ZoneInfo, recipient_id: int | None = None, *,
                include_retry_pending: bool = False) -> list[dict]:
    sql = ("SELECT recipient_id, channel, kind, priority, status, scheduled_at, error_code FROM notification_deliveries"
           " WHERE subject_type = 'alert' AND subject_id = %s")
    args: list = [alert_id]
    if recipient_id is not None:
        sql += " AND recipient_id = %s"
        args.append(recipient_id)
    return [
        {"guardian_id": to_ref("u", r["recipient_id"]), "channel": r["channel"], "kind": r["kind"],
         "priority": r["priority"], "status": r["status"], "scheduled_at": _iso(r["scheduled_at"], tz),
         **({"retry_pending": True} if include_retry_pending and r["status"] == "queued" and r["error_code"] else {})}
        for r in conn.execute(sql + " ORDER BY id", args).fetchall()
    ]


def _response(conn, alert: dict, tz: ZoneInfo) -> dict:
    """명세 4-1·4-2 응답. deliveries는 처음 발송부터 지금까지 모든 줄 (보호자 발송 기록)."""
    return {"alert_id": to_ref("al", alert["id"]), "severity": alert["severity"],
            "deliveries": _deliveries(conn, alert["id"], tz, include_retry_pending=True)}


# ─── 보호자 앱 (G4·G5) ───────────────────


def require_guardian(user: User) -> User:
    if user.role != "guardian":
        raise ApiError(403, "NOT_GUARDIAN", "보호자 계정만 쓸 수 있습니다")
    return user


def _linked_alert(conn, guardian: User, alert_ref: str) -> dict:
    """현재 연결 기간에 이 보호자에게 전달 대상으로 지정된 알림만 조회."""
    aid = from_ref("al", alert_ref)
    row = None if aid is None else conn.execute(
        f"""
        SELECT {", ".join("a." + c for c in _COLUMNS)}
          FROM alerts a
          JOIN guardian_links l ON l.senior_id = a.user_id AND l.guardian_id = %s AND {_ACTIVE_ALERT_LINK}
         WHERE a.id = %s AND {_ALERT_RECIPIENT}
        """,
        (guardian.id, aid),
    ).fetchone()
    if row is None:
        raise ApiError(404, "NOT_FOUND", "없는 alert_id입니다")
    return row


def _opened_at(conn, alert_id: int, guardian_id: int) -> datetime | None:
    return conn.execute(
        "SELECT min(opened_at) AS at FROM notification_deliveries"
        " WHERE subject_type = 'alert' AND subject_id = %s AND recipient_id = %s",
        (alert_id, guardian_id),
    ).fetchone()["at"]


def _consents_to_evidence(conn, senior_id: int) -> bool:
    """어르신의 긴급 알림 동의(emergency_alert). 이 동의로는 근거 발화를 보여 줄지만 정함 (알림은 늘 감, DB README).
    한 번도 정하지 않았으면 false (공유 기본은 하지 않음)."""
    r = conn.execute(
        "SELECT granted FROM current_consents WHERE user_id = %s AND consent_type = 'emergency_alert'", (senior_id,)
    ).fetchone()
    return bool(r and r["granted"])


def guardian_detail(conn, guardian: User, alert_ref: str) -> dict:
    """G5 알림 상세. 아무것도 바꾸지 않음 (열어 본 기록은 guardian_opened).

    GET이 열어 본 기록까지 남기면 앱이 화면을 보여 주지 않은 채 미리 불러도 재알림이 취소됨. 그래서 앱이 화면이
    보이고 앱이 앞에 있을 때만 따로 부름 (#86에서 앱이 그렇게 함).
    """
    a = _linked_alert(conn, guardian, alert_ref)
    senior = conn.execute("SELECT phone, timezone FROM users WHERE id = %s", (a["user_id"],)).fetchone()
    tz = _tz_of(conn, a["user_id"])
    consent = _consents_to_evidence(conn, a["user_id"])
    return {
        "alert_id": to_ref("al", a["id"]),
        "senior_id": to_ref("u", a["user_id"]),
        "senior_name": _senior_name(conn, a["user_id"]),
        "type": a["type"],
        "severity": a["severity"],
        "requested_severity": a["requested_severity"],
        "reason": a["reason"],
        "category": None,  # 명세에 아직 없음 (#68). 앱은 null을 안전한 쪽으로 다룸
        "stage": None,
        "evidence": {"text": a["evidence_text"], "conversation_id": a["conversation_id"],
                     "message_id": a["message_id"]} if consent else None,
        "emergency_alert_consent": consent,
        "user_response": a["user_response"],
        "detected_at": _iso(a["detected_at"], tz),
        "responded_at": _iso(a["responded_at"], tz),
        "received_at": _iso(a["created_at"], tz),
        "opened_at": _iso(_opened_at(conn, a["id"], guardian.id), tz),
        "phone": senior["phone"] if senior else None,
        "deliveries": _deliveries(conn, a["id"], tz, recipient_id=guardian.id),
    }


def guardian_list(conn, guardian: User, senior_ref: str | None = None, limit: int = 50) -> dict:
    """G4 알림 기록·G1 진행 중 알림. 현재 연결 기간에 이 보호자가 받을 알림, 최근 것부터."""
    args: list = [guardian.id, guardian.id]
    where = ""
    if senior_ref is not None:
        sid = from_ref("u", senior_ref)
        if sid is None:
            return {"alerts": []}
        where = " AND a.user_id = %s"
        args.append(sid)
    rows = conn.execute(
        f"""
        SELECT a.id, a.user_id, a.type, a.severity, a.user_response, a.detected_at, a.created_at, u.timezone,
               (SELECT min(d.opened_at) FROM notification_deliveries d
                 WHERE d.subject_type = 'alert' AND d.subject_id = a.id AND d.recipient_id = %s) AS opened_at
          FROM alerts a
          JOIN guardian_links l ON l.senior_id = a.user_id AND l.guardian_id = %s AND {_ACTIVE_ALERT_LINK}
          JOIN users u ON u.id = a.user_id
         WHERE {_ALERT_RECIPIENT}{where}
         ORDER BY a.created_at DESC, a.id DESC
         LIMIT {int(limit)}
        """,
        args,
    ).fetchall()
    out = []
    for r in rows:
        tz = _tz_of(conn, r["user_id"])
        out.append({"alert_id": to_ref("al", r["id"]), "senior_id": to_ref("u", r["user_id"]), "type": r["type"],
                    "severity": r["severity"], "user_response": r["user_response"],
                    "detected_at": _iso(r["detected_at"], tz), "received_at": _iso(r["created_at"], tz),
                    "opened_at": _iso(r["opened_at"], tz)})
    return {"alerts": out}


def guardian_opened(conn, guardian: User, alert_ref: str, now: datetime) -> dict:
    """보호자가 G5에서 알림을 봄 (guardian.md "열어 본 기록").

    한 트랜잭션에서 (1) 그 보호자의 이 알림 줄을 잠그고 아직 안 보낸 줄(재알림, 미룬 알림·후속 푸시)을 취소하고
    (2) opened_at이 빈 줄에 지금 시각을 넣음. 다시 불러도 (1)을 다시 하고 처음 연 시각은 그대로.
    """
    a = _linked_alert(conn, guardian, alert_ref)
    conn.execute(
        "SELECT id FROM notification_deliveries WHERE subject_type = 'alert' AND subject_id = %s AND recipient_id = %s"
        " FOR UPDATE",
        (a["id"], guardian.id),
    )
    _cancel_unsent(conn, a["id"], kinds=("alert", "re_alert", "follow_up"), recipient_id=guardian.id)
    conn.execute(
        "UPDATE notification_deliveries SET opened_at = %s"
        " WHERE subject_type = 'alert' AND subject_id = %s AND recipient_id = %s AND opened_at IS NULL"
        "   AND status NOT IN ('queued', 'scheduled')",
        (now, a["id"], guardian.id),
    )
    tz = _tz_of(conn, a["user_id"])
    return {"alert_id": to_ref("al", a["id"]), "opened_at": _iso(_opened_at(conn, a["id"], guardian.id), tz)}


# ─── 기다리는 줄 보내기 (알림 스레드) ─────


_DUE = f"""
SELECT d.id, d.recipient_id, d.kind, d.priority, d.scheduled_at,
       a.id AS alert_id, a.user_id, a.type, a.severity, a.detected_at,
       EXISTS (SELECT 1 FROM guardian_links l
                WHERE l.senior_id = a.user_id AND l.guardian_id = d.recipient_id AND {_ACTIVE_ALERT_LINK}) AS linked
  FROM notification_deliveries d JOIN alerts a ON a.id = d.subject_id
 WHERE d.subject_type = 'alert' AND d.status = 'queued' AND d.scheduled_at <= %s AND NOT (d.id = ANY(%s::bigint[]))
 ORDER BY d.scheduled_at, d.id
 LIMIT 1
   FOR UPDATE OF d SKIP LOCKED
"""


def run_due(conn, sender: Sender, now: datetime, batch: int = 100) -> dict:
    """보낼 때가 된 긴급 알림 줄을 보냄 (notifier.py가 30초마다). 줄마다 트랜잭션.

    줄을 잠그고 상태를 다시 본 뒤(열어 봄과 겹치지 않게, guardian.md "순서와 동시성") `sent`로 커밋하고 나서 보냄.
    보내기가 실패하면 `failed`. 버리는 경우: 연결이 끊긴 보호자, 너무 늦음(STALE_AFTER), severity를 내렸는데 남은 재알림.
    """
    counts = {"sent": 0, "failed": 0, "dropped": 0}
    skip: list[int] = []
    for _ in range(batch):
        if conn.broken:
            break
        row = None
        try:
            with conn.transaction():
                row = conn.execute(_DUE, (now, skip)).fetchone()
                if row is None:
                    break
                skip.append(row["id"])
                why = _drop_reason(row, now)
                if why:
                    conn.execute("UPDATE notification_deliveries SET status = 'canceled', error_code = %s WHERE id = %s",
                                 (why, row["id"]))
                    counts["dropped"] += 1
                    continue
                conn.execute("UPDATE notification_deliveries SET status = 'sent', sent_at = %s WHERE id = %s",
                             (now, row["id"]))
                again = False
                if row["kind"] == "alert":
                    again = _sent_alerts(conn, row["alert_id"], row["recipient_id"], row["id"]) > 0
                elif row["kind"] == "re_alert":
                    again = _sent_alerts(conn, row["alert_id"], row["recipient_id"]) > 1
                alert = {"id": row["alert_id"], "user_id": row["user_id"], "type": row["type"],
                         "detected_at": row["detected_at"]}
                push = _build(conn, sender, alert, row["recipient_id"], row["kind"], row["priority"], again)
        except Exception as e:  # noqa: BLE001 - 한 줄의 오류가 다른 알림을 막지 않게
            log.error("긴급 알림 줄 준비 실패 (%s)", type(e).__name__)
            if row is not None and not isinstance(e, OperationalError) and _give_up(conn, row["id"]):
                counts["failed"] += 1
            continue
        result = _send(conn, sender, alert, row["recipient_id"], push)
        try:
            with conn.transaction():
                _finish(conn, row["id"], result, now)
                if result.ok and row["kind"] == "alert" and row["priority"] == "urgent":
                    _insert(conn, row["recipient_id"], row["alert_id"], "re_alert", "urgent", "queued",
                            scheduled_at=now + RE_ALERT_AFTER)
        except Exception as e:  # noqa: BLE001 - 보낸 뒤라 다시 보내지 않음
            log.error("긴급 알림 보낸 뒤 기록 실패: delivery=%s (%s)", row["id"], type(e).__name__)
        counts["sent" if result.ok else "failed"] += 1
    return counts


def _give_up(conn, delivery_id: int) -> bool:
    """준비하다 오류가 난 줄은 보내지 않았으니 `failed`로 (30초마다 같은 오류를 되풀이하지 않게, 할 일 쪽과 같음)."""
    try:
        with conn.transaction():
            updated = conn.execute("UPDATE notification_deliveries SET status = 'failed', error_code = 'PREPARE_ERROR'"
                                   " WHERE id = %s AND status = 'queued'", (delivery_id,))
        return updated.rowcount == 1
    except Exception as e:  # noqa: BLE001
        log.error("긴급 알림 실패 기록도 실패: delivery=%s (%s)", delivery_id, type(e).__name__)
        return False


def _drop_reason(row: dict, now: datetime) -> str | None:
    if not row["linked"]:
        return "UNLINKED"
    if row["kind"] == "re_alert" and row["severity"] != "high":
        return "SEVERITY_LOWERED"
    if now - row["scheduled_at"] > STALE_AFTER:
        return "STALE"
    return None
