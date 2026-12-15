import calendar
import hashlib
import json
import os
import re
import sys
import traceback
from datetime import date, datetime
from pathlib import Path

# ───────────────────────── 설정 ─────────────────────────
BASE_DIR = Path(os.getenv("TODER_DIR", r"C:\Users\wookyu\Desktop\toder_dashboard"))
OUTPUT_JSON = BASE_DIR / "data.json"
PASSWORD_CONFIG = BASE_DIR / "store_passwords.json"
LOG_FILE = BASE_DIR / "collect_log.txt"
AUDIT_SUMMARY_FILE = BASE_DIR / "collect_audit_summary.txt"
CATEGORY_MAP_FILE = BASE_DIR / "category_map.json"
STATE_FILE = Path.home() / ".toder_session.json"

MASTER_PASSWORD = os.getenv("TODER_MASTER_PW", "admin")
LOGIN_URL = "https://ceo.toorder.co.kr/auth/login?returnTo=%2Fdashboard"
TODER_ID = os.getenv("TODER_ID", "")
TODER_PW = os.getenv("TODER_PW", "")

ASSISTED_START = True              # 최초 로그인/화면 이동 확인 후 Enter로 수집 시작
UNATTENDED_BATCH = True            # True면 전 가맹점 수집 중 실패 시 멈추지 않고 다음 매장으로 자동 진행
ONLY_NORMAL_STORES = True          # True면 상태가 '정상'인 매장만 수집 ('해지' 제외)
AUTO_DETECT_NEW_STORES = True      # True면 기존 data.json에 없는 신규 가맹점 자동 감지 및 3개 기간 전체 수집
SKIP_VERIFIED_COLLECTED = True     # 스마트 이어받기: 오늘 이미 범용/전용 분류까지 검증된 매장은 스킵하고 미분류 구데이터 매장만 일괄 재수집
PAUSE_ON_FINISH = True             # 전체 수집 완료 후 브라우저/터미널 유지
PAUSE_ON_ERROR = True              # 치명적 오류 시 터미널 유지
DEBUG_NETWORK = False

# "full": 전 매장 3개 기간(prev3m, prev1m, mtd) 전체 재수집 (범용/전용 일괄 갱신용)
# "auto": 전 매장 재수집 완료 후 주간 운영 시 mtd만 고속 수집 + 월 변경 시 전체 수집
# "mtd_only": 강제로 mtd만 수집(단, 신규/누락 매장은 3개 기간 전체 수집)
COLLECT_MODE = "full"

# 0 = 제한 없음 (전 가맹점 일괄 재수집)
SAMPLE_LIMIT = 0

# 비워두면 전 가맹점 자동 추출. 특정 매장만 다시 돌릴 때만 입력 예: ["합정점", "화서역점"]
TARGET_STORES: list[str] = []

MIN_EXPECTED_ITEMS = 100           # 정상 수집 판정 최소 품목 수 (100개 미만 시 과소 수집으로 보고 즉시 재수집)
MAX_RETRY = 2                      # 매장별 일반 재시도 횟수
MAX_UNDER_RETRY = 2                # 100개 미만 과소 수집 감지 시 정밀 재수집 횟수
MAX_ZERO_RETRY = 1                 # 추정 사용량·발주량 0(미오픈 추정) 시 재조회 횟수 (1회 후 동일하면 제외)
MAX_PAGES = 200                    # 페이지네이션 안전 상한
MAX_SCROLL_STEPS = 100             # 한 페이지 내 스크롤 안전 상한
STALE_SCROLL_LIMIT = 4             # 새 품목이 연속 N회 안 나오면 스크롤 조기 종료(속도)
WRITE_EVERY = 3                    # N개 매장 성공마다 data.json 저장 (종료/오류 시에는 항상 저장)
JSON_INDENT = None            # None=압축 저장(빠름/용량 작음), 2로 바꾸면 사람이 읽기 쉬움
QUICK_RANGE_LABELS = {"mtd": ("이번 달", "이번달"), "prev1m": ("지난 달", "지난달", "전월")}
STORE_SUFFIX = re.compile(r"(점$|점\s*\()")

DUMMY_STORES = {"샘플지점", "현재선택매장", "샘플", "테스트", "test", "sample"}
CONFIRM_WORDS = ("확인", "적용", "적용하기", "선택완료", "선택 완료", "선택하기", "선택", "완료", "저장", "ok")
SEARCH_WORDS = ("조회", "검색")

NOISE_EXACT = {
    "0 필터", "필터", "매장명", "상태", "주소", "대표자 명", "대표자명",
    "오픈일", "폐점일", "태그", "정상", "해지", "휴점", "폐점", "전체", "선택",
    "입고일 기준", "테이블 관리", "내보내기", "품목 선택", "발주",
    "종합 분석", "매장 매출 분석", "매장 발주 분석", "기간별 발주액",
    "재료별 분석", "재료별 발주", "지도 분석", "종합 보고서",
    "리뷰 관리", "매장 관리", "계약 관리", "공지 소통", "사용량 분석", "매장 점검",
    "품목 코드", "품목 구분", "품목 명", "규격", "추정 사용량", "실제 발주량",
    "이전 조리율", "정량 조리율", "발주액 (원)", "평균 사용량", "평균 발주량",
    "평균 조리율", "평균 발주액 (원)", "범용", "전용", "매출 변동", "일별",
    "주별", "월별", "조회", "검색", "초기화", "닫기", "취소",
}
NOISE_PATTERN = re.compile(
    r"^(\d+\s*필터|\d{2,4}[.\-/]\d{2}[.\-/]\d{2}|\+\d+|품목\s*선택\s*\+\d+|총\s*개수:\s*\d+|"
    r"(서울|경기|인천|부산|대구|광주|대전|울산|세종|강원|충북|충남|전북|전남|경북|경남|제주)\s+.+|"
    r"\d+\s*(개|건|원|%|일|개월))$",
    re.IGNORECASE,
)

_LOG_LINES: list[str] = []


# ───────────────────────── 공통 유틸 ─────────────────────────
def log(msg: str):
    line = str(msg)
    try:
        print(line, flush=True)
    except UnicodeEncodeError:
        enc = getattr(sys.stdout, "encoding", None) or "utf-8"
        print(line.encode(enc, "replace").decode(enc, "replace"), flush=True)
    _LOG_LINES.append(f"{line}  ({datetime.now().strftime('%H:%M:%S')})")


def save_log():
    try:
        LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
        LOG_FILE.write_text("\n".join(_LOG_LINES) + "\n", encoding="utf-8")
    except Exception:
        pass


def pause(msg: str):
    log(msg)
    save_log()
    try:
        input()
    except (EOFError, OSError):
        if os.name == "nt":
            try:
                os.system("pause")
            except Exception:
                pass


def clean_text(text: str | None) -> str:
    s = (text or "").replace("\u200b", " ")
    return re.sub(r"\s+", " ", s).strip()


def is_dummy(name: str) -> bool:
    n = clean_text(name)
    return (not n) or (n in DUMMY_STORES) or (n.lower() in DUMMY_STORES)


def to_num(val, allow_float: bool = False):
    s = str(val or "").replace("\u2212", "-")
    cleaned = re.sub(r"[^0-9.-]", "", s)
    if not cleaned or cleaned in ("-", ".", "-."):
        return 0.0 if allow_float else 0
    try:
        num = float(cleaned)
        return round(num, 2) if allow_float else int(round(num))
    except ValueError:
        return 0.0 if allow_float else 0


def get_period_ranges(ref_date: date | None = None) -> dict[str, dict[str, str]]:
    today = ref_date or date.today()
    mtd_start = date(today.year, today.month, 1)

    if today.month == 1:
        prev_year, prev_month = today.year - 1, 12
    else:
        prev_year, prev_month = today.year, today.month - 1

    prev_last_day = calendar.monthrange(prev_year, prev_month)[1]
    p1_start = date(prev_year, prev_month, 1)
    p1_end = date(prev_year, prev_month, prev_last_day)

    start_idx = (prev_year * 12 + (prev_month - 1)) - 2
    p3_start = date(start_idx // 12, (start_idx % 12) + 1, 1)
    p3_end = p1_end

    return {
        "prev3m": {"from": p3_start.isoformat(), "to": p3_end.isoformat()},
        "prev1m": {"from": p1_start.isoformat(), "to": p1_end.isoformat()},
        "mtd": {"from": mtd_start.isoformat(), "to": today.isoformat()},
    }


def load_store_passwords(existing_data: dict | None) -> dict[str, str]:
    pw_map: dict[str, str] = {}
    for s_name, s_obj in ((existing_data or {}).get("stores") or {}).items():
        if not is_dummy(s_name) and isinstance(s_obj, dict) and s_obj.get("password"):
            pw_map[clean_text(s_name)] = str(s_obj["password"]).strip()

    if PASSWORD_CONFIG.exists():
        try:
            cfg = json.loads(PASSWORD_CONFIG.read_text(encoding="utf-8-sig"))
            if isinstance(cfg, dict):
                for k, v in cfg.items():
                    nm = clean_text(k)
                    if nm and not is_dummy(nm) and str(v or "").strip():
                        pw_map[nm] = str(v).strip()
        except Exception as e:
            log(f"  ! store_passwords.json 읽기 실패(무시): {e}")
    return pw_map


_CATEGORY_CACHE: dict[str, str] = {}


def load_category_map() -> dict[str, str]:
    global _CATEGORY_CACHE
    if CATEGORY_MAP_FILE.exists():
        try:
            raw = json.loads(CATEGORY_MAP_FILE.read_text(encoding="utf-8-sig"))
            if isinstance(raw, dict):
                _CATEGORY_CACHE = {
                    clean_text(k): v for k, v in raw.items()
                    if clean_text(k) and v in ("범용", "전용")
                }
        except Exception as e:
            log(f"  ! category_map.json 읽기 실패(무시): {e}")
    return _CATEGORY_CACHE


def save_category_map():
    if not _CATEGORY_CACHE:
        return
    try:
        CATEGORY_MAP_FILE.parent.mkdir(parents=True, exist_ok=True)
        CATEGORY_MAP_FILE.write_text(
            json.dumps(_CATEGORY_CACHE, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    except Exception:
        pass


def write_data_json(ranges: dict, stores_dict: dict):
    clean_stores = {
        clean_text(k): v for k, v in (stores_dict or {}).items() if not is_dummy(k)
    }
    payload = {
        "updatedAt": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "masterPassword": MASTER_PASSWORD,
        "ranges": ranges,
        "stores": clean_stores,
    }
    save_category_map()
    OUTPUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(payload, ensure_ascii=False, indent=JSON_INDENT,
                      separators=None if JSON_INDENT else (",", ":"))
    tmp = OUTPUT_JSON.with_name(OUTPUT_JSON.name + ".tmp")
    try:
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, OUTPUT_JSON)
    except PermissionError:
        OUTPUT_JSON.write_text(text, encoding="utf-8")


# ───────────────────────── 표 파싱 ─────────────────────────
def detect_column_map(headers: list[str]) -> dict[str, int]:
    mapping = {
        "code": 0, "category": 1, "name": 2, "spec": 3, "estUsage": 4,
        "actualOrder": 5, "prevCookingRate": 6, "cookingRate": 7, "orderCost": 8,
    }
    for idx, h in enumerate(headers):
        norm = re.sub(r"\s+", "", clean_text(h)).lower()
        if "평균" in norm:
            continue
        if "품목코드" in norm or norm == "코드":
            mapping["code"] = idx
        elif "품목구분" in norm or norm == "구분":
            mapping["category"] = idx
        elif "품목명" in norm or norm == "품목":
            mapping["name"] = idx
        elif "규격" in norm:
            mapping["spec"] = idx
        elif "추정" in norm or "예상사용량" in norm:
            mapping["estUsage"] = idx
        elif "실제발주량" in norm or norm.startswith("실") or "발주량" in norm:
            mapping["actualOrder"] = idx
        elif "이전조리율" in norm or "이전조리" in norm:
            mapping["prevCookingRate"] = idx
        elif "정량조리율" in norm or "조리율" in norm:
            mapping["cookingRate"] = idx
        elif "발주액" in norm or "발주금액" in norm or "금액" in norm or norm.startswith("발주"):
            mapping["orderCost"] = idx
    return mapping


_SNAPSHOT_JS = r"""() => {
    const isVis = (el) => {
        const st = getComputedStyle(el);
        if (st.display === 'none' || st.visibility === 'hidden' || parseFloat(st.opacity) === 0) return false;
        const r = el.getBoundingClientRect();
        return r.width > 0 && r.height > 0;
    };
    const txt = (el) => (el.innerText || el.textContent || '')
        .replace(/\u200b/g, ' ').replace(/\s+/g, ' ').trim();

    const tables = [...document.querySelectorAll('table')].filter(isVis);
    if (tables.length) {
        const hasTh = (t) => !!t.querySelector('thead, th');
        const info = tables.map((t) => {
            const headText = txt(t.querySelector('thead') || t.querySelector('tr') || t);
            const r = t.getBoundingClientRect();
            return { t, left: r.left, rowCnt: t.querySelectorAll('tbody tr').length, isHead: hasTh(t) && (headText.includes('품목') || headText.includes('발주')) };
        });
        const byRows = (a, b) => b.rowCnt - a.rowCnt;
        const headTbl = info.filter(i => i.isHead).sort(byRows)[0] || null;

        let body;
        if (headTbl && headTbl.rowCnt > 0) body = headTbl;
        else if (headTbl) body = info.filter(i => !hasTh(i.t)).sort(byRows)[0] || headTbl;
        else body = info.slice().sort(byRows)[0];
        const headSrc = (headTbl || body).t;

        // 좌측 고정 컬럼 테이블(품목 코드 / 품목 구분 / 품목명)이 별도 table로 분리된 경우 탐색
        const leftPinned = info.find(i => i.t !== body.t && i.rowCnt === body.rowCnt && i.rowCnt > 0 && i.left < body.left - 10) || null;

        let headers = [];
        for (const tr of headSrc.querySelectorAll('thead tr')) {
            const cells = [...tr.children].map(txt);
            if (cells.length >= headers.length) headers = cells;
        }
        if (!headers.length) headers = [...headSrc.querySelectorAll('tr th')].map(txt);

        if (leftPinned) {
            const leftHeadTr = leftPinned.t.querySelector('thead tr') || leftPinned.t.querySelector('tr');
            const leftHeaders = leftHeadTr ? [...leftHeadTr.children].map(txt) : [];
            if (leftHeaders.length) headers = [...leftHeaders, ...headers];
        }

        const bodyTrs = [...body.t.querySelectorAll('tbody tr')];
        const leftTrs = leftPinned ? [...leftPinned.t.querySelectorAll('tbody tr')] : [];
        const rows = [];
        const rowTexts = [];

        for (let idx = 0; idx < bodyTrs.length; idx++) {
            const bTr = bodyTrs[idx];
            const bCells = [...bTr.children].map(txt);
            const lTr = leftTrs[idx] || null;
            const lCells = lTr ? [...lTr.children].map(txt) : [];
            const merged = lCells.length ? [...lCells, ...bCells] : bCells;
            if (merged.length < 3) continue;
            rows.push(merged);
            rowTexts.push(((lTr ? txt(lTr) + ' ' : '') + txt(bTr)).trim());
        }
        return { headers, rows, rowTexts };
    }

    const roleRows = [...document.querySelectorAll('[role="row"]')].filter(isVis);
    if (roleRows.length) {
        const defaultHeaders = [
            "품목 코드", "품목 구분", "품목명", "규격", "추정 사용량",
            "실제 발주량", "이전 조리율", "정량 조리율", "발주액",
            "평균 사용량", "평균 발주량", "평균 조리율", "평균 발주액"
        ];
        let headers = [];
        const rawEntries = [];

        for (const rEl of roleRows) {
            const rect = rEl.getBoundingClientRect();
            if (rect.width < 80) continue;
            const isShown = (el) => {
                const st = getComputedStyle(el);
                return st.display !== 'none' && st.visibility !== 'hidden';
            };
            let cellEls = [...rEl.querySelectorAll('[role="cell"], [role="gridcell"], [role="columnheader"]')].filter(isShown);
            if (!cellEls.length) {
                cellEls = [...rEl.children].filter(isShown);
            }
            const cells = cellEls.map(txt);
            if (cells.filter(Boolean).length < 1) continue;

            const isHeaderRow =
                rEl.querySelector('[role="columnheader"]') !== null ||
                (cells.includes("품목 코드") || (cells.includes("품목 구분") && cells.includes("품목명")) || (cells.includes("규격") && cells.includes("실제 발주량")));

            rawEntries.push({ top: rect.top, left: rect.left, width: rect.width, cells, fullText: txt(rEl), isHeaderRow });
        }

        // 같은 Y좌표(±6px)에 좌측 고정 row와 우측 데이터 row가 분리된 경우 좌->우 순서로 병합
        rawEntries.sort((a, b) => (Math.abs(a.top - b.top) <= 6 ? a.left - b.left : a.top - b.top));
        const grouped = [];
        for (const ent of rawEntries) {
            const last = grouped[grouped.length - 1];
            if (last && Math.abs(last.top - ent.top) <= 6 && last.isHeaderRow === ent.isHeaderRow) {
                last.cells.push(...ent.cells);
                last.fullText = (last.fullText + ' ' + ent.fullText).trim();
            } else {
                grouped.push({ top: ent.top, isHeaderRow: ent.isHeaderRow, cells: [...ent.cells], fullText: ent.fullText });
            }
        }

        const dataRows = [];
        const rowTexts = [];
        for (const g of grouped) {
            if (g.cells.filter(Boolean).length < 4) continue;
            if (g.isHeaderRow) {
                if (g.cells.length >= headers.length) headers = g.cells;
                continue;
            }
            dataRows.push(g.cells);
            rowTexts.push(g.fullText);
        }

        if (!headers.length) headers = defaultHeaders;
        return { headers, rows: dataRows, rowTexts };
    }

    return null;
}"""

_ROWS_READY_JS = r"""() => {
    const s = (__SNAPSHOT_JS__)();
    if (s && s.rows && s.rows.length) return true;
    return /데이터가\s*없|조회된\s*(데이터|내역|결과)가?\s*없|결과가\s*없|No\s+(data|results)/i.test(document.body.innerText || '');
}""".replace("__SNAPSHOT_JS__", _SNAPSHOT_JS)


def snapshot_table(page) -> dict | None:
    try:
        return page.evaluate(_SNAPSHOT_JS)
    except Exception:
        return None


def table_signature(page) -> str:
    snap = snapshot_table(page)
    if not snap or not snap["rows"]:
        return ""
    head = json.dumps(snap["rows"][:5], ensure_ascii=False)
    return hashlib.md5(head.encode("utf-8")).hexdigest() + f":{len(snap['rows'])}"


def wait_loading_done(page, timeout_ms: int = 5000):
    """스피너/로딩 오버레이가 사라질 때까지 빠르게 대기"""
    try:
        page.wait_for_function(
            r"""() => {
                const spinners = [...document.querySelectorAll(
                    '[role="progressbar"], [class*="spinner" i], [class*="loading" i], [class*="skeleton" i], .MuiCircularProgress-root, .MuiLinearProgress-root'
                )];
                return !spinners.some(el => {
                    const st = getComputedStyle(el);
                    if (st.display === 'none' || st.visibility === 'hidden' || parseFloat(st.opacity) === 0) return false;
                    const r = el.getBoundingClientRect();
                    return r.width > 0 && r.height > 0;
                });
            }""",
            timeout=timeout_ms,
        )
    except Exception:
        pass


def wait_update_finished(page, prev_sig: str, timeout_ms: int = 4500) -> bool:
    """스피너 종료 + 표 갱신(또는 빈 결과 렌더링)이 확인되는 즉시 반환"""
    waited = 0
    step = 100
    while waited < timeout_ms:
        page.wait_for_timeout(step)
        waited += step
        try:
            js_fn = r"""(arg) => {
                const isVis = (el) => {
                    const st = getComputedStyle(el);
                    if (st.display === 'none' || st.visibility === 'hidden' || parseFloat(st.opacity) === 0) return false;
                    const r = el.getBoundingClientRect();
                    return r.width > 0 && r.height > 0;
                };
                const hasSpinner = [...document.querySelectorAll(
                    '[role="progressbar"], [class*="spinner" i], [class*="loading" i], [class*="skeleton" i], .MuiCircularProgress-root, .MuiLinearProgress-root'
                )].some(isVis);
                if (hasSpinner) return { ready: false, changed: false };

                const s = (__SNAPSHOT_JS__)();
                const rowCnt = (s && s.rows) ? s.rows.length : 0;
                const noData = /데이터가\s*없|조회된\s*(데이터|내역|결과)가?\s*없|결과가\s*없|No\s+(data|results)/i.test(document.body.innerText || '');
                if (!rowCnt && !noData) return { ready: false, changed: false };

                let curSig = '';
                if (rowCnt) {
                    const head = JSON.stringify(s.rows.slice(0, 5));
                    curSig = rowCnt + ':' + head.length + ':' + (s.rows[0][0] || '') + ':' + (s.rows[rowCnt - 1][0] || '');
                }
                return { ready: true, changed: !arg.prevSig || curSig !== arg.prevSig };
            }""".replace("__SNAPSHOT_JS__", _SNAPSHOT_JS)
            done = page.evaluate(js_fn, {"prevSig": prev_sig})
            if done and done.get("ready"):
                return bool(done.get("changed"))
        except Exception:
            pass
    return False


def wait_settled(page, timeout_ms: int = 3000):
    try:
        page.wait_for_load_state("networkidle", timeout=timeout_ms)
    except Exception:
        pass
    wait_loading_done(page, timeout_ms=timeout_ms)


def normalize_item_category(raw_cat: str, cells: list[str], code: str, name: str = "", row_text: str = "") -> str:
    # 1순위: 품목 구분 컬럼 직접 추출
    c = clean_text(raw_cat)
    if "범용" in c:
        return "범용"
    if "전용" in c:
        return "전용"

    # 2순위: 앞쪽 셀 및 행 전체 텍스트에서 '범용' / '전용' 토큰 탐색
    for cell in cells[:5]:
        t = clean_text(cell)
        if t == "범용" or re.search(r"(^|\s)범용(\s|$)", t):
            return "범용"
        if t == "전용" or re.search(r"(^|\s)전용(\s|$)", t):
            return "전용"
    rt = clean_text(row_text)
    if rt:
        if re.search(r"(^|\s)범용(\s|$)", rt):
            return "범용"
        if re.search(r"(^|\s)전용(\s|$)", rt):
            return "전용"

    # 3순위: category_map.json 마스터 캐시 조회
    cd = clean_text(code)
    nm = clean_text(name)
    for k in (f"{cd}|{nm}" if cd else "", nm):
        if k and k in _CATEGORY_CACHE:
            return _CATEGORY_CACHE[k]

    # 4순위: 최후 보조 코드 판별
    if cd == "범용" or cd.startswith("1000"):
        return "범용"
    return "전용"


def row_to_item(cells: list[str], col_map: dict[str, int], store_name: str, row_text: str = "") -> dict | None:
    def pick(key: str, default: str = "") -> str:
        idx = col_map.get(key, -1)
        return cells[idx] if 0 <= idx < len(cells) else default

    code = pick("code")
    raw_cat = pick("category")
    name = pick("name")
    spec = pick("spec")
    if name in ("", "범용", "전용"):
        name = next((c for c in (cells[2] if len(cells) > 2 else "", cells[1] if len(cells) > 1 else "", code)
                     if c and c not in ("범용", "전용") and not re.fullmatch(r"[A-Z0-9_-]{2,15}", c)), "")
    if spec in ("범용", "전용") and len(cells) > 3 and cells[3] not in ("범용", "전용", ""):
        spec = cells[3]
    if not name and not code:
        return None
    if code in ("품목 코드", "코드") or name in ("품목명", "품목 명", "품목"):
        return None
    if clean_text(name) in ("합계", "총계", "소계", "총합", "전체", "합 계") or clean_text(code) in ("합계", "총계", "소계"):
        return None
    clean_code = "" if clean_text(code) in ("범용", "전용") else clean_text(code)
    clean_nm = clean_text(name)
    category = normalize_item_category(raw_cat, cells, clean_code, name=clean_nm, row_text=row_text)
    if clean_nm:
        if clean_code:
            _CATEGORY_CACHE[f"{clean_code}|{clean_nm}"] = category
        _CATEGORY_CACHE[clean_nm] = category
    return {
        "store": store_name,
        "code": clean_code,
        "category": category,
        "name": clean_nm,
        "spec": clean_text(spec),
        "estUsage": to_num(pick("estUsage", "0"), allow_float=True),
        "actualOrder": to_num(pick("actualOrder", "0"), allow_float=True),
        "prevCookingRate": to_num(pick("prevCookingRate", "0"), allow_float=True),
        "cookingRate": to_num(pick("cookingRate", "0"), allow_float=True),
        "orderCost": to_num(pick("orderCost", "0")),
    }


def _scroll_all_containers_step(page, step_px: int = 450) -> bool:
    return bool(page.evaluate(
        r"""(stepPx) => {
            const isVis = (el) => {
                const st = getComputedStyle(el);
                if (st.display === 'none' || st.visibility === 'hidden' || parseFloat(st.opacity) === 0) return false;
                const r = el.getBoundingClientRect();
                return r.width > 0 && r.height > 0;
            };
            let anyMoved = false;
            const containers = [...document.querySelectorAll('div, ul, tbody, section, main, [role="dialog"], [class*="table" i], [class*="grid" i], [class*="scroll" i]')]
                .filter(el => isVis(el) && el.scrollHeight > el.clientHeight + 10)
                .sort((a, b) => (b.scrollHeight - b.clientHeight) - (a.scrollHeight - a.clientHeight));
            for (const box of containers) {
                const prev = box.scrollTop;
                box.scrollTop = Math.min(box.scrollHeight, box.scrollTop + stepPx);
                if (box.scrollTop > prev) anyMoved = true;
            }
            const tableRows = [...document.querySelectorAll('tbody tr, [role="row"]')].filter(isVis);
            if (tableRows.length) {
                const lastRow = tableRows[tableRows.length - 1];
                const beforeTop = lastRow.getBoundingClientRect().top;
                try {
                    lastRow.scrollIntoView({ block: 'end', behavior: 'instant' });
                } catch (e) {}
                const afterTop = lastRow.getBoundingClientRect().top;
                if (Math.abs(afterTop - beforeTop) > 2) anyMoved = true;
            }
            const prevY = window.scrollY;
            window.scrollBy(0, stepPx);
            if (window.scrollY > prevY) anyMoved = true;
            return anyMoved;
        }""",
        step_px,
    ))


def _scroll_popup_step(page, step_px: int = 160) -> bool:
    return bool(page.evaluate(
        r"""(stepPx) => {
            const isVis = (el) => {
                const st = getComputedStyle(el);
                if (st.display === 'none' || st.visibility === 'hidden' || parseFloat(st.opacity) === 0) return false;
                const r = el.getBoundingClientRect();
                return r.width > 0 && r.height > 0;
            };
            const popups = [...document.querySelectorAll(
                '[role="dialog"], [role="listbox"], [class*="modal" i], [class*="popover" i], [class*="dropdown" i], [class*="drawer" i]'
            )].filter(isVis);

            const roots = popups.length ? [popups[popups.length - 1]] : [document.body];
            let anyMoved = false;
            for (const root of roots) {
                const scrollers = [root, ...root.querySelectorAll('div, ul, tbody, section')]
                    .filter(el => isVis(el) && el.scrollHeight > el.clientHeight + 10);
                for (const box of scrollers) {
                    const prev = box.scrollTop;
                    box.scrollTop = Math.min(box.scrollHeight, box.scrollTop + stepPx);
                    if (box.scrollTop > prev) anyMoved = true;
                }
            }
            return anyMoved;
        }""",
        step_px,
    ))


def _wheel_popup(page, delta_y: int = 180):
    try:
        box = page.evaluate(
            r"""() => {
                const isVis = (el) => {
                    const st = getComputedStyle(el);
                    if (st.display === 'none' || st.visibility === 'hidden' || parseFloat(st.opacity) === 0) return false;
                    const r = el.getBoundingClientRect();
                    return r.width > 0 && r.height > 0;
                };
                const popups = [...document.querySelectorAll(
                    '[role="dialog"], [role="listbox"], [class*="modal" i], [class*="popover" i], [class*="dropdown" i], [class*="drawer" i]'
                )].filter(isVis);
                if (!popups.length) return null;
                const r = popups[popups.length - 1].getBoundingClientRect();
                return { x: r.left + r.width / 2, y: r.top + r.height / 2 };
            }"""
        )
        if box:
            page.mouse.move(float(box["x"]), float(box["y"]))
            page.mouse.wheel(0, delta_y)
    except Exception:
        pass


def _reset_all_scrolls(page):
    page.evaluate(
        r"""() => {
            for (const el of document.querySelectorAll('div, ul, tbody, section, main, [role="dialog"]')) {
                if (el.scrollTop > 0) el.scrollTop = 0;
                if (el.scrollLeft > 0) el.scrollLeft = 0;
            }
            window.scrollTo(0, 0);
        }"""
    )


def go_next_page(page, prev_first_row: list[str]) -> bool:
    clicked = False
    nxt = page.locator(
        'nav button[aria-label*="next" i], [class*="pagination" i] button[aria-label*="next" i], '
        '[class*="pagination" i] button:has-text("다음"), [class*="pagination" i] button:has-text(">"), '
        'button[aria-label*="다음" i], button[title*="다음" i]'
    ).last
    try:
        if nxt.count() > 0 and nxt.get_attribute("disabled") is None and (nxt.get_attribute("aria-disabled") or "").lower() != "true":
            if nxt.is_visible() and nxt.is_enabled():
                nxt.click()
                clicked = True
    except Exception:
        pass

    if not clicked:
        try:
            clicked = bool(page.evaluate(
                r"""() => {
                    const isVis = (el) => {
                        const st = getComputedStyle(el);
                        if (st.display === 'none' || st.visibility === 'hidden' || parseFloat(st.opacity) === 0) return false;
                        const r = el.getBoundingClientRect();
                        return r.width > 0 && r.height > 0 && r.top > 250;
                    };
                    const pagers = [...document.querySelectorAll('nav, [class*="pagination" i], [class*="pager" i]')].filter(isVis);
                    for (const pg of pagers) {
                        const btns = [...pg.querySelectorAll('button, [role="button"], li, a')].filter(isVis);
                        let activeNum = null;
                        for (const b of btns) {
                            const t = (b.innerText || '').trim();
                            if (!/^\d+$/.test(t)) continue;
                            const cls = String(b.className || '').toLowerCase();
                            const aria = (b.getAttribute('aria-current') || '').toLowerCase();
                            if (aria === 'true' || aria === 'page' || /active|selected|current|primary|contained/.test(cls)) {
                                activeNum = parseInt(t, 10);
                                break;
                            }
                        }
                        if (activeNum !== null) {
                            const nextNumStr = String(activeNum + 1);
                            const nextBtn = btns.find(b => (b.innerText || '').trim() === nextNumStr && !b.hasAttribute('disabled'));
                            if (nextBtn) {
                                nextBtn.click();
                                return true;
                            }
                        }
                    }
                    return false;
                }"""
            ))
        except Exception:
            clicked = False

    if not clicked:
        return False

    for _ in range(28):
        page.wait_for_timeout(150)
        snap = snapshot_table(page)
        if snap and snap["rows"] and snap["rows"][0] != prev_first_row:
            return True
    return False


def parse_table_rows(page, store_name: str, slow_scan: bool = False) -> list[dict]:
    if slow_scan:
        wait_settled(page, timeout_ms=3500)
    wait_loading_done(page, timeout_ms=5000 if slow_scan else 4500)
    try:
        page.wait_for_function(_ROWS_READY_JS, timeout=5000)
    except Exception:
        wait_loading_done(page, timeout_ms=2000)
        snap_check = snapshot_table(page)
        if not snap_check or not snap_check.get("rows"):
            log("    ! 보이는 표 데이터 행을 찾지 못함 (0건)")
            return []

    items: dict[tuple, dict] = {}
    visited_pages: set[str] = set()

    def absorb(snap) -> int:
        if not snap or not snap["rows"]:
            return 0
        c_map = detect_column_map(snap["headers"])
        row_texts = snap.get("rowTexts") or []
        added = 0
        for r_idx, cells in enumerate(snap["rows"]):
            r_txt = row_texts[r_idx] if r_idx < len(row_texts) else ""
            it = row_to_item(cells, c_map, store_name, row_text=r_txt)
            if not it:
                continue
            key = (it["code"], it["name"], it["spec"])
            if key not in items:
                items[key] = it
                added += 1
        return added

    for _ in range(1, MAX_PAGES + 1):
        _reset_all_scrolls(page)
        snap = snapshot_table(page)
        if not snap or not snap["rows"]:
            break

        first_row = snap["rows"][0]
        absorb(snap)

        stale = 0
        stale_limit = STALE_SCROLL_LIMIT * 2 if slow_scan else STALE_SCROLL_LIMIT
        step_wait_ms = 120 if slow_scan else 60
        for _ in range(MAX_SCROLL_STEPS):
            if not _scroll_all_containers_step(page, 650):
                break
            page.wait_for_timeout(step_wait_ms)
            if absorb(snapshot_table(page)) == 0:
                stale += 1
                if stale >= stale_limit:
                    break
            else:
                stale = 0

        sig = json.dumps(first_row, ensure_ascii=False)
        if sig in visited_pages:
            break
        visited_pages.add(sig)

        _reset_all_scrolls(page)
        if not go_next_page(page, first_row):
            break
    else:
        log(f"    ! 페이지 상한({MAX_PAGES}) 도달 - 일부 누락 가능")

    _reset_all_scrolls(page)
    result = list(items.values())
    if result:
        sample = result[0]
        ded_cnt = sum(1 for x in result if x.get("category") == "전용")
        gen_cnt = sum(1 for x in result if x.get("category") == "범용")
        log(
            f"    -> 수집 확인: 총 {len(result)}건 (전용 {ded_cnt} / 범용 {gen_cnt}) | 첫 품목: [{sample.get('category')}] {sample.get('name')} "
            f"(추정={sample.get('estUsage')}, 발주={sample.get('actualOrder')}, 금액={sample.get('orderCost')})"
        )
    else:
        log("    -> 수집 확인: 0건")
    return result


# ───────────────────────── 페이지 조작 및 기간 선택 ─────────────────────────
def navigate_to_material_order(page):
    snap = snapshot_table(page)
    if snap and any("품목" in h for h in (snap.get("headers") or [])):
        log("[이동] 이미 재료별 발주 표 화면이라 메뉴 이동을 생략합니다.")
        return
    for label in ("매장 발주 분석", "재료별 분석", "재료별 발주"):
        locs = page.locator(
            f'a:has-text("{label}"), button:has-text("{label}"), '
            f'[role="button"]:has-text("{label}"), li:has-text("{label}")'
        )
        for i in range(locs.count()):
            el = locs.nth(i)
            try:
                if el.is_visible() and len(clean_text(el.inner_text())) <= 25:
                    el.click()
                    page.wait_for_timeout(350)
                    break
            except Exception:
                continue
    wait_settled(page)


def _dismiss_calendar_popup(page):
    try:
        for label in ("닫기", "취소"):
            btns = page.locator(f'button:has-text("{label}"), [role="button"]:has-text("{label}")')
            for i in range(btns.count()):
                b = btns.nth(i)
                try:
                    if b.is_visible() and b.is_enabled() and len(clean_text(b.inner_text())) <= 6:
                        b.click()
                        page.wait_for_timeout(120)
                        return
                except Exception:
                    continue
    except Exception:
        pass

    try:
        page.keyboard.press("Escape")
        page.wait_for_timeout(150)
    except Exception:
        pass


def _read_current_date_display(page) -> str:
    try:
        return page.evaluate(
            r"""() => {
                const isVis = (el) => {
                    const st = getComputedStyle(el);
                    if (st.display === 'none' || st.visibility === 'hidden' || parseFloat(st.opacity) === 0) return false;
                    const r = el.getBoundingClientRect();
                    return r.width > 0 && r.height > 0 && r.top < 260;
                };
                const found = [];
                for (const el of document.querySelectorAll('input, button, [role="button"], div, span')) {
                    if (!isVis(el)) continue;
                    const t = ((el.value !== undefined ? el.value : '') + ' ' + (el.innerText || '')).replace(/\s+/g, ' ').trim();
                    if (/\d{2,4}[.\-/]\d{1,2}[.\-/]\d{1,2}/.test(t) && t.length <= 50) {
                        found.push(t);
                    }
                }
                return found.slice(0, 8).join(' | ');
            }"""
        ) or ""
    except Exception:
        return ""


def _click_quick_range_if_present(page, period_key: str) -> bool:
    labels = QUICK_RANGE_LABELS.get(period_key)
    if not labels:
        return False
    for label in labels:
        locs = page.locator(
            f'button:has-text("{label}"), [role="button"]:has-text("{label}"), '
            f'div:has-text("{label}"), span:has-text("{label}")'
        )
        for i in range(locs.count()):
            el = locs.nth(i)
            try:
                if not el.is_visible():
                    continue
                txt = clean_text(el.inner_text())
                r = el.bounding_box()
                if txt == label and r and r["width"] <= 150 and r["height"] <= 55:
                    el.click()
                    page.wait_for_timeout(200)
                    return True
            except Exception:
                continue
    return False


def _try_fill_editable_date_inputs(page, d_from: str, d_to: str) -> bool:
    native = page.locator('input[type="date"]')
    vis_native = [native.nth(i) for i in range(native.count()) if native.nth(i).is_visible()]
    if len(vis_native) >= 2:
        try:
            vis_native[0].fill(d_from)
            vis_native[1].fill(d_to)
            page.wait_for_timeout(150)
            return True
        except Exception:
            pass

    text_inputs = page.locator('input[type="text"], input:not([type])')
    date_inputs = []
    for i in range(text_inputs.count()):
        el = text_inputs.nth(i)
        try:
            if not el.is_visible() or el.get_attribute("readonly") is not None:
                continue
            r = el.bounding_box()
            if not r or r["y"] > 260:
                continue
            val = clean_text(el.input_value())
            if re.search(r"\d{2,4}[.\-/]\d{1,2}[.\-/]\d{1,2}", val):
                date_inputs.append((el, val))
        except Exception:
            continue

    if len(date_inputs) >= 2:
        try:
            for idx, target_iso in enumerate((d_from, d_to)):
                el, sample_val = date_inputs[idx]
                sep = "." if "." in sample_val else ("/" if "/" in sample_val else "-")
                short_yr = bool(re.match(r"^\d{2}[.\-/]", sample_val))
                y, m, d = target_iso.split("-")
                formatted = f"{y[2:] if short_yr else y}{sep}{m}{sep}{d}"
                el.click()
                page.keyboard.press("Control+a")
                page.keyboard.type(formatted, delay=20)
                page.keyboard.press("Enter" if idx == 1 else "Tab")
                page.wait_for_timeout(120)
            return True
        except Exception:
            pass

    return False


def _open_date_picker_popup(page) -> bool:
    return bool(page.evaluate(
        r"""() => {
            const isVis = (el) => {
                const st = getComputedStyle(el);
                if (st.display === 'none' || st.visibility === 'hidden' || parseFloat(st.opacity) === 0) return false;
                const r = el.getBoundingClientRect();
                return r.width > 0 && r.height > 0 && r.top < 260;
            };
            const cands = [...document.querySelectorAll('button, [role="button"], input, div, span')].filter(isVis);
            let best = null, bestArea = 1e9;
            for (const el of cands) {
                const t = ((el.value !== undefined ? el.value : '') + ' ' + (el.innerText || '')).replace(/\s+/g, ' ').trim();
                const r = el.getBoundingClientRect();
                if (/\d{2,4}[.\-/]\d{1,2}[.\-/]\d{1,2}/.test(t) && t.length <= 50
                    && r.width >= 70 && r.width <= 400 && r.height >= 24 && r.height <= 68) {
                    const area = r.width * r.height;
                    if (area < bestArea) {
                        bestArea = area;
                        best = el;
                    }
                }
            }
            if (best) {
                best.click();
                return true;
            }
            return false;
        }"""
    ))


def _navigate_calendar_and_pick_day(page, target_iso: str) -> bool:
    y_str, m_str, d_str = target_iso.split("-")
    t_year, t_month, t_day = int(y_str), int(m_str), int(d_str)
    t_ym = t_year * 12 + t_month

    for _ in range(18):
        res = page.evaluate(
            r"""(arg) => {
                const isVis = (el) => {
                    const st = getComputedStyle(el);
                    if (st.display === 'none' || st.visibility === 'hidden' || parseFloat(st.opacity) === 0) return false;
                    const r = el.getBoundingClientRect();
                    return r.width > 0 && r.height > 0;
                };
                const txt = (el) => (el.innerText || el.textContent || '').replace(/\u200b/g, ' ').replace(/\s+/g, ' ').trim();

                const scopes = [...document.querySelectorAll(
                    '[role="dialog"], [class*="calendar" i], [class*="datepicker" i], [class*="date-picker" i], [class*="popover" i], [class*="picker" i]'
                )].filter(isVis);
                const root = scopes.length ? scopes[scopes.length - 1] : document.body;

                const cells = [...root.querySelectorAll('button, [role="gridcell"], td, div, span')].filter(el => {
                    if (!isVis(el)) return false;
                    const r = el.getBoundingClientRect();
                    return r.width >= 18 && r.width <= 72 && r.height >= 18 && r.height <= 72;
                });
                for (const el of cells) {
                    const meta = [el.getAttribute('aria-label') || '', el.getAttribute('data-date') || '', el.getAttribute('title') || ''].join(' ');
                    const dis = el.hasAttribute('disabled') || (el.getAttribute('aria-disabled') || '').toLowerCase() === 'true';
                    if (!dis && (meta.includes(arg.iso) || meta.includes(arg.dot))) {
                        el.click();
                        return { status: 'picked' };
                    }
                }

                const headers = [];
                for (const el of root.querySelectorAll('div, span, p, h2, h3, h4, strong, th, button')) {
                    if (!isVis(el)) continue;
                    const t = txt(el);
                    if (t.length > 25) continue;
                    let m = t.match(/(20\d{2})\s*[년.\-/]\s*(\d{1,2})\s*월?/);
                    if (m) {
                        const r = el.getBoundingClientRect();
                        headers.push({ el, y: parseInt(m[1], 10), m: parseInt(m[2], 10), x: r.left, yPos: r.top });
                    }
                }

                if (!headers.length) return { status: 'no_header' };

                const matchHeader = headers.find(h => h.y === arg.year && h.m === arg.month);
                if (matchHeader) {
                    const dayStr = String(arg.day);
                    const dayPad = String(arg.day).padStart(2, '0');
                    const candidates = cells.filter(el => {
                        const t = txt(el);
                        if (t !== dayStr && t !== dayPad) return false;
                        const cls = String(el.className || '').toLowerCase();
                        const dis = el.hasAttribute('disabled')
                            || (el.getAttribute('aria-disabled') || '').toLowerCase() === 'true'
                            || /outside|prev-month|next-month|disabled|muted|other-month/.test(cls);
                        return !dis;
                    });

                    if (candidates.length === 1) {
                        candidates[0].click();
                        return { status: 'picked' };
                    }
                    if (candidates.length > 1) {
                        candidates.sort((a, b) => {
                            const ra = a.getBoundingClientRect(), rb = b.getBoundingClientRect();
                            return Math.abs(ra.left - matchHeader.x) - Math.abs(rb.left - matchHeader.x);
                        });
                        candidates[0].click();
                        return { status: 'picked' };
                    }
                }

                const curYm = headers[0].y * 12 + headers[0].m;
                const wantPrev = arg.ym < curYm;
                const navBtns = [...root.querySelectorAll('button, [role="button"]')].filter(el => {
                    if (!isVis(el)) return false;
                    const r = el.getBoundingClientRect();
                    return r.width <= 48 && r.height <= 48;
                });

                const targetBtn = navBtns.find(b => {
                    const meta = [
                        b.getAttribute('aria-label') || '',
                        b.getAttribute('title') || '',
                        String(b.className || ''),
                        txt(b),
                    ].join(' ').toLowerCase();
                    if (wantPrev) return /prev|이전|left|‹|</.test(meta);
                    return /next|다음|right|›|>/.test(meta);
                });

                if (targetBtn) {
                    targetBtn.click();
                    return { status: 'moved' };
                }

                const headerY = headers[0].yPos;
                const rowBtns = navBtns.filter(b => Math.abs(b.getBoundingClientRect().top - headerY) <= 30)
                    .sort((a, b) => a.getBoundingClientRect().left - b.getBoundingClientRect().left);
                if (rowBtns.length >= 2) {
                    (wantPrev ? rowBtns[0] : rowBtns[rowBtns.length - 1]).click();
                    return { status: 'moved' };
                }
                return { status: 'no_nav' };
            }""",
            {
                "iso": target_iso,
                "dot": target_iso.replace("-", "."),
                "year": t_year,
                "month": t_month,
                "day": t_day,
                "ym": t_ym,
            },
        )
        status = (res or {}).get("status")
        if status == "picked":
            page.wait_for_timeout(200)
            return True
        if status == "moved":
            page.wait_for_timeout(200)
            continue
        break
    return False


def _click_search_trigger(page, wait_for_finish: bool = True) -> bool:
    """조회/검색 버튼을 찾아 클릭하고, 요청 시 로딩 완료가 감지될 때까지 대기"""
    target = page.evaluate(
        r"""() => {
            const isVis = (el) => {
                const st = getComputedStyle(el);
                if (st.display === 'none' || st.visibility === 'hidden' || parseFloat(st.opacity) === 0) return false;
                const r = el.getBoundingClientRect();
                return r.width >= 16 && r.width <= 120 && r.height >= 16 && r.height <= 96 && r.top >= 50 && r.top <= 260;
            };
            const isBlueColor = (str) => {
                if (!str) return false;
                const s = String(str).toLowerCase();
                if (/(blue|#2563eb|#3b82f6|#1d4ed8|#0284c7|#1677ff|#1890ff|#0066ff|#0ea5e9|#60a5fa|#93c5fd)/.test(s)) return true;
                const rgbs = s.match(/rgba?\(\s*\d+\s*,\s*\d+\s*,\s*\d+/g) || [];
                return rgbs.some((m) => {
                    const nums = (m.match(/\d+/g) || []).map(Number);
                    return nums.length >= 3 && nums[2] >= 140 && nums[2] - nums[0] >= 60 && nums[2] - nums[1] >= 20;
                });
            };

            let dateRight = 0;
            let dateMidY = 0;
            for (const el of document.querySelectorAll('button, [role="button"], div, span, input')) {
                if (!isVis(el)) continue;
                const r = el.getBoundingClientRect();
                const t = ((el.value !== undefined ? el.value : '') + ' ' + (el.innerText || '')).trim();
                if (/\d{2,4}[.\-/]\d{1,2}[.\-/]\d{1,2}/.test(t) && t.length <= 50 && r.width >= 80) {
                    dateRight = Math.max(dateRight, r.right);
                    dateMidY = r.top + r.height / 2;
                }
            }

            let best = null;
            let bestScore = -1;
            for (const el of document.querySelectorAll('button, [role="button"], a, div, span')) {
                if (!isVis(el)) continue;
                const r = el.getBoundingClientRect();
                const txt = (el.innerText || '').trim();
                if (txt === '조회' || txt === '검색') {
                    return { x: r.left + r.width / 2, y: r.top + r.height / 2 };
                }
                if (txt.length > 3) continue;
                const hasGraphic = !!el.querySelector('svg, path, circle, line, ellipse, rect, img, i');
                if (!hasGraphic) continue;

                const meta = [
                    el.getAttribute('aria-label') || '',
                    el.getAttribute('title') || '',
                    String(el.className || ''),
                ].join(' ').toLowerCase();
                if (/reset|clear|close|초기화|닫기|취소|prev|next|chevron|arrow/.test(meta)) continue;

                const st = getComputedStyle(el);
                const svg = el.querySelector('svg');
                const svgSt = svg ? getComputedStyle(svg) : null;
                const childColors = svg
                    ? [...svg.querySelectorAll('path, circle, line, rect')].flatMap((c) => {
                        const cs = getComputedStyle(c);
                        return [c.getAttribute('stroke') || '', c.getAttribute('fill') || '', cs.stroke || '', cs.fill || ''];
                    })
                    : [];

                const colorBlob = [
                    st.backgroundColor, st.borderColor, st.color,
                    svgSt ? svgSt.stroke : '', svgSt ? svgSt.fill : '', svgSt ? svgSt.color : '',
                    ...childColors, meta,
                ].join(' ');

                const blueHit = isBlueColor(colorBlob);
                const nearRightOfDate = dateRight > 0 && r.left >= dateRight - 15 && r.left <= dateRight + 160;
                const sameRowAsDate = dateMidY > 0 && Math.abs((r.top + r.height / 2) - dateMidY) <= 30;
                if (!blueHit && !nearRightOfDate && !/search|돋보기/.test(meta)) continue;

                let score = 0;
                if (nearRightOfDate && sameRowAsDate) score += 260;
                else if (nearRightOfDate) score += 160;
                if (blueHit) score += 180;
                if (/search|돋보기/.test(meta)) score += 40;
                if (el.tagName === 'BUTTON' || el.getAttribute('role') === 'button') score += 25;
                if (Math.abs(r.width - r.height) <= 14) score += 20;

                if (score > bestScore) {
                    bestScore = score;
                    best = el;
                }
            }

            if (!best || bestScore < 60) return null;
            const rect = best.getBoundingClientRect();
            return { x: rect.left + rect.width / 2, y: rect.top + rect.height / 2 };
        }"""
    )

    if target:
        try:
            page.mouse.click(float(target["x"]), float(target["y"]))
            if wait_for_finish:
                wait_loading_done(page, timeout_ms=4500)
            return True
        except Exception:
            pass

    for kw in SEARCH_WORDS:
        btns = page.get_by_role("button", name=re.compile(f"^{kw}$"))
        for i in range(btns.count()):
            b = btns.nth(i)
            try:
                if b.is_visible() and b.is_enabled():
                    b.click()
                    if wait_for_finish:
                        wait_loading_done(page, timeout_ms=4500)
                    return True
            except Exception:
                continue

    try:
        page.keyboard.press("Enter")
        if wait_for_finish:
            wait_loading_done(page, timeout_ms=4500)
        return True
    except Exception:
        return False


_DATE_RE = re.compile(r"(\d{2,4})\s*[.\-/]\s*(\d{1,2})\s*[.\-/]\s*(\d{1,2})")


def parse_display_dates(text: str) -> set[str]:
    out: set[str] = set()
    for y, m, d in _DATE_RE.findall(text or ""):
        yy = int(y)
        if yy < 100:
            yy += 2000
        try:
            out.add(date(yy, int(m), int(d)).isoformat())
        except ValueError:
            continue
    return out


def date_display_matches(page, d_from: str, d_to: str) -> bool | None:
    dates = parse_display_dates(_read_current_date_display(page))
    if not dates:
        return None
    return d_from in dates and d_to in dates


def ensure_period_loaded(page, d_from: str, d_to: str, period_key: str = "", prev_sig: str = "", allow_skip_if_matched: bool = False) -> bool:
    tag = period_key or "기간"
    _dismiss_calendar_popup(page)

    if allow_skip_if_matched and date_display_matches(page, d_from, d_to) is True:
        wait_loading_done(page, timeout_ms=3500)
        snap_now = snapshot_table(page)
        if snap_now and snap_now.get("rows"):
            log(f"    - [{tag}] 전환 직후 목표 기간({d_from} ~ {d_to}) 반영 확인 -> 즉시 파싱")
            return True

    used = ""
    verdict: bool | None = None
    for method in ("input", "quick", "calendar"):
        applied = False
        if method == "input":
            applied = _try_fill_editable_date_inputs(page, d_from, d_to)
        else:
            if method == "quick" and period_key not in QUICK_RANGE_LABELS:
                continue
            if not _open_date_picker_popup(page):
                continue
            if method == "quick":
                applied = _click_quick_range_if_present(page, period_key)
            else:
                ok_from = _navigate_calendar_and_pick_day(page, d_from)
                ok_to = _navigate_calendar_and_pick_day(page, d_to) if ok_from else False
                applied = ok_from and ok_to
                if applied:
                    click_confirm(page)
        _dismiss_calendar_popup(page)
        if not applied:
            continue

        verdict = date_display_matches(page, d_from, d_to)
        if verdict is not False:
            used = method
            break
        log(f"    ! [{tag}] '{method}' 방식 적용 후 화면 날짜 불일치 -> 다음 방식 시도")

    if not used:
        log(f"    ! [{tag}] 날짜({d_from} ~ {d_to}) 지정 실패 (화면: {_read_current_date_display(page) or '-'})")
        return False

    _click_search_trigger(page, wait_for_finish=False)
    changed = wait_update_finished(page, prev_sig, timeout_ms=4500)
    if not changed and date_display_matches(page, d_from, d_to) is False:
        log(f"    ! [{tag}] 조회 후 화면 기간이 목표({d_from} ~ {d_to})와 다름")
        return False

    log(f"    - [{tag}] 날짜 지정({used}): {d_from} ~ {d_to} -> 로딩 완료 즉시 수집")
    return True


# ───────────────────────── 매장 선택 ─────────────────────────
def is_valid_store(text: str) -> bool:
    t = clean_text(text)
    if is_dummy(t) or len(t) < 2 or len(t) > 30:
        return False
    if t in NOISE_EXACT or NOISE_PATTERN.match(t):
        return False
    if any(k in t for k in ("필터", "대표자", "오픈일", "폐점일", "주소", "상태",
                            "태그", "조리율", "발주액", "사용량", "발주량", "품목", "매장 선택", "입고일")):
        return False
    if re.match(r"^[가-힣]{2,4}\s+(서울|경기|인천|부산|대구|광주|대전|울산|세종|강원|충북|충남|전북|전남|경북|경남|제주)$", t):
        return False
    return bool(STORE_SUFFIX.search(t))


def dump_visible_texts(page, popup_only: bool = False) -> list[str]:
    return page.evaluate(
        r"""(popupOnly) => {
            const isVis = (el) => {
                const st = getComputedStyle(el);
                if (st.display === 'none' || st.visibility === 'hidden' || parseFloat(st.opacity) === 0) return false;
                const r = el.getBoundingClientRect();
                return r.width > 0 && r.height > 0;
            };
            let root = document;
            if (popupOnly) {
                const popups = [...document.querySelectorAll(
                    '[role="dialog"], [role="listbox"], [class*="modal" i], [class*="popover" i], [class*="dropdown" i], [class*="drawer" i]'
                )].filter(isVis);
                if (popups.length) root = popups[popups.length - 1];
            }
            const out = [], seen = new Set();
            const nodes = root.querySelectorAll('label, li, button, [role="option"], [role="checkbox"], [role="cell"], td, div, span');
            for (const el of nodes) {
                if (!isVis(el)) continue;
                const t = (el.innerText || '').replace(/\u200b/g, ' ').replace(/\s+/g, ' ').trim();
                if (!t || t.length < 2 || t.length > 35) continue;
                const r = el.getBoundingClientRect();
                if (r.height > 120) continue;
                if (!seen.has(t)) { seen.add(t); out.push(t); }
            }
            return out;
        }""",
        popup_only,
    ) or []


def dump_popup_store_rows(page) -> dict:
    return page.evaluate(
        r"""() => {
            const isVis = (el) => {
                const st = getComputedStyle(el);
                if (st.display === 'none' || st.visibility === 'hidden' || parseFloat(st.opacity) === 0) return false;
                const r = el.getBoundingClientRect();
                return r.width > 0 && r.height > 0;
            };
            const txt = (el) => (el.innerText || el.textContent || '')
                .replace(/\u200b/g, ' ').replace(/\s+/g, ' ').trim();

            const popups = [...document.querySelectorAll(
                '[role="dialog"], [role="listbox"], [class*="modal" i], [class*="popover" i], [class*="dropdown" i], [class*="drawer" i]'
            )].filter(isVis);
            const root = popups.length ? popups[popups.length - 1] : document;

            let statusIdx = -1;
            const headerCells = [...root.querySelectorAll('thead th, [role="columnheader"]')].filter(isVis);
            headerCells.forEach((el, idx) => {
                if (txt(el).replace(/\s+/g, '') === '상태') statusIdx = idx;
            });

            const rowEls = [...root.querySelectorAll('tbody tr, [role="row"], li')].filter(isVis);
            const rows = [];
            const seen = new Set();

            for (const row of rowEls) {
                if (row.querySelector('[role="columnheader"], th')) continue;
                const fullText = txt(row);
                if (!fullText || fullText.length < 2) continue;
                const key = fullText.slice(0, 100);
                if (seen.has(key)) continue;
                seen.add(key);

                const directCells = [...row.querySelectorAll('td, [role="cell"], [role="gridcell"]')].filter(isVis);
                const statusCellText = (statusIdx >= 0 && directCells[statusIdx]) ? txt(directCells[statusIdx]) : '';

                const cellEls = [...row.querySelectorAll('td, [role="cell"], [role="gridcell"], label, button, span, div')].filter(isVis);
                const tokens = [];
                for (const c of cellEls) {
                    const t = txt(c);
                    if (t && t.length <= 35 && !tokens.includes(t)) tokens.push(t);
                }
                if (fullText.length <= 35 && !tokens.includes(fullText)) tokens.push(fullText);
                rows.push({ fullText, tokens, statusCellText });
            }
            return { statusIdx, rows };
        }"""
    ) or {"statusIdx": -1, "rows": []}


def collect_all_popup_stores(page, before_set: set[str], trigger_text: str | None) -> tuple[list[str], list[str]]:
    """(수집 대상 매장, 명시적 '해지' 매장) 반환.
    '휴점' 등 기타 상태는 수집만 제외하며, 기존 data.json 삭제 대상(해지)에는 넣지 않는다."""
    found: list[str] = []
    terminated: list[str] = []
    other_status: list[str] = []
    unknown_status: list[str] = []
    skipped_candidates: list[str] = []
    status_seen = False

    def add_from_current():
        nonlocal status_seen
        res = dump_popup_store_rows(page)
        rows = res.get("rows") or []
        matched = False
        if rows:
            for row in rows:
                tokens = row.get("tokens") or []
                full_text = clean_text(row.get("fullText") or "")
                status_cell = clean_text(row.get("statusCellText") or "")

                store_name = next((t for t in tokens if is_valid_store(t)), None)
                if not store_name:
                    continue
                matched = True

                if not ONLY_NORMAL_STORES:
                    if store_name not in found:
                        found.append(store_name)
                    continue

                if status_cell:
                    is_term = "해지" in status_cell
                    is_norm = ("정상" in status_cell) and not is_term
                else:
                    is_term = ("해지" in tokens) or bool(re.search(r"(^|\s)해지(\s|$)", full_text))
                    is_norm = ((("정상" in tokens) or bool(re.search(r"(^|\s)정상(\s|$)", full_text)))
                               and not is_term)
                has_status = bool(status_cell) or is_term or is_norm
                if has_status:
                    status_seen = True

                if is_term:
                    bucket = terminated
                elif is_norm:
                    bucket = found
                elif has_status:
                    bucket = other_status
                else:
                    bucket = unknown_status
                if store_name not in bucket:
                    bucket.append(store_name)
            if matched:
                return

        # 행 구조에서 매장명을 못 찾으면 팝업 안의 보이는 텍스트에서 직접 추출
        cur = dump_visible_texts(page, popup_only=True)
        newly = [t for t in cur if t not in before_set]
        for t in newly + cur:
            if is_valid_store(t):
                if t not in found:
                    found.append(t)
            elif "점" in t and len(t) <= 35 and t not in skipped_candidates and t not in NOISE_EXACT:
                skipped_candidates.append(t)

    def total_seen() -> int:
        return len(found) + len(terminated) + len(other_status) + len(unknown_status)

    page.wait_for_timeout(350)
    add_from_current()

    no_new_streak = 0
    for _ in range(260):
        prev_cnt = total_seen()
        moved = _scroll_popup_step(page, 160)
        _wheel_popup(page, 180)
        if not moved:
            moved = _scroll_all_containers_step(page, 160)
        page.wait_for_timeout(160)
        add_from_current()

        if total_seen() == prev_cnt:
            no_new_streak += 1
        else:
            no_new_streak = 0
        if not moved and no_new_streak >= 6:
            break

    _reset_all_scrolls(page)

    if ONLY_NORMAL_STORES:
        known = set(found) | set(terminated) | set(other_status)
        unknown = [n for n in unknown_status if n not in known]
        if unknown:
            # 놓치는 매장이 생기는 것보다, 해지 매장 1~2개를 시도해 보는 편이 안전
            why = "상태 컬럼을 읽지 못해" if not status_seen else "상태를 판별하지 못해"
            log(f"  ! {why} {len(unknown)}개를 수집 대상에 포함합니다: {unknown[:20]}")
            found.extend(n for n in unknown if n not in found)

    if (not ONLY_NORMAL_STORES) and trigger_text and is_valid_store(trigger_text) and trigger_text not in found:
        found.insert(0, trigger_text)

    if terminated:
        log(f"  [상태 제외(해지) {len(terminated)}건] {terminated[:20]}")
    if other_status:
        log(f"  [상태 제외(휴점 등) {len(other_status)}건] {other_status[:20]}")
    if skipped_candidates:
        log(f"  [필터 제외 후보 {len(skipped_candidates)}건] {skipped_candidates[:20]}")
    return found, terminated


def open_store_popup(page, current_hint: str | None = None) -> str | None:
    block_words = ("알림", "공지", "안내", "도움말", "설정", "프로필", "로그아웃", "닫기", "입고일")
    patterns = [r"매장\s*선택", r"전체\s*매장", r"지점\s*선택"]
    if current_hint and not is_dummy(current_hint):
        patterns.append(r"^" + re.escape(current_hint) + r"$")
    patterns.append(r".+점$")

    for pat in patterns:
        locs = page.locator("button, [role='button'], [role='combobox']").filter(
            has_text=re.compile(pat)
        )
        for i in range(locs.count()):
            el = locs.nth(i)
            try:
                if not el.is_visible():
                    continue
                r = el.bounding_box()
                if r and r["y"] > 260:
                    continue
                txt = clean_text(el.inner_text())
                if not txt or len(txt) > 30 or is_dummy(txt):
                    continue
                if any(w in txt for w in block_words):
                    continue
                el.click()
                page.wait_for_timeout(600)
                return txt
            except Exception:
                continue

    fallback_txt = page.evaluate(
        r"""() => {
            const isVis = (el) => {
                const st = getComputedStyle(el);
                if (st.display === 'none' || st.visibility === 'hidden' || parseFloat(st.opacity) === 0) return false;
                const r = el.getBoundingClientRect();
                return r.width > 0 && r.height > 0 && r.top < 240;
            };
            const cands = [...document.querySelectorAll('div, span, input')].filter(isVis);
            for (const el of cands) {
                const t = ((el.value || '') + ' ' + (el.innerText || '')).replace(/\s+/g, ' ').trim();
                const r = el.getBoundingClientRect();
                if ((/매장\s*선택|전체\s*매장|지점\s*선택/.test(t) || /.+점$/.test(t))
                    && t.length >= 2 && t.length <= 28 && r.width >= 50 && r.width <= 320 && r.height >= 24 && r.height <= 64) {
                    el.click();
                    return t;
                }
            }
            return null;
        }"""
    )
    if fallback_txt:
        page.wait_for_timeout(600)
        return clean_text(fallback_txt)
    return None


def popup_scope(page):
    cand = page.locator(
        '[role="dialog"], [role="listbox"], [class*="modal" i], '
        '[class*="popover" i], [class*="dropdown" i], [class*="drawer" i]'
    )
    for i in reversed(range(cand.count())):
        el = cand.nth(i)
        try:
            if el.is_visible():
                return el
        except Exception:
            pass
    return page


def is_checked(el) -> bool:
    aria = el.get_attribute("aria-checked")
    if aria is not None:
        return aria.lower() == "true"
    try:
        return bool(el.is_checked())
    except Exception:
        cls = (el.get_attribute("class") or "").lower()
        return any(k in cls for k in ("checked", "active", "selected", "on"))


_CONFIRM_RE = re.compile(
    r"^\s*(" + "|".join(re.escape(w) for w in CONFIRM_WORDS) + r")\s*(\(\s*\d+\s*\))?\s*$",
    re.IGNORECASE,
)


def click_confirm(page, scope=None) -> bool:
    """'확인/적용/완료' 같은 버튼만 정확히 일치할 때 클릭 (부분 일치로 엉뚱한 버튼 누르는 것 방지)."""
    scope = scope if scope is not None else popup_scope(page)
    roots = [scope, page] if scope is not page else [page]
    for root in roots:
        btns = root.get_by_role("button", name=_CONFIRM_RE)
        for i in range(btns.count()):
            b = btns.nth(i)
            try:
                if b.is_visible() and b.is_enabled():
                    b.click()
                    page.wait_for_timeout(280)
                    return True
            except Exception:
                pass
    return False


def is_store_popup_open(page) -> bool:
    """매장 선택 모달/팝업이 현재 열려 있는지 확인"""
    try:
        return bool(page.evaluate(
            r"""() => {
                const isVis = (el) => {
                    const st = getComputedStyle(el);
                    if (st.display === 'none' || st.visibility === 'hidden' || parseFloat(st.opacity) === 0) return false;
                    const r = el.getBoundingClientRect();
                    return r.width > 80 && r.height > 80;
                };
                const popups = [...document.querySelectorAll(
                    '[role="dialog"], [role="listbox"], [class*="modal" i], [class*="popover" i], [class*="dropdown" i], [class*="drawer" i]'
                )].filter(isVis);
                return popups.length > 0;
            }"""
        ))
    except Exception:
        return False


def _read_active_store_label(page) -> str:
    """팝업이 닫힌 상태에서 상단 필터 영역(y < 260)에 현재 선택된 매장명을 읽는다."""
    try:
        return page.evaluate(
            r"""() => {
                const isVis = (el) => {
                    const st = getComputedStyle(el);
                    if (st.display === 'none' || st.visibility === 'hidden' || parseFloat(st.opacity) === 0) return false;
                    const r = el.getBoundingClientRect();
                    return r.width > 0 && r.height > 0 && r.top < 260;
                };
                const inPopup = (el) => !!el.closest(
                    '[role="dialog"], [role="listbox"], [class*="modal" i], [class*="popover" i], [class*="dropdown" i], [class*="drawer" i]'
                );
                for (const el of document.querySelectorAll('button, [role="button"], [role="combobox"]')) {
                    if (!isVis(el) || inPopup(el)) continue;
                    const t = (el.innerText || '').replace(/\u200b/g, ' ').replace(/\s+/g, ' ').trim();
                    if (t && t.length <= 32 && (/.+점(\s*\(.*\))?$/.test(t) || /매장\s*선택|전체\s*매장/.test(t))) {
                        return t;
                    }
                }
                return '';
            }"""
        ) or ""
    except Exception:
        return ""


def verify_store_selected(page, store_name: str) -> bool:
    # 팝업이 아직 열려 있으면 선택 완료로 간주하지 않음
    if is_store_popup_open(page):
        return False
    active_lbl = clean_text(_read_active_store_label(page))
    if store_name in active_lbl:
        return True
    try:
        loc = page.locator("button, [role='button'], [role='combobox']").filter(has_text=store_name)
        for i in range(loc.count()):
            el = loc.nth(i)
            if el.is_visible():
                r = el.bounding_box()
                if r and r["y"] < 260:
                    return True
    except Exception:
        pass
    return False


def _click_popup_confirm_strict(page, scope) -> bool:
    """모달/팝업 하단의 확인·적용 버튼을 버튼/role/텍스트 요소까지 폭넓게 탐색해 클릭"""
    if click_confirm(page, scope):
        return True
    try:
        clicked = page.evaluate(
            r"""(words) => {
                const isVis = (el) => {
                    const st = getComputedStyle(el);
                    if (st.display === 'none' || st.visibility === 'hidden' || parseFloat(st.opacity) === 0) return false;
                    const r = el.getBoundingClientRect();
                    return r.width >= 36 && r.height >= 24;
                };
                const popups = [...document.querySelectorAll(
                    '[role="dialog"], [role="listbox"], [class*="modal" i], [class*="popover" i], [class*="dropdown" i], [class*="drawer" i]'
                )].filter(isVis);
                const root = popups.length ? popups[popups.length - 1] : document;
                const cands = [...root.querySelectorAll('button, [role="button"], a, div, span')].filter(isVis);
                // 모달 아래쪽(확인 버튼 위치) 우선 정렬
                cands.sort((a, b) => b.getBoundingClientRect().top - a.getBoundingClientRect().top);
                for (const el of cands) {
                    const t = (el.innerText || '').replace(/\s+/g, ' ').trim();
                    if (!t || t.length > 12) continue;
                    const pure = t.replace(/\(\s*\d+\s*\)/g, '').trim();
                    if (words.includes(pure)) {
                        el.click();
                        return true;
                    }
                }
                return false;
            }""",
            list(CONFIRM_WORDS),
        )
        if clicked:
            page.wait_for_timeout(300)
            return True
    except Exception:
        pass
    return False


def _select_store_row_in_popup(page, scope, store_name: str, scoped: bool) -> bool:
    """팝업 내 매장 행(체크박스/라디오/텍스트)을 정확히 선택(체크)한다."""
    # 1) 행(tr, [role="row"], li, label) 단위로 먼저 찾아 체크박스 또는 행 클릭
    row_cands = scope.locator('tr, [role="row"], li, label').filter(has_text=store_name)
    for i in range(row_cands.count()):
        row = row_cands.nth(i)
        try:
            if not row.is_visible():
                continue
            r = row.bounding_box()
            if not scoped and r and r["y"] < 145:
                continue
            row_txt = clean_text(row.inner_text())
            # 다른 지점명(예: '수원역점' vs '수원인계동점') 오매칭 방지
            tokens = [clean_text(x) for x in row_txt.split()]
            if store_name not in tokens and store_name != row_txt:
                continue

            row.scroll_into_view_if_needed(timeout=1500)
            cb = row.locator('input[type="checkbox"], input[type="radio"], [role="checkbox"], [role="radio"]').first
            if cb.count() > 0 and cb.is_visible():
                if not is_checked(cb):
                    cb.click()
                    page.wait_for_timeout(150)
                if not is_checked(cb):
                    row.click()
                    page.wait_for_timeout(150)
            else:
                row.click()
                page.wait_for_timeout(150)
            return True
        except Exception:
            continue

    # 2) 행 단위 탐색이 안 되면 exact text 노드 클릭
    locs = scope.get_by_text(store_name, exact=True)
    for i in range(locs.count()):
        el = locs.nth(i)
        try:
            if not el.is_visible():
                continue
            r = el.bounding_box()
            if not scoped and r and r["y"] < 145:
                continue
            el.scroll_into_view_if_needed(timeout=1500)
            el.click()
            page.wait_for_timeout(150)
            return True
        except Exception:
            continue

    return False


def wait_store_switched_and_loaded(page, store_name: str, before_sig: str, timeout_ms: int = 4000) -> bool:
    """팝업 닫힘 + 상단 매장명 일치 + 로딩 스피너 종료가 확인되면 즉시 반환"""
    waited = 0
    step = 100
    while waited < timeout_ms:
        page.wait_for_timeout(step)
        waited += step
        if is_store_popup_open(page):
            continue
        if not verify_store_selected(page, store_name):
            continue
        try:
            ready = page.evaluate(
                r"""() => {
                    const isVis = (el) => {
                        const st = getComputedStyle(el);
                        if (st.display === 'none' || st.visibility === 'hidden' || parseFloat(st.opacity) === 0) return false;
                        const r = el.getBoundingClientRect();
                        return r.width > 0 && r.height > 0;
                    };
                    const hasSpinner = [...document.querySelectorAll(
                        '[role="progressbar"], [class*="spinner" i], [class*="loading" i], [class*="skeleton" i], .MuiCircularProgress-root, .MuiLinearProgress-root'
                    )].some(isVis);
                    return !hasSpinner;
                }"""
            )
            if ready:
                return True
        except Exception:
            pass
    return verify_store_selected(page, store_name)


def select_single_store(page, store_name: str, active_hint: str | None = None, before_sig: str = "") -> bool:
    _dismiss_calendar_popup(page)
    before_lbl = clean_text(_read_active_store_label(page))
    opened = open_store_popup(page, current_hint=active_hint or before_lbl or store_name)
    if not opened:
        return False

    for _ in range(15):
        if is_store_popup_open(page):
            break
        page.wait_for_timeout(80)

    scope = popup_scope(page)
    scoped = scope is not page

    checks = scope.locator('input[type="checkbox"], [role="checkbox"]')
    for i in range(checks.count()):
        cb = checks.nth(i)
        try:
            if cb.is_visible() and is_checked(cb):
                r = cb.bounding_box()
                if scoped or (r and r["y"] > 130):
                    cb.click()
        except Exception:
            pass

    search_box = None
    sb_cand = scope.locator(
        'input[type="search"], input[type="text"], input[placeholder*="검색" i], input[placeholder*="매장" i]'
    )
    for i in range(sb_cand.count()):
        sb = sb_cand.nth(i)
        try:
            if not sb.is_visible() or sb.get_attribute("readonly") is not None:
                continue
            val = clean_text(sb.input_value())
            if re.search(r"\d{2,4}[.\-/]\d{1,2}[.\-/]\d{1,2}", val):
                continue
            search_box = sb
            break
        except Exception:
            continue

    for use_filter in ((True, False) if search_box is not None else (False,)):
        if search_box is not None:
            try:
                search_box.click()
                page.keyboard.press("Control+a")
                search_box.fill(store_name if use_filter else "")
                page.wait_for_timeout(180)
            except Exception:
                pass
            if not use_filter:
                _reset_all_scrolls(page)

        for _ in range(45):
            if _select_store_row_in_popup(page, scope, store_name, scoped):
                clicked_ok = _click_popup_confirm_strict(page, scope)
                if not clicked_ok and is_store_popup_open(page):
                    try:
                        page.keyboard.press("Enter")
                    except Exception:
                        pass
                if is_store_popup_open(page):
                    _dismiss_calendar_popup(page)
                if wait_store_switched_and_loaded(page, store_name, before_sig, timeout_ms=4000):
                    return True
                if not is_store_popup_open(page):
                    break
            if not _scroll_popup_step(page, 260):
                break
            page.wait_for_timeout(80)

    _dismiss_calendar_popup(page)
    return verify_store_selected(page, store_name)


# ───────────────────────── 무결성 감사 · 엄격 스킵 · 수집 ─────────────────────────
class PeriodError(Exception):
    """기간 지정/검증 실패 - 잘못된 기간의 데이터를 저장하지 않기 위해 사용"""


class ZeroActivityError(Exception):
    """추정 사용량·발주량 모두 0(미오픈 추정) 매장 예외"""


class UnderCollectedError(Exception):
    """수집 품목 수 100개 미만 과소 수집 의심 예외"""


def _items_fingerprint(items: list[dict]) -> str:
    if not items:
        return ""
    payload = [(it.get("code"), it.get("name"), it.get("actualOrder"), it.get("orderCost")) for it in items]
    return hashlib.md5(json.dumps(payload, ensure_ascii=False).encode("utf-8")).hexdigest()


def fingerprint(periods: dict | None) -> str:
    if not periods:
        return ""
    payload = []
    for k in ("prev3m", "prev1m", "mtd"):
        for it in periods.get(k, {}).get("items", []):
            payload.append((k, it.get("code"), it.get("name"), it.get("actualOrder"), it.get("orderCost")))
    if not payload:
        return ""
    return hashlib.md5(json.dumps(payload, ensure_ascii=False).encode("utf-8")).hexdigest()


def is_zero_activity_periods(periods: dict | None) -> bool:
    """조회된 전체 기간에서 추정 사용량 합계와 실제 발주량 합계가 모두 0(또는 0건)인지 판별"""
    if not isinstance(periods, dict) or not periods:
        return True
    total_items = 0
    sum_est = 0.0
    sum_act = 0.0
    for p_obj in periods.values():
        if not isinstance(p_obj, dict):
            continue
        items = p_obj.get("items") or []
        total_items += len(items)
        for it in items:
            sum_est += float(it.get("estUsage") or 0)
            sum_act += float(it.get("actualOrder") or 0)
    if total_items == 0:
        return True
    return abs(sum_est) < 1e-9 and abs(sum_act) < 1e-9


def has_complete_past_periods(store_obj: dict | None, ranges: dict) -> bool:
    """저장된 매장에 현재 기준 ranges와 일치하는 prev3m, prev1m 데이터가 있는지 확인"""
    if not isinstance(store_obj, dict):
        return False
    periods = store_obj.get("periods") or {}
    for key in ("prev3m", "prev1m"):
        p = periods.get(key)
        if not isinstance(p, dict):
            return False
        if p.get("from") != ranges[key]["from"] or p.get("to") != ranges[key]["to"]:
            return False
        if not isinstance(p.get("items"), list) or len(p.get("items") or []) == 0:
            return False
    return True


def is_store_verified_valid(store_obj: dict | None, today_str: str, ranges: dict) -> tuple[bool, str]:
    """10건 샘플 검증 통과 후 전체 이어받기 시 엄격 스킵 판정 (4대 조건 모두 충족 시만 스킵)"""
    if not isinstance(store_obj, dict):
        return False, "기존 데이터 없음"

    # 1. 수집 일자 최신성
    if not str(store_obj.get("collectedAt") or "").startswith(today_str):
        return False, "오늘 수집 이력 아님"

    # 2. 무결성 경고 유무
    if store_obj.get("auditWarnings"):
        return False, f"기존 무결성 경고 존재({store_obj.get('auditWarnings')})"

    # 3. 기간 범위(from ~ to) 100% 일치
    periods = store_obj.get("periods") or {}
    for key in ("prev3m", "prev1m", "mtd"):
        p = periods.get(key)
        if not isinstance(p, dict):
            return False, f"{key} 누락"
        if p.get("from") != ranges[key]["from"] or p.get("to") != ranges[key]["to"]:
            return False, f"{key} 날짜 불일치"

    # 4. 유효 데이터 존재 + 100개 미만 과소 수집 차단 (미분류/잘림 구데이터 자동 재수집 유도)
    p3_items = (periods.get("prev3m") or {}).get("items") or []
    p1_items = (periods.get("prev1m") or {}).get("items") or []
    mtd_items = (periods.get("mtd") or {}).get("items") or []
    if len(p3_items) == 0 or len(p1_items) == 0:
        return False, "과거 기간 0건"
    if len(mtd_items) == 0 and date.today().day > 2:
        return False, "당월 mtd 0건"
    if is_zero_activity_periods(periods):
        return False, "추정/발주 합계 0"
    if len(p3_items) < MIN_EXPECTED_ITEMS:
        return False, f"prev3m {len(p3_items)}건(<{MIN_EXPECTED_ITEMS}건 과소수집)"
    if len(p1_items) < MIN_EXPECTED_ITEMS:
        return False, f"prev1m {len(p1_items)}건(<{MIN_EXPECTED_ITEMS}건 과소수집)"
    if len(mtd_items) < MIN_EXPECTED_ITEMS and date.today().day > 3:
        return False, f"mtd {len(mtd_items)}건(<{MIN_EXPECTED_ITEMS}건 과소수집)"
    if max(len(p3_items), len(p1_items)) >= MIN_EXPECTED_ITEMS and len(mtd_items) < int(max(len(p3_items), len(p1_items)) * 0.4):
        return False, f"과거({max(len(p3_items), len(p1_items))}건) 대비 mtd({len(mtd_items)}건) 급감 의심"

    # 5. 모든 품목에 명시적 category('범용'/'전용')가 저장되어 있는지 확인 (구버전 data.json 자동 재수집 유도)
    for k_chk, chk_items in (("prev3m", p3_items), ("prev1m", p1_items), ("mtd", mtd_items)):
        if any(it.get("category") not in ("범용", "전용") for it in chk_items):
            return False, f"{k_chk} 품목 구분(범용/전용) 미분류 구데이터"

    fp_p3 = _items_fingerprint(p3_items)
    fp_mtd = _items_fingerprint(mtd_items)
    if fp_p3 and fp_mtd and fp_p3 == fp_mtd:
        return False, "prev3m과 mtd 동일 지문 의심"

    return True, "오늘 수집 + 5대 무결성(범용/전용 포함) 검증 통과"


def audit_store_periods(store_name: str, periods: dict, ranges: dict, prev_fp: str = "") -> list[str]:
    """수집 직후 6대 자동 무결성 체크 및 경고 목록 반환"""
    warnings: list[str] = []

    # ① 기간 날짜 일치
    for k, target_r in ranges.items():
        if k not in periods:
            continue
        p = periods[k]
        if p.get("from") != target_r["from"] or p.get("to") != target_r["to"]:
            raise PeriodError(f"{k} 기간 날짜 불일치 ({p.get('from')}~{p.get('to')} != {target_r['from']}~{target_r['to']})")

    # ② 직전 매장 중복 의심
    cur_fp = fingerprint(periods)
    if prev_fp and cur_fp and cur_fp == prev_fp:
        warnings.append("직전 매장과 동일 지문")

    # ③ 기간 간 동일 데이터 의심
    fp_p3 = _items_fingerprint((periods.get("prev3m") or {}).get("items") or [])
    fp_mtd = _items_fingerprint((periods.get("mtd") or {}).get("items") or [])
    if fp_p3 and fp_mtd and fp_p3 == fp_mtd:
        warnings.append("prev3m과 mtd 동일 결과")

    # ⑤ 수치 범위·컬럼 밀림 검사
    bad_rows = 0
    for _, p in periods.items():
        for it in p.get("items") or []:
            nm = clean_text(it.get("name"))
            if nm in ("전용", "범용") or float(it.get("orderCost") or 0) < 0 or float(it.get("actualOrder") or 0) < 0:
                bad_rows += 1
    if bad_rows > 0:
        warnings.append(f"컬럼/수치 이상 의심 {bad_rows}건")

    # ⑥ 조리율·발주액 급변 이상치
    p1_items = (periods.get("prev1m") or {}).get("items") or []
    mtd_items = (periods.get("mtd") or {}).get("items") or []
    p1_cost = sum(float(x.get("orderCost") or 0) for x in p1_items)
    mtd_cost = sum(float(x.get("orderCost") or 0) for x in mtd_items)
    if p1_cost > 100000 and mtd_cost > p1_cost * 5:
        warnings.append(f"당월 발주액 급증({int(mtd_cost):,}원 vs 전월 {int(p1_cost):,}원)")

    p3_items = (periods.get("prev3m") or {}).get("items") or []
    base_cnt = max(len(p3_items), len(p1_items))
    if base_cnt >= MIN_EXPECTED_ITEMS and len(mtd_items) < max(MIN_EXPECTED_ITEMS, int(base_cnt * 0.4)):
        warnings.append(f"과거({base_cnt}건) 대비 mtd({len(mtd_items)}건) 과소 수집 의심")

    return warnings


def collect_periods(page, ranges: dict, store_name: str, period_keys: list[str], initial_sig: str, slow_scan: bool = False) -> dict:
    periods: dict[str, dict] = {}
    prev_sig = initial_sig
    first_key = period_keys[0] if period_keys else ""

    for idx_k, key in enumerate(period_keys):
        r = ranges[key]
        applied = False
        for _ in range(2):
            if ensure_period_loaded(
                page,
                r["from"],
                r["to"],
                period_key=key,
                prev_sig=prev_sig,
                allow_skip_if_matched=(idx_k == 0 and key == first_key and not slow_scan),
            ):
                applied = True
                break
            page.wait_for_timeout(150)

        if not applied:
            raise PeriodError(f"{key} 기간({r['from']} ~ {r['to']}) 지정 실패")

        if date_display_matches(page, r["from"], r["to"]) is False:
            raise PeriodError(f"{key} 조회 후 화면 기간이 목표({r['from']} ~ {r['to']})와 다름")

        items = parse_table_rows(page, store_name, slow_scan=slow_scan)
        # 단일 기간이 100개 미만이면 즉시 해당 기간만 1회 정밀 재스캔 보완
        if 0 < len(items) < MIN_EXPECTED_ITEMS and not slow_scan:
            log(f"    ! [{key}] {len(items)}건(<{MIN_EXPECTED_ITEMS}건) 감지 -> 정밀 스크롤 재스캔 수행")
            _click_search_trigger(page, wait_for_finish=True)
            retry_items = parse_table_rows(page, store_name, slow_scan=True)
            if len(retry_items) > len(items):
                items = retry_items

        new_sig = table_signature(page)
        if new_sig:
            prev_sig = new_sig
        periods[key] = {"from": r["from"], "to": r["to"], "items": items}
        log(f"    - {key} ({r['from']} ~ {r['to']}): {len(items)}건")

    if "prev3m" in periods and "mtd" in periods:
        fp_p3 = _items_fingerprint(periods["prev3m"].get("items") or [])
        fp_mtd = _items_fingerprint(periods["mtd"].get("items") or [])
        if fp_p3 and fp_mtd and fp_p3 == fp_mtd:
            log("    ! prev3m과 mtd 결과가 동일 -> mtd 1회 강제 재조회 검증")
            r_mtd = ranges["mtd"]
            if ensure_period_loaded(page, r_mtd["from"], r_mtd["to"], period_key="mtd", prev_sig=prev_sig, allow_skip_if_matched=False):
                periods["mtd"]["items"] = parse_table_rows(page, store_name, slow_scan=True)

    return periods


def _find_under100_periods(periods: dict) -> list[str]:
    under: list[str] = []
    for k, p_obj in (periods or {}).items():
        if not isinstance(p_obj, dict):
            continue
        cnt = len(p_obj.get("items") or [])
        if cnt < MIN_EXPECTED_ITEMS:
            if k == "mtd" and date.today().day <= 3 and cnt > 0:
                continue
            under.append(f"{k}={cnt}건")
    return under


def collect_store(
    page,
    ranges: dict,
    s_name: str,
    active_hint: str | None,
    prev_fp: str = "",
    period_keys: list[str] | None = None,
) -> tuple[dict | None, list[str]]:
    """반환: (수집된 periods 또는 None, 경고 목록). 미오픈 추정(추정/발주 0) 시 ZeroActivityError 발생."""
    keys = period_keys or ["prev3m", "prev1m", "mtd"]
    zero_retries = 0
    under_retries = 0
    best_periods: dict | None = None
    best_total_items = -1

    total_attempts = MAX_RETRY + MAX_UNDER_RETRY + 1
    for attempt in range(1, total_attempts + 1):
        use_slow = under_retries > 0
        try:
            before_sig = table_signature(page)
            ok = select_single_store(page, s_name, active_hint=active_hint, before_sig=before_sig)
            if not ok or not verify_store_selected(page, s_name):
                cur_lbl = _read_active_store_label(page)
                log(f"  ! 매장 전환 미확인 (시도 {attempt}, 현재 표시: '{cur_lbl or '-'}')")
                if (not UNATTENDED_BATCH) and attempt == total_attempts:
                    pause(f"  -> 브라우저에서 '{s_name}' 1개만 선택한 뒤 Enter를 누르세요.")
                else:
                    _dismiss_calendar_popup(page)
                    continue

            after_switch_sig = table_signature(page)
            if after_switch_sig == before_sig or use_slow:
                _click_search_trigger(page, wait_for_finish=False)
                wait_update_finished(page, before_sig, timeout_ms=4500)

            periods = collect_periods(page, ranges, s_name, keys, initial_sig=table_signature(page), slow_scan=use_slow)
        except ZeroActivityError:
            raise
        except Exception as e:
            if page.is_closed() or "has been closed" in str(e) or "Target closed" in str(e):
                raise
            log(f"  ! '{s_name}' 시도 {attempt} 오류: {e}")
            _dismiss_calendar_popup(page)
            continue

        # 추정 사용량·발주량 0(미오픈 추정) 판별: 1회 재수집 후에도 동일하면 제외
        if is_zero_activity_periods(periods):
            zero_retries += 1
            if zero_retries <= MAX_ZERO_RETRY:
                log(f"  ! '{s_name}' 추정 사용량·발주량 0 확인 -> 미오픈 여부 재확인 위해 1회 재수집 수행")
                continue
            log(f"  -> '{s_name}' 재수집 후에도 추정 사용량·발주량 0 -> 미오픈 추정 매장으로 제외")
            raise ZeroActivityError(f"{s_name}: 추정 사용량·발주량 0 (미오픈 추정)")

        cur_total = sum(len((p or {}).get("items") or []) for p in periods.values())
        if cur_total > best_total_items:
            best_total_items = cur_total
            best_periods = periods

        fp = fingerprint(periods)
        if prev_fp and fp and fp == prev_fp:
            if attempt <= MAX_RETRY:
                log(f"  ! '{s_name}' 결과가 직전 매장과 동일 -> 재조회 재시도 (시도 {attempt})")
                continue
            if verify_store_selected(page, s_name):
                log(f"  ! '{s_name}' 상단 매장명 전환 확인됨 -> 동일 지문 허용 후 저장")
                return periods, ["상단 매장명 확인 후 직전 지문과 동일 허용"]
            log(f"  ! '{s_name}' 결과가 직전 매장과 동일 -> 매장 전환 실패로 보고 재시도 (시도 {attempt})")
            continue

        # 100개 미만 과소 수집 감지: 검토 완료로 통과시키지 않고 정밀 재수집 수행
        under_list = _find_under100_periods(periods)
        if under_list:
            under_retries += 1
            if under_retries <= MAX_UNDER_RETRY:
                log(f"  ! '{s_name}' 100개 미만 과소 수집 감지({', '.join(under_list)}) -> 수집량 정합을 위해 정밀 재수집 ({under_retries}/{MAX_UNDER_RETRY}회)")
                _click_search_trigger(page, wait_for_finish=True)
                continue
            final_p = best_periods or periods
            final_under = _find_under100_periods(final_p)
            warnings = audit_store_periods(s_name, final_p, ranges, prev_fp=prev_fp)
            if final_under:
                warnings.append(f"정밀 재수집 후 100개 미만({', '.join(final_under)})")
            return final_p, warnings

        warnings = audit_store_periods(s_name, periods, ranges, prev_fp=prev_fp)
        return periods, warnings

    if best_periods is not None:
        final_under = _find_under100_periods(best_periods)
        warnings = audit_store_periods(s_name, best_periods, ranges, prev_fp=prev_fp)
        if final_under:
            warnings.append(f"재시도 후 100개 미만({', '.join(final_under)})")
        return best_periods, warnings

    return None, []


def build_and_write_audit_summary(
    ranges: dict,
    stores_dict: dict,
    new_stores: list[str],
    zero_excluded: list[str],
    store_warnings: dict[str, list[str]],
    failed_stores: list[str],
    ok_count: int,
    skip_count: int,
    effective_mode: str,
):
    normal_ok = 0
    partial_zero_stores: list[str] = []
    under100_stores: list[str] = []
    agg_ded_items = 0
    agg_gen_items = 0
    unclassified_stores = 0

    for s_name, s_obj in (stores_dict or {}).items():
        if is_dummy(s_name) or not isinstance(s_obj, dict):
            continue
        periods = s_obj.get("periods") or {}
        p3_items = (periods.get("prev3m") or {}).get("items") or []
        p1_items = (periods.get("prev1m") or {}).get("items") or []
        mtd_items = (periods.get("mtd") or {}).get("items") or []
        p3_cnt, p1_cnt, mtd_cnt = len(p3_items), len(p1_items), len(mtd_items)

        has_unclassified = False
        for it in p3_items + p1_items + mtd_items:
            cat = it.get("category")
            if cat == "전용":
                agg_ded_items += 1
            elif cat == "범용":
                agg_gen_items += 1
            else:
                has_unclassified = True
        if has_unclassified:
            unclassified_stores += 1

        if p3_cnt == 0 and p1_cnt == 0:
            partial_zero_stores.append(f"{s_name}(prev3m={p3_cnt}, prev1m={p1_cnt}, mtd={mtd_cnt})")
        else:
            if p3_cnt < MIN_EXPECTED_ITEMS or p1_cnt < MIN_EXPECTED_ITEMS or mtd_cnt < MIN_EXPECTED_ITEMS:
                under100_stores.append(f"{s_name}(prev3m={p3_cnt}, prev1m={p1_cnt}, mtd={mtd_cnt})")
            if (p3_cnt >= MIN_EXPECTED_ITEMS or p1_cnt >= MIN_EXPECTED_ITEMS) and s_name not in store_warnings and not s_obj.get("auditWarnings"):
                normal_ok += 1

    cat_alert = ""
    if (agg_ded_items + agg_gen_items) > 0 and agg_gen_items == 0:
        cat_alert = "  [긴급 점검 경고] 전체 수집 품목에서 '범용'이 0건입니다! 토더 표 컬럼 구조를 확인하세요."
    elif len(stores_dict) >= 3 and agg_gen_items <= 6:
        cat_alert = f"  [점검 경고] 저장 매장 {len(stores_dict)}개 누적 '범용'이 {agg_gen_items}건으로 매우 적습니다. 토더 표 '품목 구분' 컬럼 노출 여부를 확인하세요."

    lines = [
        "=== 이자카야 우규 원가 수집 요약 검토 리포트 ===",
        f"생성 시각       : {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        f"적용 수집 모드  : {effective_mode} (SAMPLE_LIMIT={SAMPLE_LIMIT}, SKIP_VERIFIED_COLLECTED={SKIP_VERIFIED_COLLECTED})",
        f"기간 기준(ranges): prev3m={ranges['prev3m']['from']}~{ranges['prev3m']['to']} | prev1m={ranges['prev1m']['from']}~{ranges['prev1m']['to']} | mtd={ranges['mtd']['from']}~{ranges['mtd']['to']}",
        f"이번 배치 결과  : 신규수집 성공 {ok_count}개 / 검증완료 스킵 {skip_count}개 / 미오픈 제외 {len(zero_excluded)}개 / 실패 {len(failed_stores)}개",
        f"전체 저장 매장  : {len(stores_dict)}개 (정상 데이터 확인: {normal_ok}개 | 미분류 구데이터 매장: {unclassified_stores}개)",
        f"품목 구분 누적  : 전용 {agg_ded_items:,}건 / 범용 {agg_gen_items:,}건 (마스터 캐시 {len(_CATEGORY_CACHE):,}개)",
    ]
    if cat_alert:
        lines.append(cat_alert)
    lines += [
        "",
        f"[신규 추가된 매장 ({len(new_stores)}개)]",
        ", ".join(new_stores) if new_stores else "없음",
        "",
        f"[미오픈 추정 제외 매장 - 추정/발주 0 ({len(zero_excluded)}개)]",
        ", ".join(zero_excluded) if zero_excluded else "없음",
        "",
        f"[부분 0건 / 초기 데이터 확인 매장 ({len(partial_zero_stores)}개)]",
        ", ".join(partial_zero_stores) if partial_zero_stores else "없음",
        "",
        f"[100개 미만 과소 수집 재검토 대상 매장 ({len(under100_stores)}개)]",
        ", ".join(under100_stores) if under100_stores else "없음",
        "",
        f"[경고 발생 검토 대상 매장 ({len(store_warnings)}개)]",
        "\n".join(f" - {k}: {', '.join(v)}" for k, v in store_warnings.items()) if store_warnings else "없음",
        "",
        f"[최종 실패 매장 ({len(failed_stores)}개)]",
        ", ".join(failed_stores) if failed_stores else "없음",
    ]
    report_text = "\n".join(lines) + "\n"
    try:
        AUDIT_SUMMARY_FILE.parent.mkdir(parents=True, exist_ok=True)
        AUDIT_SUMMARY_FILE.write_text(report_text, encoding="utf-8")
    except Exception as e:
        log(f"  ! 요약 리포트 파일 저장 실패(무시): {e}")
    log("\n" + report_text.strip())


def try_login(page) -> bool:
    if "/auth/login" not in page.url:
        return True
    if TODER_ID and TODER_PW:
        id_box = page.locator('input[type="text"], input[name*="id" i], input[name*="email" i]').first
        pw_box = page.locator('input[type="password"]').first
        if id_box.count() > 0 and pw_box.count() > 0:
            id_box.fill(TODER_ID)
            pw_box.fill(TODER_PW)
            btn = page.locator('button[type="submit"], button:has-text("로그인")').first
            if btn.count() > 0:
                btn.click()
                try:
                    page.wait_for_url(lambda u: "/auth/login" not in u, timeout=10000)
                except Exception:
                    pass
                wait_settled(page)
    return "/auth/login" not in page.url


def decide_effective_mode(old_data: dict | None, ranges: dict) -> str:
    mode = (COLLECT_MODE or "auto").strip().lower()
    if mode == "full":
        return "full"
    if mode == "mtd_only":
        return "mtd_only"

    if not isinstance(old_data, dict):
        return "full"
    old_ranges = old_data.get("ranges") or {}
    old_p1 = (old_ranges.get("prev1m") or {})
    old_p3 = (old_ranges.get("prev3m") or {})
    if old_p1.get("from") != ranges["prev1m"]["from"] or old_p1.get("to") != ranges["prev1m"]["to"]:
        return "full"
    if old_p3.get("from") != ranges["prev3m"]["from"] or old_p3.get("to") != ranges["prev3m"]["to"]:
        return "full"
    return "mtd_only"


def run():
    try:
        from playwright.sync_api import sync_playwright
    except Exception as e:
        log(f"[오류] playwright 패키지를 불러오지 못했습니다: {e}")
        pause("확인 후 Enter를 누르면 종료합니다.")
        return

    today_str = date.today().isoformat()
    ranges = get_period_ranges()
    old_data = None
    collected_stores: dict[str, dict] = {}
    if OUTPUT_JSON.exists():
        try:
            old_data = json.loads(OUTPUT_JSON.read_text(encoding="utf-8-sig"))
            for s_name, s_obj in (old_data.get("stores") or {}).items():
                if not is_dummy(s_name):
                    collected_stores[s_name] = s_obj
        except Exception as e:
            log(f"  ! 기존 data.json 읽기 실패(무시): {e}")

    effective_mode = decide_effective_mode(old_data, ranges)
    log("[이자카야 우규 원가 수집 시작]")
    log(f"  적용 모드              : {effective_mode} (COLLECT_MODE={COLLECT_MODE}, SAMPLE_LIMIT={SAMPLE_LIMIT}, SKIP_VERIFIED={SKIP_VERIFIED_COLLECTED})")
    log(f"  전월 기준 3개월(prev3m): {ranges['prev3m']}")
    log(f"  전월 1개월(prev1m)     : {ranges['prev1m']}")
    log(f"  당월 1일~현재(mtd)     : {ranges['mtd']}")

    old_passwords = load_store_passwords(old_data)
    load_category_map()
    existing_store_names_before = set(collected_stores.keys())
    write_data_json(ranges, collected_stores)
    save_log()

    browser = None
    had_error = False
    failed: list[str] = []
    zero_excluded: list[str] = []
    new_stores_detected: list[str] = []
    store_warnings: dict[str, list[str]] = {}
    ok_count = 0
    skip_count = 0

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=False, args=["--start-maximized"])
            context = None
            if STATE_FILE.exists():
                try:
                    context = browser.new_context(viewport=None, storage_state=str(STATE_FILE))
                    log("[세션] 저장된 로그인 세션 사용")
                except Exception:
                    try:
                        STATE_FILE.unlink(missing_ok=True)
                    except Exception:
                        pass
            if context is None:
                context = browser.new_context(viewport=None)

            page = context.new_page()

            if DEBUG_NETWORK:
                def _on_response(resp):
                    try:
                        if "json" in (resp.headers.get("content-type") or "") and "toorder" in resp.url:
                            log(f"[API] {resp.request.method} {resp.url}")
                    except Exception:
                        pass
                page.on("response", _on_response)

            log("[브라우저 열림] 토더 로그인 페이지 이동 중...")
            page.goto(LOGIN_URL, wait_until="domcontentloaded", timeout=30000)
            wait_settled(page)
            logged_in = try_login(page)

            if ASSISTED_START or not logged_in:
                pause("\n[안내] 브라우저에서 로그인 후 [매장 발주 분석 > 재료별 분석 > 재료별 발주] 화면으로 이동한 뒤\n"
                      "       터미널에서 Enter를 누르면 자동 수집을 시작합니다...")
            try:
                context.storage_state(path=str(STATE_FILE))
            except Exception:
                pass

            navigate_to_material_order(page)

            targets: list[str] = []
            excluded_terminated: list[str] = []
            seen: set[str] = set()
            for raw in TARGET_STORES:
                nm = clean_text(raw)
                if not is_dummy(nm) and nm not in seen:
                    seen.add(nm)
                    targets.append(nm)

            trigger_text = None
            if targets:
                log(f"[지정 목록 수집] 총 {len(targets)}개 -> {targets}")
            else:
                before_set = set(dump_visible_texts(page, popup_only=False))
                trigger_text = open_store_popup(page)
                targets, excluded_terminated = collect_all_popup_stores(page, before_set, trigger_text)

                if len(targets) <= 1:
                    pause(
                        "\n[안내] 자동 추출된 정상 매장이 1개 이하입니다.\n"
                        "       브라우저에서 '매장 선택' 팝업(목록)을 직접 열어 둔 상태에서 터미널 Enter를 누르세요..."
                    )
                    targets, excluded_terminated = collect_all_popup_stores(page, before_set, trigger_text)

                try:
                    page.keyboard.press("Escape")
                except Exception:
                    pass
                log(f"[전 가맹점 자동 추출] 정상 {len(targets)}개 / 해지 제외 {len(excluded_terminated)}개")

            # 신규 매장 자동 감지
            if AUTO_DETECT_NEW_STORES:
                new_stores_detected = [n for n in targets if n not in existing_store_names_before]
                if new_stores_detected:
                    log(f"[신규 매장 자동 감지 {len(new_stores_detected)}개] {new_stores_detected}")

            # 기존 data.json에 남아있던 해지 매장 자동 정리
            if ONLY_NORMAL_STORES and excluded_terminated:
                to_remove = [n for n in excluded_terminated if n in collected_stores]
                limit = max(3, int(len(collected_stores) * 0.3))
                if len(to_remove) > limit:
                    log(f"  ! 해지 판정 {len(to_remove)}개가 기존 {len(collected_stores)}개의 30%를 넘어 자동 삭제를 건너뜁니다: {to_remove[:10]}")
                elif to_remove:
                    for n in to_remove:
                        collected_stores.pop(n, None)
                    log(f"  [기존 data.json 해지 매장 정리] {len(to_remove)}개 제거 -> {to_remove}")
                    write_data_json(ranges, collected_stores)
            save_log()

            cur_active = trigger_text if (trigger_text and not is_dummy(trigger_text)) else (targets[0] if targets else None)
            prev_fp = ""

            def resolve_period_keys_for_store(store_name: str) -> list[str]:
                is_new = store_name in new_stores_detected or (store_name not in collected_stores)
                if effective_mode == "full" or is_new:
                    return ["prev3m", "prev1m", "mtd"]
                if not has_complete_past_periods(collected_stores.get(store_name), ranges):
                    return ["prev3m", "prev1m", "mtd"]
                return ["mtd"]

            def _count_batch_categories(p_dict: dict) -> tuple[int, int]:
                d_cnt, g_cnt = 0, 0
                for p_obj in (p_dict or {}).values():
                    if not isinstance(p_obj, dict):
                        continue
                    for it in p_obj.get("items") or []:
                        if it.get("category") == "전용":
                            d_cnt += 1
                        elif it.get("category") == "범용":
                            g_cnt += 1
                return d_cnt, g_cnt

            cum_ded_items = 0
            cum_gen_items = 0
            attempted_new_stores = 0
            total_targets = len(targets)
            for idx, s_name in enumerate(targets, start=1):
                if is_dummy(s_name):
                    continue
                if page.is_closed():
                    log("  x 브라우저(탭)가 닫혀 수집을 중단합니다.")
                    break

                # 엄격 검증 스킵 판정 (10건 샘플 검증 통과 후 이어받기 시 이미 검증된 매장은 건너뜀)
                if SKIP_VERIFIED_COLLECTED and not TARGET_STORES:
                    skip_ok, skip_reason = is_store_verified_valid(collected_stores.get(s_name), today_str, ranges)
                    if skip_ok:
                        skip_count += 1
                        log(f"[매장 {idx}/{len(targets)}] {s_name} -> 스킵 ({skip_reason})")
                        continue

                # SAMPLE_LIMIT 게이트: 미수집 매장 기준으로 상위 N개만 수집 후 검토 리포트 출력
                if SAMPLE_LIMIT and SAMPLE_LIMIT > 0 and not TARGET_STORES and attempted_new_stores >= SAMPLE_LIMIT:
                    log(f"\n[샘플 선행 검토 게이트 도달] 신규 수집 {SAMPLE_LIMIT}개 완료 -> collect_audit_summary.txt 검토 후 SAMPLE_LIMIT=0 으로 전체 실행하세요.")
                    break

                attempted_new_stores += 1
                remaining_cnt = max(0, total_targets - idx)
                p_keys = resolve_period_keys_for_store(s_name)
                log(
                    f"\n[매장 {idx}/{total_targets}] {s_name} | 기간={p_keys} "
                    f"(진행: 완료 {ok_count} / 스킵 {skip_count} / 잔여 {remaining_cnt} / 제외 {len(zero_excluded)} / 실패 {len(failed)} | "
                    f"누적 전용 {cum_ded_items:,}건 · 범용 {cum_gen_items:,}건)"
                )
                try:
                    fetched_periods, warns = collect_store(page, ranges, s_name, cur_active, prev_fp, period_keys=p_keys)
                    cur_active = _read_active_store_label(page) or s_name
                except ZeroActivityError:
                    zero_excluded.append(s_name)
                    cur_active = _read_active_store_label(page) or s_name
                    continue
                except Exception as e:
                    log(f"  x '{s_name}' 처리 중 예외 발생 -> 다음 매장으로 진행: {e}")
                    _dismiss_calendar_popup(page)
                    fetched_periods, warns = None, []

                if fetched_periods is None:
                    failed.append(s_name)
                    log(f"  x '{s_name}' 1차 수집 실패 -> 2차 보완 재수집 대기열 등록")
                else:
                    merged_periods = dict((collected_stores.get(s_name) or {}).get("periods") or {})
                    merged_periods.update(fetched_periods)
                    d_add, g_add = _count_batch_categories(fetched_periods)
                    cum_ded_items += d_add
                    cum_gen_items += g_add
                    prev_fp = fingerprint(fetched_periods) or prev_fp
                    ok_count += 1
                    store_entry = {
                        "password": old_passwords.get(s_name, "1234"),
                        "collectedAt": datetime.now().strftime("%Y-%m-%d %H:%M"),
                        "periods": merged_periods,
                    }
                    if warns:
                        store_warnings[s_name] = warns
                        store_entry["auditWarnings"] = warns
                    collected_stores[s_name] = store_entry
                    if ok_count % WRITE_EVERY == 0:
                        write_data_json(ranges, collected_stores)
                save_log()

            # 1차 실패 매장 자동 2차 보완 재수집 (미오픈 추정 제외 매장은 대상에서 제외)
            if failed and not page.is_closed():
                log(f"\n[실패 매장 2차 자동 보완 재수집 시작] 대상 {len(failed)}개 -> {failed}")
                try:
                    page.reload(wait_until="domcontentloaded", timeout=30000)
                    wait_settled(page, 3500)
                    navigate_to_material_order(page)
                except Exception as e:
                    log(f"  ! 페이지 새로고침 중 경고(계속 진행): {e}")

                still_failed: list[str] = []
                for r_idx, s_name in enumerate(failed, start=1):
                    if page.is_closed():
                        still_failed.extend(failed[r_idx - 1:])
                        break
                    p_keys = resolve_period_keys_for_store(s_name)
                    log(f"\n[보완 재수집 {r_idx}/{len(failed)}] {s_name} | 기간={p_keys}")
                    try:
                        cur_active = _read_active_store_label(page) or cur_active
                        fetched_periods, warns = collect_store(page, ranges, s_name, cur_active, prev_fp, period_keys=p_keys)
                        cur_active = _read_active_store_label(page) or s_name
                    except ZeroActivityError:
                        zero_excluded.append(s_name)
                        cur_active = _read_active_store_label(page) or s_name
                        continue
                    except Exception as e:
                        log(f"  x '{s_name}' 보완 재수집 중 예외 발생: {e}")
                        _dismiss_calendar_popup(page)
                        fetched_periods, warns = None, []

                    if fetched_periods is None:
                        still_failed.append(s_name)
                        log(f"  x '{s_name}' 최종 수집 실패 -> 기존 데이터 유지")
                    else:
                        merged_periods = dict((collected_stores.get(s_name) or {}).get("periods") or {})
                        merged_periods.update(fetched_periods)
                        d_add, g_add = _count_batch_categories(fetched_periods)
                        cum_ded_items += d_add
                        cum_gen_items += g_add
                        prev_fp = fingerprint(fetched_periods) or prev_fp
                        ok_count += 1
                        store_entry = {
                            "password": old_passwords.get(s_name, "1234"),
                            "collectedAt": datetime.now().strftime("%Y-%m-%d %H:%M"),
                            "periods": merged_periods,
                        }
                        if warns:
                            store_warnings[s_name] = warns
                            store_entry["auditWarnings"] = warns
                        collected_stores[s_name] = store_entry
                        write_data_json(ranges, collected_stores)
                        log(f"  -> '{s_name}' 보완 재수집 성공!")
                    save_log()

                failed = still_failed

            write_data_json(ranges, collected_stores)
            build_and_write_audit_summary(
                ranges=ranges,
                stores_dict=collected_stores,
                new_stores=new_stores_detected,
                zero_excluded=zero_excluded,
                store_warnings=store_warnings,
                failed_stores=failed,
                ok_count=ok_count,
                skip_count=skip_count,
                effective_mode=effective_mode,
            )

            if PAUSE_ON_FINISH:
                pause("\n[수집 완료] 브라우저와 요약 리포트(collect_audit_summary.txt)를 확인한 뒤 Enter를 누르세요.")
    except Exception:
        had_error = True
        log("\n[실행 중 오류 발생]")
        log(traceback.format_exc())
        save_log()
        if PAUSE_ON_ERROR:
            pause("[안내] 오류 확인 후 Enter를 누르면 종료합니다.")
    finally:
        try:
            if browser is not None:
                browser.close()
        except Exception:
            pass
        write_data_json(ranges, collected_stores)
        status = "오류 종료" if had_error else "수집 종료"
        log(f"\n[{status}] {OUTPUT_JSON} (저장 매장 수: {len(collected_stores)}개 | 이번 성공: {ok_count}개, 스킵: {skip_count}개, 미오픈 제외: {len(zero_excluded)}개, 실패: {len(failed)}개)")
        save_log()


if __name__ == "__main__":
    try:
        run()
    except BaseException:
        log("\n[치명적 오류 발생]")
        log(traceback.format_exc())
        save_log()
        pause("[안내] 위 오류 내용을 확인한 뒤 Enter를 누르면 종료합니다.")
