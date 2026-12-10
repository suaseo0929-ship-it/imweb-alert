# 아임웹 작업 의뢰 새 글 알림봇 (텔레그램)
import json, os, sys, urllib.request, urllib.parse
from playwright.sync_api import sync_playwright

URL = "https://www.imweb.me/expert/project"
SEEN_FILE = "seen.json"
TOKEN = os.environ["TELEGRAM_TOKEN"]
CHAT_ID = os.environ["TELEGRAM_CHAT_ID"]
STATUSES = ("모집중", "모집마감", "매칭완료")


def send(text):
    data = urllib.parse.urlencode({
        "chat_id": CHAT_ID,
        "text": text,
        "disable_web_page_preview": "true",
    }).encode()
    urllib.request.urlopen(
        f"https://api.telegram.org/bot{TOKEN}/sendMessage", data=data, timeout=20
    )


def get_projects():
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(
            locale="ko-KR",
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36",
        )
        page.goto(URL, wait_until="domcontentloaded", timeout=60000)
        try:
            # '모집중' 글자가 화면에 나타날 때까지 최대 30초 기다리기
            page.wait_for_function(
                "document.body && document.body.innerText.includes('모집중')",
                timeout=30000,
            )
        except Exception:
            pass
        page.wait_for_timeout(2000)
        text = page.inner_text("body")
        browser.close()

    lines = [l.strip() for l in text.splitlines() if l.strip()]
    projects = []
    for i, line in enumerate(lines):
        # '모집중' 표시가 붙은 카드만 찾기
        if not (line.startswith("모집중") and len(line) <= 10):
            continue
        j = i + 1
        while j < len(lines) and lines[j] == "내 의뢰":
            j += 1
        if j >= len(lines) or lines[j].startswith(STATUSES):
            continue  # 상단 필터 버튼 등은 건너뛰기
        title = lines[j]
        desc = ""
        if j + 1 < len(lines) and not lines[j + 1].startswith(STATUSES):
            desc = lines[j + 1]
        projects.append((title, desc))
    return projects


def main():
    first_run = not os.path.exists(SEEN_FILE)
    seen = [] if first_run else json.load(open(SEEN_FILE, encoding="utf-8"))

    projects = get_projects()
    if not projects:
        sys.exit("의뢰 목록을 읽지 못했어요. 페이지 구조가 바뀌었을 수 있어요.")

    keys = [f"{t}|{d}" for t, d in projects]

    if first_run:
        send(f"✅ 아임웹 의뢰 알림봇 시작!\n지금 모집중인 의뢰 {len(projects)}건을 기억했어요.\n새 의뢰가 올라오면 바로 알려드릴게요.")
    else:
        for (t, d), k in zip(projects, keys):
            if k not in seen:
                send(f"🔔 새 의뢰가 올라왔어요!\n\n📌 {t}\n{d}\n\n👉 {URL}")

    seen = list(dict.fromkeys(seen + keys))[-300:]
    json.dump(seen, open(SEEN_FILE, "w", encoding="utf-8"), ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
