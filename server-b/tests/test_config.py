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


def test_알림_스레드는_기본이_로그만이고_끌_수_있음():
    base = {"DATABASE_URL": "postgresql://x", "CONNECT_ENV": "dev"}
    assert load_settings(base).notifier == "log"
    assert load_settings({**base, "B_NOTIFIER": "off"}).notifier == "off"
    with pytest.raises(ConfigError):
        load_settings({**base, "B_NOTIFIER": "expo"})  # Expo 계정이 생기면 더함
