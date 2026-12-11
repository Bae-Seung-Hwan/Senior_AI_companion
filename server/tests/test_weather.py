import datetime as dt
import http.client
import unittest
import urllib.error
from urllib.parse import parse_qs, urlparse

from companion.clock import KST
from companion.service import CompanionSession
from companion.users import UserProfile
from companion.weather.areas import locate
from companion.weather.client import WeatherApi, describe

from tests.test_chat import Clock, router

NOW = dt.datetime(2026, 12, 9, 9, 0, tzinfo=KST)


def forecast(day="2026-12-09", code=3, low=-3.2, high=5.4, rain=60):
    return {"daily": {"time": [day], "weather_code": [code], "temperature_2m_min": [low],
                      "temperature_2m_max": [high], "precipitation_probability_max": [rain]}}


class FakeGet:
    def __init__(self, *answers):
        self.answers = list(answers)
        self.urls = []

    def __call__(self, url, timeout):
        self.urls.append(url)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


class DescribeTest(unittest.TestCase):
    def test_한_줄(self):
        self.assertEqual(describe(3, -3.2, 5.4, 60), "흐림, 최저 영하 3도·최고 5도, 비나 눈 올 확률 60%")
        self.assertEqual(describe(0, 0.4, 12.6, 10), "맑음, 최저 0도·최고 13도")  # 30% 밑이면 말하지 않음
        self.assertEqual(describe(71, -0.6, 1.0, None), "눈, 최저 영하 1도·최고 1도")

    def test_모르는_코드는_None(self):
        self.assertIsNone(describe(42, 1, 2, 0))


class LocateTest(unittest.TestCase):
    def test_시_구(self):
        lat, lon = locate("서울 강남구")
        self.assertAlmostEqual(lat, 37.5, delta=0.05)
        self.assertAlmostEqual(lon, 127.06, delta=0.05)
        self.assertNotEqual(locate("강원 고성군"), locate("경남 고성군"))  # 같은 이름은 시·도로 구분

    def test_일반구와_시(self):
        self.assertIsNotNone(locate("경기 성남시 분당구"))
        self.assertIsNotNone(locate("경기 성남시"))
        self.assertNotEqual(locate("경기 성남시 분당구"), locate("경기 성남시 수정구"))

    def test_표에_없으면_한_마디씩_뗌(self):
        self.assertEqual(locate("경기 화성시 동탄구"), locate("경기 화성시"))
        self.assertEqual(locate("서울 없는구"), locate("서울"))
        self.assertEqual(locate("세종"), locate("세종 한솔동"))

    def test_시_도_전체_이름(self):
        self.assertEqual(locate("서울특별시 강남구"), locate("서울 강남구"))
        self.assertEqual(locate("강원특별자치도 춘천시"), locate("강원 춘천시"))

    def test_2018_뒤에_바뀐_곳(self):
        self.assertEqual(locate("인천 미추홀구"), locate("인천 남구"))
        self.assertIsNotNone(locate("대구 군위군"))

    def test_모르면_None(self):
        for name in (None, "", "  ", "도쿄 신주쿠구"):
            self.assertIsNone(locate(name))


class WeatherApiTest(unittest.TestCase):
    def setUp(self):
        self.clock = Clock(NOW)

    def api(self, get):
        return WeatherApi("https://weather.test", clock=self.clock, get=get)

    def test_좌표와_날짜만_보냄(self):
        get = FakeGet(forecast())
        self.assertEqual(self.api(get).today("서울 강남구"), "흐림, 최저 영하 3도·최고 5도, 비나 눈 올 확률 60%")
        url = urlparse(get.urls[0])
        self.assertEqual((url.netloc, url.path), ("weather.test", "/v1/forecast"))
        q = parse_qs(url.query)
        self.assertEqual(set(q), {"latitude", "longitude", "timezone", "daily", "start_date", "end_date"})
        self.assertEqual((q["start_date"], q["end_date"], q["timezone"]), (["2026-12-09"], ["2026-12-09"], ["Asia/Seoul"]))
        self.assertNotIn("강남", get.urls[0])

    def test_같은_날은_한_번만_다음_날은_다시(self):
        get = FakeGet(forecast(), forecast(day="2026-12-10", code=0, rain=0))
        api = self.api(get)
        api.today("서울 강남구")
        self.clock.advance(minutes=600)
        self.assertEqual(api.today("서울 강남구"), "흐림, 최저 영하 3도·최고 5도, 비나 눈 올 확률 60%")
        self.assertEqual(len(get.urls), 1)
        self.clock.advance(minutes=24 * 60)
        self.assertEqual(api.today("서울 강남구"), "맑음, 최저 영하 3도·최고 5도")
        self.assertEqual(len(get.urls), 2)

    def test_실패하면_10분_동안_다시_묻지_않음(self):
        get = FakeGet(urllib.error.URLError("timeout"), forecast())
        api = self.api(get)
        self.assertIsNone(api.today("서울 강남구"))
        self.assertIsNone(api.today("서울 강남구"))
        self.assertEqual(len(get.urls), 1)
        self.clock.advance(minutes=10)
        self.assertIsNotNone(api.today("서울 강남구"))

    def test_이상한_응답은_None(self):
        for bad in ({}, {"daily": {}}, forecast(day="2026-12-08"), forecast(code=42), TimeoutError()):
            with self.subTest(bad=bad):
                self.assertIsNone(self.api(FakeGet(bad)).today("서울 강남구"))

    def test_응답이_끊겨도_None이고_10분_기억(self):
        # http.client.HTTPException은 OSError가 아니라서 따로 잡아야 추천이 500이 되지 않는다
        for bad in (http.client.IncompleteRead(b'{"dai'), http.client.BadStatusLine("")):
            with self.subTest(bad=type(bad).__name__):
                get = FakeGet(bad, forecast())
                api = self.api(get)
                self.assertIsNone(api.today("서울 강남구"))
                self.assertIsNone(api.today("서울 강남구"))
                self.assertEqual(len(get.urls), 1)

    def test_지역을_모르면_묻지_않음(self):
        get = FakeGet()
        for name in (None, "도쿄"):
            self.assertIsNone(self.api(get).today(name))
        self.assertEqual(get.urls, [])


class FakeRecommender:
    def __init__(self):
        self.weathers = []

    def recommend(self, weather=None):
        self.weathers.append(weather)
        return []


class FakeWeather:
    def __init__(self):
        self.areas = []

    def today(self, area_name):
        self.areas.append(area_name)
        return "맑음, 최저 0도·최고 10도" if area_name else None


class Users:
    def __init__(self, profile):
        self.p = profile

    def profile(self, user_id):
        return self.p


class SessionWeatherTest(unittest.TestCase):
    def session(self, profile, weather):
        rec = FakeRecommender()
        s = CompanionSession(user_id="u_123", router=router()[0], chat=None, log=None, users=Users(profile),
                             clock=Clock(NOW), recommender=rec, weather=weather)
        return s, rec

    def test_사용자_지역의_날씨로_추천(self):
        weather = FakeWeather()
        s, rec = self.session(UserProfile("u_123", area_name="서울 강남구"), weather)
        s.recommend()
        self.assertEqual((weather.areas, rec.weathers), (["서울 강남구"], ["맑음, 최저 0도·최고 10도"]))

    def test_지역이_없거나_날씨가_없으면_날씨_없이(self):
        s, rec = self.session(UserProfile("u_123"), FakeWeather())
        s.recommend()
        s2, rec2 = self.session(None, None)  # B에 사용자 없음 / 날씨 끔
        s2.recommend()
        self.assertEqual((rec.weathers, rec2.weathers), ([None], [None]))


class ProfileAreaTest(unittest.TestCase):
    def test_명세_7_area_name(self):
        self.assertEqual(UserProfile.from_api({"user_id": "u_1", "area_name": " 서울 강남구 "}).area_name, "서울 강남구")
        for raw in (None, "", 3):
            self.assertIsNone(UserProfile.from_api({"user_id": "u_1", "area_name": raw}).area_name)


if __name__ == "__main__":
    unittest.main()
