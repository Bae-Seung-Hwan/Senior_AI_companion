"""사용자·공유 범위 조회(명세 7, #42) + 대화 사용량(명세 6, #58) + 어르신 앱 보호자 번호(#103) mock

A가 B의 실제 서버를 기다리지 않고 대화 호칭·공유 범위 안내(7)와 무료 등급 대화 제한(6)을 개발할 수 있게 하는
가짜 서버. docs/api-contracts.md 6·7번 (PR #67 초안) 형식을 따른다. 6번의 한도는 7번의 등급(plan)으로 정해지므로
한 서버에 같이 둔다. 데이터는 메모리에만 저장하고, 끄면 사라진다. 표준 라이브러리만 사용한다.

사용법:
    python tools/mocks/user_mock.py                   # http://127.0.0.1:8042
    python tools/mocks/user_mock.py --free-limit 2    # 무료 한도를 2회로 (한도 초과 흐름을 빨리 볼 때)
    python tools/mocks/user_mock.py --host 0.0.0.0    # 같은 와이파이의 실기기에서 접속할 때

엔드포인트:
    GET   /users/{user_id}               7. 사용자·공유 범위 조회
    GET   /usage/{user_id}/today         6-1. 대화 시작 전 확인
    POST  /usage/conversations           6-2. 대화 1회 기록
    GET   /senior/guardians?user_id=     어르신 앱: 보호자 목록 + 번호 (#103, 명세 7이 아닌 B 앱 API. 실제 B와 같은 모양)
    GET   /senior/sharing?user_id=       어르신 앱: 공유 범위 (#41, 실제 B와 같은 모양. share_*는 sharing과 같은 값)
    PATCH /senior/sharing                {user_id, sharing: {share_mood: true, emergency_alert: false, …}}
    POST  /senior/signup                 어르신 가입 (#39) {name, display_name, birth_year, region_code} → 201 + 프로필.
                                         mock은 토큰을 보지 않고 새 user_id("u_" + 8자리)를 만듦
    GET   /senior/profile?user_id=       내 프로필: 이름·호칭·생년·동네 (#39, 실제 B와 같은 모양)
    PUT   /senior/profile                {user_id, name, display_name, birth_year, region_code}. 네 칸을 통째로 바꿈
    GET   /regions?q=                    동네 찾기 (#39). mock은 아래 REGIONS 세 곳만 앎
    POST  /senior/guardian-invites       보호자 초대 코드 (#40) {user_id, relation} → 201 {code, expires_at, …}. 72시간, 한 번만
    DELETE /senior/guardians/{id}?user_id=  보호자 연결 끊기 (#40) → 남은 보호자 목록
    POST  /guardian/invites/accept       초대 수락 (#40) {code, name, display_name, phone} → 201. 새 보호자 계정을 만듦.
                                         user_id(보호자)를 주면 그 계정으로 수락 (실제 B dev와 같음)
    GET   /guardian/seniors?user_id=     보호자 앱 G1: 어르신 목록 + 호칭·번호 (#51, 실제 B와 같은 모양)
    PATCH /mock/users/{user_id}          사용자 정보 바꾸기 (mock 전용: plan, display_name, area_name, sharing,
                                         phone: {"phone": "+821012345678"} 또는 null)
    POST  /mock/usage/{user_id}/reset    오늘 횟수 비우기 (mock 전용)
    GET   /health                        살아 있는지 확인

테스트용 헤더 (mock 전용, 명세에는 없음):
    X-Mock-Fail: 500        5xx 응답을 강제로 돌려줌 → A의 재시도·"B 장애 시 대화 허용" 확인
    X-Mock-Delay: 3         응답을 3초 늦춤 → 6-1 시간 초과(2초) 처리 확인

테스트용 user_id (mock 전용):
    u_123           어르신, 무료, 호칭 "김영자 님", 지역 "서울 강남구", 보호자 u_789(딸), 일정·기분 공유 (명세 예시와 같음)
    u_456           어르신, premium (무제한), 지역 "부산 해운대구"
    u_no_guardian   어르신, 무료, 보호자 없음
    u_789           보호자 계정 (sharing은 null, preferences는 보호자 자신의 방해 금지 시간). 호칭 "지은 님",
                    번호는 처음엔 없음 (PATCH /mock/users/u_789 {"phone": …}로 넣음. 어르신 번호도 같음)
    u_unknown       404 USER_NOT_FOUND
    그 밖의 사용자    어르신, 무료, 호칭·지역 없음, 보호자 u_789, 공유 안 함

Windows에는 시간대 데이터(tzdata)가 없을 수 있어서, 그때 Asia/Seoul은 고정 +09:00으로 대신 쓴다 (tz() 참고).
"""

import copy
import re
import secrets
import threading
import uuid
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from _common import (
    KST,
    ApiError,
    MockHandler,
    invalid,
    parse_datetime,
    require_text,
    require_user,
    require_uuid,
    run,
)

PLANS = {"free", "basic", "premium"}
SECTIONS = ("schedule", "health", "mood")
# 번호는 앱 API(#103 보호자 번호, #51 어르신 번호)에만 나옴 (명세 7 응답에는 넣지 않음)
PATCHABLE = {"plan", "display_name", "area_name", "sharing", "phone"}
DEFAULT_FREE_LIMIT = 10  # 임시값 (#67 회의에서 정할 것)
GUARDIAN_ID = "u_789"
DEFAULT_TIMEZONE = "Asia/Seoul"
SEED_DECIDED_AT = "2026-11-20T19:05:00+09:00"
DEFAULT_TTS_SPEED = 1.0  # DB user_preferences.tts_speed 기본값
GUARDIAN_QUIET_HOURS = {"start": "22:00", "end": "07:00"}  # 보호자 기본값 (임시, 회의에서 정할 것)
# 동네 찾기용 행정동 (실제 B는 regions 표)
REGIONS = {"1168064000": "서울 강남구 역삼1동", "1168065000": "서울 강남구 역삼2동", "2635051000": "부산 해운대구 우1동"}
MAX_NAME_LENGTH = 20  # 실제 B와 같음
INVITE_TTL = timedelta(hours=72)  # 실제 B connect/invites.py와 같음
INVITE_ALPHABET = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"


def area_name(region_name):
    """실제 B profile.area_name과 같음: 마지막 행정동을 뗀 시·구."""
    parts = region_name.split()
    return " ".join(parts[:-1] if len(parts) >= 2 else parts)


def seed_profiles():
    return {"u_123": {"name": "김영자", "birth_year": 1948, "region_code": "1168064000"},
            "u_456": {"name": "박정호", "birth_year": 1952, "region_code": "2635051000"}}


def tz(name):
    """시간대. Windows에 tzdata가 없으면 ZoneInfo가 실패하므로 Asia/Seoul은 고정 KST로 대신 쓴다.

    한국은 서머타임이 없어서 고정 +09:00이어도 결과가 같다. 다른 시간대는 그대로 오류를 낸다.
    """
    try:
        return ZoneInfo(name)
    except ZoneInfoNotFoundError:
        if name == DEFAULT_TIMEZONE:
            return KST
        raise


def _sharing(granted=(), decided_at=SEED_DECIDED_AT):
    return {n: {"granted": n in granted, "decided_at": decided_at if n in granted else None} for n in SECTIONS}


def _senior(user_id, **over):
    user = {
        "user_id": user_id,
        "role": "senior",
        "display_name": None,
        "timezone": DEFAULT_TIMEZONE,
        "area_name": None,  # 날씨용 시·구 (예: "서울 강남구"). 행정동은 넣지 않음. null이면 지역 미설정
        "plan": "free",
        "guardians": [{"guardian_id": GUARDIAN_ID, "relation": "딸", "linked_at": "2026-11-20T19:02:00+09:00"}],
        "sharing": _sharing(),
        "preferences": {
            "time_hints": {"morning": "08:00", "noon": "12:00", "evening": "18:00", "bedtime": "21:00"},
            "quiet_hours": {"start": "22:00", "end": "07:00"},
            "report_send_time": "21:00",
            "tts_speed": DEFAULT_TTS_SPEED,
        },
        "updated_at": "2026-11-20T19:05:00+09:00",
    }
    user.update(over)
    return user


def seed_users():
    return {
        "u_123": _senior("u_123", display_name="김영자 님", area_name="서울 강남구",
                         sharing={**_sharing(("schedule",)),
                                  "health": {"granted": False, "decided_at": SEED_DECIDED_AT},
                                  "mood": {"granted": True, "decided_at": "2026-11-21T09:30:00+09:00"}},
                         updated_at="2026-11-21T09:30:00+09:00"),
        "u_456": _senior("u_456", display_name="박정호 님", area_name="부산 해운대구", plan="premium"),
        "u_no_guardian": _senior("u_no_guardian", guardians=[]),
        GUARDIAN_ID: {
            "user_id": GUARDIAN_ID, "role": "guardian", "display_name": "지은 님", "timezone": DEFAULT_TIMEZONE,
            "area_name": None, "plan": "free", "guardians": [], "sharing": None,
            # 보호자 자신의 설정. 어르신 quiet_hours(할 일 알림)와 달리 하루 요약·medium 알림을 아침까지 미루는 기준
            "preferences": {"quiet_hours": dict(GUARDIAN_QUIET_HOURS)},
            "updated_at": "2026-11-20T19:02:00+09:00",
        },
    }


class Store:
    def __init__(self, clock=lambda: datetime.now(KST), free_limit=DEFAULT_FREE_LIMIT):
        self.clock = clock
        self.free_limit = free_limit
        self.lock = threading.Lock()
        self.users = seed_users()
        self.conversations = {}  # request_id → {"user_id", "date", "response"}
        self.emergency_alerts = {}
        self.phones = {}  # user_id → 번호 (E.164). 명세 7 응답에는 넣지 않고 /senior/guardians·/guardian/seniors에만
        self.profiles = seed_profiles()  # user_id → 실명·생년·동네. 호칭은 users의 display_name
        self.invites = {}  # 초대 코드 → {"senior_id", "relation", "expires_at", "used"}

    # --- 7. 사용자 ---

    def _user(self, user_id):
        require_user(user_id)
        if user_id not in self.users:
            self.users[user_id] = _senior(user_id)
        return self.users[user_id]

    def get_user(self, user_id):
        with self.lock:
            return 200, copy.deepcopy(self._user(user_id))

    def patch_user(self, user_id, body):
        """mock 전용: plan, display_name, area_name, sharing({schedule: true, …}), phone만 바꾼다."""
        with self.lock:
            user = self._user(user_id)
            if not isinstance(body, dict) or not body or set(body) - PATCHABLE:
                raise invalid("plan / display_name / area_name / sharing / phone 만 바꿀 수 있습니다")
            phone = body.get("phone")
            # E.164: + 뒤 0이 아닌 숫자로 시작하는 ASCII 숫자 8~15자리 (isdigit은 아랍 숫자 등도 통과시킴)
            if phone is not None and (not isinstance(phone, str) or not re.fullmatch(r"\+[1-9][0-9]{7,14}", phone)):
                raise invalid("phone은 E.164 형식이어야 합니다 (예: +821012345678)")
            if "plan" in body and body["plan"] not in PLANS:
                raise invalid("plan은 free / basic / premium 중 하나여야 합니다")
            for field in ("display_name", "area_name"):
                if field in body and body[field] is not None:
                    require_text(body[field], field)
            sharing = body.get("sharing")
            if sharing is not None:
                if user["role"] != "senior":
                    raise invalid("보호자 계정에는 공유 범위가 없습니다")
                if not isinstance(sharing, dict) or any(k not in SECTIONS or not isinstance(v, bool)
                                                        for k, v in sharing.items()):
                    raise invalid("sharing은 schedule / health / mood 를 true·false로 보내세요")
            now = self.clock().isoformat()
            if "plan" in body:
                user["plan"] = body["plan"]
            for field in ("display_name", "area_name"):
                if field in body:
                    user[field] = body[field]
            for name, granted in (sharing or {}).items():
                user["sharing"][name] = {"granted": granted, "decided_at": now}
            if "phone" in body:
                self.phones[user_id] = phone
            user["updated_at"] = now
            return 200, copy.deepcopy(user)

    # --- 어르신 앱: 보호자 번호 (#103) ---

    def senior_guardians(self, user_id):
        """실제 B GET /senior/guardians와 같은 모양. 명세 7 guardians와 같은 사람·같은 순서에 호칭·번호를 더함."""
        with self.lock:
            return 200, self._guardians_view(self._senior_only(user_id, "어르신 계정만 보호자 목록을 볼 수 있습니다"))

    def _guardians_view(self, user):
        out = []
        for g in user["guardians"]:
            guardian = self.users.get(g["guardian_id"], {})
            # 빈 글자는 B처럼 null로 (#104 A 리뷰)
            out.append({"guardian_id": g["guardian_id"], "relation": g["relation"] or None,
                        "display_name": guardian.get("display_name") or None,
                        "phone": self.phones.get(g["guardian_id"])})
        return {"guardians": out}

    # --- 보호자 초대·연결 (#40). 실제 B connect/invites.py와 같은 규칙 ---

    def create_invite(self, body):
        body = body if isinstance(body, dict) else {}
        with self.lock:
            user = self._senior_only(body.get("user_id"), "어르신 계정만 보호자를 초대할 수 있습니다")
            relation = body.get("relation")
            if relation is not None and not isinstance(relation, str):
                raise invalid("relation은 글자여야 합니다")
            relation = (relation or "").strip() or None
            if relation and len(relation) > MAX_NAME_LENGTH:
                raise invalid(f"relation은 {MAX_NAME_LENGTH}자 이하여야 합니다")
            code = "".join(secrets.choice(INVITE_ALPHABET) for _ in range(8))
            expires_at = self.clock() + INVITE_TTL
            self.invites[code] = {"senior_id": user["user_id"], "relation": relation, "expires_at": expires_at,
                                  "used": False}
            return 201, {"invite_id": f"gi_{len(self.invites)}", "code": code, "relation": relation,
                         "expires_at": expires_at.isoformat()}

    def accept_invite(self, body):
        body = body if isinstance(body, dict) else {}
        with self.lock:
            code = body.get("code")
            code = re.sub(r"[\s-]", "", code).upper() if isinstance(code, str) else ""
            if not code:
                raise invalid("code가 필요합니다")
            invite = self.invites.get(code)
            if invite is None:
                raise ApiError(404, "INVITE_NOT_FOUND", "없는 초대 코드입니다")
            if invite["used"]:
                raise ApiError(409, "INVITE_USED", "이미 쓴 초대 코드입니다. 어르신께 새 코드를 받아 주세요")
            if invite["expires_at"] <= self.clock():
                raise ApiError(410, "INVITE_EXPIRED", "기간이 지난 초대 코드입니다. 어르신께 새 코드를 받아 주세요")
            senior = self.users[invite["senior_id"]]
            now = self.clock().isoformat()
            if body.get("user_id") is not None:
                guardian = self._user(body["user_id"])
                if guardian["role"] != "guardian":
                    raise ApiError(403, "NOT_GUARDIAN", "어르신 계정으로는 보호자 초대를 받을 수 없습니다")
                if any(g["guardian_id"] == guardian["user_id"] for g in senior["guardians"]):
                    raise ApiError(409, "ALREADY_LINKED", "이미 연결된 어르신입니다")
            else:
                f = self._profile_fields({"name": body.get("name"), "display_name": body.get("display_name")})
                phone = body.get("phone")
                if phone is not None and not isinstance(phone, str):
                    raise invalid("phone은 글자여야 합니다")
                phone = re.sub(r"[\s()-]", "", phone or "")
                if re.fullmatch(r"0[0-9]{8,10}", phone):
                    phone = "+82" + phone[1:]
                if phone and not re.fullmatch(r"\+[1-9][0-9]{7,14}", phone):
                    raise invalid("phone은 휴대폰 번호여야 합니다 (예: 010-1234-5678)")
                gid = f"u_{secrets.token_hex(4)}"
                # mock에는 보호자 실명 칸이 없어서 호칭이 없으면 B 규칙대로 이름 + " 님"을 호칭에 넣음
                guardian = self.users[gid] = {**copy.deepcopy(self.users[GUARDIAN_ID]), "user_id": gid,
                                              "display_name": f["display_name"] or f"{f['name']} 님", "updated_at": now}
                self.phones[gid] = phone or None
            senior["guardians"].append({"guardian_id": guardian["user_id"], "relation": invite["relation"],
                                        "linked_at": now})
            invite["used"] = True
            return 201, {"guardian_id": guardian["user_id"], "senior_id": senior["user_id"],
                         "senior_name": senior["display_name"] or "어르신", "relation": invite["relation"],
                         "linked_at": now}

    def disconnect_guardian(self, user_id, guardian_id):
        with self.lock:
            user = self._senior_only(user_id, "어르신 계정만 보호자 연결을 끊을 수 있습니다")
            left = [g for g in user["guardians"] if g["guardian_id"] != guardian_id]
            if len(left) == len(user["guardians"]):
                raise ApiError(404, "NOT_FOUND", "연결된 보호자가 아닙니다")
            user["guardians"] = left
            return 200, self._guardians_view(user)

    # --- 어르신 앱: 가입·프로필 (#39) ---

    def _profile_fields(self, body):
        """실제 B senior_profile._fields와 같은 검사."""
        if not isinstance(body, dict):
            raise invalid("요청 본문은 JSON 객체여야 합니다")
        out = {}
        for field in ("name", "display_name"):
            value = body.get(field)
            if value is not None and not isinstance(value, str):
                raise invalid(f"{field}는 글자여야 합니다")
            value = (value or "").strip() or None
            if value is None and field == "name":
                raise invalid("name가 필요합니다")
            default_call = field == "display_name" and value == f"{out['name']} 님"
            if value is not None and len(value) > MAX_NAME_LENGTH and not default_call:
                raise invalid(f"{field}는 {MAX_NAME_LENGTH}자 이하여야 합니다")
            out[field] = value
        year = body.get("birth_year")
        if year is not None and (type(year) is not int or not 1900 <= year <= self.clock().year):
            raise invalid(f"birth_year는 1900~{self.clock().year} 사이의 숫자여야 합니다")
        code = body.get("region_code")
        if code is not None and code not in REGIONS:
            raise invalid("없는 동네입니다. /regions에서 고른 region_code를 보내 주세요")
        return {**out, "birth_year": year, "region_code": code}

    def _profile_view(self, user):
        p = self.profiles.get(user["user_id"], {"name": "어르신", "birth_year": None, "region_code": None})
        return {"user_id": user["user_id"], "name": p["name"], "display_name": user["display_name"],
                "birth_year": p["birth_year"], "region_code": p["region_code"],
                "region_name": REGIONS.get(p["region_code"])}

    def _save_profile(self, user, f):
        self.profiles[user["user_id"]] = {k: f[k] for k in ("name", "birth_year", "region_code")}
        user["display_name"] = f["display_name"]
        user["area_name"] = area_name(REGIONS[f["region_code"]]) if f["region_code"] else None
        user["updated_at"] = self.clock().isoformat()

    def signup(self, body):
        with self.lock:
            f = self._profile_fields(body)
            user_id = f"u_{uuid.uuid4().hex[:8]}"
            user = self.users[user_id] = _senior(user_id, guardians=[])
            self._save_profile(user, f)
            return 201, self._profile_view(user)

    def senior_profile(self, user_id):
        with self.lock:
            return 200, self._profile_view(self._senior_only(user_id, "어르신 계정만 프로필을 볼 수 있습니다"))

    def set_senior_profile(self, body):
        with self.lock:
            user_id = body.get("user_id") if isinstance(body, dict) else None
            user = self._senior_only(user_id, "어르신 계정만 프로필을 바꿀 수 있습니다")
            self._save_profile(user, self._profile_fields(body))
            return 200, self._profile_view(user)

    def regions(self, q):
        q = (q or "").strip()
        if not 1 <= len(q) <= 20:
            raise invalid("q는 1~20자여야 합니다")
        return 200, {"regions": [{"code": c, "name": n} for c, n in sorted(REGIONS.items(), key=lambda r: r[1])
                                 if q in n]}

    # --- 어르신 앱: 공유 범위 (#41) ---

    def _senior_only(self, user_id, message="어르신 계정만 공유 범위를 바꿀 수 있습니다"):
        user = self._user(user_id)
        if user["role"] != "senior":
            raise ApiError(403, "NOT_SENIOR", message)
        return user

    def _sharing_view(self, user):
        off = {"granted": False, "decided_at": None}
        out = {f"share_{n}": dict(user["sharing"].get(n, off)) for n in SECTIONS}
        out["emergency_alert"] = dict(self.emergency_alerts.get(user["user_id"], off))
        return {"sharing": out}

    def senior_sharing(self, user_id):
        with self.lock:
            return 200, self._sharing_view(self._senior_only(user_id))

    def set_senior_sharing(self, body):
        """실제 B PATCH /senior/sharing과 같은 규칙: 모르는 항목·bool 아닌 값은 400, 같은 값이면 decided_at 그대로."""
        body = body if isinstance(body, dict) else {}
        with self.lock:
            user = self._senior_only(body.get("user_id"))
            changes = body.get("sharing")
            items = {f"share_{n}" for n in SECTIONS} | {"emergency_alert"}
            if not isinstance(changes, dict) or not changes or any(
                    k not in items or not isinstance(v, bool) for k, v in changes.items()):
                raise invalid("sharing에 바꿀 항목을 {항목: true/false}로 보내 주세요")
            now = self.clock().isoformat()
            view = self._sharing_view(user)["sharing"]
            for item, on in changes.items():
                if view[item]["granted"] == on:
                    continue
                if item == "emergency_alert":
                    self.emergency_alerts[user["user_id"]] = {"granted": on, "decided_at": now}
                else:
                    user["sharing"][item.removeprefix("share_")] = {"granted": on, "decided_at": now}
                user["updated_at"] = now
            return 200, self._sharing_view(user)

    # --- 보호자 앱 G1: 어르신 호칭·번호 (#51) ---

    def guardian_seniors(self, user_id):
        """실제 B GET /guardian/seniors와 같은 모양. 그 보호자와 연결된 어르신, 연결한 순서대로.

        mock에는 실명이 없어서 호칭이 없으면 "어르신" (B는 실명 + " 님"). 알림 mock의 senior_name과 같음.
        """
        with self.lock:
            user = self._user(user_id)
            if user["role"] != "guardian":
                raise ApiError(403, "NOT_GUARDIAN", "보호자 계정만 어르신 목록을 볼 수 있습니다")
            linked = sorted(
                ((g["linked_at"], u["user_id"]) for u in self.users.values() if u["role"] == "senior"
                 for g in u["guardians"] if g["guardian_id"] == user_id),
            )
            return 200, {"seniors": [
                {"senior_id": sid, "senior_name": self.users[sid]["display_name"] or "어르신",
                 "phone": self.phones.get(sid)}
                for _, sid in linked
            ]}

    # --- 6. 사용량 ---

    def _limit(self, user):
        return self.free_limit if user["plan"] == "free" else None  # basic·premium은 무제한

    def _usage(self, user, day):
        used = sum(1 for c in self.conversations.values() if c["user_id"] == user["user_id"] and c["date"] == day)
        limit = self._limit(user)
        resets_at = datetime.combine(day + timedelta(days=1), time(0, 0), tzinfo=tz(user["timezone"]))
        return {
            "user_id": user["user_id"],
            "date": day.isoformat(),
            "limit": limit,
            "used": used,
            "remaining": None if limit is None else max(limit - used, 0),
            "allowed": limit is None or used < limit,
            "resets_at": resets_at.isoformat(),
        }

    def today(self, user_id):
        with self.lock:
            user = self._user(user_id)
            day = self.clock().astimezone(tz(user["timezone"])).date()
            return 200, self._usage(user, day)

    def record(self, body):
        """6-2. 같은 request_id면 횟수를 늘리지 않고 그 날짜의 지금 횟수를 돌려준다 (B와 같음).
        다른 사용자로 같은 request_id를 보내면 400. 한도를 넘어도 거절하지 않는다."""
        with self.lock:
            rid = body.get("request_id") if isinstance(body, dict) else None
            if isinstance(rid, str) and rid in self.conversations:
                stored = self.conversations[rid]
                user = self._user(body.get("user_id"))
                if user["user_id"] != stored["user_id"]:
                    raise invalid("다른 사용자의 기록에 쓴 request_id입니다")
                return 200, self._usage(user, stored["date"])

            if not isinstance(body, dict):
                raise invalid("요청 본문은 JSON 객체여야 합니다")
            require_uuid(rid)
            user = self._user(body.get("user_id"))
            require_text(body.get("conversation_id"), "conversation_id")
            started_at = parse_datetime(body.get("started_at"), "started_at")
            now = self.clock()
            if not now - timedelta(hours=48) <= started_at <= now + timedelta(minutes=10):  # B와 같음
                raise invalid("started_at이 너무 옛날이거나 미래입니다 (48시간 전 ~ 10분 뒤)")

            day = started_at.astimezone(tz(user["timezone"])).date()  # 늦게 기록해도 대화한 날짜로
            self.conversations[rid] = {"user_id": user["user_id"], "date": day,
                                       "conversation_id": body["conversation_id"]}
            return 201, self._usage(user, day)

    def reset(self, user_id):
        """mock 전용: 오늘 기록을 지운다."""
        with self.lock:
            user = self._user(user_id)
            day = self.clock().astimezone(tz(user["timezone"])).date()
            self.conversations = {k: v for k, v in self.conversations.items()
                                  if not (v["user_id"] == user_id and v["date"] == day)}
            return 200, self._usage(user, day)


def make_handler(store):
    class Handler(MockHandler):
        log_name = "user-mock"
        allowed_methods = ("GET", "POST", "PATCH", "PUT", "DELETE")

        def route(self, method, path, query, body):
            parts = path.strip("/").split("/")
            if method == "GET" and len(parts) == 2 and parts[0] == "users":
                return store.get_user(parts[1])
            if method == "GET" and len(parts) == 3 and parts[0] == "usage" and parts[2] == "today":
                return store.today(parts[1])
            if method == "POST" and path == "/usage/conversations":
                return store.record(body)
            if method == "GET" and path == "/senior/guardians":
                return store.senior_guardians(query.get("user_id", [None])[0])
            if method == "GET" and path == "/senior/sharing":
                return store.senior_sharing(query.get("user_id", [None])[0])
            if method == "PATCH" and path == "/senior/sharing":
                return store.set_senior_sharing(body)
            if method == "POST" and path == "/senior/signup":
                return store.signup(body)
            if method == "GET" and path == "/senior/profile":
                return store.senior_profile(query.get("user_id", [None])[0])
            if method == "PUT" and path == "/senior/profile":
                return store.set_senior_profile(body)
            if method == "GET" and path == "/regions":
                return store.regions(query.get("q", [None])[0])
            if method == "POST" and path == "/senior/guardian-invites":
                return store.create_invite(body)
            if method == "DELETE" and len(parts) == 3 and parts[:2] == ["senior", "guardians"]:
                return store.disconnect_guardian(query.get("user_id", [None])[0], parts[2])
            if method == "POST" and path == "/guardian/invites/accept":
                return store.accept_invite(body)
            if method == "GET" and path == "/guardian/seniors":
                return store.guardian_seniors(query.get("user_id", [None])[0])
            if method == "PATCH" and len(parts) == 3 and parts[:2] == ["mock", "users"]:
                return store.patch_user(parts[2], body)
            if method == "POST" and len(parts) == 4 and parts[:2] == ["mock", "usage"] and parts[3] == "reset":
                return store.reset(parts[2])
            return super().route(method, path, query, body)

    return Handler


def add_arguments(ap):
    ap.add_argument("--free-limit", type=int, default=DEFAULT_FREE_LIMIT,
                    help=f"무료 등급 하루 대화 한도 (기본 {DEFAULT_FREE_LIMIT}, 임시값)")


def main():
    run(None, "사용자·공유 범위(명세 7) + 대화 사용량(명세 6) mock", 8042, "사용자·사용량 mock",
        add_arguments=add_arguments,
        handler_factory=lambda args: make_handler(Store(free_limit=args.free_limit)))


if __name__ == "__main__":
    main()
