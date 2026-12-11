# 아임웹 작업 의뢰 새 글 알림봇 (텔레그램 + 제미나이 AI 지원서 초안)
import json, os, re, sys, time, urllib.request, urllib.parse, urllib.error
from playwright.sync_api import sync_playwright

LIST_URL = "https://www.imweb.me/expert/project"
SEEN_FILE = "seen.json"
TOKEN = os.environ["TELEGRAM_TOKEN"]
CHAT_ID = os.environ["TELEGRAM_CHAT_ID"]
API_KEY = os.environ.get("GEMINI_API_KEY", "").strip()
TEST_MODE = os.environ.get("TEST_MODE", "false").lower() == "true"
# 앞에서부터 차례로 시도 (무료 한도 초과·모델 변경 대비)
MODELS = ["gemini-flash-latest", "gemini-flash-lite-latest", "gemini-2.5-flash"]
MAX_PER_RUN = 5
STATUSES = ("모집중", "모집마감", "매칭완료")
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"

SYSTEM = """너는 1인 웹디자인 스튜디오 '루미웹(Lumiweb)' 대표를 대신해 아임웹 '작업 의뢰하기'에 올라온 의뢰에 지원서를 쓰는 담당자야.

[루미웹 정보]
- 아임웹·워드프레스 기반 브랜드 홈페이지 제작 (병원, 로펌, 제조, 바이오, 숙박, 건설 등 다양한 업종 경험)
- 템플릿이 아닌 100% 맞춤 코딩 제작 (아임웹은 게시판·입력폼만 위젯, 나머지는 코드)
- 제작 기간 2~3주, 디자인 수정 무제한, 모바일 반응형 무료
- 사이트 소유권 100% 고객에게 이전, 오픈 후 1개월 무상 유지보수
- 파비콘·구글/네이버 SEO 기본 등록, 직접 관리할 수 있도록 운영 매뉴얼 제공

[출력 형식] 아래 형식 그대로, 마크다운 기호(**, #) 없이 출력해.
📋 의뢰 요약
- 업종/서비스:
- 작업 유형:
- 핵심 요구사항:
- 참고 사이트:
- 예산·기간:
===
(지원서 초안)

[지원서 규칙]
- 반드시 "안녕하세요 루미웹입니다."로 시작
- 공백 포함 200자 안팎, 한 문단
- 의뢰인의 업종과 핵심 요구사항을 콕 집어 구체적인 해결 방법을 제안 (가장 중요)
- 루미웹 강점은 이 의뢰에 맞는 것만 1~2개
- 과장·허위 금지, 의뢰에 없는 내용을 지어내지 말 것
- 친절하고 자신감 있는 존댓말

[좋은 예시 1 - 해외 박람회 상품 판매 회사, 전시 정보 수백 개, 매년 날짜 수정]
안녕하세요 루미웹입니다. 수백 개의 전시 정보를 1~12월 카테고리 게시판으로 구성해, 매년 날짜만 수정하면 바로 반영되도록 관리하기 쉽게 만들겠습니다. 각 전시 상세 페이지에는 문의 버튼을 배치해 파워링크로 들어온 방문자가 상담으로 이어지도록 설계하고, 신뢰감 있는 회사소개·해외 뉴스 페이지까지 깔끔하게 제작해 드리겠습니다. 운영 매뉴얼도 함께 드립니다.

[좋은 예시 2 - 족발보쌈 프랜차이즈, 가맹점주 대상, AI 레퍼런스 기반, 빠른 일정]
안녕하세요 루미웹입니다. 가맹점주님이 가장 궁금해하는 수익, 운영 난이도, 창업 비용을 첫 화면에 숫자로 크게 보여 줘서 바로 스크롤하게 만드는 프랜차이즈 사이트를 제작하겠습니다. 전달해 주실 AI 레퍼런스는 템플릿이 아닌 100% 맞춤 코딩으로 그대로 구현하고, 가맹 문의 폼까지 2~3주 안에 빠르게 오픈해 드리겠습니다. 이후 런칭할 브랜드도 쉽게 추가할 수 있는 구조로 만들겠습니다.
"""


def send(text):
    data = urllib.parse.urlencode({
        "chat_id": CHAT_ID,
        "text": text[:4000],
        "disable_web_page_preview": "true",
    }).encode()
    urllib.request.urlopen(
        f"https://api.telegram.org/bot{TOKEN}/sendMessage", data=data, timeout=20
    )


def open_list(page):
    page.goto(LIST_URL, wait_until="domcontentloaded", timeout=60000)
    try:
        page.wait_for_function(
            "document.body && document.body.innerText.includes('모집중')",
            timeout=30000,
        )
    except Exception:
        pass
    page.wait_for_timeout(2000)


def parse_projects(text):
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    projects = []
    for i, line in enumerate(lines):
        if not (line.startswith("모집중") and len(line) <= 10):
            continue
        j = i + 1
        while j < len(lines) and lines[j] == "내 의뢰":
            j += 1
        if j >= len(lines) or lines[j].startswith(STATUSES):
            continue
        title = lines[j]
        desc = ""
        if j + 1 < len(lines) and not lines[j + 1].startswith(STATUSES):
            desc = lines[j + 1]
        projects.append((title, desc))
    return projects


def get_detail(page, title):
    """목록에서 의뢰 카드를 눌러 상세 페이지 주소와 내용을 가져오기 (여러 방법으로 재시도)"""
    short = title.split(" 웹사이트")[0].split(" 외 ")[0][:20]
    finders = [
        lambda: page.get_by_text(title, exact=True),
        lambda: page.get_by_text(re.compile(re.escape(title), re.I)),
        lambda: page.get_by_text(re.compile(re.escape(short), re.I)),
    ]
    last_err = ""
    for attempt in range(2):
        for find in finders:
            try:
                open_list(page)
                page.wait_for_timeout(1500)
                find().first.click(timeout=8000)
                page.wait_for_url(re.compile(r".*/expert/project/w.+"), timeout=15000)
                page.wait_for_timeout(3000)
                text = page.inner_text("body")
                start = text.lower().find(short.lower())
                detail = text[start:] if start >= 0 else text
                m = re.search(r"(\d+)명의 전문가가 지원", text)
                applicants = m.group(1) if m else None
                return page.url, detail[:6000], applicants, ""
            except Exception as e:
                last_err = str(e).splitlines()[0][:150]
                print("상세 페이지 읽기 재시도:", title, last_err)
    return LIST_URL, "", None, last_err


def ai_draft(title, detail):
    if not API_KEY:
        return None
    body = json.dumps({
        "system_instruction": {"parts": [{"text": SYSTEM}]},
        "contents": [{
            "role": "user",
            "parts": [{"text": f"의뢰 제목: {title}\n\n의뢰 페이지 내용(메뉴·광고 문구가 섞여 있을 수 있음):\n{detail}"}],
        }],
        "generationConfig": {"maxOutputTokens": 8192, "temperature": 0.7},
    }).encode()
    last_err = ""
    for model in MODELS:
        req = urllib.request.Request(
            f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
            data=body,
            headers={"x-goog-api-key": API_KEY, "content-type": "application/json"},
        )
        try:
            try:
                r = json.load(urllib.request.urlopen(req, timeout=90))
            except urllib.error.HTTPError as he:
                if he.code in (429, 500, 503):
                    time.sleep(30)
                    r = json.load(urllib.request.urlopen(req, timeout=90))
                else:
                    raise
            parts = r["candidates"][0]["content"]["parts"]
            text = "".join(p.get("text", "") for p in parts if not p.get("thought")).strip()
            if text:
                return text
            last_err = f"{model}: 빈 응답"
        except Exception as e:
            last_err = f"{model}: {e}"
            print("AI 초안 생성 실패:", last_err)
    return f"(AI 초안 생성 실패: {last_err})"


def notify(page, title, desc):
    url, detail, applicants, err = get_detail(page, title)
    head = f"🔔 새 의뢰가 올라왔어요!\n\n📌 {title}\n{desc}"
    if applicants:
        head += f"\n👥 현재 지원자 {applicants}명"
    head += f"\n\n👉 {url}"

    result = ai_draft(title, detail) if detail else None
    if result and "===" in result:
        summary, draft = result.split("===", 1)
        send(head + "\n\n" + summary.strip())
        send(draft.strip())  # 길게 눌러 바로 복사할 수 있도록 초안만 따로 보내기
    elif result:
        send(head + "\n\n" + result)
    elif err:
        send(head + f"\n\n⚠️ 상세 내용을 읽지 못해 초안을 만들지 못했어요. 링크에서 직접 확인해 주세요.\n(사유: {err})")
    else:
        send(head)


def main():
    first_run = not os.path.exists(SEEN_FILE)
    seen = [] if first_run else json.load(open(SEEN_FILE, encoding="utf-8"))

    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(locale="ko-KR", user_agent=UA)
        open_list(page)
        projects = parse_projects(page.inner_text("body"))
        if not projects:
            sys.exit("의뢰 목록을 읽지 못했어요. 페이지 구조가 바뀌었을 수 있어요.")

        keys = [f"{t}|{d}" for t, d in projects]

        if TEST_MODE:
            t, d = projects[0]
            send("🧪 테스트: 가장 최근 모집중 의뢰로 알림을 보내 볼게요.")
            notify(page, t, d)
            browser.close()
            return

        if first_run:
            send(f"✅ 아임웹 의뢰 알림봇 시작!\n지금 모집중인 의뢰 {len(projects)}건을 기억했어요.\n새 의뢰가 올라오면 바로 알려드릴게요.")
            done = keys
        else:
            done = []
            new = [(pr, k) for pr, k in zip(projects, keys) if k not in seen]
            for i, ((t, d), k) in enumerate(new[:MAX_PER_RUN]):
                if i:
                    time.sleep(10)
                notify(page, t, d)
                done.append(k)
        browser.close()

    seen = list(dict.fromkeys(seen + done))[-300:]
    json.dump(seen, open(SEEN_FILE, "w", encoding="utf-8"), ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
