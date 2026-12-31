# -*- coding: utf-8 -*-
"""영어 스터디 디스코드 자동 봇 — morning / evening / night / settle / ledger / check (구글 시트 연동)

실행 시각(KST)은 Apps Script가 정시에 workflow_dispatch로 깨우고, GitHub 예약 실행은 예비용.
모드마다 허용 시간대가 있고, 같은 날(정산은 같은 주) 이미 올렸으면 다시 올리지 않음.

정산 때: 벌금 대상자를 멘션하고, '입금 현황' 탭에서 입금 확인 안 된 지난 주차 벌금을 함께 안내.
입금 확인: 시트 '입금 현황' 탭 D열 체크, 또는 관리자가 정산 채널에 '입금 이름 [MM/DD]' 작성.
입금 기한: 정산일(월)부터 2일(화 23:59). 화요일 아침 정산 채널에 마감 리마인드(미입금자 멘션).
관리자가 토스 내역을 대조해 '입금 현황' H1에 확인 기준일(기한 이후)을 적으면, 그날 저녁(수~일 20시)
기한 지난 미입금자에게 경고 1회(주 1회),
경고 누적 2회면 스터디 마무리 안내('경고 기록' 탭). 공휴일(평일 빨간날)이 있는 주는 그 수만큼 주간 목표 차감,
그 주 월요일 아침에 공지 채널로 안내."""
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
CAPTURE_RANGE = "B1:R27"           # 캡처할 범위 (10명 기준)
COL_GOAL = "M"                     # 공휴일 주에만 보이는 '금주 기준' 칸 (L '둘 다 인증' 바로 옆)
COL_REST, COL_ABSENT, COL_REASON, COL_FINE = "O", "P", "Q", "R"
B3_DEFAULT = "시작일(월요일)을 입력하면 종료일은 자동"
ARCHIVE = True                     # 매주 주차 탭 복사 보관
SHOW_LINK = True                   # 정산 글에 시트 링크 표시
LEDGER_TAB = "입금 현황"           # 주차별 벌금 입금 장부 (없으면 자동 생성)
BANK = "토스뱅크 모임통장"          # 벌금 입금처 안내 문구
BASE_GOAL = 5                      # 기본 주간 목표(회). 평일 공휴일 수만큼 차감
PAY_DAYS = 2                       # 입금 기한: 정산일(월)부터 2일 → 화요일 23:59
RULE_START = "2026-12-29"
CONFIRM_CELL = "H1"                # 입금 현황 탭: 토스 내역을 이 날짜까지 대조했다는 표시(G1 라벨). 이 날짜가 입금 기한 이후여야 경고 발송          # 입금 기한 규칙 시작(그 전 주차 미입금도 이 날까지)
WARN_TAB = "경고 기록"              # 경고 이력 탭 (없으면 자동 생성)
WARN_LIMIT = 2                     # 경고 누적 이 횟수면 스터디 마무리
NOTICE_CHANNEL = ""                # 공휴일 안내 채널 ID. 비우면 이름에 '공지'가 들어간 채널을 찾음
# 평일·주말 포함 공휴일(대체공휴일 포함). 목표 차감은 월~금에 있는 날만 셈. 임시공휴일은 EXTRA_HOLIDAYS에 추가
HOLIDAYS = {
    "2026-01-01": "신정", "2026-02-16": "설날 연휴", "2026-02-17": "설날", "2026-02-18": "설날 연휴",
    "2026-03-01": "삼일절", "2026-03-02": "삼일절 대체공휴일", "2026-05-01": "노동절", "2026-05-05": "어린이날",
    "2026-05-24": "부처님오신날", "2026-05-25": "부처님오신날 대체공휴일", "2026-06-03": "지방선거일",
    "2026-06-06": "현충일", "2026-07-17": "제헌절", "2026-08-15": "광복절", "2026-08-17": "광복절 대체공휴일",
    "2026-09-24": "추석 연휴", "2026-09-25": "추석", "2026-09-26": "추석 연휴", "2026-10-03": "개천절",
    "2026-10-05": "개천절 대체공휴일", "2026-10-09": "한글날", "2026-12-25": "성탄절",
    "2027-01-01": "신정", "2027-02-06": "설날 연휴", "2027-02-07": "설날", "2027-02-08": "설날 연휴",
    "2027-02-09": "설날 대체공휴일", "2027-03-01": "삼일절", "2027-05-01": "노동절", "2027-05-03": "노동절 대체공휴일",
    "2027-05-05": "어린이날", "2027-05-13": "부처님오신날", "2027-06-06": "현충일", "2027-07-17": "제헌절",
    "2027-07-19": "제헌절 대체공휴일", "2027-08-15": "광복절", "2027-08-16": "광복절 대체공휴일",
    "2027-09-14": "추석 연휴", "2027-09-15": "추석", "2027-09-16": "추석 연휴", "2027-10-03": "개천절",
    "2027-10-04": "개천절 대체공휴일", "2027-10-09": "한글날", "2027-10-11": "한글날 대체공휴일",
    "2027-12-25": "성탄절", "2027-12-27": "성탄절 대체공휴일",
    "2028-01-01": "신정", "2028-01-26": "설날 연휴", "2028-01-27": "설날", "2028-01-28": "설날 연휴",
    "2028-03-01": "삼일절", "2028-04-12": "국회의원 선거일", "2028-05-01": "노동절", "2028-05-02": "부처님오신날",
    "2028-05-05": "어린이날", "2028-06-06": "현충일", "2028-07-17": "제헌절", "2028-08-15": "광복절",
    "2028-10-02": "추석 연휴", "2028-10-03": "개천절·추석", "2028-10-04": "추석 연휴", "2028-10-05": "추석 대체공휴일",
    "2028-10-09": "한글날", "2028-12-25": "성탄절",
}
EXTRA_HOLIDAYS = {}                # 예: {"2027-06-03": "임시공휴일"}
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
    ("선정", "yuseonjeong1044"),
]
JOIN = {"선정": "2026-12-21"}  # 중간 합류 멤버: 합류 주 월요일 (그 전 주는 '합류 전' 불참 처리)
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
# 저녁 8시 알림 (⏰로 시작해야 중복 방지가 인식함). {label}=단어/공부, {what}=인증할 것, {tags}=멘션
EVENING = [
    "⏰ 저녁 8시 체크! 오늘 {label} 인증이 아직이에요 👀\n{tags}\n자정까지 4시간 남았어요. {what}, 10분이면 충분해요 💪",
    "⏰ Hey {tags}!\n오늘 {label} 인증이 아직 안 보여요 🤔 It's not too late! 지금 올리면 오늘 인증으로 인정돼요.",
    "⏰ 오늘의 {label} 인증, 잊으신 거 아니죠? 🙈\n{tags}\n타일러가 되는 길도 하루 한 걸음부터! {what} 기다릴게요 🚶",
    "⏰ Friendly reminder ✋ 오늘 {label} 인증 칸이 비어 있어요.\n{tags}\n벌금 500원보다 {what}가 훨씬 이득이에요 😎",
    "⏰ 8 PM check-in! 🔔 {label} 인증 아직인 분들\n{tags}\nLet's get it done before midnight 🌙",
]
WHAT = {"단어": "단어·표현 10개", "공부": "공부 사진 한 장"}
# 모드별 허용 시간대 (KST, 시작 시각 이상 ~ 끝 시각 미만). 늦게 도착한 예약 실행은 건너뜀
WINDOW = {"morning": ("06:00", "12:00"), "evening": ("19:30", "22:00"), "night": ("22:00", "24:00")}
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


def in_window(mode, now):
    a, b = WINDOW[mode]
    hm = now.hour * 60 + now.minute
    to_m = lambda s: int(s[:2]) * 60 + int(s[3:])
    if to_m(a) <= hm < to_m(b):
        return True
    print(f"{mode}: 허용 시간대({a}~{b})가 아니라 건너뜀 (지금 {now:%H:%M} KST)")
    return False


def posted_by_bot(ch, since, pred):
    """since 이후 ch에 웹후크/봇이 올린 글 중 pred(내용)를 만족하는 글이 있는지 (중복 방지)"""
    try:
        after = snowflake(since)
        while True:
            batch = api_get(f"/channels/{ch}/messages", {"limit": 100, "after": after})
            if not batch:
                return False
            for m in batch:
                if (m.get("webhook_id") or m["author"].get("bot")) and pred(m.get("content", "")):
                    return True
            after = max(batch, key=lambda m: int(m["id"]))["id"]
            if len(batch) < 100:
                return False
    except Exception as e:
        print("중복 확인 실패 → 그대로 진행:", e)
        return False


def joined(name, day):
    """day(날짜/일시)가 합류일 이후인지"""
    j = JOIN.get(name)
    d = day.date() if hasattr(day, "hour") else day
    return j is None or d >= dt.date.fromisoformat(j)


def holiday_name(day):
    d = day.date() if hasattr(day, "hour") else day
    return {**HOLIDAYS, **EXTRA_HOLIDAYS}.get(d.isoformat())


def week_holidays(mon):
    """주(월요일 기준)의 평일(월~금) 공휴일 [(날짜, 이름)]"""
    m = mon.date() if hasattr(mon, "hour") else mon
    out = []
    for i in range(5):
        d = m + D(days=i)
        n = holiday_name(d)
        if n:
            out.append((d, n))
    return out


def week_goal(mon):
    return max(0, BASE_GOAL - len(week_holidays(mon)))


WD = "월화수목금토일"


def hol_text(hs):
    return ", ".join(f"{d.month}/{d.day}({WD[d.weekday()]}) {n}" for d, n in hs)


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


def notice_channel():
    if NOTICE_CHANNEL:
        return NOTICE_CHANNEL
    try:
        chs = [c for c in api_get(f"/guilds/{GUILD_ID}/channels") if c.get("type") in (0, 5)]
        cand = [c for c in chs if "공지" in c.get("name", "")]
        cand.sort(key=lambda c: (0 if "전체" in c["name"] else 1, c.get("position", 0)))
        return cand[0]["id"] if cand else None
    except Exception as e:
        print("공지 채널 찾기 실패:", e)
        return None


def post_channel(ch, content):
    r = requests.post(f"{API}/channels/{ch}/messages", headers=HEADERS, timeout=30,
                      json={"content": content, "allowed_mentions": {"parse": ["users"]}})
    r.raise_for_status()


def holiday_notice(now, dry=False):
    """공휴일이 있는 주 월요일 아침: 공지 채널에 이번 주 목표 안내"""
    if now.weekday() != 0:
        return
    hs = week_holidays(now)
    if not hs:
        return
    goal = week_goal(now)
    sun = now + D(days=6)
    text = (f"📅 **이번 주({now:%m/%d}~{sun:%m/%d}) 인증 목표 안내**\n"
            f"이번 주는 공휴일이 **{len(hs)}일**({hol_text(hs)}) 있어서, "
            f"단어·공부 모두 **{goal}회만** 인증하셔도 괜찮아요! 🎉\n"
            f"(평소 주 {BASE_GOAL}회 − 공휴일 {len(hs)}일 = {goal}회) 쉬는 날도 즐겁게 보내세요 😊")
    if dry:
        print(text)
        return
    ch = notice_channel()
    if ch and posted_by_bot(ch, midnight(now), lambda t: t.startswith("📅")):
        print("공휴일 안내 이미 올림 → 건너뜀")
        return
    try:
        if not ch:
            raise RuntimeError("공지 채널 없음")
        post_channel(ch, text)
    except Exception as e:
        print("공지 채널 게시 실패 → 단어/공부 채널에 올림:", e)
        for c, h in [(CH_WORD, WEBHOOK_WORD), (CH_STUDY, WEBHOOK_STUDY)]:
            if not posted_by_bot(c, midnight(now), lambda t: t.startswith("📅")):
                post(h, text)


def morning(dry=False):
    now = dt.datetime.now(KST)
    if not dry and not in_window("morning", now):
        return
    i = now.toordinal()
    for ch, hook, msgs in [(CH_WORD, WEBHOOK_WORD, WORD_AM), (CH_STUDY, WEBHOOK_STUDY, STUDY_AM)]:
        if posted_by_bot(ch, midnight(now), lambda t: t in msgs):
            print("오늘 아침 응원 이미 올림 → 건너뜀")
            continue
        text = msgs[i % len(msgs)]
        print(text) if dry else post(hook, text)
    for job in (holiday_notice, pay_reminder):
        try:
            job(now, dry)
        except Exception as e:
            print(f"{job.__name__} 실패:", e)


def missing_today(now):
    """오늘 단어/공부 채널별 미인증 멤버 [(이름, 사용자명)] (휴식·불참·합류 전 제외)"""
    today = midnight(now)
    d = today.weekday()
    mon = today - D(days=d)
    rested, _, absent, _ = rest_info(mon)
    skip = set(rested) | set(absent) | {n for n, _ in MEMBERS if not joined(n, today)}
    out = {}
    for ch, label in [(CH_WORD, "단어"), (CH_STUDY, "공부")]:
        done = posted_days(ch, mon)
        out[label] = [(n, u) for n, u in MEMBERS if n not in skip and d not in done[n]]
    return out


def evening(dry=False):
    now = dt.datetime.now(KST)
    if not dry and not in_window("evening", now):
        return
    try:
        warn_overdue(now, dry)
    except Exception as e:
        print("warn_overdue 실패:", e)
    if holiday_name(now):
        print(f"오늘은 공휴일({holiday_name(now)}) → 저녁 알림 없음")
        return
    miss = missing_today(now)
    ids = member_ids()
    i = now.toordinal()
    for ch, label, hook in [(CH_WORD, "단어", WEBHOOK_WORD), (CH_STUDY, "공부", WEBHOOK_STUDY)]:
        if not miss[label]:
            print(f"저녁 {label}: 전원 인증 완료 → 알림 없음")
            continue
        if not dry and posted_by_bot(ch, midnight(now), lambda t: t.startswith("⏰")):
            print(f"저녁 {label}: 오늘 이미 알림 → 건너뜀")
            continue
        tags = " ".join(f"<@{ids[u]}>" if u in ids else n for n, u in miss[label])
        text = EVENING[(i + (label == "공부")) % len(EVENING)].format(label=label, what=WHAT[label], tags=tags)
        print(text) if dry else post(hook, text)


def night(dry=False):
    now = dt.datetime.now(KST)
    if not dry and not in_window("night", now):
        return
    if holiday_name(now):
        print(f"오늘은 공휴일({holiday_name(now)}) → 밤 리마인드 없음")
        return
    miss = missing_today(now)
    ids = member_ids()
    for ch, label, hook in [(CH_WORD, "단어", WEBHOOK_WORD), (CH_STUDY, "공부", WEBHOOK_STUDY)]:
        if not dry and posted_by_bot(ch, midnight(now), lambda t: t.startswith("🌙")):
            print(f"밤 {label}: 오늘 이미 리마인드 → 건너뜀")
            continue
        missing = miss[label]
        if missing:
            tags = " ".join(f"<@{ids[u]}>" if u in ids else n for n, u in missing)
            text = (f"🌙 오늘 {label} 인증 마감(자정 00:00)이 얼마 안 남았어요!\n"
                    f"아직 인증 안 한 분: {tags}\n지금 올리면 오늘 인증으로 인정돼요 💪")
        else:
            text = f"🌙 오늘 {label} 인증 전원 완료! 다들 수고했어요 👏"
        print(text) if dry else post(hook, text)


def hook_channel(hook):
    """웹후크 URL → 채널 ID"""
    try:
        r = requests.get(hook, timeout=30)
        r.raise_for_status()
        return r.json().get("channel_id")
    except Exception as e:
        print("웹후크 채널 조회 실패:", e)
        return None


def check():
    """아무 글도 올리지 않고 설정 점검 + 오늘 저녁/밤 알림 미리보기"""
    ok = True
    names = {}
    try:
        ms = api_get(f"/guilds/{GUILD_ID}/members", {"limit": 1000})
        names = {m["user"]["username"]: (m.get("nick") or m["user"].get("global_name") or "") for m in ms}
    except Exception as e:
        ok = False
        print("❌ 서버 멤버 조회 실패:", e)
    for n, u in MEMBERS:
        if names and u not in names:
            ok = False
        print(f"{'✅' if (not names or u in names) else '❌'} {n} = {u} {names.get(u, '(서버에 없음)')}"
              + (f" · 합류 {JOIN[n]}" if n in JOIN else ""))
    for k, h in [("단어", WEBHOOK_WORD), ("공부", WEBHOOK_STUDY), ("정산", WEBHOOK_SETTLE)]:
        cid = hook_channel(h)
        ok &= bool(cid)
        print(f"{'✅' if cid else '❌'} 웹후크 {k} → 채널 {cid}")
    try:
        _, sh = open_sheet()
        col_b = sh.worksheet(SHEET_TAB).get("B5:B60")
        rows = {str(r[0]).strip() for r in col_b if r and str(r[0]).strip()}
        for n, _ in MEMBERS:
            ok &= n in rows
            print(f"{'✅' if n in rows else '❌'} 시트 이름 {n}")
    except Exception as e:
        ok = False
        print("❌ 시트 열기 실패:", e)
    try:
        lw = sh.worksheet(LEDGER_TAB).get("A2:F500")
        pend = [r for r in lw if len(r) >= 5 and not is_paid(r[3])]
        print(f"✅ 입금 장부 '{LEDGER_TAB}': {len(lw)}건, 미입금 {len(pend)}건")
        for r in pend:
            print(f"   · {r[1]} {r[2]} {r[4]}")
    except Exception as e:
        print(f"ℹ️ 입금 장부 '{LEDGER_TAB}' 없음(첫 정산 또는 ledger 모드에서 자동 생성):", e)
    now = dt.datetime.now(KST)
    mon = midnight(now) - D(days=now.weekday())
    for w in (mon, mon + D(days=7)):
        hs = week_holidays(w)
        print(f"📅 {w:%m/%d} 주: 공휴일 {len(hs)}일 {hol_text(hs)} → 목표 {week_goal(w)}회")
    ch = notice_channel()
    print(f"{'✅' if ch else '❌'} 공지 채널: {ch}")
    try:
        wr = sh.worksheet(WARN_TAB).get("A2:E300")
        print(f"✅ 경고 기록 {len(wr)}건")
    except Exception:
        print(f"ℹ️ '{WARN_TAB}' 탭 없음(첫 경고 때 자동 생성)")
    print(f"--- 오늘({now:%m/%d %H:%M} KST) 저녁 알림 미리보기 ---")
    evening(dry=True)
    print("--- 밤 리마인드 미리보기 ---")
    night(dry=True)
    print("점검 결과:", "이상 없음" if ok else "문제 있음")
    if not ok:
        sys.exit(1)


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


def ensure_layout(sh, ws, wk):
    """'둘 다 인증'(L) 옆에 '금주 기준'(M) 칸을 두고(없으면 한 번 삽입), 공휴일 주에만 보이게.
    공휴일 주에는 B3에 빨간날 줄을 빨간 글씨로 표시, 아니면 원래 안내 문구로 복원"""
    sid = ws.id
    head = ws.get(f"{COL_GOAL}4")
    col_bc = ws.get("B5:C60")
    rows = [5 + i for i, r in enumerate(col_bc) if len(r) > 1 and str(r[0]).strip() and str(r[1]).strip() == "단어"]
    if not head or str(head[0][0]).strip() != "금주 기준":
        reqs = [{"insertDimension": {"range": {"sheetId": sid, "dimension": "COLUMNS", "startIndex": 12,
                                               "endIndex": 13}, "inheritFromBefore": True}}]
        reqs += [{"mergeCells": {"range": {"sheetId": sid, "startRowIndex": r - 1, "endRowIndex": r + 1,
                                           "startColumnIndex": 12, "endColumnIndex": 13}, "mergeType": "MERGE_ALL"}}
                 for r in rows]
        reqs.append({"repeatCell": {"range": {"sheetId": sid, "startRowIndex": 4, "endRowIndex": 60,
                                              "startColumnIndex": 12, "endColumnIndex": 13},
                                    "cell": {"userEnteredFormat": {"numberFormat": {"type": "NUMBER", "pattern": '0"회"'},
                                                                   "horizontalAlignment": "CENTER",
                                                                   "verticalAlignment": "MIDDLE",
                                                                   "textFormat": {"bold": True,
                                                                                  "foregroundColor": {"red": 0.85, "green": 0.19, "blue": 0.15}}}},
                                    "fields": "userEnteredFormat(numberFormat,horizontalAlignment,verticalAlignment,textFormat)"}})
        sh.batch_update({"requests": reqs})
        vals = [{"range": f"{COL_GOAL}4", "values": [["금주 기준"]]}]
        vals += [{"range": f"{COL_GOAL}{r}", "values": [[f'=IF($B{r}="","",$L$2)']]} for r in rows]
        ws.batch_update(vals, value_input_option="USER_ENTERED")
        print("레이아웃: '금주 기준' 칸 추가")
    # 멤버 줄 아래(합계·안내문)는 '금주 기준' 칸 비우기 + 안내문 문구를 주간 목표 기준으로
    tail = (rows[-1] + 2) if rows else 25
    sh.batch_update({"requests": [{"unmergeCells": {"range": {"sheetId": sid, "startRowIndex": tail - 1, "endRowIndex": 60,
                                                              "startColumnIndex": 12, "endColumnIndex": 13}}}]})
    ws.batch_clear([f"{COL_GOAL}{tail}:{COL_GOAL}60"])
    sh.batch_update({"requests": [{"copyPaste": {
        "source": {"sheetId": sid, "startRowIndex": tail - 1, "endRowIndex": 60, "startColumnIndex": 11, "endColumnIndex": 12},
        "destination": {"sheetId": sid, "startRowIndex": tail - 1, "endRowIndex": 60, "startColumnIndex": 12, "endColumnIndex": 13},
        "pasteType": "PASTE_FORMAT"}}]})
    for i, r in enumerate(col_bc):
        t = str(r[0]) if r else ""
        if t.startswith("둘 다 체크한") and "주 5회 이상" in t:
            ws.update(values=[[t.replace("주 5회 이상", "주간 목표(공휴일 주는 '금주 기준') 이상")]],
                      range_name=f"B{5 + i}")
    hs = week_holidays(wk)
    goal = week_goal(wk)
    red = {"red": 0.85, "green": 0.19, "blue": 0.15}
    gray = {"red": 0.5, "green": 0.5, "blue": 0.5}
    b3 = (f"🔴 빨간날 {len(hs)}일 · {hol_text(hs)} → 금주 충족 기준 {goal}회 (기본 {BASE_GOAL}회)"
          if hs else B3_DEFAULT)
    tf = ({"bold": True, "italic": False, "fontSize": 10, "foregroundColor": red} if hs
          else {"bold": False, "italic": True, "fontSize": 9, "foregroundColor": gray})
    sh.batch_update({"requests": [
        {"updateDimensionProperties": {"range": {"sheetId": sid, "dimension": "COLUMNS", "startIndex": 12,
                                                 "endIndex": 13},
                                       "properties": {"hiddenByUser": not hs, "pixelSize": 84},
                                       "fields": "hiddenByUser,pixelSize"}},
        {"updateCells": {"range": {"sheetId": sid, "startRowIndex": 2, "endRowIndex": 3,
                                   "startColumnIndex": 1, "endColumnIndex": 2},
                         "rows": [{"values": [{"userEnteredValue": {"stringValue": b3},
                                               "userEnteredFormat": {"textFormat": tf}}]}],
                         "fields": "userEnteredValue,userEnteredFormat.textFormat"}}]})
    print(f"레이아웃: {wk:%m/%d} 주 공휴일 {len(hs)}일 → '금주 기준' 칸 {'표시' if hs else '숨김'}")


def layout(arg=None):
    """layout: 현재 주(C2) 기준 표시 갱신 / layout preview YYYY-MM-DD: '미리보기' 탭에 그 주 표시 / layout del: 미리보기 삭제"""
    import gspread
    _, sh = open_sheet()
    if arg == "del":
        try:
            sh.del_worksheet(sh.worksheet("미리보기"))
            print("미리보기 탭 삭제")
        except gspread.exceptions.WorksheetNotFound:
            print("미리보기 탭 없음")
        return
    ws = sh.worksheet(SHEET_TAB)
    if arg and arg.startswith("preview"):
        ensure_layout(sh, ws, dt.datetime.fromisoformat(str(ws.get("C2")[0][0]).split("(")[0].strip()))
        wk = dt.datetime.fromisoformat(arg.split()[1])
        try:
            sh.del_worksheet(sh.worksheet("미리보기"))
        except gspread.exceptions.WorksheetNotFound:
            pass
        pv = sh.duplicate_sheet(ws.id, insert_sheet_index=len(sh.worksheets()), new_sheet_name="미리보기")
        pv.batch_update([{"range": "C2", "values": [[wk.strftime("%Y-%m-%d")]]},
                         {"range": "L2", "values": [[week_goal(wk)]]}], value_input_option="USER_ENTERED")
        ensure_layout(sh, pv, wk)
        print("미리보기 탭 gid:", pv.id)
        return
    start = str(ws.get("C2")[0][0]).split("(")[0].strip()
    ensure_layout(sh, ws, dt.datetime.fromisoformat(start))


def num(v):
    x = v[0][0] if v and v[0] else 0
    return x if isinstance(x, (int, float)) else 0


def week_label(mon):
    """주 월요일 → '12월 3주차(12/14~12/20)' (그 주 목요일이 속한 달 기준)"""
    th = mon + D(days=3)
    return f"{th.month}월 {(th.day - 1) // 7 + 1}주차({mon:%m/%d}~{mon + D(days=6):%m/%d})"


def tag_of(name, ids):
    u = dict(MEMBERS).get(name)
    return f"<@{ids[u]}>({name})" if u in ids else name


def ledger_ws(sh):
    """입금 현황 탭 (없으면 만들고 D열을 체크박스로)"""
    import gspread
    try:
        return sh.worksheet(LEDGER_TAB)
    except gspread.exceptions.WorksheetNotFound:
        ws = sh.add_worksheet(LEDGER_TAB, rows=500, cols=6)
        ws.update(values=[["주차 시작일", "주차", "이름", "입금 확인", "벌금", "메모"]], range_name="A1:F1")
        sh.batch_update({"requests": [
            {"setDataValidation": {"range": {"sheetId": ws.id, "startRowIndex": 1, "endRowIndex": 500,
                                             "startColumnIndex": 3, "endColumnIndex": 4},
                                   "rule": {"condition": {"type": "BOOLEAN"}}}},
            {"repeatCell": {"range": {"sheetId": ws.id, "startRowIndex": 0, "endRowIndex": 1},
                            "cell": {"userEnteredFormat": {"textFormat": {"bold": True}}},
                            "fields": "userEnteredFormat.textFormat.bold"}},
            {"updateSheetProperties": {"properties": {"sheetId": ws.id, "gridProperties": {"frozenRowCount": 1}},
                                       "fields": "gridProperties.frozenRowCount"}}]})
        return ws


def norm_date(v):
    """'2026-10-26', '2026. 10. 26', '2026/10/26' 등 → '2026-10-26' (아니면 빈 문자열)"""
    import re
    m = re.findall(r"\d+", str(v))
    return f"{int(m[0]):04d}-{int(m[1]):02d}-{int(m[2]):02d}" if len(m) >= 3 and len(m[0]) == 4 else ""


def is_paid(v):
    return v is True or str(v).strip().upper() in ("TRUE", "O", "Y", "완료", "입금")


def admin_paid_marks(since):
    """since 이후 관리자가 정산 채널에 쓴 '입금 이름 [이름…] [MM/DD]' → [(이름, 'MM/DD' 또는 None)]"""
    ch = hook_channel(WEBHOOK_SETTLE)
    if not ch:
        return []
    marks, names = [], {n for n, _ in MEMBERS}
    try:
        for user, _, content in fetch(ch, since, dt.datetime.now(KST) + D(minutes=1)):
            t = content.strip()
            if user != ADMIN or not t.startswith("입금"):
                continue
            toks = t.split()[1:]
            wk = next((x for x in toks if len(x) == 5 and x[2] == "/"), None)
            marks += [(x, wk) for x in toks if x in names]
    except Exception as e:
        print("관리자 입금 표시 읽기 실패 → 시트 체크만 사용:", e)
    return marks


def update_ledger(sh, wk, fines, since):
    """지난주 벌금(fines {이름: 금액})을 장부에 기록하고(wk=None이면 입금 표시만 반영),
    wk 이전 주차의 미입금 [(월요일, 이름, 금액)] 반환"""
    from gspread.utils import ValueInputOption, ValueRenderOption
    ws = ledger_ws(sh)
    rows = ws.get("A2:F500", value_render_option=ValueRenderOption.formatted)
    recs = []
    for r in rows:
        r = (r + [""] * 6)[:6]
        r[0] = norm_date(r[0])
        if r[0] and str(r[2]).strip():
            recs.append(r)
    key = {(str(r[0]).strip(), str(r[2]).strip()): r for r in recs}
    wks = wk.strftime("%Y-%m-%d") if wk else "9999-12-31"
    for name, fine in (fines.items() if wk else []):
        r = key.get((wks, name))
        if r:
            r[4] = int(fine)
        else:
            r = [wks, week_label(wk), name, False, int(fine), ""]
            recs.append(r)
            key[(wks, name)] = r
    for name, w in admin_paid_marks(since):
        for r in recs:
            if str(r[2]).strip() == name and not is_paid(r[3]) and (w is None or r[0][5:].replace("-", "/") == w):
                r[3], r[5] = True, (str(r[5]) + " 디스코드 입금 표시").strip()
    recs.sort(key=lambda r: (str(r[0]), [n for n, _ in MEMBERS].index(r[2]) if r[2] in dict(MEMBERS) else 99))
    out = [[str(r[0]).lstrip("'"), r[1], r[2], is_paid(r[3]), int(str(r[4]).replace(",", "").replace("원", "") or 0), r[5]] for r in recs]
    if out:
        ws.update(values=[["'" + r[0]] + r[1:] for r in out], range_name=f"A2:F{len(out) + 1}", value_input_option=ValueInputOption.user_entered)
    unpaid = []
    for r in out:
        if not r[3] and r[4] > 0 and r[0] < wks:
            unpaid.append((dt.datetime.fromisoformat(r[0]).replace(tzinfo=KST), r[2], r[4]))
    return unpaid


def unpaid_lines(unpaid, ids):
    lines = []
    for mon in sorted({m for m, _, _ in unpaid}):
        items = [f"{tag_of(n, ids)} {f:,}원" for m, n, f in unpaid if m == mon]
        lines.append(f"• {week_label(mon)}: " + ", ".join(items))
    return lines


def pay_deadline(item_mon):
    """주차(월요일) 벌금의 입금 마감일(date): 다음 주 월요일 정산 + PAY_DAYS-1일, 규칙 시작 전 주차는 RULE_START"""
    m = item_mon.date() if hasattr(item_mon, "hour") else item_mon
    return max(m + D(days=7 + PAY_DAYS - 1), dt.date.fromisoformat(RULE_START))


def warn_ws(sh):
    import gspread
    try:
        return sh.worksheet(WARN_TAB)
    except gspread.exceptions.WorksheetNotFound:
        ws = sh.add_worksheet(WARN_TAB, rows=300, cols=5)
        ws.update(values=[["입금 기한", "이름", "미입금 내역", "누적 경고", "결과"]], range_name="A1:E1")
        return ws


def pay_reminder(now, dry=False):
    """화요일 아침: 오늘 23:59 입금 마감 리마인드(벌금 정산 채널, 미입금자 멘션)"""
    if now.weekday() != PAY_DAYS - 1 or now.date() < dt.date.fromisoformat(RULE_START):
        return
    ch = hook_channel(WEBHOOK_SETTLE)
    if not dry and ch and posted_by_bot(ch, midnight(now), lambda t: t.startswith("🔔")):
        print("오늘 입금 리마인드 이미 올림 → 건너뜀")
        return
    _, sh = open_sheet()
    mon = midnight(now) - D(days=now.weekday())
    unpaid = update_ledger(sh, None, {}, mon - D(days=7))
    if not unpaid:
        print("입금 리마인드: 미입금 없음 → 글 없음")
        return
    ids = member_ids()
    lines = [f"🔔 **오늘({now.month}/{now.day} 화) 23:59까지 벌금 입금 마감이에요**",
             "아직 입금 확인이 안 된 벌금이에요. (토스뱅크 모임통장)"]
    lines += unpaid_lines(unpaid, ids)
    lines.append("이미 입금하셨다면 괜찮아요! 내일 입금 내역을 확인한 뒤, 기한이 지난 미입금 건만 다시 안내드릴게요 🙏")
    text = "\n".join(lines)
    print(text) if dry else post(WEBHOOK_SETTLE, text)


def warn_overdue(now, dry=False):
    """수~일 저녁(입금 확인 기준일이 기한 이후일 때만): 이번 주 화요일 입금 기한이 지난 미입금자에게 경고 1회(주 1회). 누적 WARN_LIMIT회면 마무리 안내"""
    today = now.date()
    mon = today - D(days=today.weekday())
    due = mon + D(days=PAY_DAYS - 1)
    if today <= due or today <= dt.date.fromisoformat(RULE_START):
        return
    _, sh = open_sheet()
    lw = ledger_ws(sh)
    conf = norm_date((lw.acell(CONFIRM_CELL).value or ""))
    if conf < due.isoformat():
        print(f"입금 확인 기준일({conf or '없음'})이 기한({due}) 전 → 토스 내역 대조 후 경고 (오늘은 건너뜀)")
        return
    unpaid = update_ledger(sh, None, {}, dt.datetime.combine(mon - D(days=7), dt.time(), KST))
    over = {}
    for m, n, f in unpaid:
        if pay_deadline(m) < today:
            over.setdefault(n, []).append((m, f))
    ws = warn_ws(sh)
    rows = [(r + [""] * 5)[:5] for r in ws.get("A2:E300")]
    count = {}
    for r in rows:
        if r[1]:
            count[r[1]] = count.get(r[1], 0) + 1
    done = {(norm_date(r[0]), r[1]) for r in rows if r[1]}
    new = []
    for n, _ in MEMBERS:
        if n not in over or (due.isoformat(), n) in done or count.get(n, 0) >= WARN_LIMIT:
            continue
        c = count.get(n, 0) + 1
        items = over[n]
        detail = " · ".join(f"{week_label(dt.datetime.combine(m.date() if hasattr(m, 'hour') else m, dt.time()))} {f:,}원" for m, f in items)
        new.append((n, c, sum(f for _, f in items), detail))
    if not new:
        print("입금 기한 경고 대상 없음")
        return
    ids = member_ids()
    lines = [f"🚨 **입금 기한({due.month}/{due.day} 화 23:59) 지난 벌금 안내**"]
    for n, c, tot, detail in new:
        lines.append(f"• {tag_of(n, ids)} 미입금 {tot:,}원 ({detail}) → **경고 {c}회**")
    lines.append(f"경고가 {WARN_LIMIT}회 쌓이면 아쉽지만 스터디를 마무리하게 돼요. 입금 후 관리자에게 알려주세요 🙏")
    bye = [n for n, c, _, _ in new if c >= WARN_LIMIT]
    for n in bye:
        lines += ["", f"🌱 {tag_of(n, ids)}님은 경고가 {WARN_LIMIT}회 쌓여 이번 스터디 여정은 여기서 마무리하게 되었어요. "
                      "그동안 함께해 주셔서 고마웠어요. 다시 도전하고 싶을 때 언제든 환영이에요!"]
    text = "\n".join(lines)
    if dry:
        print(text)
        return
    ws.append_rows([[due.isoformat(), n, detail, c, "마무리" if c >= WARN_LIMIT else "경고"]
                    for n, c, _, detail in new], value_input_option="USER_ENTERED")
    post(WEBHOOK_SETTLE, text)
    print(text)
    if bye:
        print("관리자 할 일: MEMBERS·시트에서 정리할 멤버 →", ", ".join(bye))


def ledger():
    """글은 올리지 않고, 벌금 계산기 탭에 있는 주차의 벌금을 입금 장부에 기록(처음 설정·보정용)"""
    from gspread.utils import ValueRenderOption
    _, sh = open_sheet()
    ws = sh.worksheet(SHEET_TAB)
    start = str(ws.get("C2")[0][0]).split("(")[0].strip()
    wk = dt.datetime.fromisoformat(start).replace(tzinfo=KST)
    col_b = ws.get("B5:B60")
    row_of = {str(r[0]).strip(): 5 + i for i, r in enumerate(col_b) if r and str(r[0]).strip()}
    rows = [(n, row_of[n]) for n, _ in MEMBERS if n in row_of]
    got = ws.batch_get([f"{COL_FINE}{r}" for _, r in rows], value_render_option=ValueRenderOption.unformatted)
    fines = {n: int(num(got[i])) for i, (n, _) in enumerate(rows) if num(got[i])}
    print(f"{week_label(wk)} 벌금:", fines or "없음")
    unpaid = update_ledger(sh, wk, fines, wk + D(days=7))
    print("이전 주차 미입금:", [(f"{m:%m/%d}", n, f) for m, n, f in unpaid] or "없음")


def settle():
    import gspread
    from gspread.utils import ValueInputOption, ValueRenderOption
    now = dt.datetime.now(KST)
    this_mon = midnight(now) - D(days=now.weekday())
    wk = this_mon - D(days=7)  # 지난주 월요일
    mark = f"주간 정산 ({wk:%m/%d} ~"
    ch_settle = hook_channel(WEBHOOK_SETTLE)
    if ch_settle and posted_by_bot(ch_settle, this_mon, lambda t: mark in t):
        print(f"{mark} 이미 올림 → 건너뜀")
        return
    word, study = posted_days(CH_WORD, wk), posted_days(CH_STUDY, wk)
    rested, _, absent, month_used = rest_info(wk)
    for n, _ in MEMBERS:
        if not joined(n, wk):
            absent.setdefault(n, "합류 전")
    next_rest, next_over, _, _ = rest_info(this_mon)

    creds, sh = open_sheet()
    ws = sh.worksheet(SHEET_TAB)
    ensure_layout(sh, ws, wk)
    col_b = ws.get("B5:B60")
    row_of = {str(r[0]).strip(): 5 + i for i, r in enumerate(col_b) if r and str(r[0]).strip()}

    # 1) 시트에 기록 (시작일, 주간 목표(공휴일 차감), 체크박스, 휴식(이번 주/이번 달)/불참/사유)
    hs = week_holidays(wk)
    updates = [{"range": "C2", "values": [[wk.strftime("%Y-%m-%d")]]},
               {"range": "L2", "values": [[week_goal(wk)]]}]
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
    fined, clean, total, fines = [], [], 0, {}
    for i, (name, _) in enumerate(rows):
        both, fine = num(got[i]), num(got[k + i])
        total += fine
        if fine:
            fines[name] = int(fine)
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

    # 5) 입금 장부: 지난주 벌금 기록 + 이전 주차 미입금 확인
    try:
        unpaid = update_ledger(sh, wk, fines, this_mon - D(days=7))
    except Exception as e:
        print("입금 장부 처리 실패 → 미입금 안내 생략:", e)
        unpaid = None
    ids = member_ids()

    # 6) 정산방에 올리기 (표 캡처 이미지 + 벌금 대상 멘션 + 미입금 안내)
    title = f"주간 정산 ({wk:%m/%d} ~ {wk + D(days=6):%m/%d})"
    short = [f"📊 **{title}** · 합계 {int(total):,}원", ""]
    if hs:
        short.append(f"📅 공휴일 {len(hs)}일({hol_text(hs)}) → 이번 정산 목표 주 {week_goal(wk)}회")
    due = pay_deadline(wk)
    if fines:
        short.append(f"💸 **{week_label(wk)} 벌금 입금 대상** ({BANK})")
        short += [f"• {tag_of(n, ids)} {f:,}원" for n, f in fines.items()]
    else:
        short.append("🎉 이번 정산 벌금 대상 없음")
    if unpaid:
        short += ["", "⚠️ **아직 입금 확인이 안 된 벌금**"] + unpaid_lines(unpaid, ids)
    if fines or unpaid:
        short.append(f"⏰ 입금 기한: **{due.month}/{due.day}({WD[due.weekday()]}) 23:59**까지 · "
                     f"지나면 경고 1회, 경고 {WARN_LIMIT}회면 스터디 마무리")
        short.append("입금하셨다면 관리자에게 알려주세요 🙏")
    if not_found:
        short.append("❗ 시트에 없는 이름: " + ", ".join(not_found))
    if unpaid is None:
        short.append("❗ 입금 장부 확인 실패 (미입금 안내 생략)")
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
    print("\n".join(short))
    print("\n".join(lines))


def announce():
    """announce.md 내용을 벌금-정산 채널(타일러 웹후크)에 그대로 올림. 수동 실행 전용"""
    p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "announce.md")
    text = open(p, encoding="utf-8").read().strip()
    if not text:
        print("announce.md 비어 있음 → 건너뜀")
        return
    post(WEBHOOK_SETTLE, text)
    print(text)


if __name__ == "__main__":
    args = " ".join(sys.argv[1:]).split()
    if args[0] == "layout":
        layout(" ".join(args[1:]) or None)
    else:
        {"morning": morning, "evening": evening, "night": night, "settle": settle, "ledger": ledger,
         "check": check, "announce": announce,
         "remind": lambda: pay_reminder(dt.datetime.now(KST), True),
         "warn": lambda: warn_overdue(dt.datetime.now(KST), True)}[args[0]]()
