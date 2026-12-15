# A 서버 (말벗 AI)

> 기술 스택(#1)이 정해지기 전이라 **Python 3.10+** 로 기능 로직만 먼저 만듭니다. HTTP 서버·앱 연결은 스택이 정해지면 붙입니다.
> B 연결은 [연결 지점 명세](../docs/api-contracts.md)를 따르고, B 실제 서버 전에는 B mock(`tools/mocks/`)에 붙입니다.

## 말로 할 일 등록 (#22, 명세 1)

```
어르신: 내일 오후 세 시 반에 치과 예약 있어요
AI:     내일 오후 3시 반 치과 예약, 등록해 드릴까요?
어르신: 네
AI:     내일 오후 3시 반 치과 예약, 등록해 두었어요.      ← 이때만 B POST /todos 호출
```

| 파일 | 하는 일 |
| --- | --- |
| [`companion/todos/flow.py`](companion/todos/flow.py) | 대화 하나의 흐름. 할 일 찾기 → (시각을 모르면 한 번 묻기) → 확인 → **동의했을 때만** 등록 |
| [`companion/todos/extract.py`](companion/todos/extract.py) | 발화에서 할 일·복약 추출. Claude Haiku 5.5 + 구조화 출력(JSON 스키마) |
| [`companion/todos/parse.py`](companion/todos/parse.py) | 짧은 대답 읽기: "네/아니요", "세 시 반", "아침에", "몰라요" (LLM 없이 규칙으로) |
| [`companion/todos/speech.py`](companion/todos/speech.py) | 어르신에게 들려줄 말 (TTS용 문장) |
| [`companion/todos/b_client.py`](companion/todos/b_client.py) | B `POST /todos` 호출. 같은 `request_id`로 5xx·시간 초과 재시도, `409 DUPLICATE_TODO` 처리. 음성 대화용(`TodoApi.for_voice`)은 짧게 기다림 (아래) |
| [`companion/todos/models.py`](companion/todos/models.py) | 할 일 초안 → 명세 1 요청 본문 |

### 지키는 규칙

- **동의한 뒤에만 B를 호출합니다.** "네"가 아니면 등록하지 않습니다. 두 번 알아듣지 못하면 접고 일반 대화로 넘깁니다
- **시각을 추측하지 않습니다.** "아침에"는 `time_hint: "morning"`으로 보내고 B가 사용자별 기본 시각으로 바꿉니다. 등록 뒤에는 B가 정한 실제 시각을 알려 드립니다 ("오전 8시에 알려 드릴게요")
- 오전·오후를 말하지 않은 1~6시는 오후로 보고, 확인 질문에서 "오후 3시"로 다시 읽어 드립니다. 확인 질문에 **"아니, 아침 여섯 시"처럼 시각을 바로잡으면** 고친 시각으로 다시 확인합니다 (같은 말에 다른 할 일이 있으면 바로잡기가 아니라 새 할 일로 봄)
- **"네?", "예? 뭐라고요?"처럼 되물으면 동의로 보지 않고** 내용을 다시 읽어 드립니다. STT가 물음표를 빼먹을 수 있어서 "뭐라고", "못 들" 같은 말도 되묻기로 봅니다. "네네", "예예"는 동의입니다
- 시각도 대략적인 때도 없으면 "몇 시로 알려 드릴까요?"를 **한 번만** 묻고, 모르면 시각 없이 등록합니다 (B는 알림 없이 저장, "알림은 따로 드리지 않을게요"라고 안내). 나중에 시각을 붙이는 방법은 명세 1에 수정 API가 없어서 회의(#68) 안건입니다
- 같은 대화에서 **끝난 할 일**(등록함, 이미 있음, 거절함)은 다시 제안하지 않습니다. 제목·날짜·시각·반복이 모두 같아야 같은 할 일입니다 ("다음 주 화요일에도 치과"는 새로 제안)
- 등록에 실패하면("다시 말씀해 주세요") 끝난 것으로 치지 않아서, 다시 말하면 다시 제안합니다
- 한 번에 여러 개를 말하면 하나씩 확인합니다. 확인 질문에 새 할 일을 말해도 뒤에 줄 세워 묻습니다
- 헷갈리는 대답은 거절 쪽으로 봅니다 ("그래도 안 할래요" → 거절). 단 "잊지 말고 꼭 알려 줘"는 동의입니다
- 할 일 추출 Claude 호출도 대화 턴 안이라 짧게 기다립니다 (8초 × 재시도 1번, `companion/llm.py`). 늦으면 할 일 제안만 건너뜁니다
- **음성 대화 중 B 재시도는 짧게** 합니다: 3초 시간 초과 × 2번 + 1초 간격(최대 약 7초). 공통 규칙(1·3·10초, 3번 재시도)대로 하면 "네" 뒤에 30초 넘게 말이 없을 수 있어서입니다. 실패하면 "조금 있다가 다시 말씀해 주세요"로 안내하고, 뒤에서 다시 보내는 것은 음성 연결 때 추가합니다
- 대화 원문(`original_text`)은 로그에 남기지 않습니다

### 실행 (글자로 해 보는 데모)

```bash
python tools/mocks/todo_mock.py          # B mock 먼저 (PR #62)
cd server
pip install -r requirements.txt          # anthropic SDK, FastAPI, uvicorn
python -m companion.todos.demo           # ANTHROPIC_API_KEY 필요
```

### 테스트

```bash
python -m unittest discover -s server/tests -t server
```

테스트는 Claude를 부르지 않습니다 (가짜 client). B 호출은 테스트 안에서 띄운 가짜 HTTP 서버로 확인합니다.

### 남은 일 (할 일 등록)

- 음성 대화(STT·TTS, 대화 LLM)에 붙이기: 추출이 1~3초 걸리므로 **대화 답변과 동시에** 돌리고, 할 일이 나오면 답변 뒤에 확인 질문을 붙이는 방식 권장
- 추출 정확도 검증용 문장 모음 (사투리, 숫자 표현, 할 일이 아닌 말)
- 사용자별 호칭·기본 시각은 명세 7(`GET /users/{user_id}`)이 정해지면 반영

## 하루 요약 (#29 생성, #31 B 전송, 명세 3)

```
그날 대화 (samples/day_u_123.json)  →  요약 쓰기 (Claude Sonnet 5.5)  →  규칙 검사  →  B POST /guardian-reports/daily  →  결과 저장
```

| 파일 | 하는 일 |
| --- | --- |
| [`companion/reports/writer.py`](companion/reports/writer.py) | 요약 쓰기. 하루 한 번 돌고 보호자가 읽는 글이라 Sonnet 5.5 (음성 스택 조사 결론). 거절되면 서버가 다른 모델로 다시 쓰게 server-side fallback 켬 |
| [`companion/reports/guard.py`](companion/reports/guard.py) | 보호자에게 나가기 전 규칙 검사 (아래) |
| [`companion/reports/batch.py`](companion/reports/batch.py) | 사용자마다 쓰기 → 보내기 → 저장. 명령줄로 실행 |
| [`companion/reports/b_client.py`](companion/reports/b_client.py) | 명세 3 호출. 배치라 공통 규칙대로 재시도 (1·3·10초), `409 ALREADY_SENT`면 덮어쓰지 않음 |
| [`companion/reports/models.py`](companion/reports/models.py) | 하루치 대화(입력)와 명세 3 요청 본문 |
| [`companion/b_http.py`](companion/b_http.py) | B 호출 공통부 (재시도, 에러 본문 읽기). 할 일 등록도 같이 씀 |

### 지키는 규칙

- **brief는 LLM이 쓰지 않고 대화 횟수로 만듭니다** ("AI와 세 번 이야기를 나누셨어요." 지난 요약으로 다시 볼 때 어색하지 않게 "오늘"을 넣지 않음). brief는 공유 범위와 상관없이 모든 보호자에게 가고 잠금 화면에 뜨는 푸시 본문에도 들어가서, 일정·건강·기분 내용이 샐 길을 아예 없앴습니다. 대화 횟수는 `stats`로 어차피 항상 가는 정보입니다
- **각 section에는 자기 항목 내용만** 넣습니다. 보호자는 동의한 항목만 받기 때문에, 예를 들어 기분만 공유했는데 mood에 "치과 가기 귀찮아하셨어요"가 있으면 일정이 새어 나갑니다
- 의료 표현을 쓰지 않습니다 ("치매", "건망증", "기억력", 병명, "진단", "증상", "가 보셔야" 같은 의료 조언 등)
- 위 규칙은 프롬프트로 지시하고, **보내기 전에 단어 목록으로 한 번 더 검사**합니다. 걸리면 이유를 알려 주고 한 번 다시 쓰게 하고, 그래도 걸리면(또는 다시 쓰기 호출이 실패하면) 해당 section은 뺍니다 (동의하지 않은 내용이 새는 것보다 빠지는 편이 낫다고 봄)
- 단어 목록은 완벽하지 않습니다. 놓치는 표현도 있고, 멀쩡한 문장이 걸려 section이 빠질 수도 있습니다. 짧은 말은 다른 낱말 안에 들어 있기 쉬워서("스마트폰"의 "마트", "대화가"의 "화가", "붓글씨"의 "붓") 좁혀 두었습니다
- section을 빼도 `mood_level`은 보냅니다. 기분 공유 동의 여부로 B가 따로 거르고, "며칠째 low" 판단에 쓰이기 때문입니다
- 대화 횟수(`stats.conversation_count`, brief, 프롬프트의 "대화 N번")는 모두 어르신이 한 마디라도 한 대화만 셉니다. 다른 날짜(한국 시간 기준)에 시작한 대화는 뺍니다
- 대화가 없는 날은 보내지 않습니다 (임시, 아래)
- 화면·로그에는 상태만 남기고, 요약 문장은 `--out` 폴더(`.gitignore`)에만 저장합니다
- **같은 날짜로 다시 돌려도 안전합니다.** 결과 파일이 그날의 기록입니다
  - B가 받았거나(`accepted`) 이미 보호자에게 보냈으면(`already_sent`) 아무것도 하지 않습니다. 보호자가 실제로 받은 내용의 기록이 지워지지 않습니다
  - `accepted`는 "B가 받음(202)"입니다. 보호자에게 실제로 갔는지는 응답의 `deliveries[].status`를 봅니다 (무료 등급은 `scheduled`라 다음 주에 받음)
  - `already_sent`를 받으면 이번에 보낸 본문은 보호자가 받은 것이 아니라서 기록에 `request`를 남기지 않습니다
  - B가 응답하지 않았으면(`unavailable`) 요약을 새로 쓰지 않고 **같은 `request_id`로 같은 본문을 다시 보냅니다** (B는 받았는데 응답만 끊긴 경우에도 중복이 생기지 않게). 사용자 없음(`user_not_found`)과 보호자 계정(`not_senior`, B `403 NOT_SENIOR`)도 Claude를 다시 부르지 않고 같은 본문을 다시 보냅니다. 거절(`rejected`, 400)은 같은 본문을 보내면 매번 거절되므로 새 `request_id`로 처음부터 다시 씁니다
  - 그 밖(쓰기 실패, 대화 없음)은 처음부터 다시 합니다
- 입력 파일 하나가 깨져도 다른 사용자는 계속 돌리고, 실패가 있으면 종료 코드 1로 끝납니다

### 실행

```bash
python tools/mocks/report_mock.py        # B mock 먼저 (PR #66)
cd server
python -m companion.reports.batch samples/day_u_123.json --out ../.reports
```

### 정해야 할 것

- **대화가 없는 날**: 지금은 보내지 않습니다. "오늘은 대화가 없었어요"를 보호자에게 알리면 안부 확인이 되지만 감시 느낌을 줄 수 있습니다. `mood_level`이 필수라 보낸다면 값도 정해야 합니다
- **`stats.completed_todos`**: 이슈 #29는 "완료한 할 일(B 조회)"인데 명세에 B 조회 API가 없습니다. 지금은 입력 파일에 있으면 넣고 없으면 뺍니다
- **입력**: DB에 남긴 대화는 `DbConversationLog.day(날짜)`로 같은 형식을 꺼낼 수 있습니다. 배치가 DB에서 바로 읽는 것은 Cron Job을 켤 때(tech-stack 7장 5번) 붙입니다
- **실행 시각**: 보호자 요약 발송 시각(명세 7 `report_send_time`, 기본 21:00) 전에 돌리는 스케줄러는 서버 스택(#1)이 정해지면 붙입니다

## 사기·응급 감지 (#25, #26, 명세 4 긴급 알림 #28)

어르신 말에서 사기 피해나 응급 상황을 찾아, 경고·연결 제안을 들려 드리고 B를 통해 보호자에게 알립니다. 두 감지기는 같은 구조(규칙 문지기 → Claude 판단 → 실패 시 규칙 안전망)이고, `SafetyConversation`이 **응급 먼저, 다음 사기** 순서로 돌립니다.

| 파일 | 하는 일 |
| --- | --- |
| [`companion/safety/flow.py`](companion/safety/flow.py) | 대화 하나의 흐름. 감지 → **곧바로** B 알림(4-1) + 경고 → 어르신 선택을 B에(4-2) |
| [`companion/safety/emergency_rules.py`](companion/safety/emergency_rules.py) | 응급 1단계 규칙. 몸·위험 낱말(넘어짐, 가슴, 숨, 말·마비, 쓰러짐, 피, 불·가스, 죽고 싶다 등)이 없으면 LLM을 부르지 않음. 안전망은 지금 일어나는 분명한 위급 표현만 |
| [`companion/safety/rules.py`](companion/safety/rules.py) | 1단계 규칙. 돈·개인정보·기관 사칭 낱말이 없으면 LLM을 부르지 않음(문지기), LLM이 실패하면 돈·정보 요구 + 압박·사칭이 함께 있을 때만 알림(안전망) |
| [`companion/safety/detect.py`](companion/safety/detect.py) | 2단계 Claude Haiku 5.5 판단 (구조화 출력): 사기인지, 유형, 어디까지 갔는지 |
| [`companion/safety/models.py`](companion/safety/models.py) | 감지 결과 → severity·보호자용 설명·명세 4-1 요청 본문 |
| [`companion/safety/speech.py`](companion/safety/speech.py) | 어르신에게 들려줄 경고 |
| [`companion/safety/b_client.py`](companion/safety/b_client.py) | `POST /alerts`, `PATCH /alerts/{id}`. 대화 턴 안이라 짧게 기다림 (3초 × 2번 + 1초) |
| [`companion/safety/eval.py`](companion/safety/eval.py) | 테스트 문장 세트로 감지율·오탐률 재기 |
| [`companion/llm.py`](companion/llm.py) | Claude 구조화 출력 호출 공통부 (할 일 추출도 같이 씀). 대화 턴 안이라 8초 × 재시도 1번까지만 기다림 |

### 지키는 규칙

- **할 일 흐름보다 먼저** 봅니다. `SafetyConversation.handle()`이 `None`이면 위험한 말이 아니므로 할 일·일반 대화로 넘깁니다
- 사기 유형: 가족·지인 사칭, 검찰·경찰·금융기관 사칭, 고수익 투자, 대출 미끼, 로맨스 스캠, 당첨·환급 미끼, 앱 설치·인증번호 요구, 그 밖의 돈·개인정보 요구
- 단계: 이미 거절함(`refused`) / 받았음(`received`) / 따르려 함(`about_to_act`) / 이미 따름(`already_acted`)
  - **거절했으면 보호자에게 알리지 않고** "잘하셨어요"만 합니다 (감시 느낌 줄이기)
  - severity: 따르려 하거나 이미 따랐으면 `high`. 받기만 했으면 그날 바로 돈이 나가는 유형(가족 사칭, 기관 사칭, 앱·인증번호)은 `high`, 나머지는 `medium`
- **severity와 보호자에게 보일 설명(`reason`)은 코드가 정합니다.** 모델에게는 유형·단계만 받습니다 (모델이 지어낸 글이 보호자에게 가지 않게)
- LLM 판단 확신이 낮으면(`low`) 알리지 않습니다. LLM 호출이 실패하거나 늦으면(8초 × 2번) 규칙 안전망만으로 알립니다. 안전망은 LLM 없이 보호자에게 긴급 푸시를 보내므로 좁게 잡았습니다 ("딸이 택배 보냈대", "병원 검사 결과 보내 준대"는 걸리지 않음)
- 문지기는 넓게 잡되, 흔한 낱말 안에 든 짧은 말("기억"의 "억", "건강검사"의 "검사", "사진 보내"의 "보내", "경찰서", "택배")에는 걸리지 않게 했습니다. 일상 대화마다 LLM을 부르지 않기 위해서입니다
- 경고는 탓하지 않고 할 일 하나만 말합니다: "돈을 보내거나 번호를 알려 주기 전에 꼭 가족에게 먼저 확인해 주세요". 이미 보냈다면 112나 은행에 바로 전화하도록 안내합니다
- **보호자에게 알렸으면 숨기지 않고** "보호자분께도 알려 드렸어요"라고 말합니다. B가 응답하지 않았거나 보호자에게 못 갔으면 그렇게 말하지 않습니다
- 같은 대화에서 **같은 유형의 사기**로 경고를 되풀이하지 않습니다. 더 위급해졌을 때(`medium` → `high`)만 새로 알리고, 다른 유형의 사기는 따로 알립니다
- 어르신 선택: "확인해 볼게"(`guardian_check_requested`), "전화 걸어 줘"(`guardian_call_requested`), "괜찮아", "아니", "싫어"(`dismissed`). 섞이면 확인 쪽으로 봅니다. 그냥 "네"·"아니"는 짧은 대답일 때만 선택으로 봅니다 ("내일 치과 예약해 줘"의 "해 줘"는 동의가 아님)
- "네?"처럼 되물으면 한 번 다시 묻습니다. 대답이 아닌 말("내일 치과 예약해 줘")은 붙잡지 않고 할 일·일반 대화로 넘기며, 화면 버튼(#27)의 `respond()`나 대답 없음 `expire()`(`no_response`)를 기다립니다
- **대답을 기다리는 동안에도 감지는 계속합니다.** "알았어, 그래도 지금 은행 가서 보낼게", "벌써 인증번호 알려줬어"처럼 더 위급해지면 새로 알리고, 앞 알림에는 그 대답(없으면 `no_response`)을 보내서 B에 `pending`으로 남지 않게 합니다
- B가 응답하지 않아도 경고는 그대로 하고, 보내지 못한 4-1·4-2는 `flush()`에서 **같은 `request_id`로** 다시 보냅니다. 사용자 없음·형식 거절처럼 다시 보내도 같은 실패는 다시 보내지 않습니다 (원문이 B로 되풀이해 가지 않게)
- 발화 원문은 로그에 남기지 않습니다. 감지 기록(`events`)에도 원문은 없고 유형·단계·severity·선택만 남깁니다 (원문은 B에 `evidence.text`로만 감, 명세 4)

### 응급 감지 (#26)

- 유형: 넘어짐, 가슴 통증·답답함, 숨쉬기 힘듦, 말이 어눌함·몸 한쪽 힘 빠짐, 쓰러짐·정신 잃음, 크게 다침·피, 목에 걸림, 불·연기·가스, 함께 있는 분이 위급함, 죽고 싶다는 말, 그 밖의 도움 요청
- 단계: 지금 심함(`acute`) / 지금이지만 견딜 만함(`mild`) / 이미 지나 괜찮음(`past`, 알리지 않음)
- severity: `acute`는 `high`. `mild`라도 시간이 중요한 유형(가슴, 숨, 말·마비, 쓰러짐, 목에 걸림, 불·가스, 다른 분, 죽고 싶다)은 `high`, 넘어짐·다침만 `medium`
- **진단하지 않습니다.** 보호자용 설명은 어르신이 말한 사실만 적습니다 ("뇌졸중 의심" X → "말이 어눌하거나 몸 한쪽에 힘이 없다고 하심"). 어르신에게도 병명을 말하지 않고, 누구나 할 수 있는 것("무리해서 일어나지 마세요", "다친 곳을 천으로 꾹 눌러 주세요", "밖으로 나가 주세요")과 연결 제안만 합니다
- 놓치면 안 되므로 사기와 달리 LLM 확신이 낮아도(`low`) 알리고, "헷갈리면 응급 쪽으로" 판단하게 했습니다. 관용 표현("더워 죽겠어", "배불러 죽겠어")과 마음의 답답함은 응급이 아닙니다
- 보호자에게 갔으면 "119에 연결해 드릴까요, 보호자분께 전화해 드릴까요?", **못 갔으면(보호자 없음, 발송 실패, B 장애) "지금 119에 전화해 주세요"**로 안내합니다 (명세 4-1)
- 어르신 선택: "119 불러 줘"(`call_119_requested`), "딸한테 전화해 줘"(`guardian_call_requested`), "괜찮아"(`dismissed`, 응급은 B가 severity를 그대로 둠), 대답 없음 `expire()`(`no_response`, B가 `high`로 올림). 119와 보호자가 함께 나오면 119로 봅니다. 그냥 "네"는 한쪽만 물었을 때만 그쪽으로 보고, 둘 다 물었으면 119만 다시 묻습니다 (그다음 "네"는 119)
- "안 괜찮아"는 괜찮다는 뜻이 아니라서 다시 묻고, "119는 부르지 마", "아들한테 연락하지 마"는 그 전화를 거는 요청으로 보지 않습니다 ("아들한테 연락하지 말고 119 불러"는 119)
- "119 불러 줘"처럼 분명히 고른 대답은 그 자체가 도움 요청이라 응급 감지를 다시 돌리지 않습니다 (새 알림이 또 나가지 않게). "어제 넘어졌었는데, 아들이라며 돈 보내래"처럼 지난 응급 뒤의 사기는 따로 봅니다
- 전화를 걸어야 하는 선택이면 `SafetyConversation.action`(`call_119` / `call_guardian` / `call_109`)에 남기고, 앱(#27)이 연결합니다
- **죽고 싶다는 말**: 보호자에게 `high`로 알리고, 어르신에게는 "혼자 견디지 않으셔도 돼요. 109에 전화하시면 언제든 이야기를 들어 줘요"와 보호자 전화를 제안합니다. 지난 일처럼 말해도 알립니다. 109를 고르면 4-2에 `helpline_requested`로 보냅니다 (#109. `call_119_requested`로 보내면 보호자가 구급차를 부른 줄 압니다). A 안에서는 앱 버튼과 같은 `helpline_109`로 부릅니다

### 테스트 문장 세트

- [`samples/fraud_cases.json`](samples/fraud_cases.json): 알려야 할 문장 24개, 거절한 사기 3개, 사기 아닌 문장 20개. 사기 아닌 문장은 용돈·적금·공과금·사기 뉴스처럼 헷갈리기 쉬운 것으로 골랐습니다
- [`samples/emergency_cases.json`](samples/emergency_cases.json): 알려야 할 문장 26개, 이미 지난 응급 3개, 응급 아닌 문장 20개. 응급 아닌 문장은 관용 표현("더워 죽겠어"), 가벼운 아픔, 남의 일·뉴스, 마음의 답답함처럼 헷갈리기 쉬운 것으로 골랐습니다
- 모두 지어낸 문장입니다

```bash
cd server
python -m unittest tests.test_safety      # CI: 문지기가 사기 문장을 하나도 놓치지 않는지 등 (LLM 안 부름)
pip install -r requirements.txt
python -m companion.safety.eval --show-misses                   # 사기: 실제 Haiku로 감지율·오탐률 (ANTHROPIC_API_KEY, 비용 있음)
python -m companion.safety.eval --kind emergency --show-misses  # 응급
```

사기 결과 (2026-11-27, Claude Haiku 5.5, effort medium, 47문장 한 번):

| 감지율 | 오탐률 | 거절한 사기를 칭찬으로 | 유형 맞춤 |
| --- | --- | --- | --- |
| 100% (24/24) | 0% (0/20) | 100% (3/3) | 92% (22/24) |

유형이 다른 2개(`rem-2` 카드 결제 취소하려면 앱 설치, `oth-1` 모르는 사람이 주민번호 확인)는 모두 알림은 나갔고, 기관 사칭으로도 볼 수 있는 문장입니다. 문장 수가 적어서 실제 대화 기록이 생기면(#18) 문장을 늘려 다시 잽니다.

### 정해야 할 것

- 무응답(`no_response`)으로 볼 시간 (명세 4의 30초?). 화면(#27)·음성 연결 때 `expire()`를 부르는 타이머를 붙입니다
- `flush()`를 언제 부를지 (다음 턴, 백그라운드 작업). 서버 스택(#1)이 정해지면 붙입니다
- 확신이 `medium`인 판단도 보호자에게 알릴지 (지금은 알림). 테스트 세트 결과를 보고 정합니다

## 대화 사용량과 마무리 (#24, 명세 6)

무료 등급의 하루 대화 횟수를 넘으면 숫자 없이 따뜻하게 대화를 마무리합니다. **사기·응급 감지는 한도와 상관없이 항상 동작합니다.**

| 파일 | 하는 일 |
| --- | --- |
| [`companion/conversation.py`](companion/conversation.py) | 말 한 마디의 처리 순서: **안전 감지 → 사용량 → 할 일 → (없으면) 일반 대화**. 대화가 바뀌면 대화마다 쓰는 흐름을 새로 만듦 |
| [`companion/usage/gate.py`](companion/usage/gate.py) | 대화 경계(첫 마디에 시작, 10분 침묵 뒤 새 대화)와 6-1 확인·6-2 기록 |
| [`companion/usage/b_client.py`](companion/usage/b_client.py) | `GET /usage/{user_id}/today`(2초, 재시도 없음), `POST /usage/conversations` |
| [`companion/usage/queue.py`](companion/usage/queue.py) | 보내지 못한 6-2 기록을 모아 두는 A 서버 큐 (DB 또는 파일에 저장, 24시간 안에 같은 `request_id`로 다시 보냄) |
| [`companion/usage/speech.py`](companion/usage/speech.py) | 마무리 인사 |

### 지키는 규칙

- **대화 1회**: 어르신이 첫 마디를 한 때 시작하고, 말이 10분 이상 없다가 다시 말하면 새 대화입니다 (명세 6, 명세 2와 같은 기준)
- **안전 감지가 먼저입니다.** `TurnRouter`는 사용량을 확인하기 전에 사기·응급 감지를 돌립니다. 한도를 다 쓴 뒤에도 감지·경고·보호자 알림은 그대로 나가고, 사용량 확인 때문에 경고가 늦어지지 않습니다
- **세지 않는 것**: 사기·응급 경고와 그 대답만 오간 대화, 마무리 인사. 새 대화에서 **안전 감지가 받지 않은 첫 마디**에서만 6-1로 확인하고, 허용되면 그때 6-2로 한 번 기록합니다
- A는 `remaining`으로 계산하지 않고 `allowed`만 봅니다 (명세 6-1). 등급·체험 기간 규칙은 B 한 곳에만 있습니다
- **B 장애 때는 대화를 허용합니다** (명세 6 권장). 6-1이 실패하거나 2초 안에 답이 없으면 재시도하지 않고 허용합니다. 6-2는 대화 턴 안에서 한 번만 짧게 보내 보고, 안 되면 큐에 넣어 나중에 공통 규칙(1·3·10초 재시도)으로 같은 `request_id`를 다시 보냅니다(`UsageGate.flush()`). 큐는 앱이 아니라 A 서버 파일에 있어서(`RecordQueue(path)`, 어르신마다 파일 하나) 서버를 다시 켜도 남습니다. 형식 거절(400)은 큐에 넣지 않고, 408·429는 버리지 않고 다시 보냅니다
- 이미 시작한 대화는 끊지 않습니다. 6-2 결과가 `allowed: false`여도 지금 대화는 이어 가고, 다음 대화부터 마무리합니다
- 마무리 인사에는 **횟수·토큰 같은 숫자를 넣지 않습니다**: "오늘은 이야기를 많이 나눴네요. 푹 쉬시고 내일 또 이야기해요. 몸이 불편하거나 급한 일이 있으면 언제든 말씀해 주세요." 마무리한 뒤에도 같은 대화에서 계속 말씀하시면 짧은 인사로 바꿉니다
- 마무리 중에도 자정(`resets_at`)이 지나면 다시 확인합니다
- `404 USER_NOT_FOUND`(탈퇴 등)면 대화를 시작하지 않습니다 (6-1이 실패해서 몰랐어도 6-2에서 404면 같음)
- 자정 뒤 다시 열린 대화는 새 날의 대화 1회로 기록합니다 (새 `request_id`, `started_at`은 다시 연 시각)
- 대화가 바뀔 때 앞 대화의 긴급 알림 마무리(무응답 보내기, 못 보낸 알림 다시 보내기)는 새 대화를 막지 않게 뒤에서 하고, 그래도 못 보낸 것은 `TurnRouter.flush()`로 다시 보냅니다
- 6-2 본문에는 대화 원문이 없습니다 (`request_id`, `user_id`, `conversation_id`, `started_at`)

### 확인 방법

```bash
cd server
python -m unittest tests.test_usage
```

B mock(`tools/mocks/user_mock.py --free-limit 2`, PR #69)에 실제 HTTP로 붙여서, 대화 1·2는 기록되고(`used` 1 → 2) 대화 3부터는 마무리 인사가 나오며, 그 뒤에도 사기 문장은 감지되는 것을 확인했습니다.

### 정해야 할 것 (#68)

- 무료 하루 한도, 날짜 경계 시각, "대화 1회" 길이 상한, 할 일 알림에 답하는 짧은 대답을 셀지 (명세 6 안건 그대로)
- 남은 횟수를 어르신에게 알릴지 (지금은 알리지 않음. 마지막 1회일 때만 말로 알리는 안도 있음)
- `UsageGate.flush()`를 언제 부를지 (백그라운드 작업). 서버 스택(#1)이 정해지면 붙입니다

## 말벗 대화 (#21)

안전 감지·사용량·할 일이 답하지 않은 말에 Claude가 말벗으로 답합니다. 대화 한 마디를 받는 임시 API와 대화 기록 저장도 여기 있습니다.

| 파일 | 하는 일 |
| --- | --- |
| [`companion/service.py`](companion/service.py) | `CompanionSession`: 어르신 한 분의 세션. `TurnRouter`(안전 → 사용량 → 할 일) 다음에 아무도 답하지 않으면 말벗이 답하고, 양쪽 말을 모두 기록. `build_session()`은 실제 Claude·B에 붙임 |
| [`companion/chat/engine.py`](companion/chat/engine.py) | 말벗 답 (Claude Haiku 5.5, effort `low`). 이 대화의 모든 말(다른 기능이 한 말 포함)을 맥락으로 보냄 |
| [`companion/chat/persona.py`](companion/chat/persona.py) | 페르소나 프롬프트와 대화마다 바뀌는 정보 (호칭, 날짜·시각, 연결된 가족, 오늘 앞선 대화 몇 마디) |
| [`companion/chat/guard.py`](companion/chat/guard.py) | 의료 표현 검사, 음성으로 읽기 좋게 다듬기 (목록·마크다운·이모지 지움) |
| [`companion/chat/store.py`](companion/chat/store.py) | 대화 기록. `DATABASE_URL`이 있으면 DB(`DbConversationLog`), 없으면 사용자·날짜마다 JSON 파일 하나. 둘 다 **하루 요약 배치(#29)가 읽는 형식 그대로** 꺼낼 수 있음 |
| [`companion/users.py`](companion/users.py) | 명세 7 `GET /users/{user_id}` (호칭·보호자 관계). 2초, 재시도 없음, 5분 캐시 |
| [`companion/api_server.py`](companion/api_server.py) | 대화 API `POST /conversation/turns`, `GET /recommendations`, `GET /health` (FastAPI + uvicorn, `--docs`로 켜면 `/docs`에 문서) |

### 지키는 규칙

- **검사를 통과한 답만 내보냅니다.** "치매", "진단", "증상", "보청기", "난청" 같은 진단처럼 들리는 말이 있으면 쓰지 말아야 할 말만 알려 주고 한 번 다시 쓰게 합니다(대화 끝 system 메시지, 나쁜 답은 다시 보내지 않음). 그래도 있으면 "그러셨군요. 조금 더 이야기해 주시겠어요?"로 답합니다. "병원이나 보건소에서 상담해 보세요" 같은 권유는 허용합니다
- 그래서 스트리밍은 쓰지 않습니다 (검사 전에 읽기 시작하면 막을 수 없음). 음성 연결(#20) 때 문장 단위로 검사하며 읽는 방식을 다시 봅니다
- API 오류·거절·잘림이면 미리 정한 짧은 말로 답합니다. 잘린 답은 읽지 않습니다
- 할 일 등록 제안은 말벗이 하지 않습니다 (할 일 흐름이 따로 여쭘, 벤치에서 Haiku가 제안을 되풀이함). 하지 않은 일(등록, 가족에게 알림)을 했다고 말하지 않습니다
- 호칭은 명세 7 `display_name`을 그대로 씁니다. 조회가 실패하면 "어르신"
- 대화 기록은 `DATABASE_URL`이 있으면 DB의 `companion` 스키마에(아래 "저장"), 없으면 `../.conversations/`(저장소 밖으로 안 나감, `.gitignore`)에 남깁니다. 대화는 시작한 날의 파일에 들어가고, 파일이 깨졌으면 `.broken-시각.json`으로 옮겨 두고 새로 시작합니다 (읽기만 실패하면 파일을 건드리지 않음). 로그에는 대화 원문을 남기지 않습니다

### 실행

```bash
python tools/mocks/user_mock.py     # 명세 6·7 (8042)
python tools/mocks/todo_mock.py     # 명세 1 (8045)
python tools/mocks/alert_mock.py    # 명세 4 (8049)
python tools/mocks/meetup_mock.py   # 명세 2 관심사·5 모임 목록 (8057)
cd server
python -m companion.chat.demo                        # 터미널에서 글자로
python -m companion.api_server --docs                # http://127.0.0.1:8040 (API 문서: /docs)
curl -X POST http://127.0.0.1:8040/conversation/turns -H "Content-Type: application/json" \
     -d '{"user_id": "u_123", "text": "오늘 손주가 다녀갔어요", "message_id": "m_1"}'
# → {"reply": "...", "handled_by": "chat", "conversation_id": "c_...", "action": null, "warning": null}
curl -X POST http://127.0.0.1:8040/conversation/safety-choice -H "Content-Type: application/json"      -d '{"user_id": "u_123", "choice": "call_119_requested", "message_id": "m_2"}'   # 경고 화면 버튼 (#27)
curl "http://127.0.0.1:8040/recommendations?user_id=u_123"   # 오늘의 추천 (#33, 아래)

python -m companion.reports.batch ../.conversations/u_123_2026-11-30.json   # 그날 기록으로 하루 요약
```

`handled_by`는 `safety` / `usage` / `todos` / `chat`, `action`은 앱이 걸 전화(`call_119` / `call_guardian` / `call_109`)입니다. `warning`은 대답을 기다리는 사기·응급 경고(`{"type": "fraud" | "emergency", "choices": [...]}`, 없으면 `null`)로, 앱은 이것이 있는 동안 경고 화면(#27)을 띄웁니다. `choices`는 명세 4 `user_response` 값(사기: `guardian_check_requested`·`guardian_call_requested`·`dismissed`, 응급: `call_119_requested`·`guardian_call_requested`·`dismissed`, 죽고 싶다는 말: `guardian_call_requested`·`helpline_109`·`dismissed`)이고, 버튼을 누르면 `POST /conversation/safety-choice`로 보냅니다. 말로 고른 것과 똑같이 B에 4-2를 보내고 `/conversation/turns`와 같은 모양으로 답합니다. 기다리는 경고가 없으면(이미 말로 골랐거나 대화가 끝남) 409 `NO_WARNING`, 지금 경고의 `choices`에 없는 값이면 409 `CHOICE_NOT_OFFERED`(B에 보내지 않음)이고, 앱은 둘 다 경고 화면을 닫습니다. 인증이 아직 없어서(#39) 기본으로 이 컴퓨터에서만 받습니다. 설정은 명령줄 인자나 환경 변수(`PORT`, `COMPANION_HOST`, `DATABASE_URL`, `COMPANION_LOG_DIR`, `COMPANION_QUEUE_DIR`, `B_TODOS_URL`·`B_ALERTS_URL`·`B_USERS_URL`·`B_INTERESTS_URL`·`B_MEETUPS_URL`, `COMPANION_WEATHER_URL`(`off`면 날씨 없이), `COMPANION_DOCS=1`, `COMPANION_CORS_ORIGINS`)로 줍니다. `--cors-origin`(쉼표로 여럿은 `COMPANION_CORS_ORIGINS`)은 앱을 웹(`npm run web`)으로 띄워 개발할 때만 씁니다. 폰 앱은 CORS를 보지 않아서 배포 서버에는 주지 않습니다. B 서버 키는 환경 변수 `B_SERVER_KEY`로만 주고, 있으면 B를 부를 때마다 `Authorization: Bearer …`로 보냅니다 (B 배포 서버는 키가 없거나 틀리면 401. 그때 A는 요청을 버리지 않고 나중에 다시 보냄) (배포용, `python -m companion.api_server --help`). `message_id`는 필수이고, 같은 값으로 다시 보내면 처리하지 않고 같은 답을 돌려줍니다(앱이 응답을 못 받아 다시 보낼 때 "네"가 두 번 처리되지 않게). B에 못 보낸 긴급 알림·사용량 기록은 서버가 30초마다 다시 보냅니다. 같은 주기에 10분 넘게 말이 없는 대화를 끝난 것으로 보고 관심사를 보냅니다 (아래).

### 저장 (#18)

`DATABASE_URL`(또는 `--database-url`)을 주면 아래 셋을 PostgreSQL(Supabase)의 **`companion` 스키마**에 둡니다 ([`db/companion.sql`](db/companion.sql), B는 읽지 않음). VM을 다시 만들거나 옮기면 디스크가 사라지므로 **배포 서버는 꼭 줍니다**. 주지 않으면 지금처럼 파일입니다 (로컬 개발).

| 무엇 | 테이블 | 파일일 때 |
| --- | --- | --- |
| 대화 기록 [민감] | `conversations`, `turns` | `../.conversations/` |
| B에 못 보낸 6-2 사용량 기록 | `usage_queue` | `../.queue/` |
| B에 못 보낸 긴급 알림(4-1)·어르신 선택(4-2) [민감] | `alert_outbox` | 없음 (메모리에만 → 서버를 다시 켜면 사라졌음) |

- 스키마는 서버가 켜질 때 넣습니다 (여러 번 넣어도 같음). 넣지 못하면 서버를 켜지 않습니다
- 긴급 알림은 **못 보낸 것이 남아 있는 동안만** 한 줄을 두고 다 보내면 지웁니다. 서버를 다시 켜면 꺼진 서버가 남긴 줄을 넘겨받아 같은 `request_id`로 보냅니다 ([`companion/safety/outbox.py`](companion/safety/outbox.py)). 배포 중 새 서버가 켜진 뒤에 옛 서버가 남기고 꺼진 줄도, 2분 동안 아무도 손대지 않으면 30초 주기에 넘겨받습니다. 배포 중 잠깐 두 서버가 같이 보내도 B가 같은 `request_id`를 새로 만들지 않아 알림은 하나입니다
- 두 서버가 한 줄을 같이 다룰 때(배포 중): 대화를 가진 옛 서버는 아는 것(4-2 등)을 **더하기만** 하고 줄의 주인을 되찾지 않습니다. 넘겨받은 서버는 30초마다 DB에서 새로 읽어 보내고, 읽은 뒤 줄이 바뀌었으면(`version`) 지우지 않고 다음 차례에 다시 읽습니다. 그래서 넘겨받은 뒤 옛 서버에서 생긴 4-2도 사라지지 않습니다
- B에 못 보낸 6-2는 어르신 세션과 상관없이 **서버 전체에서 30초마다** DB 큐를 보냅니다 (`PendingRecords`). 세션은 그분이 다시 말해야 생겨서, 세션에서만 보내면 재배포 전에 쌓인 기록이 그분이 다시 말할 때까지 B에 가지 않습니다
- DB가 멈춰도 대화는 이어 가고, **대답이 늦어지지 않습니다**: 연결이 안 되면(연결 빌리기 3초 초과) 그때부터 30초 동안은 DB를 부르지 않고 바로 실패로 봅니다(회로 차단기, [`companion/db.py`](companion/db.py)). 그동안 대화 기록은 메모리에 순서대로 두고(이번 대화의 맥락에도 들어감) DB가 살아나면 넣습니다. 6-2와 긴급 알림은 메모리에서 계속 다시 보냅니다
- 서버와 DB(서울) 사이 왕복이 Render 싱가포르 기준 70~80ms였고(VM은 국내라 더 짧을 것) 말 한 마디를 기록할 때 한 문장(왕복 한 번)으로 넣습니다
- 쿼리를 서버에 미리 준비시키지 않습니다(`prepare_threshold=None`). Supabase 풀러의 transaction 모드(6543)에서도 되게 하려고입니다
- PostgreSQL text에 넣을 수 없는 NUL 문자는 빼고 저장합니다. 로그에는 원문을 남기지 않습니다
- 대화 기록 보관 기간·암호화는 아직 정하지 않았습니다 (#18 "민감정보 취급 방침")

```bash
# 테스트 (tests/test_db.py, 실제 PostgreSQL. 주소가 없으면 건너뜀, CI는 postgres:17로 돌림)
docker run -d --name companion-test-pg -e POSTGRES_PASSWORD=postgres -e POSTGRES_DB=companion_test -p 55432:5432 postgres:17
TEST_DATABASE_URL=postgresql://postgres:postgres@localhost:55432/companion_test python -m unittest discover -s tests -t .
```

### 정해야 할 것

- 응답 지연: 지금은 할 일 추출(약 1초)을 마친 뒤 말벗을 불러서 말벗 답이 2~4초 걸립니다. 할 일 추출과 말벗을 동시에 부르는 것을 음성 연결(#20) 때 봅니다
- 대화 품질: 실제 Claude로 돌려 보면 가끔 4문장 넘게 말하거나 앞 질문을 다시 묻습니다. #17 벤치의 대화 품질 점수처럼 어르신·팀원과 대화 샘플을 읽고 프롬프트를 고칩니다
- 대화 기록을 DB(#3 스키마)로 옮기는 시점과 보관 기간

## 취미·관심사 (#23)

대화에서 어르신이 **지금 즐기는 취미·활동**을 뽑아 B 프로필에 넣습니다 (명세 2 `POST /interests`). 모임 추천(명세 5)의 재료입니다.

| 파일 | 하는 일 |
| --- | --- |
| [`companion/interests/flow.py`](companion/interests/flow.py) | 대화 하나의 관심사 모으기. 대화 중에는 어르신의 말을 모으기만 하고, 대화가 끝나면 한 번에 뽑아서 보냄 |
| [`companion/interests/extract.py`](companion/interests/extract.py) | 대화 하나의 말에서 관심사 추출. Claude Haiku 5.5 + 구조화 출력. 명세 2 "관심사로 보는 것"과 같은 기준 |
| [`companion/interests/b_client.py`](companion/interests/b_client.py) | `POST /interests`. 대화가 끝난 뒤라 공통 규칙대로 재시도 (1·3·10초) |

### 지키는 규칙

- **대화가 끝난 뒤 한 번** 보냅니다 (명세 2). 끝나는 때는 명세 6과 같은 기준입니다: 다음 말이 10분 넘게 뒤에 오면 새 대화가 시작되면서 앞 대화를 보내고, 다시 말씀하지 않으시면 서버의 30초 주기(`flush()`)가 10분 침묵을 보고 보냅니다. 대화 경계는 `usage/gate.py`의 `is_over()` 한 곳에서만 판단합니다
- 10분 침묵으로 끝날 때도 새 대화가 시작될 때와 **같은 마무리**를 합니다: 대답을 기다리던 사기·응급 경고는 무응답(`no_response`)으로 B에 보냅니다. 어르신이 다시 말씀하지 않으셔도 보호자 화면에 무응답이 남습니다
- 대화 중에 LLM·B를 부르지 않아서 대화를 느리게 하지 않고, "기억해 둘게요"라고 말하지 않습니다 (명세 2, 임시)
- 사용량을 통과한 말만 모읍니다. 사기·응급 경고와 그 대답, 마무리 뒤의 말은 관심사 추출에 보내지 않습니다
- 넣지 않는 것: 장소, 가족·사람, 일정·할 일, 돈, 건강·치료, 종교·정치, 예전에 하던 취미, 해 보고 싶다는 바람, 그만둔 것, 다른 사람의 취미
- `original_text`는 모델이 옮겨 쓴 글이 아니라 **어르신이 한 말 그대로**를 넣습니다 (모델은 몇 번째 말인지만 답함). 이름은 1~20자, 같은 이름은 한 번, 한 번에 5개까지 (명세 2 형식)
- 뽑기나 보내기가 실패하면 **버립니다** (명세 2 "B 장애 시"). 다음 대화에서 다시 나오면 그때 보냅니다. 보냈든 못 보냈든 모은 말은 지웁니다
- 로그에는 관심사 이름·원문을 남기지 않고 결과 개수만 남깁니다

### 정해야 할 것

- 명세 2 "회의에서 정할 것" 그대로 (어르신에게 먼저 물을지, 예전에 하던 취미를 넣을지 등). 지금은 예전 취미를 넣지 않습니다
- AI의 말 없이 어르신의 말만 보냅니다. "그림 좋아하세요?" → "응"처럼 대답만 한 경우는 못 뽑습니다. 필요하면 AI의 말도 맥락으로 넣습니다

## 오늘의 추천 (#33)

최근 대화에 맞는 활동 2~3개를 고르고, 근처 모임이 있으면 붙입니다 (명세 5). 홈 추천 카드(#34)가 `GET /recommendations?user_id=`로 가져갑니다.

| 파일 | 하는 일 |
| --- | --- |
| [`companion/recommend/engine.py`](companion/recommend/engine.py) | 최근 대화 → 활동 → 근처 모임. 모자라면 저장된 관심사(명세 2)에 맞는 모임으로 채움 |
| [`companion/recommend/ideas.py`](companion/recommend/ideas.py) | 최근 3일 어르신의 말로 활동 고르기. Claude Haiku 5.5 (effort `medium`) + 구조화 출력 |
| [`companion/recommend/b_client.py`](companion/recommend/b_client.py) | `GET /meetups/recommendations`. 2초, 재시도 없음, 캐시 없음 (명세 5) |
| [`companion/recommend/speech.py`](companion/recommend/speech.py) | 모임 안내 문장(B 응답 그대로), 돈 이야기 안내, 건강 효과 표현 검사 |

```
GET /recommendations?user_id=u_123
→ {"recommendations": [{"activity": "수중 걷기", "kind": "health", "say": "물속에서 천천히 걷는 활동이에요. …",
                        "meetup": {"meetup_id": "mt_16", "title": "…", "place_name": "…", "starts_at": "…", …},
                        "meetup_say": "12월 6일 일요일 오전 10시에 역삼문화센터 수영장에서 '…' 모임이 있대요. 자리가 4개 남았어요.",
                        "notice": "모임에서 돈을 빌려 달라거나 투자하라는 사람이 있으면 바로 알려 주세요.",
                        "speech": "(say + meetup_say + notice, 소리 내어 읽을 전체 문장)"}]}
```

`kind`: `health`(몸 상태) / `mood`(기분) / `hobby`(취미) / `weather`(날씨) / `daily`(그 밖) / `interest`(대화가 아니라 저장된 관심사에 맞는 모임)

### 오늘 날씨 (#32)

추천을 만들 때 명세 7 `area_name`("서울 강남구")의 오늘 날씨를 한 줄로 넣습니다: "흐림, 최저 영하 3도·최고 5도, 비나 눈 올 확률 60%" (비·눈 확률은 30% 이상일 때만).

| 파일 | 하는 일 |
| --- | --- |
| [`companion/weather/areas.py`](companion/weather/areas.py) | 시·구 → 위경도. 표에 없으면 뒤에서부터 한 마디씩 떼어 찾음 ("경기 화성시 동탄구" → "경기 화성시" → "경기") |
| `companion/weather/areas.json` | 시·구 282곳의 가운데 좌표. [`tools/weather/build_areas.py`](../tools/weather/build_areas.py)가 통계청 2018 시·군·구 경계로 만듦 (2018 뒤 바뀐 곳은 그 파일의 `CHANGES`) |
| [`companion/weather/client.py`](companion/weather/client.py) | Open-Meteo 하루 예보. 2초, 재시도 없음 |

- **같은 좌표·같은 날은 하루에 한 번만** 받습니다. 추천은 날씨 문장이 바뀌면 활동을 다시 만들어서(Claude 호출), 낮에 예보가 1도 바뀔 때마다 다시 부르지 않게 합니다. 실패는 10분만 기억하고 그동안 날씨 없이 추천합니다
- Open-Meteo에는 **시·구 가운데 좌표와 날짜만** 보냅니다. 사용자 ID·지역 이름은 보내지 않고, 로그에도 지역을 남기지 않습니다
- 지역을 정하지 않았거나(`area_name: null`), B 조회가 실패했거나, 날씨를 받지 못하면 날씨 없이 추천합니다
- Open-Meteo는 데이터 출처 표시(CC BY 4.0)가 필요합니다. 홈 추천 카드(#34)를 만들 때 "날씨: Open-Meteo"를 적습니다

### 지키는 규칙

- **건강 효과나 몸 상태를 말하지 않습니다** (명세 5). 프롬프트로 막고, 그래도 "치료", "효과", "통증", "무릎" 같은 말이나 진단처럼 들리는 말이 있으면 그 추천은 내보내지 않습니다. 로그에는 걸린 낱말도 남기지 않고 개수만 남깁니다
- **모임의 사실(날짜·시각·장소·자리)은 B 응답 그대로** 씁니다. Claude는 활동을 권하는 말만 쓰고 모임 문장은 쓰지 않습니다. 값이 하나라도 이상한 모임은 읽지 않습니다
- 모임 검색(`hobby` 쿼리)에는 활동 이름만 넣고 **건강 상태는 넣지 않습니다** (명세 5)
- 추천만 합니다. 참여 신청은 어르신이 앱 화면에서 직접 합니다 (명세 5, 임시)
- 모임을 처음 추천할 때 돈 이야기 안내를 한 번 붙입니다 (세션마다 한 번, 서버를 다시 켜면 다시 한 번)
- B가 안 되면 모임 없이 활동만 (이번 추천에서는 B를 더 부르지 않음), B에 사용자가 없으면 추천하지 않습니다
- 활동은 어르신이 새로 말씀하시기 전까지 다시 만들지 않습니다 (LLM 호출을 아낌). 모임은 자리 수가 바뀌어서 매번 조회합니다

### 정해야 할 것

- 명세 5 "회의에서 정할 것" 그대로 (돈 이야기 안내를 얼마나 자주 할지 등)
- 날씨 이용 조건: Open-Meteo 무료 API는 비상업 용도만 됩니다. 이 프로젝트는 상업 서비스로 내지 않아서 무료 API를 씁니다 (아래 "오늘 날씨")
- 대화 중에 말로 추천할지 (지금은 홈 카드만). 그때는 "관심 없다고 하면 같은 대화에서 다시 권하지 않음"(명세 5)을 대화 흐름에 넣습니다
