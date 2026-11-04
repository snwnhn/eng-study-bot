# -*- coding: utf-8 -*-
"""영어 스터디 디스코드 자동 봇 — morning / night / settle (구글 시트 연동)"""
import os, sys, json, time, subprocess, tempfile
import datetime as dt
import requests

# ===== 설정 (10번째 멤버는 MEMBERS에 한 줄 + 시트에 두 줄 추가) =====
GUILD_ID = "1560094488414789636"
CH_STUDY = "1560094852014669874"   # 공부 인증
CH_WORD  = "1560094879445418035"   # 단어 인증
CH_REST  = "1567488692610793562"   # 휴식 신청
ADMIN    = "2hseungwon"            # '불참 이름 사유'를 올릴 수 있는 관리자
SHEET_TAB = "벌금 계산기"           # 구글 시트 탭 이름
CAPTURE_RANGE = "B1:Q25"           # 캡처할 범위
COL_REST, COL_ABSENT, COL_REASON, COL_FINE = "N", "O", "P", "Q"
ARCHIVE = True                     # 매주 주차 탭 복사 보관
SHOW_LINK = True                   # 정산 글에 시트 링크 표시
MEMBERS = [  # (시트 B열 이름, 디스코드 사용자명)
    ("승원", "2hseungwon"),
    ("인수", "jeonginsu5273"),
    ("현진", "ramruah"),
    ("승현", "useunghyeon2788"),
    ("현석", "gongdewhyeonseok"),
    ("지은", "gimjieun9406"),
    ("준성", "iseonyu_"),
    ("채영", "caeyeong0356"),
    ("유담", "yudamkim"),
]
WORD_AM = [
    "☀️ 좋은 아침이에요! 하루 10단어면 1년에 3,650단어예요. 오늘도 단어 인증 기다릴게요 📚",
    "🌱 굿모닝! 오늘 외운 단어가 내일의 문장이 됩니다. 오늘도 단어 인증 잊지 마세요!",
    "🔥 Rise and shine! 출근·등굣길 5분이면 충분해요. 오늘 단어 인증 가봅시다!",
    "☕ 커피 한 잔에 단어 몇 개 어때요? 꾸준함이 실력이에요. 오늘도 단어 인증!",
    "💪 작은 습관이 큰 차이를 만들어요. 오늘도 단어 인증으로 하루를 시작해봐요!",
]
STUDY_AM = [
    "☀️ Good morning! 오늘도 영어 공부 한 걸음 가볼까요? 공부 인증 기다릴게요 ✍️",
    "🌤️ 어제보다 1%만 더! 오늘의 영어 공부, 인증으로 남겨주세요.",
    "📖 짧게라도 꾸준히가 정답이에요. 공부 인증은 밤 12시 전까지!",
    "🚀 Today is a great day to learn English! 오늘도 공부 인증 화이팅!",
    "🎧 듣기든 읽기든 좋아요. 오늘도 영어와 함께하는 하루 보내요!",
]
# ======================================================

KST = dt.timezone(dt.timedelta(hours=9))
D = dt.timedelta
API = "https://discord.com/api/v10"
def env(k):
    return os.environ.get(k, "").strip()  # 시크릿 앞뒤 공백·줄바꿈 제거


HEADERS = {"Authorization": f"Bot {env('DISCORD_TOKEN')}"}
WEBHOOK_SETTLE = env("WEBHOOK_SETTLE")
WEBHOOK_STUDY = env("WEBHOOK_STUDY")
WEBHOOK_WORD = env("WEBHOOK_WORD")
SHEET_ID = env("SHEET_ID")
USER2NAME = {u: n for n, u in MEMBERS}


def midnight(t):
    return t.replace(hour=0, minute=0, second=0, microsecond=0)


def snowflake(t):
    return str((int(t.timestamp() * 1000) - 1420070400000) << 22)


def api_get(path, params=None):
    while True:
        r = requests.get(API + path, headers=HEADERS, params=params, timeout=30)
        if r.status_code == 429:
            time.sleep(float(r.json().get("retry_after", 1)))
            continue
        r.raise_for_status()
        return r.json()


def fetch(ch, start, end):
    """start~end(KST) 사이 메시지 → [(사용자명, KST 시각, 내용)]"""
    out, after = [], snowflake(start)
    while True:
        batch = api_get(f"/channels/{ch}/messages", {"limit": 100, "after": after})
        if not batch:
            break
        for m in batch:
            ts = dt.datetime.fromisoformat(m["timestamp"]).astimezone(KST)
            if start <= ts < end:
                out.append((m["author"].get("username", ""), ts, m.get("content", "")))
        last = max(batch, key=lambda m: int(m["id"]))
        after = last["id"]
        if len(batch) < 100 or dt.datetime.fromisoformat(last["timestamp"]) >= end:
            break
    return out


def posted_days(ch, mon):
    """주(월~일) 동안 멤버별 인증한 요일 번호(0=월). 하루 여러 번 = 1회"""
    days = {n: set() for n, _ in MEMBERS}
    for user, ts, _ in fetch(ch, mon, mon + D(days=7)):
        if user in USER2NAME:
            days[USER2NAME[user]].add((ts.date() - mon.date()).days)
    return days


def rest_info(week_mon):
    """week_mon 주의 (휴식 인정, 휴식 한도 초과, 불참{이름: 사유}, 이번 달 휴식 사용)"""
    wk = week_mon.date()
    msgs = fetch(CH_REST, week_mon.replace(day=1) - D(days=7), week_mon + D(days=7))
    req, absent = {}, {}
    for user, ts, content in msgs:
        text = content.strip()
        if user == ADMIN and text.startswith("불참"):
            parts = text.split(maxsplit=2)
            if len(parts) >= 2 and week_mon <= ts < week_mon + D(days=7):
                absent[parts[1]] = parts[2] if len(parts) > 2 else "사유 미기재"
            continue
        if user in USER2NAME:
            d = ts.date()
            req.setdefault(USER2NAME[user], set()).add(d - D(days=d.weekday()) + D(days=7))
    rested, over, month_used = [], [], []
    for name, _ in MEMBERS:
        mons = req.get(name, set())
        used = [m for m in mons if m < wk and (m.year, m.month) == (wk.year, wk.month)]
        if wk in mons:
            (over if used else rested).append(name)
        if used or name in rested:
            month_used.append(name)
    return rested, over, absent, month_used


def member_ids():
    try:
        ms = api_get(f"/guilds/{GUILD_ID}/members", {"limit": 1000})
        return {m["user"]["username"]: m["user"]["id"] for m in ms}
    except Exception as e:
        print("멤버 목록 조회 실패 → 이름으로 표시:", e)
        return {}


def post(hook, content, files=None):
    payload = {"content": content, "allowed_mentions": {"parse": ["users"]}}
    if files:
        fs = {f"files[{i}]": f for i, f in enumerate(files)}
        r = requests.post(hook, data={"payload_json": json.dumps(payload)}, files=fs, timeout=60)
    else:
        r = requests.post(hook, json=payload, timeout=30)
    r.raise_for_status()


def morning():
    i = dt.datetime.now(KST).toordinal()
    post(WEBHOOK_WORD, WORD_AM[i % len(WORD_AM)])
    post(WEBHOOK_STUDY, STUDY_AM[i % len(STUDY_AM)])


def night():
    now = dt.datetime.now(KST)
    if now.hour < 18:
        print("밤 시간대가 아니라 건너뜀")
        return
    today = midnight(now)
    d = today.weekday()
    mon = today - D(days=d)
    rested, _, absent, _ = rest_info(mon)
    skip = set(rested) | set(absent)
    ids = member_ids()
    for ch, label, hook in [(CH_WORD, "단어", WEBHOOK_WORD), (CH_STUDY, "공부", WEBHOOK_STUDY)]:
        done = posted_days(ch, mon)
        missing = [(n, u) for n, u in MEMBERS if n not in skip and d not in done[n]]
        if missing:
            tags = " ".join(f"<@{ids[u]}>" if u in ids else n for n, u in missing)
            text = (f"🌙 오늘 {label} 인증 마감(자정 00:00)이 얼마 안 남았어요!\n"
                    f"아직 인증 안 한 분: {tags}\n지금 올리면 오늘 인증으로 인정돼요 💪")
        else:
            text = f"🌙 오늘 {label} 인증 전원 완료! 다들 수고했어요 👏"
        post(hook, text)


# ---------- 구글 시트 ----------
def open_sheet():
    import gspread
    from google.oauth2.service_account import Credentials
    creds = Credentials.from_service_account_info(
        json.loads(env("GOOGLE_SA_JSON")),
        scopes=["https://www.googleapis.com/auth/spreadsheets",
                "https://www.googleapis.com/auth/drive"])
    return creds, gspread.authorize(creds).open_by_key(SHEET_ID)


def export_png(creds, gid):
    """시트 범위를 PDF로 내보낸 뒤 PNG로 변환(구글 시트 화면 그대로)"""
    from google.auth.transport.requests import Request
    creds.refresh(Request())
    params = {"format": "pdf", "gid": gid, "range": CAPTURE_RANGE, "portrait": "false",
              "fitw": "true", "gridlines": "false", "printtitle": "false",
              "sheetnames": "false", "pagenum": "UNDEFINED", "top_margin": "0.2",
              "bottom_margin": "0.2", "left_margin": "0.2", "right_margin": "0.2"}
    r = requests.get(f"https://docs.google.com/spreadsheets/d/{SHEET_ID}/export",
                     params=params, headers={"Authorization": f"Bearer {creds.token}"},
                     timeout=120)
    r.raise_for_status()
    if not r.content.startswith(b"%PDF"):
        raise RuntimeError("시트 캡처 실패: 서비스 계정에 시트 '편집자' 공유가 됐는지 확인하세요")
    with tempfile.TemporaryDirectory() as t:
        pdf = os.path.join(t, "s.pdf")
        with open(pdf, "wb") as f:
            f.write(r.content)
        subprocess.run(["pdftoppm", "-png", "-r", "170", "-singlefile", pdf,
                        os.path.join(t, "s")], check=True)
        with open(os.path.join(t, "s.png"), "rb") as f:
            return f.read()


def num(v):
    x = v[0][0] if v and v[0] else 0
    return x if isinstance(x, (int, float)) else 0


def settle():
    import gspread
    from gspread.utils import ValueInputOption, ValueRenderOption
    now = dt.datetime.now(KST)
    this_mon = midnight(now) - D(days=now.weekday())
    wk = this_mon - D(days=7)  # 지난주 월요일
    word, study = posted_days(CH_WORD, wk), posted_days(CH_STUDY, wk)
    rested, _, absent, month_used = rest_info(wk)
    next_rest, next_over, _, _ = rest_info(this_mon)

    creds, sh = open_sheet()
    ws = sh.worksheet(SHEET_TAB)
    col_b = ws.get("B5:B60")
    row_of = {str(r[0]).strip(): 5 + i for i, r in enumerate(col_b) if r and str(r[0]).strip()}

    # 1) 시트에 기록 (시작일, 체크박스, 휴식(이번 주/이번 달)/불참/사유)
    updates = [{"range": "C2", "values": [[wk.strftime("%Y-%m-%d")]]}]
    not_found = []
    for name, _ in MEMBERS:
        r = row_of.get(name)
        if r is None:
            not_found.append(name)
            continue
        updates.append({"range": f"D{r}:J{r + 1}", "values": [
            [d in word[name] for d in range(7)],
            [d in study[name] for d in range(7)]]})
        updates.append({"range": f"{COL_REST}{r}:{COL_REASON}{r}",
                        "values": [[name in rested, name in absent, absent.get(name, "")]]})
        updates.append({"range": f"{COL_REST}{r + 1}", "values": [[name in month_used]]})
    ws.batch_update(updates, value_input_option=ValueInputOption.user_entered)
    time.sleep(4)  # 수식 재계산 대기

    # 2) 시트 수식이 계산한 결과 읽기
    U = ValueRenderOption.unformatted
    goal, unit = num(ws.get("L2", value_render_option=U)), num(ws.get("L3", value_render_option=U))
    rows = [(n, row_of[n]) for n, _ in MEMBERS if n in row_of]
    got = ws.batch_get([f"L{r}" for _, r in rows] + [f"{COL_FINE}{r}" for _, r in rows],
                       value_render_option=ValueRenderOption.unformatted)
    k = len(rows)
    fined, clean, total = [], [], 0
    for i, (name, _) in enumerate(rows):
        both, fine = num(got[i]), num(got[k + i])
        total += fine
        if fine:
            fined.append(f"• {name} {int(fine):,}원 (둘 다 {int(both)}회)")
        elif name not in rested and name not in absent:
            clean.append(name)

    # 3) 캡처
    png = export_png(creds, ws.id)

    # 4) 주차 탭 보관
    tab = f"{wk:%m.%d}~{wk + D(days=6):%m.%d}"
    if ARCHIVE:
        try:
            sh.del_worksheet(sh.worksheet(tab))
        except gspread.exceptions.WorksheetNotFound:
            pass
        sh.duplicate_sheet(ws.id, insert_sheet_index=len(sh.worksheets()), new_sheet_name=tab)

    # 5) 정산방에 올리기 (표 캡처 이미지 + 제목 한 줄)
    title = f"주간 정산 ({wk:%m/%d} ~ {wk + D(days=6):%m/%d})"
    short = [f"📊 **{title}** · 합계 {int(total):,}원"]
    if not_found:
        short.append("❗ 시트에 없는 이름: " + ", ".join(not_found))
    lines = [f"📊 **{title}**",
             f"기준: 단어+공부 둘 다 인증한 날 주 {int(goal)}회 · 부족 1회당 {int(unit):,}원", "",
             "💸 **벌금 대상**"] + (fined or ["• 없음 🎉"])
    lines += [f"**합계: {int(total):,}원**", ""]
    if clean:
        lines.append("👏 벌금 없음: " + ", ".join(clean))
    if rested:
        lines.append("😴 휴식: " + ", ".join(rested))
    if absent:
        lines.append("📝 불참: " + ", ".join(f"{n}({r})" for n, r in absent.items()))
    if month_used:
        lines.append(f"📅 {wk.month}월 휴식 사용: " + ", ".join(month_used))
    if next_rest:
        lines.append("🛌 이번 주 휴식 인정: " + ", ".join(next_rest))
    if next_over:
        lines.append("⚠️ 휴식 한도 초과(이번 달 이미 사용): " + ", ".join(next_over))
    if not_found:
        lines.append("❗ 시트에 없는 이름: " + ", ".join(not_found))
    if SHOW_LINK:
        lines.append(f"📎 시트: https://docs.google.com/spreadsheets/d/{SHEET_ID}")
    post(WEBHOOK_SETTLE, "\n".join(short), [(f"settle_{wk:%Y-%m-%d}.png", png, "image/png")])
    print("\n".join(lines))


if __name__ == "__main__":
    {"morning": morning, "night": night, "settle": settle}[sys.argv[1]]()
