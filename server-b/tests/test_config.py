"""설정 (DB 없이 돎)."""

import pytest

from connect.config import ConfigError, load_settings
from connect.ids import from_ref, to_ref


def test_배포_모드는_서버_키가_필요():
    with pytest.raises(ConfigError):
        load_settings({"DATABASE_URL": "postgresql://x"})
    s = load_settings({"DATABASE_URL": "postgresql://x", "B_SERVER_KEY": "k"})
    assert (s.dev, s.server_key) == (False, "k")


def test_개발_모드는_키_없이도_됨():
    s = load_settings({"DATABASE_URL": "postgresql://x", "CONNECT_ENV": "dev", "CORS_ORIGINS": "http://a, http://b"})
    assert (s.dev, s.server_key, s.cors_origins) == (True, None, ("http://a", "http://b"))


def test_DB_주소는_필수():
    with pytest.raises(ConfigError):
        load_settings({"CONNECT_ENV": "dev"})


@pytest.mark.parametrize("ref, num", [("u_123", 123), ("u_0", None), ("u_01", None), ("t_5", None), ("u_", None),
                                      ("u_12a", None), (123, None), ("u_١٢", None)])
def test_ID_읽기(ref, num):
    assert from_ref("u", ref) == num


def test_ID_만들기():
    assert to_ref("t", 7) == "t_7"


def test_알림_스레드는_로컬_기본이_로그만이고_배포_기본은_꺼짐():
    base = {"DATABASE_URL": "postgresql://x", "CONNECT_ENV": "dev"}
    assert load_settings(base).notifier == "log"
    assert load_settings({**base, "B_NOTIFIER": "off"}).notifier == "off"
    # 배포에서 log를 켜 두면 줄은 "보냄"인데 폰은 안 울림 → 기본은 끔 (#90 A 재리뷰)
    prod = {"DATABASE_URL": "postgresql://x", "B_SERVER_KEY": "k"}
    assert load_settings(prod).notifier == "off"
    # log·off는 폰에 보내지 않아서 reminder: true를 주지 않음
    assert not load_settings(base).delivers and not load_settings(prod).delivers
    expo = load_settings({**base, "B_NOTIFIER": "expo", "EXPO_ACCESS_TOKEN": "test-token"})
    assert expo.delivers and expo.expo_access_token == "test-token"
    with pytest.raises(ConfigError):
        load_settings({**base, "B_NOTIFIER": "unknown"})
