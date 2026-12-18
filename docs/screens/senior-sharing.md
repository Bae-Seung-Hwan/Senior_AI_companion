# 어르신 공유 범위 설정 (#41)

어르신 본인이 보호자에게 무엇을 보여 줄지 정하는 화면과 API입니다.
"내 정보" 탭 아래 "보호자에게 보여 줄 것"에서 들어갑니다 (`app/src/app/senior/sharing.tsx`).

## 항목

| 항목 | 화면 이름 | 꺼져 있으면 |
|---|---|---|
| `share_schedule` | 일정 | 보호자 하루 요약(G3)에 일정 칸이 없음 |
| `share_health` | 건강 | 건강 칸이 없음 |
| `share_mood` | 기분 | 기분 칸·기분 단계가 없음 |
| `emergency_alert` | 긴급할 때 하신 말씀 | 긴급 알림은 그대로 가지만 근거 발화는 보호자에게 안 보임 (명세 4) |

- 처음에는 모두 꺼짐 (한 번도 정하지 않은 항목 = 꺼짐)
- 끄면 바로 반영됨: 읽는 쪽(`profile`·`reports`·`guardian_reports`·`alerts`)이 `current_consents`를 그때그때 읽으므로 지난 요약에서도 사라짐
- 보호자는 보거나 바꿀 수 없음 (403 `NOT_SENIOR`). DB도 `share_*`는 본인(`actor_id = user_id`)만 받음

## API (B 앱 API, 로그인(#4) 전에는 로컬 개발에서 `user_id`를 믿음)

`GET /senior/sharing?user_id=u_123`

```json
{"sharing": {"share_schedule": {"granted": false, "decided_at": null},
             "share_health":   {"granted": true,  "decided_at": "2026-12-15T10:00:00+09:00"},
             "share_mood":     {"granted": false, "decided_at": null},
             "emergency_alert": {"granted": false, "decided_at": null}}}
```

`PATCH /senior/sharing` — 바꿀 항목만 보냄. 응답은 GET과 같은 모양

```json
{"user_id": "u_123", "sharing": {"share_health": false}}
```

- 바꿀 때마다 `consent_events`에 `grant`/`revoke` 한 줄을 INSERT (UPDATE·DELETE 안 함). 이것이 이력
- 지금 값과 같으면 줄을 남기지 않음
- 모르는 항목, true/false가 아닌 값, 빈 `sharing`은 400이고 아무것도 바꾸지 않음
- mock: `tools/mocks/user_mock.py`가 같은 모양으로 둠 (`share_*`는 명세 7 `sharing`과 같은 값)

## 화면

- 항목마다 카드: "기분: 보여 줌 / 안 보여 줌", 짧은 설명, 큰 "켜기/끄기" 버튼
- 버튼 접근성 설명에 지금 상태와 누르면 어떻게 되는지를 넣음
- 저장 중에는 버튼을 막고, 실패하면 값은 그대로 두고 "바꾸지 못했어요" 안내
