"""사용자·사용량 mock 테스트.  실행: python -m unittest discover tools/mocks"""

import contextlib
import io
import json
import sys
import threading
import unittest
import urllib.error
import urllib.request
import uuid
from datetime import datetime, timedelta
from http.server import ThreadingHTTPServer
from unittest import mock
from zoneinfo import ZoneInfoNotFoundError

import _common
import user_mock
from _common import KST, ApiError, MockHandler, run
from user_mock import Store, make_handler, tz

NOW = datetime(2026, 11, 24, 10, 0, tzinfo=KST)


def conv(user_id="u_123", started_at="2026-11-24T09:50:00+09:00", **over):
    body = {"request_id": str(uuid.uuid4()), "user_id": user_id,
            "conversation_id": f"c_{uuid.uuid4().hex[:6]}", "started_at": started_at}
    body.update(over)
    return body


def error_code(fn, *args):
    try:
        fn(*args)
    except ApiError as e:
        return e.status, e.code
    raise AssertionError("ApiError가 나야 합니다")


class UserTest(unittest.TestCase):
    def setUp(self):
        self.store = Store(clock=lambda: NOW)

    def test_명세_예시와_같은_사용자(self):
        status, user = self.store.get_user("u_123")
        self.assertEqual(status, 200)
        self.assertEqual(user["display_name"], "김영자 님")
        self.assertEqual(user["guardians"][0]["guardian_id"], "u_789")  # 보호자도 u_
        self.assertEqual({k: v["granted"] for k, v in user["sharing"].items()},
                         {"schedule": True, "health": False, "mood": True})
        self.assertEqual(user["preferences"]["time_hints"]["morning"], "08:00")

    def test_TTS_속도(self):
        _, user = self.store.get_user("u_123")
        self.assertEqual(user["preferences"]["tts_speed"], 1.0)  # 기본값, DB user_preferences.tts_speed
        self.assertEqual(self.store.get_user("u_new")[1]["preferences"]["tts_speed"], 1.0)

    def test_날씨용_지역은_시_구까지만(self):
        self.assertEqual(self.store.get_user("u_123")[1]["area_name"], "서울 강남구")
        self.assertIsNone(self.store.get_user("u_new")[1]["area_name"])  # 지역 미설정
        _, user = self.store.patch_user("u_123", {"area_name": None})
        self.assertIsNone(user["area_name"])
        _, user = self.store.patch_user("u_123", {"area_name": "대구 수성구"})
        self.assertEqual(user["area_name"], "대구 수성구")

    def test_개인정보는_넣지_않음(self):
        _, user = self.store.get_user("u_123")
        # 지역은 날씨용 area_name(시·구)만. 행정동·지역 코드는 넣지 않음
        for field in ("name", "phone", "birth_year", "region_code", "region_name", "dong"):
            self.assertNotIn(field, user)

    def test_처음_보는_사용자는_공유_안_함(self):
        _, user = self.store.get_user("u_new")
        self.assertEqual(user["role"], "senior")
        self.assertIsNone(user["display_name"])
        self.assertEqual(user["sharing"]["health"], {"granted": False, "decided_at": None})

    def test_보호자_계정(self):
        _, user = self.store.get_user("u_789")
        self.assertEqual((user["role"], user["guardians"], user["sharing"]), ("guardian", [], None))
        # 보호자 자신의 방해 금지 시간 (하루 요약·medium 알림을 미루는 기준). 어르신용 항목은 없음
        self.assertEqual(user["preferences"], {"quiet_hours": {"start": "22:00", "end": "07:00"}})
        self.assertIsNone(user["area_name"])

    def test_어르신과_보호자의_방해_금지_시간은_따로(self):
        senior = self.store.get_user("u_123")[1]["preferences"]
        guardian = self.store.get_user("u_789")[1]["preferences"]
        self.assertIn("time_hints", senior)
        self.assertEqual(set(guardian), {"quiet_hours"})
        guardian["quiet_hours"]["start"] = "23:00"  # 응답을 바꿔도 저장된 값은 그대로
        self.assertEqual(self.store.get_user("u_789")[1]["preferences"]["quiet_hours"]["start"], "22:00")

    def test_보호자_없는_사용자(self):
        _, user = self.store.get_user("u_no_guardian")
        self.assertEqual(user["guardians"], [])

    def test_mock으로_공유_범위와_등급_바꾸기(self):
        _, user = self.store.patch_user("u_123", {"sharing": {"health": True}, "plan": "basic"})
        self.assertEqual(user["sharing"]["health"], {"granted": True, "decided_at": NOW.isoformat()})
        self.assertEqual(user["plan"], "basic")
        self.assertEqual(user["updated_at"], NOW.isoformat())

    def test_오류_코드(self):
        self.assertEqual(error_code(self.store.get_user, "u_unknown"), (404, "USER_NOT_FOUND"))
        self.assertEqual(error_code(self.store.patch_user, "u_123", {"phone": "010"}), (400, "INVALID_REQUEST"))
        self.assertEqual(error_code(self.store.patch_user, "u_123", {"plan": "gold"}), (400, "INVALID_REQUEST"))
        self.assertEqual(error_code(self.store.patch_user, "u_123", {"area_name": ""}), (400, "INVALID_REQUEST"))
        self.assertEqual(error_code(self.store.patch_user, "u_789", {"sharing": {"mood": True}}),
                         (400, "INVALID_REQUEST"))


class UsageTest(unittest.TestCase):
    def setUp(self):
        self.store = Store(clock=lambda: NOW, free_limit=2)

    def test_처음에는_허용(self):
        status, usage = self.store.today("u_123")
        self.assertEqual(status, 200)
        self.assertEqual(usage, {"user_id": "u_123", "date": "2026-11-24", "limit": 2, "used": 0,
                                 "remaining": 2, "allowed": True, "resets_at": "2026-11-25T00:00:00+09:00"})

    def test_한도까지_쓰면_allowed_false(self):
        s1, r1 = self.store.record(conv())
        s2, r2 = self.store.record(conv())
        self.assertEqual((s1, r1["used"], r1["allowed"]), (201, 1, True))
        self.assertEqual((s2, r2["used"], r2["remaining"], r2["allowed"]), (201, 2, 0, False))
        self.assertFalse(self.store.today("u_123")[1]["allowed"])

    def test_한도를_넘어도_기록은_거절하지_않음(self):
        for _ in range(3):  # B 장애 때 허용한 대화를 나중에 기록하는 경우
            status, resp = self.store.record(conv())
        self.assertEqual((status, resp["used"], resp["remaining"], resp["allowed"]), (201, 3, 0, False))

    def test_같은_request_id는_두_번_세지_않음(self):
        body = conv()
        first = self.store.record(body)
        again = self.store.record({**body, "conversation_id": "c_other"})
        self.assertEqual(first[0], 201)
        self.assertEqual(again, (200, first[1]))
        self.assertEqual(self.store.today("u_123")[1]["used"], 1)

    def test_같은_request_id는_그_날짜의_지금_횟수(self):
        body = conv()
        self.store.record(body)
        self.store.record(conv())
        self.assertEqual(self.store.record(body)[1]["used"], 2)  # 처음 결과(1)가 아니라 지금 (B와 같음)

    def test_같은_request_id를_다른_사용자로_보내면_400(self):
        body = conv()
        self.store.record(body)
        self.assertEqual(error_code(self.store.record, {**body, "user_id": "u_456"}), (400, "INVALID_REQUEST"))

    def test_늦게_기록해도_대화한_날짜로(self):
        status, resp = self.store.record(conv(started_at="2026-11-23T23:50:00+09:00"))
        self.assertEqual((status, resp["date"], resp["used"]), (201, "2026-11-23", 1))
        self.assertEqual(resp["resets_at"], "2026-11-24T00:00:00+09:00")
        self.assertEqual(self.store.today("u_123")[1]["used"], 0)  # 오늘 횟수에는 안 들어감

    def test_다른_시간대_시각도_사용자_시간대로_날짜를_정함(self):
        # UTC 14:50 = 한국 23:50 (같은 날), UTC 15:10 = 한국 다음 날 00:10
        _, a = self.store.record(conv(started_at="2026-11-23T14:50:00+00:00"))
        _, b = self.store.record(conv(started_at="2026-11-23T15:10:00+00:00"))
        self.assertEqual((a["date"], b["date"]), ("2026-11-23", "2026-11-24"))

    def test_유료는_무제한(self):
        for _ in range(5):
            _, resp = self.store.record(conv(user_id="u_456"))
        self.assertEqual((resp["limit"], resp["remaining"], resp["used"], resp["allowed"]), (None, None, 5, True))

    def test_등급을_바꾸면_바로_반영(self):
        self.store.record(conv())
        self.store.record(conv())
        self.store.patch_user("u_123", {"plan": "premium"})
        self.assertTrue(self.store.today("u_123")[1]["allowed"])

    def test_사용자마다_따로_셈(self):
        self.store.record(conv(user_id="u_123"))
        self.assertEqual(self.store.today("u_no_guardian")[1]["used"], 0)

    def test_mock으로_오늘_횟수_비우기(self):
        self.store.record(conv())
        self.store.record(conv(started_at="2026-11-23T20:00:00+09:00"))
        _, usage = self.store.reset("u_123")
        self.assertEqual(usage["used"], 0)
        self.assertEqual(len(self.store.conversations), 1)  # 어제 기록은 남김

    def test_오류_코드(self):
        self.assertEqual(error_code(self.store.today, "u_unknown"), (404, "USER_NOT_FOUND"))
        self.assertEqual(error_code(self.store.record, conv(user_id="u_unknown")), (404, "USER_NOT_FOUND"))
        for over in ({"request_id": "abc"}, {"conversation_id": ""}, {"started_at": "2026-11-24T09:50:00"},
                     {"started_at": "아침"}, {"user_id": ""},
                     {"started_at": "2026-11-22T09:59:00+09:00"}, {"started_at": "2026-11-24T10:11:00+09:00"}):
            with self.subTest(over=over):
                self.assertEqual(error_code(self.store.record, conv(**over)), (400, "INVALID_REQUEST"))

    def test_오류는_기록하지_않음(self):
        body = conv(started_at="아침")
        with self.assertRaises(ApiError):
            self.store.record(body)
        status, _ = self.store.record({**body, "started_at": "2026-11-24T09:50:00+09:00"})
        self.assertEqual(status, 201)


class SeniorSharingTest(unittest.TestCase):
    """어르신 공유 범위 (#41). 실제 B GET/PATCH /senior/sharing과 같은 모양."""

    def setUp(self):
        self.store = Store(clock=lambda: NOW)

    def test_켜고_끄기(self):
        _, body = self.store.set_senior_sharing({"user_id": "u_9", "sharing": {"share_mood": True,
                                                                               "emergency_alert": True}})
        self.assertEqual(body["sharing"]["share_mood"], {"granted": True, "decided_at": NOW.isoformat()})
        self.assertTrue(body["sharing"]["emergency_alert"]["granted"])
        self.assertNotIn("emergency_alert", self.store.get_user("u_9")[1])
        self.assertNotIn("emergency_alert", self.store.patch_user("u_9", {"display_name": "테스트"})[1])
        self.assertFalse(body["sharing"]["share_health"]["granted"])
        _, body = self.store.set_senior_sharing({"user_id": "u_9", "sharing": {"share_mood": False}})
        self.assertFalse(self.store.senior_sharing("u_9")[1]["sharing"]["share_mood"]["granted"])
        self.assertFalse(self.store.get_user("u_9")[1]["sharing"]["mood"]["granted"])  # 명세 7에도 반영

    def test_빠진_항목은_꺼짐이며_켤_수_있음(self):
        self.store.get_user("u_9")
        del self.store.users["u_9"]["sharing"]["health"]
        _, body = self.store.senior_sharing("u_9")
        self.assertEqual(set(body["sharing"]), {"share_schedule", "share_health", "share_mood", "emergency_alert"})
        self.assertEqual(body["sharing"]["share_health"], {"granted": False, "decided_at": None})
        _, body = self.store.set_senior_sharing({"user_id": "u_9", "sharing": {"share_health": True}})
        self.assertTrue(body["sharing"]["share_health"]["granted"])

    def test_보호자와_잘못된_값(self):
        with self.assertRaises(ApiError) as e:
            self.store.senior_sharing("u_789")
        self.assertEqual(e.exception.status, 403)
        for bad in ({}, {"location": True}, {"share_mood": 1}):
            with self.assertRaises(ApiError):
                self.store.set_senior_sharing({"user_id": "u_123", "sharing": bad})


class SeniorProfileTest(unittest.TestCase):
    """어르신 가입·프로필 (#39). 실제 B POST /senior/signup, GET·PUT /senior/profile, GET /regions와 같은 모양."""

    def setUp(self):
        self.store = Store(clock=lambda: NOW)

    def test_가입하면_새_어르신과_명세_7(self):
        status, body = self.store.signup({"name": " 이순자 ", "display_name": "순자 님", "birth_year": 1948,
                                          "region_code": "2635051000"})
        self.assertEqual(status, 201)
        self.assertEqual(body, {"user_id": body["user_id"], "name": "이순자", "display_name": "순자 님",
                                "birth_year": 1948, "region_code": "2635051000", "region_name": "부산 해운대구 우1동"})
        _, user = self.store.get_user(body["user_id"])
        self.assertEqual((user["display_name"], user["area_name"], user["guardians"]), ("순자 님", "부산 해운대구", []))

    def test_고치기는_통째로(self):
        self.assertEqual(self.store.senior_profile("u_123")[1]["region_name"], "서울 강남구 역삼1동")
        _, body = self.store.set_senior_profile({"user_id": "u_123", "name": "김영자"})
        self.assertEqual((body["display_name"], body["birth_year"], body["region_code"]), (None, None, None))
        self.assertIsNone(self.store.get_user("u_123")[1]["area_name"])

    def test_긴_이름의_기본_호칭으로_가입하고_수정할_수_있음(self):
        for length in (19, 20):
            with self.subTest(length=length):
                name = "가" * length
                status, body = self.store.signup({"name": name, "display_name": f"{name} 님"})
                self.assertEqual(status, 201)
                self.assertEqual(body["display_name"], f"{name} 님")
                name = "나" * length
                status, body = self.store.set_senior_profile(
                    {"user_id": body["user_id"], "name": name, "display_name": f"{name} 님"})
                self.assertEqual(status, 200)
                self.assertEqual(body["display_name"], f"{name} 님")

    def test_틀린_값과_보호자(self):
        for bad in ({}, {"name": " "}, {"name": "가" * 21}, {"name": "가", "birth_year": 1899},
                    {"name": "가", "birth_year": NOW.year + 1}, {"name": "가", "birth_year": True},
                    {"name": "가", "region_code": "0"}, {"name": 1},
                    {"name": "가" * 20, "display_name": f"{'나' * 20} 님"}):
            with self.assertRaises(ApiError) as e:
                self.store.signup(bad)
            self.assertEqual(e.exception.code, "INVALID_REQUEST")
        with self.assertRaises(ApiError) as e:
            self.store.senior_profile("u_789")
        self.assertEqual(e.exception.code, "NOT_SENIOR")

    def test_동네_찾기(self):
        self.assertEqual([r["name"] for r in self.store.regions("역삼")[1]["regions"]],
                         ["서울 강남구 역삼1동", "서울 강남구 역삼2동"])
        with self.assertRaises(ApiError):
            self.store.regions(" ")


class GuardianInviteTest(unittest.TestCase):
    """보호자 초대·수락·끊기 (#40). 실제 B connect/invites.py와 같은 규칙."""

    def setUp(self):
        self.now = NOW
        self.store = Store(clock=lambda: self.now)

    def test_초대하고_수락하면_그_어르신에게만_연결(self):
        status, inv = self.store.create_invite({"user_id": "u_456", "relation": " 아들 "})
        self.assertEqual((status, len(inv["code"]), inv["relation"]), (201, 8, "아들"))
        self.assertEqual(inv["expires_at"], "2026-11-27T10:00:00+09:00")  # 72시간
        status, got = self.store.accept_invite({"code": inv["code"].lower(), "name": "김민수", "phone": "010-1111-2222",
                                                "senior_id": "u_123"})
        self.assertEqual((status, got["senior_id"], got["senior_name"]), (201, "u_456", "박정호 님"))
        gid = got["guardian_id"]
        self.assertEqual(self.store.guardian_seniors(gid)[1]["seniors"][0]["senior_id"], "u_456")
        self.assertEqual(self.store.senior_guardians("u_456")[1]["guardians"][-1:],  # 시드 보호자 u_789 다음
                         [{"guardian_id": gid, "relation": "아들", "display_name": "김민수 님", "phone": "+821011112222"}])
        self.assertEqual([g["guardian_id"] for g in self.store.senior_guardians("u_123")[1]["guardians"]], ["u_789"])

    def test_한_번만_기간_안에만(self):
        code = self.store.create_invite({"user_id": "u_123"})[1]["code"]
        self.store.accept_invite({"code": code, "name": "김민수"})
        self.assertEqual(error_code(self.store.accept_invite, {"code": code, "name": "이수진"}), (409, "INVITE_USED"))
        code = self.store.create_invite({"user_id": "u_123"})[1]["code"]
        self.now = NOW + timedelta(hours=72)
        self.assertEqual(error_code(self.store.accept_invite, {"code": code, "name": "김민수"}), (410, "INVITE_EXPIRED"))
        self.assertEqual(error_code(self.store.accept_invite, {"code": "ZZZZ2222", "name": "김민수"}),
                         (404, "INVITE_NOT_FOUND"))
        self.assertEqual(error_code(self.store.accept_invite, {"name": "김민수"}), (400, "INVALID_REQUEST"))

    def test_이미_연결된_보호자와_어르신_계정(self):
        code = self.store.create_invite({"user_id": "u_123"})[1]["code"]
        self.assertEqual(error_code(self.store.accept_invite, {"code": code, "user_id": "u_789"}), (409, "ALREADY_LINKED"))
        self.assertEqual(error_code(self.store.accept_invite, {"code": code, "user_id": "u_456"}), (403, "NOT_GUARDIAN"))
        self.assertEqual(error_code(self.store.create_invite, {"user_id": "u_789"}), (403, "NOT_SENIOR"))
        self.assertEqual(self.store.accept_invite({"code": code, "name": "김민수"})[0], 201)  # 실패해도 코드는 남음

    def test_연결_끊기(self):
        self.assertEqual(self.store.disconnect_guardian("u_123", "u_789"), (200, {"guardians": []}))
        self.assertNotIn("u_123", [x["senior_id"] for x in self.store.guardian_seniors("u_789")[1]["seniors"]])
        self.assertEqual(error_code(self.store.disconnect_guardian, "u_123", "u_789"), (404, "NOT_FOUND"))


class SeniorGuardiansTest(unittest.TestCase):
    """어르신 앱 보호자 번호 (#103). 실제 B GET /senior/guardians와 같은 모양."""

    def setUp(self):
        self.store = Store(clock=lambda: NOW)

    def test_처음에는_번호가_없음(self):
        status, body = self.store.senior_guardians("u_123")
        self.assertEqual((status, body), (200, {"guardians": [
            {"guardian_id": "u_789", "relation": "딸", "display_name": "지은 님", "phone": None}]}))

    def test_mock으로_보호자_번호_넣고_빼기(self):
        self.store.patch_user("u_789", {"phone": "+821012345678"})
        self.assertEqual(self.store.senior_guardians("u_123")[1]["guardians"][0]["phone"], "+821012345678")
        self.assertNotIn("phone", self.store.get_user("u_789")[1])  # 명세 7 응답에는 넣지 않음
        self.store.patch_user("u_789", {"phone": None})
        self.assertIsNone(self.store.senior_guardians("u_123")[1]["guardians"][0]["phone"])

    def test_빈_글자는_null(self):
        # B guardians._text처럼 (#104 A 리뷰)
        self.store.users["u_789"]["display_name"] = ""  # PATCH는 빈 글자를 막지만 시드·직접 넣은 값은 올 수 있음
        self.store.users["u_123"]["guardians"][0]["relation"] = ""
        g = self.store.senior_guardians("u_123")[1]["guardians"][0]
        self.assertEqual((g["display_name"], g["relation"]), (None, None))

    def test_보호자가_없는_어르신(self):
        self.assertEqual(self.store.senior_guardians("u_no_guardian")[1], {"guardians": []})

    def test_오류_코드(self):
        self.assertEqual(error_code(self.store.senior_guardians, "u_789"), (403, "NOT_SENIOR"))
        self.assertEqual(error_code(self.store.senior_guardians, "u_unknown"), (404, "USER_NOT_FOUND"))
        self.assertEqual(error_code(self.store.senior_guardians, None), (400, "INVALID_REQUEST"))
        # 번호는 E.164만
        for phone in ("010-1234-5678", "+٠١٠١٢٣٤٥٦٧٨", "+0101234567", "+8210123"):  # 아랍 숫자, 0으로 시작, 7자리
            with self.subTest(phone=phone):
                self.assertEqual(error_code(self.store.patch_user, "u_789", {"phone": phone}), (400, "INVALID_REQUEST"))


class GuardianSeniorsTest(unittest.TestCase):
    """보호자 앱 G1 어르신 호칭·번호 (#51). 실제 B GET /guardian/seniors와 같은 모양."""

    def setUp(self):
        self.store = Store(clock=lambda: NOW)

    def test_연결된_어르신_호칭과_번호(self):
        self.store.patch_user("u_123", {"phone": "+821098765432"})
        self.assertNotIn("phone", self.store.get_user("u_123")[1])  # 명세 7 응답에는 넣지 않음
        self.assertEqual(self.store.guardian_seniors("u_789"), (200, {"seniors": [
            {"senior_id": "u_123", "senior_name": "김영자 님", "phone": "+821098765432"},
            {"senior_id": "u_456", "senior_name": "박정호 님", "phone": None},
        ]}))

    def test_연결한_순서_호칭이_없으면_어르신(self):
        self.store.users["u_456"]["guardians"][0]["linked_at"] = "2026-11-19T09:00:00+09:00"
        self.store.users["u_456"]["display_name"] = None
        self.assertEqual([(s["senior_id"], s["senior_name"]) for s in self.store.guardian_seniors("u_789")[1]["seniors"]],
                         [("u_456", "어르신"), ("u_123", "김영자 님")])

    def test_연결을_끊은_어르신은_안_보임(self):
        self.store.users["u_456"]["guardians"] = []
        self.assertEqual([s["senior_id"] for s in self.store.guardian_seniors("u_789")[1]["seniors"]], ["u_123"])

    def test_오류_코드(self):
        self.assertEqual(error_code(self.store.guardian_seniors, "u_123"), (403, "NOT_GUARDIAN"))
        self.assertEqual(error_code(self.store.guardian_seniors, "u_unknown"), (404, "USER_NOT_FOUND"))
        self.assertEqual(error_code(self.store.guardian_seniors, None), (400, "INVALID_REQUEST"))


class TimezoneTest(unittest.TestCase):
    """Windows에 tzdata가 없을 때 (python -I -S로 site-packages를 빼면 재현됨)"""

    def no_tzdata(self):
        return mock.patch.object(user_mock, "ZoneInfo", side_effect=ZoneInfoNotFoundError("no tzdata"))

    def test_tzdata가_없으면_서울은_고정_KST(self):
        with self.no_tzdata():
            self.assertIs(tz("Asia/Seoul"), KST)
            with self.assertRaises(ZoneInfoNotFoundError):
                tz("Europe/Paris")  # 서울 말고는 숨기지 않음

    def test_tzdata가_없어도_사용량_계산은_같음(self):
        with self.no_tzdata():
            store = Store(clock=lambda: NOW, free_limit=2)
            _, usage = store.today("u_123")
            _, late = store.record(conv(started_at="2026-11-23T15:10:00+00:00"))  # 한국 11/24 00:10
        self.assertEqual((usage["date"], usage["resets_at"]), ("2026-11-24", "2026-11-25T00:00:00+09:00"))
        self.assertEqual(late["date"], "2026-11-24")


class FakeServer:
    """run()이 만든 Handler를 보기 위한 가짜 서버. serve_forever는 Ctrl+C처럼 바로 끝난다."""

    def __init__(self, address, handler_cls):
        self.address, self.handler_cls = address, handler_cls
        FakeServer.last = self

    def serve_forever(self):
        raise KeyboardInterrupt


class RunTest(unittest.TestCase):
    def start(self, argv, *args, **kwargs):
        with mock.patch.object(_common, "ThreadingHTTPServer", FakeServer),                 mock.patch.object(sys, "argv", ["mock", *argv]), contextlib.redirect_stdout(io.StringIO()):
            run(*args, **kwargs)
        return FakeServer.last

    def test_옵션_없는_mock은_Handler_클래스를_그대로(self):
        # todo·alert·report mock의 기존 호출 방식
        server = self.start(["--port", "9001"], MockHandler, "설명", 8000, "이름")
        self.assertEqual((server.address, server.handler_cls), (("127.0.0.1", 9001), MockHandler))

    def test_옵션이_있는_mock은_handler_factory로(self):
        with mock.patch.object(sys, "argv", ["user_mock.py", "--free-limit", "3"]),                 mock.patch.object(_common, "ThreadingHTTPServer", FakeServer),                 contextlib.redirect_stdout(io.StringIO()):
            user_mock.main()
        server = FakeServer.last
        self.assertEqual(server.address, ("127.0.0.1", 8042))
        self.assertTrue(issubclass(server.handler_cls, MockHandler))

    def test_handler_factory가_옵션_값을_받음(self):
        seen = []
        server = self.start(["--free-limit", "3"], None, "설명", 8000, "이름",
                            add_arguments=user_mock.add_arguments,
                            handler_factory=lambda args: seen.append(args.free_limit) or MockHandler)
        self.assertEqual((seen, server.handler_cls), ([3], MockHandler))

    def test_handler와_handler_factory는_하나만(self):
        with self.assertRaises(TypeError):
            run(None, "설명", 8000, "이름")
        with self.assertRaises(TypeError):
            run(MockHandler, "설명", 8000, "이름", handler_factory=lambda args: MockHandler)


class HttpTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(Store(clock=lambda: NOW, free_limit=1)))
        cls.base = f"http://127.0.0.1:{cls.server.server_port}"
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def call(self, method, path, body=None, headers=None):
        data = json.dumps(body).encode() if body is not None else None
        r = urllib.request.Request(self.base + path, data=data, method=method,
                                   headers={"Content-Type": "application/json", **(headers or {})})
        try:
            with urllib.request.urlopen(r) as resp:
                return resp.status, json.loads(resp.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def test_대화_흐름(self):
        # 호칭 조회 → 시작 전 확인 → 기록 → 다음 대화는 막힘
        _, user = self.call("GET", "/users/u_http")
        self.assertEqual(user["plan"], "free")
        _, usage = self.call("GET", "/usage/u_http/today")
        self.assertTrue(usage["allowed"])
        status, usage = self.call("POST", "/usage/conversations", conv(user_id="u_http"))
        self.assertEqual((status, usage["allowed"]), (201, False))
        _, usage = self.call("GET", "/usage/u_http/today")
        self.assertFalse(usage["allowed"])

    def test_mock_PATCH(self):
        status, user = self.call("PATCH", "/mock/users/u_patch", {"display_name": "이순자 님"})
        self.assertEqual((status, user["display_name"]), (200, "이순자 님"))

    def test_명세_7_새_필드(self):
        _, senior = self.call("GET", "/users/u_123")
        self.assertEqual((senior["area_name"], senior["preferences"]["tts_speed"]), ("서울 강남구", 1.0))
        _, guardian = self.call("GET", "/users/u_789")
        self.assertEqual((guardian["sharing"], guardian["preferences"]["quiet_hours"]["end"]), (None, "07:00"))

    def test_보호자_번호(self):
        status, body = self.call("GET", "/senior/guardians?user_id=u_123")
        self.assertEqual((status, body["guardians"][0]["guardian_id"]), (200, "u_789"))
        status, body = self.call("GET", "/senior/guardians")
        self.assertEqual((status, body["error"]["code"]), (400, "INVALID_REQUEST"))

    def test_보호자_앱_어르신_목록(self):
        status, body = self.call("GET", "/guardian/seniors?user_id=u_789")
        self.assertEqual((status, body["seniors"][0]["senior_id"]), (200, "u_123"))

    def test_가입과_프로필_HTTP(self):
        status, body = self.call("POST", "/senior/signup", {"name": "이순자"})
        self.assertEqual(status, 201)
        status, body = self.call("PUT", "/senior/profile", {"user_id": body["user_id"], "name": "이순자",
                                                            "region_code": "1168064000"})
        self.assertEqual((status, body["region_name"]), (200, "서울 강남구 역삼1동"))
        _, got = self.call("GET", f"/senior/profile?user_id={body['user_id']}")
        self.assertEqual(got, body)
        status, found = self.call("GET", "/regions?q=%ED%95%B4%EC%9A%B4%EB%8C%80")  # 해운대
        self.assertEqual((status, found["regions"][0]["code"]), (200, "2635051000"))

    def test_초대와_끊기_HTTP(self):
        status, inv = self.call("POST", "/senior/guardian-invites", {"user_id": "u_123"})
        self.assertEqual(status, 201)
        status, got = self.call("POST", "/guardian/invites/accept", {"code": inv["code"], "name": "김민수"})
        self.assertEqual((status, got["senior_id"]), (201, "u_123"))
        status, left = self.call("DELETE", f"/senior/guardians/{got['guardian_id']}?user_id=u_123")
        self.assertEqual((status, [g["guardian_id"] for g in left["guardians"]]), (200, ["u_789"]))

    def test_없는_경로와_사용자(self):
        status, resp = self.call("GET", "/users/u_unknown")
        self.assertEqual((status, resp["error"]["code"]), (404, "USER_NOT_FOUND"))
        status, resp = self.call("GET", "/usage/u_123")
        self.assertEqual((status, resp["error"]["code"]), (404, "ROUTE_NOT_FOUND"))

    def test_가짜_장애_헤더(self):
        status, resp = self.call("POST", "/usage/conversations", conv(), headers={"X-Mock-Fail": "503"})
        self.assertEqual((status, resp["error"]["code"]), (503, "MOCK_FAILURE"))
        # 6-1(GET)도 장애를 흉내 낼 수 있어야 A가 "B 장애 시 대화 허용"을 확인할 수 있음
        status, resp = self.call("GET", "/usage/u_123/today", headers={"X-Mock-Fail": "500"})
        self.assertEqual((status, resp["error"]["code"]), (500, "MOCK_FAILURE"))
        status, _ = self.call("GET", "/health", headers={"X-Mock-Fail": "500"})
        self.assertEqual(status, 200)  # /health는 그대로


if __name__ == "__main__":
    unittest.main()
