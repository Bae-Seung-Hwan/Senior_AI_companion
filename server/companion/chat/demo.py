"""말벗 대화 전체(안전 감지 → 사용량 → 할 일 → 말벗)를 터미널에서 글자로 해 보는 데모 (#21).

B mock 세 개를 먼저 띄워 둔다 (api_server.py 맨 위 참고). 대화 기록은 ../.conversations/에 남는다.

    cd server
    python -m companion.chat.demo --user u_123

ANTHROPIC_API_KEY(또는 ant auth login)가 필요하다. 끝내려면 빈 줄 또는 Ctrl+C.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from ..service import build_session


def main():
    ap = argparse.ArgumentParser(description="말벗 대화 데모 (#21)")
    ap.add_argument("--user", default="u_123")
    ap.add_argument("--log-dir", type=Path, default=Path("../.conversations"))
    args = ap.parse_args()

    session = build_session(args.user, log_dir=args.log_dir, queue_path=None)
    print("어르신 역할로 말해 보세요. (예: 오늘 손주가 다녀갔어요 / 내일 세 시에 치과 가야 해)")
    try:
        while True:
            text = input("\n어르신> ").strip()
            if not text:
                break
            reply = session.handle(text)
            extra = f" [전화: {reply.action}]" if reply.action else ""
            print(f"AI({reply.handled_by})> {reply.text}{extra}")
    except (KeyboardInterrupt, EOFError):
        pass


if __name__ == "__main__":
    main()
