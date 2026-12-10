"""긴급 알림 수신 API mock (명세 4, #49)

A가 B의 실제 서버를 기다리지 않고 "사기·응급 감지 → 보호자 알림" 흐름을 개발할 수 있게 하는 가짜 서버.
docs/api-contracts.md 4번과 공통 규칙 "보호자 발송 기록" (PR #37 초안, 557c732) 형식을 따른다.
MVP는 앱 푸시만 쓴다. 실제로 푸시를 보내지는 않고, 보냈다고 가정한 결과(deliveries)만 돌려준다.
데이터는 메모리에만 저장하고, 끄면 사라진다.
표준 라이브러리만 사용하므로 설치할 것이 없다.

사용법:
    python tools/mocks/alert_mock.py                 # http://127.0.0.1:8049
    python tools/mocks/alert_mock.py --port 9000
    python tools/mocks/alert_mock.py --host 0.0.0.0  # 같은 와이파이의 실기기에서 접속할 때

엔드포인트:
    POST  /alerts               4-1. 감지 즉시 긴급 알림 (보통 user_response: "pending")
    PATCH /alerts/{alert_id}    4-2. 어르신의 선택 전달 → severity 조정, 필요하면 추가 발송
    POST  /alerts/{alert_id}/opened
                                보호자가 알림을 열어 봄 (mock 전용) → 아직 안 보낸 줄 모두 취소, 처음 연 시각 기록
    GET   /alerts?user_id=…     받은 알림 보기 (mock 전용, 확인용)
    GET   /alerts/{alert_id}    알림 하나 (mock 전용, 확인용)
    GET   /health               살아 있는지 확인

보호자 앱 API (실제 B 서버 server-b와 같은 경로·모양. 앱 G1·G4·G5는 이것만 씀):
    GET   /guardian/alerts?user_id=보호자                      연결된 어르신들의 알림, 최근 것부터 (G1)
    GET   /guardian/seniors/{senior_id}/alerts?user_id=보호자  한 어르신의 알림 (G1 배너·G4)
    GET   /guardian/alerts/{alert_id}?user_id=보호자           알림 상세 (G5). 아무것도 바꾸지 않음
    POST  /guardian/alerts/{alert_id}/opened  {"user_id"}     보호자가 G5를 봄 → 안 보낸 줄 취소, 처음 연 시각
    mock의 보호자는 u_789 하나 (그 밖의 user_id는 403 NOT_GUARDIAN). u_no_guardian 말고 모든 어르신과 연결돼 있음.
    긴급 알림 동의(emergency_alert)를 모르므로 B의 기본값처럼 emergency_alert_consent: false, evidence: null,
    어르신 번호도 모르므로 phone: null

테스트용 헤더 (mock 전용, 명세에는 없음):
    X-Mock-Fail: 500        5xx 응답을 강제로 돌려줌 → A의 재시도 정책 확인
    X-Mock-Delay: 3         응답을 3초 늦춤 → 시간 초과 처리 확인

테스트용 user_id (mock 전용):
    u_unknown               404 USER_NOT_FOUND
    u_no_guardian           보호자가 없음 → deliveries: []
    u_push_fail             푸시 발송이 모두 실패함 → kind: "alert"가 전부 failed (A가 119 직접 전화 안내)
"""

import copy
import threading
from datetime import datetime, timedelta

from _common import (
    KST,
    ApiError,
    MockHandler,
    invalid,
    not_found,
    parse_datetime,
    require_text,
    require_user,
    require_uuid,
    run,
)

TYPES = {"fraud", "emergency"}
SEVERITIES = {"high", "medium"}
# pending을 뺀 최종 선택
FINAL_RESPONSES = {
    "call_119_requested",
    "guardian_call_requested",
    "guardian_check_requested",
    "helpline_requested",  # 109 상담 전화 (#109)
    "dismissed",
    "no_response",
}
USER_RESPONSES = FINAL_RESPONSES | {"pending"}
# 4-1 선택 필드 (A 제안, #68 안건. 아직 명세에 없음). 유형마다 쓸 수 있는 stage
STAGES = {
    "fraud": {"received", "about_to_act", "already_acted"},
    "emergency": {"acute", "mild", "recent"},
}

# 보호자 상세의 senior_name (user_mock·B 시연 시드와 같은 호칭)
SENIOR_NAMES = {"u_123": "김영자 님"}
# 이 user_id로 보내면 보호자가 없는 것으로 보고 deliveries: [] 응답
NO_GUARDIAN_USER_ID = "u_no_guardian"
# 이 user_id로 보내면 푸시 발송이 모두 실패한 것으로 본다
PUSH_FAIL_USER_ID = "u_push_fail"
# 그 밖의 사용자는 보호자 한 명(u_789)이 연결되어 있다고 가정한다
DEFAULT_GUARDIAN_ID = "u_789"
# high 알림을 보호자가 열어 보지 않았을 때 재알림까지 걸리는 시간
RE_ALERT_AFTER = timedelta(minutes=5)


def adjusted_severity(alert_type, severity, user_response):
    """명세 4 severity 규칙 (B가 적용).

    - 사기 + dismissed → medium으로 낮춤
    - 응급 + dismissed → 그대로 (안전 우선)
    - 응급 + no_response → high로 올림
    - 그 밖에는 그대로
    """
    if alert_type == "fraud" and user_response == "dismissed":
        return "medium"
    if alert_type == "emergency" and user_response == "no_response":
        return "high"
    return severity


def validate_post(body):
    if not isinstance(body, dict):
        raise invalid("요청 본문은 JSON 객체여야 합니다")
    require_uuid(body.get("request_id"))
    require_user(body.get("user_id"))
    if body.get("type") not in TYPES:
        raise invalid("type은 fraud / emergency 중 하나여야 합니다")
    if body.get("severity") not in SEVERITIES:
        raise invalid("severity는 high / medium 중 하나여야 합니다")
    require_text(body.get("reason"), "reason")
    evidence = body.get("evidence")
    if not isinstance(evidence, dict):
        raise invalid("evidence가 필요합니다")
    require_text(evidence.get("text"), "evidence.text")
    if body.get("user_response") not in USER_RESPONSES:
        raise invalid("user_response는 " + " / ".join(sorted(USER_RESPONSES)) + " 중 하나여야 합니다")
    parse_datetime(body.get("detected_at"), "detected_at")
    # 선택 필드: 없으면 null로 저장. 보호자 앱은 category가 없는 응급을 self_harm일 수 있다고 보고 다룬다
    if body.get("category") is not None:
        require_text(body["category"], "category")
    stage = body.get("stage")
    if stage is not None and (not isinstance(stage, str) or stage not in STAGES[body["type"]]):
        raise invalid(f"{body['type']}의 stage는 " + " / ".join(sorted(STAGES[body["type"]])) + " 중 하나여야 합니다")


def validate_patch(body):
    if not isinstance(body, dict):
        raise invalid("요청 본문은 JSON 객체여야 합니다")
    require_uuid(body.get("request_id"))
    if body.get("user_response") not in FINAL_RESPONSES:
        raise invalid("user_response는 " + " / ".join(sorted(FINAL_RESPONSES)) + " 중 하나여야 합니다 (pending 불가)")
    parse_datetime(body.get("responded_at"), "responded_at")


class Store:
    """메모리 저장소. 같은 request_id는 처음 응답을 그대로 돌려준다 (중복 발송하지 않음)."""

    def __init__(self, clock=lambda: datetime.now(KST)):
        self.clock = clock
        self.lock = threading.Lock()
        self.post_results = {}   # request_id → 응답
        self.patch_results = {}  # request_id → (alert_id, 응답)
        self.alerts = {}         # alert_id → 알림 (등록 순서 유지)

    # --- 발송 (흉내) ---

    def _push(self, alert, kind, priority):
        """푸시 한 건을 deliveries에 남긴다. 보호자가 없으면 아무것도 하지 않는다."""
        if alert["user_id"] == NO_GUARDIAN_USER_ID:
            return
        failed = alert["user_id"] == PUSH_FAIL_USER_ID
        alert["deliveries"].append({
            "guardian_id": DEFAULT_GUARDIAN_ID,
            "channel": "push",
            "kind": kind,
            "priority": priority,
            "status": "failed" if failed else "sent",
            "scheduled_at": None,
        })
        if kind == "alert" and priority == "urgent" and not failed:
            # 5분 안에 열어 보지 않으면 한 번 더 보냄 (high만). 보내기 전이라 queued
            alert["deliveries"].append({
                "guardian_id": DEFAULT_GUARDIAN_ID,
                "channel": "push",
                "kind": "re_alert",
                "priority": "urgent",
                "status": "queued",
                "scheduled_at": (self.clock() + RE_ALERT_AFTER).isoformat(),
            })

    def _send_alert(self, alert):
        """긴급 알림 푸시. high는 긴급 채널 + 재알림, medium은 일반 알림만."""
        self._push(alert, "alert", "urgent" if alert["severity"] == "high" else "normal")

    @staticmethod
    def _cancel_unsent(alert, kinds):
        """아직 보내지 않은(queued·scheduled) 줄 중 kinds만 취소한다. 이미 보낸(sent) 푸시는 취소하지 않는다."""
        for d in alert["deliveries"]:
            if d["kind"] in kinds and d["status"] in ("queued", "scheduled"):
                d["status"] = "canceled"

    def _cancel_re_alerts(self, alert):
        self._cancel_unsent(alert, {"re_alert"})

    def _apply_severity(self, alert, severity):
        """severity를 바꾸고 발송을 맞춘다."""
        before, alert["severity"] = alert["severity"], severity
        if before == "medium" and severity == "high":
            # 올릴 때: 아직 안 보낸 처음 알림(방해 금지로 queued)은 취소하고, 긴급 푸시를 다시 보내고 재알림을 건다.
            # "대답이 없으셔서 다시 알려 드려요."는 보호자에게 이미 보낸(sent) 처음 알림이 있을 때만 붙인다 (명세 4)
            self._cancel_unsent(alert, {"alert"})
            self._send_alert(alert)
        elif before == "high" and severity == "medium":
            self._cancel_re_alerts(alert)  # 낮출 때: 아직 안 보낸 재알림만 취소

    @staticmethod
    def _response(alert):
        return copy.deepcopy({k: alert[k] for k in ("alert_id", "severity", "deliveries")})

    # --- API ---

    def create(self, body):
        """POST /alerts. (HTTP 상태, 응답 본문)을 돌려준다."""
        with self.lock:
            rid = body.get("request_id") if isinstance(body, dict) else None
            if isinstance(rid, str) and rid in self.post_results:
                return 202, self.post_results[rid]

            validate_post(body)
            alert = {
                "alert_id": f"al_{len(self.alerts) + 1:03d}",
                "user_id": body["user_id"],
                "type": body["type"],
                "category": body.get("category"),
                "stage": body.get("stage"),
                "reason": body["reason"],
                "evidence": copy.deepcopy(body["evidence"]),
                "detected_at": body["detected_at"],
                "requested_severity": body["severity"],
                "severity": body["severity"],
                "user_response": body["user_response"],
                "deliveries": [],
                "received_at": self.clock().isoformat(),
                "responded_at": None,
                "opened_at": None,  # mock 전용: 보호자가 앱에서 처음 연 시각 (DB notification_deliveries.opened_at)
            }
            # 처음부터 최종 선택을 알고 보냈으면 규칙을 먼저 적용 (이때는 4-2를 보내지 않음)
            if body["user_response"] != "pending":
                alert["responded_at"] = body["detected_at"]
                alert["severity"] = adjusted_severity(alert["type"], alert["severity"], body["user_response"])
            # 바로 발송: high는 긴급 채널 + 재알림, medium은 일반 알림
            self._send_alert(alert)

            self.alerts[alert["alert_id"]] = alert
            resp = self._response(alert)
            self.post_results[rid] = resp
            return 202, resp

    def respond(self, alert_id, body):
        """PATCH /alerts/{alert_id}. (HTTP 상태, 응답 본문)을 돌려준다."""
        with self.lock:
            alert = self.alerts.get(alert_id)
            if alert is None:
                raise not_found("없는 alert_id입니다")
            rid = body.get("request_id") if isinstance(body, dict) else None
            if isinstance(rid, str) and rid in self.patch_results:
                done_alert_id, resp = self.patch_results[rid]
                if done_alert_id != alert_id:
                    # 다른 알림에 쓴 request_id를 재사용하면 A의 재시도 버그일 가능성이 커서 거절한다
                    raise invalid(f"request_id가 이미 다른 알림({done_alert_id})에 쓰였습니다")
                return 200, resp

            validate_patch(body)
            if alert["user_response"] != "pending":
                raise ApiError(409, "ALREADY_RESPONDED", "이미 최종 선택이 기록된 알림입니다")

            choice = body["user_response"]
            alert["user_response"] = choice
            alert["responded_at"] = body["responded_at"]
            self._apply_severity(alert, adjusted_severity(alert["type"], alert["severity"], choice))
            if choice == "dismissed":
                self._push(alert, "follow_up", "normal")  # 명세 4: 응급 "괜찮다고 하셨어요", 사기 "확인은 필요 없다고 하셨어요"

            resp = self._response(alert)
            self.patch_results[rid] = (alert_id, resp)
            return 200, resp

    def open(self, alert_id):
        """POST /alerts/{alert_id}/opened (mock 전용). 보호자가 앱에서 알림을 열어 봄.

        명세 공통 규칙 "열어 본 기록"대로 (1) 이 알림의 아직 안 보낸 줄(alert·re_alert·follow_up)을 모두 취소하고
        (2) 처음 연 시각을 남긴다. 다시 열면 (1)만 다시 한다 (그 사이 생긴 안 보낸 줄도 이미 G5에서 봤으므로).
        """
        with self.lock:
            alert = self.alerts.get(alert_id)
            if alert is None:
                raise not_found("없는 alert_id입니다")
            self._mark_opened(alert)
            return 200, {**self._response(alert), "opened_at": alert["opened_at"]}

    def _mark_opened(self, alert):
        """open()·guardian_opened()가 같이 씀. self.lock을 잡은 채로 부름."""
        self._cancel_unsent(alert, {"alert", "re_alert", "follow_up"})
        if alert["opened_at"] is None:
            alert["opened_at"] = self.clock().isoformat()

    def get(self, alert_id):
        """GET /alerts/{alert_id} (mock 전용). 보호자 앱 G5 화면이 그리는 알림 하나.

        실제 B 앱 API(GET /guardian/alerts/{id}, #76)는 어르신 번호 phone도 함께 준다.
        mock은 번호를 모르므로 늘 null (보호자 앱의 "번호가 없을 때" 안내를 볼 수 있음).
        열어 본 기록(재알림 취소)은 남기지 않는다. 그건 POST /alerts/{alert_id}/opened.
        """
        with self.lock:
            alert = self.alerts.get(alert_id)
            if alert is None:
                raise not_found("없는 alert_id입니다")
            return 200, {**copy.deepcopy(alert), "phone": None}

    def list(self, user_id=None):
        with self.lock:
            return [copy.deepcopy(a) for a in self.alerts.values() if user_id in (None, a["user_id"])]

    # --- 보호자 앱 API (실제 B server-b/connect/alerts.py guardian_*와 같은 모양) ---

    @staticmethod
    def _require_guardian(user_id):
        require_user(user_id)
        if user_id != DEFAULT_GUARDIAN_ID:
            raise ApiError(403, "NOT_GUARDIAN", "보호자 계정만 쓸 수 있습니다")

    def _linked_alert(self, alert_id):
        """연결된 어르신의 알림만 (B와 같이, 남의 알림이 있는지도 알려 주지 않음)."""
        alert = self.alerts.get(alert_id)
        if alert is None or alert["user_id"] == NO_GUARDIAN_USER_ID:
            raise not_found("없는 alert_id입니다")
        return alert

    @staticmethod
    def _guardian_row(a):
        return {"alert_id": a["alert_id"], "senior_id": a["user_id"], "type": a["type"], "severity": a["severity"],
                "user_response": a["user_response"], "detected_at": a["detected_at"],
                "received_at": a["received_at"], "opened_at": a["opened_at"]}

    def guardian_list(self, guardian_id, senior_id=None):
        """GET /guardian/alerts, /guardian/seniors/{senior_id}/alerts. 최근 것부터."""
        with self.lock:
            self._require_guardian(guardian_id)
            rows = [self._guardian_row(a) for a in reversed(list(self.alerts.values()))
                    if a["user_id"] != NO_GUARDIAN_USER_ID and senior_id in (None, a["user_id"])]
            return 200, {"alerts": rows}

    def guardian_detail(self, guardian_id, alert_id):
        """GET /guardian/alerts/{alert_id}. 아무것도 바꾸지 않음 (열어 본 기록은 guardian_opened)."""
        with self.lock:
            self._require_guardian(guardian_id)
            a = self._linked_alert(alert_id)
            return 200, copy.deepcopy({
                **self._guardian_row(a),
                # B와 같게: 호칭은 채우고(user_mock과 같은 시연 호칭, 모르는 사람은 B의 기본값),
                # category·stage는 명세에 아직 없어서 B가 늘 null로 줌 (#106 A 리뷰)
                "senior_name": SENIOR_NAMES.get(a["user_id"], "어르신"),
                "requested_severity": a["requested_severity"],
                "reason": a["reason"],
                "category": None,
                "stage": None,
                "evidence": None,  # B는 긴급 알림 동의가 있을 때만 줌. mock은 동의를 몰라서 B 기본값(동의 안 함)처럼
                "emergency_alert_consent": False,
                "responded_at": a["responded_at"],
                "phone": None,
                "deliveries": [d for d in a["deliveries"] if d["guardian_id"] == guardian_id],
            })

    def guardian_opened(self, guardian_id, alert_id):
        """POST /guardian/alerts/{alert_id}/opened. open()과 같은 일을 하고 B와 같은 모양으로 답함.
        확인과 기록을 한 번의 잠금 안에서 함 (B는 한 트랜잭션 + FOR UPDATE, #106 A 리뷰)."""
        with self.lock:
            self._require_guardian(guardian_id)
            alert = self._linked_alert(alert_id)
            self._mark_opened(alert)
            return 200, {"alert_id": alert["alert_id"], "opened_at": alert["opened_at"]}


def make_handler(store):
    class Handler(MockHandler):
        log_name = "alert-mock"
        allowed_methods = ("GET", "POST", "PATCH")

        def route(self, method, path, query, body):
            if path == "/alerts" and method == "POST":
                return store.create(body)
            if path == "/alerts" and method == "GET":
                user_id = query.get("user_id", [None])[0]
                return 200, {"alerts": store.list(user_id)}
            parts = path.strip("/").split("/")
            guardian = query.get("user_id", [None])[0]
            if parts[0] == "guardian":
                if method == "GET" and parts[1:] == ["alerts"]:
                    return store.guardian_list(guardian)
                if method == "GET" and len(parts) == 4 and parts[1] == "seniors" and parts[3] == "alerts":
                    return store.guardian_list(guardian, parts[2])
                if method == "GET" and len(parts) == 3 and parts[1] == "alerts":
                    return store.guardian_detail(guardian, parts[2])
                if method == "POST" and len(parts) == 4 and parts[1] == "alerts" and parts[3] == "opened":
                    return store.guardian_opened(body.get("user_id") if isinstance(body, dict) else None, parts[2])
            if method == "GET" and len(parts) == 2 and parts[0] == "alerts":
                return store.get(parts[1])
            if method == "PATCH" and len(parts) == 2 and parts[0] == "alerts":
                return store.respond(parts[1], body)
            if method == "POST" and len(parts) == 3 and parts[0] == "alerts" and parts[2] == "opened":
                return store.open(parts[1])
            return super().route(method, path, query, body)

    return Handler


def main():
    run(make_handler(Store()), "긴급 알림 수신 API mock (명세 4)", 8049, "긴급 알림 mock")


if __name__ == "__main__":
    main()
