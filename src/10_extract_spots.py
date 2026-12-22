# 使い方（コマンド例）
# 1) 件数とAPI回数の見積もりだけ確認（API消費ゼロ）
#    python 10_extract_spots.py --dry-run
#
# 2) 数本だけテスト実行（Phase 1: 英語ハブ抽出 → Phase 2: 多言語翻訳）
#    python 10_extract_spots.py --limit 5
#
# 3) 読み込み元を絞って実行（auto / raw_sub / video）
#    python 10_extract_spots.py --source raw_sub --limit 5
#    python 10_extract_spots.py --source video --limit 5
#
# 4) 特定動画IDだけテスト実行
#    python 10_extract_spots.py --video-ids RWYXiDz2QOg bx-BdC0yFcs
#
# 5) 抽出（英語ハブ）だけ先に回す / あとから翻訳だけ回す
#    python 10_extract_spots.py --skip-translate
#    python 10_extract_spots.py --translate-only
#
# 6) 後から video_xxx.json ができた動画を、raw_sub 抽出結果から差し替え更新
#    python 10_extract_spots.py --upgrade-from-raw --dry-run
#    python 10_extract_spots.py --upgrade-from-raw
#
# 7) 特定テーマだけ再スキャン
#    python 10_extract_spots.py --rescan place
#
# 8) API消費ゼロで重複整理・target_key/日付/ID等の整形のみ再適用
#    python 10_extract_spots.py --clean

import argparse
import json
import os
import re
import time
import unicodedata
from collections import defaultdict
from dotenv import load_dotenv
from google import genai
from google.genai import types

# .envの読み込み
load_dotenv()

# === パス設定（09_extract_episodes.py と同じ main/src/ 配置想定） ===
RAW_SUBS_DIR = "../data/raw_subs"
TRANSCRIPTS_DIR = "../data/transcripts"
VIDEOS_JSON_PATH = "../data/videos.json"
STATUS_FILE_PATH = "../pipeline_status.json"
OUTPUT_JSON_PATH = "../data/10_spot_index.json"
TAGS_JSON_PATH = "../data/tags.json"

EXCLUDED_GROUP_TAGS = {"#GNEST"}
EXCLUDED_MEMBER_TAGS = {"#OTHERS/GUESTS"}
PERSES_ALLOWED_MEMBERS = {"Jung", "Nay", "Krittin", "Palm", "Pluggy"}

# === モデル・レート制限設定 ===
MODEL_NAME = "gemini-3.5-flash-lite"
API_SLEEP_SECONDS = 4.0  # 1分に15回以内 = 最低4秒間隔

# === 多言語設定（英語をハブにして他言語を一括翻訳） ===
TARGET_LANGS = ["ja", "ko", "zh-TW", "id", "pt","th"]
TRANSLATE_BATCH_SIZE = 35  # 1回の翻訳リクエストで処理する件数

# === 文字数・抽出設定 ===
PACK_CHAR_LIMIT = 35000         # 短〜中尺動画をまとめる上限文字数
SINGLE_PASS_CHAR_LIMIT = 45000  # 単独処理の最大文字数
CHUNK_CHAR_LIMIT = 15000        # 超長尺動画のチャンクサイズ
CHUNK_OVERLAP_LINES = 5         # チャンク境界の重複行数

MIN_TRANSCRIPT_CHARS = 180      # ノイズ除去後の実質発話文字数の下限
MARK_SHORT_VIDEO_AS_SCANNED = True
MAX_DIALOGUE_LINES = 6

# === 重複判定設定 ===
DEDUPE_TEASER_DUPLICATES = True
TEASER_MAX_START_SEC = 120.0
MAIN_BODY_MIN_START_SEC = 180.0
TEASER_SUMMARY_OVERLAP_TH = 0.45
GENERAL_SUMMARY_JACCARD_TH = 0.60

# === テーマ定義（案A: place / food / fashion 限定） ===
THEME_DEFINITIONS = {
    "place": {
        "description": (
            "Places visited, filmed at, performed at (for notable venues/cities), "
            "or specifically mentioned: cafes, restaurants, shops, hotels, landmarks, "
            "neighborhoods, tourist spots, cities, or filming locations."
        ),
        "target_rule": (
            "Specific place/venue/city name in English (e.g., 'Chiang Mai', "
            "'Siam Square', 'ICONSIAM', 'Wannasorn Building', 'Shibuya'). "
            "Use the most specific name available."
        ),
    },
    "food": {
        "description": (
            "Specific dishes, drinks, desserts, snacks, local specialties, ingredients, "
            "favorite/disliked foods, allergies, or food gifts actually eaten or discussed. "
            "Exclude generic filler like 'I'm hungry', 'Let's eat', or 'It's delicious' "
            "without naming a food/drink."
        ),
        "target_rule": (
            "Specific dish/drink/food name in English (e.g., 'Khao Soi', 'Mala Hot Pot', "
            "'Thai Tea', 'Mango Sticky Rice'). Avoid putting shop names here unless "
            "the item itself is inseparable from the brand."
        ),
    },
    "fashion": {
        "description": (
            "ONLY specific named fashion/beauty/accessory brands, designer labels, "
            "collaborations, or identifiable branded product/model names mentioned in "
            "the transcript or title (e.g., clothing brands, sneaker models, named "
            "perfumes/skincare brands, official named jewelry/merch). "
            "EXCLUDE generic clothing descriptions (e.g., 'long-sleeve shirt', 'jeans', "
            "'leather jacket', 'cowboy outfit'), hairstyles, hair colors, makeup, "
            "tattoos, stage themes, and unbranded accessories. "
            "If no specific brand or identifiable product name is mentioned, extract nothing."
        ),
        "target_rule": (
            "Canonical brand name (plus specific product/model name if stated) in English "
            "(e.g., 'ISSUE', 'Nike Air Force 1', 'Gentle Monster'). "
            "Do NOT include member names or generic item descriptions alone."
        ),
    },
}

# === 音楽・SEノイズ行判定（raw_sub と video の両方、全角・半角括弧に対応） ===
NOISE_MARKER_RE = re.compile(
    r"([\[［](?:เพลง|เสียงร้องเพลง|เสียงหัวเราะ|ปรบมือ|เสียงปรบมือ|เสียงกรีดร้อง|เสียงกระแอม|"
    r"เสียงสูดหายใจ|music|singing|song|laughter|applause|scream|throat\s*clearing|"
    r"muzic[ăa]|musik|música|음악|音樂|歌|音楽|기침\s*소리|清喉嚨|웃음|笑聲|비명|尖叫聲)[\]］]"
    r"|[（(](?:music|singing|laughter|applause|音楽|歌唱?|BGM|笑い声?|笑|拍手|歓声|咳払い|息を吸う音|コホンと咳払い)[）)])",
    re.IGNORECASE,
)

# === APIキー管理 ===
API_KEYS = []
current_key_index = 0
exhausted_keys = set()
last_api_call_time = 0.0

# === 言語表示名（翻訳プロンプト用） ===
LANG_LABELS = {
    "ja": "Japanese (日本語)",
    "ko": "Korean (한국어)",
    "zh-TW": "Traditional Chinese (繁體中文)",
    "id": "Indonesian (Bahasa Indonesia)",
    "pt": "Portuguese (Português)",
    "th": "Thai (ภาษาไทย)",
}


# ============================================================
# 文字列・メタデータ整形ユーティリティ
# ============================================================
def clean_title_value(raw):
    """'{\\n  translation: ...\\n}' や不要な括弧ラップを除去する"""
    if raw is None:
        return ""
    s = str(raw).strip()
    if not s:
        return ""
    m = re.match(r"^\{\s*['\"]?translation['\"]?\s*:\s*(.*?)\s*\}$", s, re.DOTALL | re.IGNORECASE)
    if m:
        s = m.group(1).strip()
        if len(s) >= 2 and s[0] == s[-1] and s[0] in ('"', "'"):
            s = s[1:-1].strip()
    m2 = re.match(r"^\[\s*['\"]?(.*?)['\"]?\s*\]$", s, re.DOTALL)
    if m2 and "\n" in s:
        s = m2.group(1).strip()
    # 壊れた設定メモ誤混入の簡易除外
    if "優先度 0 最優先" in s or "888 歌詞" in s:
        return ""
    return re.sub(r"\s+", " ", s).strip()


def normalize_upload_date(raw):
    """'20261117' や ISO日時文字列を 'YYYY-MM-DD' へ正規化する"""
    s = str(raw or "").strip()
    if not s:
        return ""
    m = re.match(r"^(\d{4})(\d{2})(\d{2})$", s)
    if m:
        return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
    m_iso = re.match(r"^(\d{4}-\d{2}-\d{2})", s)
    if m_iso:
        return m_iso.group(1)
    return s


def build_target_key(target_en):
    """英語ハブ名を集計・名寄せ用のslugへ変換（例: 'Siam Square & Café' -> 'siam_square_and_cafe'）"""
    s = unicodedata.normalize("NFKD", str(target_en or ""))
    s = s.encode("ascii", "ignore").decode("ascii").lower().strip()
    s = s.replace("&", " and ")
    s = re.sub(r"[^a-z0-9\s_-]+", "", s)
    s = re.sub(r"[\s-]+", "_", s)
    s = re.sub(r"_+", "_", s).strip("_")
    return s


def make_spot_id(vid, start_sec, category, target_key):
    slug = (target_key or "item")[:24].strip("_") or "item"
    return f"{vid}_{int(round(float(start_sec)))}_{category}_{slug}"


def ensure_unique_spot_ids(spots):
    """万が一IDが衝突した場合は連番サフィックスを付けて一意化する"""
    used = set()
    fixed = 0
    for sp in spots:
        base_id = str(sp.get("id") or "").strip()
        if not base_id:
            base_id = make_spot_id(
                sp.get("video_id", "vid"),
                sp.get("start", 0),
                sp.get("category", "item"),
                sp.get("target_key", "item"),
            )
        cand = base_id
        n = 2
        while cand in used:
            cand = f"{base_id}_{n}"
            n += 1
        if cand != sp.get("id"):
            sp["id"] = cand
            fixed += 1
        used.add(cand)
    return fixed


def strip_noise_markers(text):
    cleaned = NOISE_MARKER_RE.sub(" ", str(text or ""))
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


def is_meaningful_line(text):
    cleaned = strip_noise_markers(text)
    cleaned_alpha = re.sub(r"[\s.,!?;:\-–—…'\"()（）\[\]［］{}♪🎵🎶]+", "", cleaned)
    return len(cleaned_alpha) >= 2


def format_timestamp(seconds):
    total_sec = max(0, int(round(float(seconds))))
    h = total_sec // 3600
    m = (total_sec % 3600) // 60
    s = total_sec % 60
    if h > 0:
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m:02d}:{s:02d}"


def clean_str_list(val):
    if not isinstance(val, list):
        return []
    out = []
    seen = set()
    for x in val:
        s = re.sub(r"\s+", " ", str(x or "")).strip()
        if not s:
            continue
        k = s.lower()
        if k not in seen:
            seen.add(k)
            out.append(s)
    return out

# ============================================================
# tags.json による group / members 判定
# ============================================================
def load_member_group_rules(path=TAGS_JSON_PATH):
    """tags.json の GROUPS / MEMBERS をそのまま読み込んで返す"""
    raw = load_json(path, {})
    if not isinstance(raw, dict):
        return {}, {}

    def _clean_section(section, excluded):
        rules = {}
        if not isinstance(section, dict):
            return rules
        for tag, keywords in section.items():
            if tag in excluded or not isinstance(keywords, list):
                continue
            # 空文字だけ除外し、"#iZ" のような前後空白付きキーワードは保持する
            valid_kws = [str(kw).lower() for kw in keywords if isinstance(kw, str) and kw.strip()]
            if valid_kws:
                rules[tag.lstrip("#")] = valid_kws
        return rules

    group_rules = _clean_section(raw.get("GROUPS", {}), EXCLUDED_GROUP_TAGS)
    member_rules = _clean_section(raw.get("MEMBERS", {}), EXCLUDED_MEMBER_TAGS)
    return group_rules, member_rules


def resolve_group_str(original_title, group_rules):
    """original_title から group 文字列を確定（複数ヒット時はカンマ区切り）"""
    target = str(original_title or "").lower()
    if not target or not group_rules:
        return ""
    found = [name for name, kws in group_rules.items() if any(kw in target for kw in kws)]
    return ", ".join(found)


def resolve_members_list(original_title, group_name, raw_members, member_rules):
    """PERSES の場合はタイトル一致＋許可リストでフィルタし、それ以外は整形して返す"""
    cleaned = clean_str_list(raw_members)
    if "PERSES" not in group_name:
        return cleaned

    target = str(original_title or "").lower()
    title_members = [
        name.capitalize()
        for name, kws in member_rules.items()
        if any(kw in target for kw in kws)
    ]
    filtered = [m for m in cleaned if m in PERSES_ALLOWED_MEMBERS]
    return clean_str_list(title_members + filtered)

# ============================================================
# 重複排除（英語ハブ向け：単語トークン集合 Jaccard / Overlap）
# ============================================================
_EN_STOPWORDS = {
    "a", "an", "the", "and", "or", "but", "in", "on", "at", "to", "for",
    "of", "with", "by", "from", "as", "is", "was", "are", "were", "be",
    "been", "they", "them", "their", "he", "she", "it", "this", "that",
    "who", "about", "while", "during", "after", "before", "also", "very",
}


def make_en_tokens(text):
    t = unicodedata.normalize("NFKC", str(text or "")).lower()
    words = re.findall(r"[a-z0-9]+", t)
    return {w for w in words if len(w) >= 2 and w not in _EN_STOPWORDS}


def summary_overlap_coeff(s1, s2):
    t1 = make_en_tokens(s1)
    t2 = make_en_tokens(s2)
    min_len = min(len(t1), len(t2))
    if min_len < 4:
        return 0.0
    return len(t1 & t2) / min_len


def summary_jaccard(s1, s2):
    t1 = make_en_tokens(s1)
    t2 = make_en_tokens(s2)
    union = len(t1 | t2)
    if union == 0:
        return 0.0
    return len(t1 & t2) / union


def choose_better_spot(a, b):
    sa = float(a.get("start") or 0.0)
    sb = float(b.get("start") or 0.0)
    if sa <= TEASER_MAX_START_SEC and sb >= MAIN_BODY_MIN_START_SEC:
        return b
    if sb <= TEASER_MAX_START_SEC and sa >= MAIN_BODY_MIN_START_SEC:
        return a
    score_a = len(str(a.get("summary_en") or "")) + len(str(a.get("orig_dialogue") or ""))
    score_b = len(str(b.get("summary_en") or "")) + len(str(b.get("orig_dialogue") or ""))
    if score_b > score_a:
        return b
    return a


def dedupe_spots_for_video(video_spots, verbose=False):
    if len(video_spots) <= 1:
        return video_spots, 0

    kept = []
    removed = 0
    ordered = sorted(video_spots, key=lambda e: float(e.get("start") or 0.0), reverse=True)

    for cand in ordered:
        cand_cat = cand.get("category")
        cand_key = str(cand.get("target_key") or "").strip().lower()
        cand_s_id = int(cand.get("start_id", -1))
        cand_e_id = int(cand.get("end_id", -1))
        cand_start = float(cand.get("start") or 0.0)
        cand_sum = cand.get("summary_en", "")

        matched_idx = None
        reason = ""

        for idx, ex in enumerate(kept):
            if ex.get("category") != cand_cat:
                continue
            if str(ex.get("target_key") or "").strip().lower() != cand_key:
                continue

            ex_s_id = int(ex.get("start_id", -1))
            ex_e_id = int(ex.get("end_id", -1))
            ex_start = float(ex.get("start") or 0.0)
            ex_sum = ex.get("summary_en", "")

            if cand_s_id >= 0 and ex_s_id >= 0 and not (cand_e_id < ex_s_id or cand_s_id > ex_e_id):
                matched_idx = idx
                reason = "ID重複"
                break

            if DEDUPE_TEASER_DUPLICATES:
                is_teaser_pair = (
                    (cand_start <= TEASER_MAX_START_SEC and ex_start >= MAIN_BODY_MIN_START_SEC)
                    or (ex_start <= TEASER_MAX_START_SEC and cand_start >= MAIN_BODY_MIN_START_SEC)
                )
                if is_teaser_pair and summary_overlap_coeff(cand_sum, ex_sum) >= TEASER_SUMMARY_OVERLAP_TH:
                    matched_idx = idx
                    reason = "冒頭ダイジェスト重複"
                    break

            if summary_jaccard(cand_sum, ex_sum) >= GENERAL_SUMMARY_JACCARD_TH:
                matched_idx = idx
                reason = "要約重複"
                break

        if matched_idx is not None:
            winner = choose_better_spot(kept[matched_idx], cand)
            loser = cand if winner is kept[matched_idx] else kept[matched_idx]
            kept[matched_idx] = winner
            removed += 1
            if verbose:
                print(
                    f"  🧹 [{cand.get('video_id')}] {reason}を統合: "
                    f"除外 {loser.get('timestamp')} ({loser.get('target_en')}) → 採用 {winner.get('timestamp')}"
                )
        else:
            kept.append(cand)

    kept.sort(key=lambda e: (float(e.get("start") or 0.0), str(e.get("category") or "")))
    return kept, removed


# ============================================================
# APIキー管理・Gemini呼び出し
# ============================================================
def init_api_keys():
    global API_KEYS
    api_keys_str = os.getenv("GEMINI_API_KEYS")
    if not api_keys_str:
        raise ValueError("エラー: .envファイルに GEMINI_API_KEYS が設定されていません。")
    normalized = api_keys_str.replace("\\n", "\n")
    API_KEYS = [
        k.strip(' "\'')
        for k in re.split(r"[,\r\n]+", normalized)
        if k.strip(' "\'')
    ]
    if not API_KEYS:
        raise ValueError("エラー: 有効なAPIキーが1つも読み込めませんでした。")


def wait_for_rate_limit():
    global last_api_call_time
    if last_api_call_time > 0:
        elapsed = time.time() - last_api_call_time
        if elapsed < API_SLEEP_SECONDS:
            time.sleep(API_SLEEP_SECONDS - elapsed)
    last_api_call_time = time.time()


def get_client():
    global current_key_index
    if len(exhausted_keys) >= len(API_KEYS):
        raise RuntimeError("⛔ すべてのAPIキーのクォータ（制限）に達しました。処理を中断します。")
    while current_key_index in exhausted_keys:
        current_key_index = (current_key_index + 1) % len(API_KEYS)
    return genai.Client(api_key=API_KEYS[current_key_index])


def rotate_key():
    global current_key_index
    print(f"🔄 APIキー #{current_key_index + 1} が制限に達したため切り替えます...")
    exhausted_keys.add(current_key_index)
    if len(exhausted_keys) >= len(API_KEYS):
        raise RuntimeError("⛔ すべてのAPIキーのクォータ（制限）に達しました。処理を中断します。")
    while current_key_index in exhausted_keys:
        current_key_index = (current_key_index + 1) % len(API_KEYS)
    print(f"✅ APIキー #{current_key_index + 1} に切り替えました。")


def parse_and_fix_json(raw_text):
    if not raw_text:
        return None
    text = raw_text.strip()
    if text.startswith("```json"):
        text = text[7:]
    elif text.startswith("```"):
        text = text[3:]
    if text.endswith("```"):
        text = text[:-3]
    text = text.strip()

    candidates = [text, re.sub(r",\s*([}\]])", r"\1", text)]
    brace_start = text.find("{")
    brace_end = text.rfind("}")
    if brace_start != -1 and brace_end > brace_start:
        sliced = text[brace_start:brace_end + 1]
        candidates.append(sliced)
        candidates.append(re.sub(r",\s*([}\]])", r"\1", sliced))

    for cand in candidates:
        try:
            return json.loads(cand)
        except json.JSONDecodeError:
            continue
    return None


def call_gemini_with_retry(prompt, response_mime_type="application/json"):
    global last_api_call_time
    max_retries = len(API_KEYS) * 2 + 2
    for attempt in range(max_retries):
        try:
            wait_for_rate_limit()
            client = get_client()
            config = types.GenerateContentConfig(
                temperature=0.15,
                response_mime_type=response_mime_type,
            )
            response = client.models.generate_content(
                model=MODEL_NAME,
                contents=prompt,
                config=config,
            )
            last_api_call_time = time.time()
            return getattr(response, "text", None)
        except Exception as e:
            last_api_call_time = time.time()
            err_msg = str(e)
            if "429" in err_msg or "RESOURCE_EXHAUSTED" in err_msg:
                rotate_key()
            elif "503" in err_msg or "UNAVAILABLE" in err_msg or "500" in err_msg:
                print(f"⚠️ サーバー一時エラー ({attempt + 1}/{max_retries})。5秒待機します...")
                time.sleep(5)
            else:
                print(f"⚠️ APIエラー: {e}")
                time.sleep(API_SLEEP_SECONDS)
    return None


# ============================================================
# ファイル読み込み（raw_subs + transcripts + videos.json + status）
# ============================================================
def load_json(path, default_val=None):
    if not os.path.exists(path):
        return default_val if default_val is not None else {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception as e:
        print(f"⚠️ JSON読み込み失敗 ({path}): {e}")
        return default_val if default_val is not None else {}


def load_status_map(path):
    """フラット構造（トップレベル=動画ID）と {'videos': {...}} ラップ構造の両対応"""
    raw = load_json(path, {})
    if not isinstance(raw, dict):
        return {}
    if isinstance(raw.get("videos"), dict):
        return raw["videos"]
    return raw


def load_videos_meta_map(path):
    """videos.json があれば id -> メタ情報辞書 を返す"""
    raw = load_json(path, [])
    meta_map = {}
    if isinstance(raw, list):
        for item in raw:
            if isinstance(item, dict) and item.get("id"):
                meta_map[str(item["id"])] = item
    elif isinstance(raw, dict):
        for k, v in raw.items():
            if isinstance(v, dict):
                meta_map[str(k)] = v
    return meta_map


def scan_available_files(raw_dir, video_dir):
    catalog = defaultdict(dict)
    if os.path.isdir(raw_dir):
        for name in os.listdir(raw_dir):
            m = re.match(r"^raw_sub_([A-Za-z0-9_-]{11})\.json$", name)
            if m:
                catalog[m.group(1)]["raw_sub"] = os.path.join(raw_dir, name)
    if os.path.isdir(video_dir):
        for name in os.listdir(video_dir):
            m = re.match(r"^video_([A-Za-z0-9_-]{11})\.json$", name)
            if m:
                catalog[m.group(1)]["video"] = os.path.join(video_dir, name)
    return dict(catalog)


def pick_title_from_video_json(video_data):
    title_obj = video_data.get("title")
    if isinstance(title_obj, str):
        return clean_title_value(title_obj)
    if isinstance(title_obj, dict):
        for lang in ("en", "ja", "th", "ko", "zh-TW", "id", "pt"):
            cleaned = clean_title_value(title_obj.get(lang))
            if cleaned:
                return cleaned
    return ""


def extract_items_from_raw_sub(raw_data):
    transcript = raw_data.get("transcript", [])
    items = []
    for row in transcript:
        if not isinstance(row, dict):
            continue
        orig_text = str(row.get("text") or "").strip()
        if not is_meaningful_line(orig_text):
            continue
        llm_text = strip_noise_markers(orig_text)
        try:
            start_sec = float(row.get("start", 0))
        except (ValueError, TypeError):
            start_sec = 0.0
        items.append({
            "id": len(items),
            "start": start_sec,
            "orig": orig_text,
            "text": llm_text,
            "lang_hint": "orig",
        })
    return items


def extract_items_from_video_json(video_data):
    """video_xxx.json から translations.en（なければ ja、なければ原文 text）を抽出する"""
    transcript = video_data.get("transcript", [])
    items = []
    for row in transcript:
        if not isinstance(row, dict):
            continue
        orig_text = str(row.get("text") or "").strip()
        trans = row.get("translations") if isinstance(row.get("translations"), dict) else {}
        en_text = str(trans.get("en") or "").strip()
        ja_text = str(trans.get("ja") or "").strip()

        if en_text and is_meaningful_line(en_text):
            llm_text = strip_noise_markers(en_text)
            lang_hint = "en"
        elif ja_text and is_meaningful_line(ja_text):
            llm_text = strip_noise_markers(ja_text)
            lang_hint = "ja"
        elif is_meaningful_line(orig_text):
            llm_text = strip_noise_markers(orig_text)
            lang_hint = "orig"
        else:
            continue

        try:
            start_sec = float(row.get("start", 0))
        except (ValueError, TypeError):
            start_sec = 0.0

        items.append({
            "id": len(items),
            "start": start_sec,
            "orig": orig_text,
            "text": llm_text,
            "lang_hint": lang_hint,
        })
    return items


def load_video_bundle(vid, paths, source_mode, videos_meta_map, status_map):
    has_raw = "raw_sub" in paths
    has_video = "video" in paths

    if source_mode == "raw_sub":
        if not has_raw:
            return None
        chosen_source = "raw_sub"
    elif source_mode == "video":
        if not has_video:
            return None
        chosen_source = "video"
    else:  # auto: 字幕は video_xxx.json 優先、メタデータは両方から補完
        if has_video:
            chosen_source = "video"
        elif has_raw:
            chosen_source = "raw_sub"
        else:
            return None

    raw_data = load_json(paths["raw_sub"], {}) if has_raw else {}
    video_data = load_json(paths["video"], {}) if has_video else {}
    vjson_meta = videos_meta_map.get(vid, {})
    status_entry = status_map.get(vid, {}) if isinstance(status_map.get(vid), dict) else {}

    keywords = vjson_meta.get("keywords", [])
    if isinstance(keywords, list) and "#HIDDEN" in keywords:
        return {"hidden": True, "vid": vid}

    if chosen_source == "video":
        items = extract_items_from_video_json(video_data)
        if not items and has_raw and source_mode == "auto":
            items = extract_items_from_raw_sub(raw_data)
            chosen_source = "raw_sub"
    else:
        items = extract_items_from_raw_sub(raw_data)

    original_title = (
        str(vjson_meta.get("original_title") or "").strip()
        or str(raw_data.get("original_title") or "").strip()
        or pick_title_from_video_json(video_data)
    )
    if not original_title and isinstance(status_entry.get("title"), str):
        original_title = clean_title_value(status_entry.get("title"))

    published_at = (
        normalize_upload_date(vjson_meta.get("published_at"))
        or normalize_upload_date(raw_data.get("upload_date"))
    )

    raw_tags = clean_str_list(raw_data.get("raw_tags", []))
    video_members = clean_str_list(video_data.get("members", []))
    title_obj = video_data.get("title") if isinstance(video_data.get("title"), dict) else {}
    title_ja = clean_title_value(title_obj.get("ja"))
    title_en = clean_title_value(title_obj.get("en"))

    return {
        "hidden": False,
        "vid": vid,
        "source_type": chosen_source,
        "items": items,
        "meta": {
            "id": vid,
            "published_at": published_at,
            "original_title": original_title,
            "title_en": title_en,
            "title_ja": title_ja,
            "raw_tags": raw_tags,
            "video_members_hint": video_members,
            "source_type": chosen_source,
        },
    }


def load_spot_index(path):
    data = load_json(path, {})
    if not isinstance(data, dict):
        return {"schema_version": "1.0", "scanned": {}, "spots": []}
    scanned = data.get("scanned") if isinstance(data.get("scanned"), dict) else {}
    spots = data.get("spots") if isinstance(data.get("spots"), list) else []
    normalized_scanned = {}
    for vid, val in scanned.items():
        if isinstance(val, dict):
            normalized_scanned[vid] = {
                "source": str(val.get("source") or "unknown"),
                "themes": sorted(set(str(t) for t in val.get("themes", []))),
            }
        elif isinstance(val, list):
            normalized_scanned[vid] = {
                "source": "unknown",
                "themes": sorted(set(str(t) for t in val)),
            }
    return {
        "schema_version": str(data.get("schema_version") or "1.0"),
        "scanned": normalized_scanned,
        "spots": spots,
    }


def save_spot_index(path, index_data):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    sorted_scanned = {
        vid: {
            "source": str(info.get("source") or "unknown"),
            "themes": sorted(set(str(t) for t in info.get("themes", []))),
        }
        for vid, info in sorted(index_data["scanned"].items())
    }
    spots = list(index_data["spots"])
    ensure_unique_spot_ids(spots)
    spots.sort(key=lambda sp: (str(sp.get("video_id") or ""), float(sp.get("start") or 0.0)))
    spots.sort(key=lambda sp: str(sp.get("published_at") or ""), reverse=True)

    out = {
        "schema_version": index_data.get("schema_version", "1.0"),
        "scanned": sorted_scanned,
        "spots": spots,
    }
    tmp_path = path + ".tmp"
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    os.replace(tmp_path, path)


# ============================================================
# Phase 1: 英語ハブ抽出
# ============================================================
def build_video_block(meta, items):
    header_parts = [
        f"VIDEO_START: {meta['id']}",
        f"SOURCE: {meta['source_type']}",
        f"TITLE: {meta['original_title']}",
    ]
    if meta.get("title_en") and meta["title_en"] != meta["original_title"]:
        header_parts.append(f"TITLE_EN: {meta['title_en']}")
    if meta.get("raw_tags"):
        header_parts.append(f"TAG_HINTS(spelling only): {', '.join(meta['raw_tags'][:20])}")
    if meta.get("video_members_hint"):
        header_parts.append(f"VIDEO_MEMBER_HINTS: {', '.join(meta['video_members_hint'])}")

    lines = [
        f"[ID: {x['id']}] ({format_timestamp(x['start'])}) {x['text']}"
        for x in items
    ]
    return (
        f"=== {' | '.join(header_parts)} ===\n"
        + "\n".join(lines)
        + f"\n=== VIDEO_END: {meta['id']} ==="
    )


def split_items_into_chunks(items, max_chars=CHUNK_CHAR_LIMIT, overlap_lines=CHUNK_OVERLAP_LINES):
    chunks = []
    n = len(items)
    i = 0
    while i < n:
        chunk = []
        chunk_len = 0
        start_i = i
        while i < n:
            x = items[i]
            line_len = len(f"[ID: {x['id']}] ({format_timestamp(x['start'])}) {x['text']}") + 1
            if chunk and (chunk_len + line_len > max_chars):
                break
            chunk.append(x)
            chunk_len += line_len
            i += 1
        chunks.append(chunk)
        if i >= n:
            break
        step_floor = start_i + max(1, len(chunk) // 2)
        i = max(step_floor, i - overlap_lines)
    return chunks


def build_extraction_prompt(batch_text, theme_keys):
    category_lines = []
    for idx, key in enumerate(theme_keys, start=1):
        t_def = THEME_DEFINITIONS[key]
        category_lines.append(
            f'{idx}. "{key}": {t_def["description"]}\n'
            f'   - target_en: {t_def["target_rule"]}'
        )
    categories_block = "\n".join(category_lines)
    category_union = " | ".join(theme_keys)

    return f"""You are building a multilingual T-POP pilgrimage / fan-guide database.
Extract ONLY concrete, worthwhile items for the specified categories from the timestamped transcript logs below, and output ONLY valid JSON in ENGLISH (English hub schema).

[CATEGORIES TO EXTRACT]
{categories_block}

[STRICT RULES]
1. Output language:
   - Always write `target_en`, `location_area`, `summary_en`, `group`, and `members` in clean standard ENGLISH.
   - Put the original local-language proper noun (Thai / Chinese / Japanese / etc.) in `target_native` if clearly present in the text/title; otherwise "".
2. Do NOT extract songs or general member profile/personality episodes:
   - Focus strictly on concrete places, food/drinks, and named fashion/beauty brands or identifiable branded products.
3. Group & members attribution (IMPORTANT):
   - `group`: The main group or solo artist associated with this spot/item (e.g., "PROXIE", "PERSES"). Infer cleanly from TITLE, TAG_HINTS, or transcript. If unknown, use "".
   - `members`: Array of specific member names (in English) who actually visited, wore, ate, or talked about THAT SPECIFIC item in the cited lines (e.g., ["Kim", "Gun"]).
   - `TAG_HINTS` often lists ALL members of the group on every video regardless of who appears in a scene. Treat `TAG_HINTS` ONLY as a spelling reference—do NOT copy all members from `TAG_HINTS` into `members`. If a specific member cannot be confirmed for that item, or it refers to the whole group, output `[]`.
4. Auto-caption typo tolerance:
   - Some transcripts are raw auto-generated captions (especially Thai) with phonetic misspellings of group names, member names, or places. Use TITLE, `TAG_HINTS`, and surrounding context to fix obvious spelling errors, while NEVER inventing places, foods, or facts not supported by the log.
5. Avoid teaser duplicates & noise:
   - Ignore brief opening highlight teasers (~first 2 minutes) if the same spot/food/outfit appears in the main body.
   - Ignore greetings, generic filler, lyrics, or lines where no concrete place, food/drink, or named fashion/beauty brand exists.
   - Return `"spots": []` if nothing qualifies.
6. ID constraints:
   - Copy `video_id` exactly from `VIDEO_START:`.
   - `start_id` and `end_id` must be existing integer IDs from that video (span at most {MAX_DIALOGUE_LINES} lines).

[OUTPUT JSON FORMAT]
{{
  "spots": [
    {{
      "video_id": "EXACT_VIDEO_ID",
      "category": "{category_union}",
      "group": "GROUP_NAME_OR_EMPTY",
      "members": [],
      "location_area": "City, Country (e.g., 'Chiang Mai, Thailand' or '')",
      "target_en": "Concise canonical English name",
      "target_native": "Original-script name if present, else ''",
      "summary_en": "1 concise English sentence describing what happened / why it's notable (15-35 words)",
      "start_id": 3,
      "end_id": 5
    }}
  ]
}}

[TRANSCRIPT LOGS]
{batch_text}
"""


def build_spot_record(raw_ep, meta_map, items_map, allowed_themes, group_rules=None, member_rules=None):
    if not isinstance(raw_ep, dict):
        return None

    vid = str(raw_ep.get("video_id") or "").strip()
    if vid not in meta_map or vid not in items_map:
        return None

    category = str(raw_ep.get("category") or "").strip().lower()
    if category not in allowed_themes:
        return None

    target_en = re.sub(r"\s+", " ", str(raw_ep.get("target_en") or "")).strip()
    summary_en = re.sub(r"\s+", " ", str(raw_ep.get("summary_en") or "")).strip()
    if not target_en or not summary_en:
        return None

    target_key = build_target_key(target_en)
    if not target_key:
        return None

    start_id = raw_ep.get("start_id")
    end_id = raw_ep.get("end_id")
    if (
        not isinstance(start_id, int) or isinstance(start_id, bool)
        or not isinstance(end_id, int) or isinstance(end_id, bool)
    ):
        return None

    items = items_map[vid]
    max_idx = len(items) - 1
    if start_id < 0 or start_id > max_idx:
        return None
    if end_id < start_id:
        end_id = start_id
    if end_id - start_id > MAX_DIALOGUE_LINES - 1:
        end_id = start_id + (MAX_DIALOGUE_LINES - 1)
    if end_id > max_idx:
        end_id = max_idx

    orig_parts = []
    for i in range(start_id, end_id + 1):
        t = items[i]["orig"].strip().strip("「」")
        if t:
            orig_parts.append(f"「{t}」")

    meta = meta_map[vid]
    chosen_start = items[start_id]["start"]
    if group_rules:
        group = resolve_group_str(meta["original_title"], group_rules)
    else:
        group = re.sub(r"\s+", " ", str(raw_ep.get("group") or "")).strip()

    raw_members = raw_ep.get("members", [])
    if member_rules:
        members = resolve_members_list(meta["original_title"], group, raw_members, member_rules)
    else:
        members = clean_str_list(raw_members)
    location_area = re.sub(r"\s+", " ", str(raw_ep.get("location_area") or "")).strip()
    target_native = re.sub(r"\s+", " ", str(raw_ep.get("target_native") or "")).strip()

    return {
        "id": make_spot_id(vid, chosen_start, category, target_key),
        "video_id": vid,
        "source_type": meta["source_type"],
        "published_at": meta["published_at"],
        "original_title": meta["original_title"],
        "category": category,
        "group": group,
        "members": members,
        "location_area": location_area,
        "target_en": target_en,
        "target_key": target_key,
        "target_native": target_native,
        "summary_en": summary_en,
        "i18n": {},
        "timestamp": format_timestamp(chosen_start),
        "start": round(chosen_start, 2),
        "start_id": start_id,
        "end_id": end_id,
        "orig_dialogue": "".join(orig_parts),
    }


def extract_spots_from_text(batch_text, theme_keys):
    prompt = build_extraction_prompt(batch_text, theme_keys)
    raw = call_gemini_with_retry(prompt, response_mime_type="application/json")
    parsed = parse_and_fix_json(raw)
    if not isinstance(parsed, dict):
        return None
    spots = parsed.get("spots")
    if not isinstance(spots, list):
        return None
    return spots


def pack_entries_into_batches(entries, max_chars=PACK_CHAR_LIMIT):
    batches = []
    current = []
    current_len = 0
    for e in entries:
        blen = len(e["block"]) + 2
        if current and current_len + blen > max_chars:
            batches.append(current)
            current = [e]
            current_len = blen
        else:
            current.append(e)
            current_len += blen
    if current:
        batches.append(current)
    return batches


def process_batch_with_fallback(batch_entries, theme_keys, group_rules=None, member_rules=None):
    batch_text = "\n\n".join(e["block"] for e in batch_entries)
    raw_spots = extract_spots_from_text(batch_text, theme_keys)

    if raw_spots is None:
        if len(batch_entries) > 1:
            mid = len(batch_entries) // 2
            print(f"  ⚠️ JSON解析に失敗したため、バッチを {mid}本 / {len(batch_entries) - mid}本 に分割して再試行します...")
            ok_l, sp_l = process_batch_with_fallback(batch_entries[:mid], theme_keys, group_rules, member_rules)
            ok_r, sp_r = process_batch_with_fallback(batch_entries[mid:], theme_keys, group_rules, member_rules)
            return ok_l | ok_r, sp_l + sp_r
        vid = batch_entries[0]["vid"]
        print(f"  ⚠️ [{vid}] の抽出またはJSONパースに失敗しました（次回再試行対象）。")
        return set(), []

    meta_map = {e["vid"]: e["meta"] for e in batch_entries}
    items_map = {e["vid"]: e["items"] for e in batch_entries}
    allowed = set(theme_keys)

    valid = []
    for raw_sp in raw_spots:
        rec = build_spot_record(raw_sp, meta_map, items_map, allowed, group_rules, member_rules)
        if rec:
            valid.append(rec)

    return {e["vid"] for e in batch_entries}, valid


def process_long_video(entry, theme_keys, group_rules=None, member_rules=None):
    vid = entry["vid"]
    meta = entry["meta"]
    items = entry["items"]
    chunks = split_items_into_chunks(items, CHUNK_CHAR_LIMIT, CHUNK_OVERLAP_LINES)
    print(f"\n📚 超長尺動画 [{vid}] ({meta['source_type']}) {meta['original_title']} ({len(entry['block']):,}文字 -> {len(chunks)}チャンク)")

    meta_map = {vid: meta}
    items_map = {vid: items}
    allowed = set(theme_keys)

    valid = []
    all_ok = True

    for idx, chunk_items in enumerate(chunks, start=1):
        print(f"  - チャンク {idx}/{len(chunks)} 解析中 (ID {chunk_items[0]['id']}〜{chunk_items[-1]['id']})...")
        block = build_video_block(meta, chunk_items)
        raw_spots = extract_spots_from_text(block, theme_keys)
        if raw_spots is None:
            print(f"  ⚠️ チャンク {idx}/{len(chunks)} 失敗（動画全体は未走査扱いで再試行可能）。")
            all_ok = False
            continue
        for raw_sp in raw_spots:
            rec = build_spot_record(raw_sp, meta_map, items_map, allowed, group_rules, member_rules)
            if rec:
                valid.append(rec)

    return all_ok, valid


def merge_and_dedupe_spots(existing_spots, new_spots, verbose=True):
    by_vid = defaultdict(list)
    affected_vids = set()
    for sp in existing_spots:
        by_vid[sp.get("video_id")].append(sp)
    for sp in new_spots:
        vid = sp.get("video_id")
        by_vid[vid].append(sp)
        affected_vids.add(vid)

    prev_total = len(existing_spots)
    merged = []
    for vid, sp_list in by_vid.items():
        if vid in affected_vids:
            deduped, _ = dedupe_spots_for_video(sp_list, verbose=verbose)
            merged.extend(deduped)
        else:
            merged.extend(sp_list)

    return merged, len(merged) - prev_total


# ============================================================
# Phase 2: 英語ハブ → 多言語（i18n）一括翻訳
# ============================================================
def build_translation_prompt(items_payload, langs):
    lang_spec = "\n".join(f'- "{code}": {LANG_LABELS.get(code, code)}' for code in langs)
    lang_keys_example = ",\n        ".join(
        f'"{code}": {{"target": "...", "summary": "..."}}' for code in langs
    )
    payload_json = json.dumps(items_payload, ensure_ascii=False, indent=2)

    return f"""You are translating a T-POP pilgrimage / fan-guide database from English into multiple languages.
Translate `target_en` and `summary_en` for each item into ALL requested languages.

[TARGET LANGUAGES]
{lang_spec}

[RULES]
1. Keep group names and member names in their standard English spelling (e.g., PERSES, PROXIE, KRITTIN, Kim) for cross-language search consistency.
2. For well-known cities/venues/dishes, use the natural standard name in each target language (using `target_native` and `location_area` as disambiguation context).
3. Keep `summary` concise, accurate, and faithful to `summary_en`. Do not add facts.
4. Preserve every `id` exactly as provided.
5. Output ONLY valid JSON.

[OUTPUT JSON FORMAT]
{{
  "translations": [
    {{
      "id": "ITEM_ID",
      "i18n": {{
        {lang_keys_example}
      }}
    }}
  ]
}}

[INPUT ITEMS]
{payload_json}
"""


def translate_missing_i18n(index_data, langs, dry_run=False):
    spots = index_data["spots"]
    ensure_unique_spot_ids(spots)
    pending = []
    for sp in spots:
        i18n = sp.get("i18n") if isinstance(sp.get("i18n"), dict) else {}
        sp["i18n"] = i18n
        missing_langs = [
            lc for lc in langs
            if not (
                isinstance(i18n.get(lc), dict)
                and str(i18n[lc].get("target") or "").strip()
                and str(i18n[lc].get("summary") or "").strip()
            )
        ]
        if missing_langs:
            pending.append((sp, missing_langs))

    if not pending:
        print("✨ 未翻訳の i18n 項目はありません。")
        return 0

    batches = [pending[i:i + TRANSLATE_BATCH_SIZE] for i in range(0, len(pending), TRANSLATE_BATCH_SIZE)]
    print(f"🌐 多言語翻訳対象: {len(pending)}件 / 言語: {', '.join(langs)} ({len(batches)}リクエスト)")
    if dry_run:
        return 0

    spot_by_id = {sp["id"]: sp for sp in spots if sp.get("id")}
    updated_count = 0

    for b_idx, batch in enumerate(batches, start=1):
        batch_langs = [lc for lc in langs if any(lc in ml for _, ml in batch)]
        payload = [
            {
                "id": sp["id"],
                "category": sp.get("category", ""),
                "group": sp.get("group", ""),
                "location_area": sp.get("location_area", ""),
                "target_en": sp.get("target_en", ""),
                "target_native": sp.get("target_native", ""),
                "summary_en": sp.get("summary_en", ""),
            }
            for sp, _ in batch
        ]
        print(f"  - 翻訳バッチ {b_idx}/{len(batches)} ({len(batch)}件 / 言語: {', '.join(batch_langs)})...")
        prompt = build_translation_prompt(payload, batch_langs)
        raw = call_gemini_with_retry(prompt, response_mime_type="application/json")
        parsed = parse_and_fix_json(raw)
        if not isinstance(parsed, dict) or not isinstance(parsed.get("translations"), list):
            print(f"  ⚠️ 翻訳バッチ {b_idx} のJSON解析に失敗しました（次回再実行で補完可能）。")
            continue

        batch_updated = 0
        for row in parsed["translations"]:
            if not isinstance(row, dict):
                continue
            sid = str(row.get("id") or "")
            sp = spot_by_id.get(sid)
            tr_map = row.get("i18n")
            if not sp or not isinstance(tr_map, dict):
                continue
            changed = False
            for lc in batch_langs:
                entry = tr_map.get(lc)
                if not isinstance(entry, dict):
                    continue
                t_val = re.sub(r"\s+", " ", str(entry.get("target") or "")).strip()
                s_val = re.sub(r"\s+", " ", str(entry.get("summary") or "")).strip()
                if t_val and s_val:
                    sp["i18n"][lc] = {"target": t_val, "summary": s_val}
                    changed = True
            if changed:
                batch_updated += 1

        updated_count += batch_updated
        save_spot_index(OUTPUT_JSON_PATH, index_data)
        print(f"  ✅ 翻訳保存: {batch_updated}/{len(batch)}件")

    return updated_count


# ============================================================
# --clean（API消費ゼロの整形・重複排除）
# ============================================================
def clean_existing_index(index_data, group_rules=None, member_rules=None):
    stats = {
        "fixed_key": 0,
        "fixed_date": 0,
        "fixed_group": 0,
        "fixed_members": 0,
        "fixed_id": 0,
        "deduped": 0,
    }
    by_vid = defaultdict(list)

    for sp in index_data["spots"]:
        rec = dict(sp)
        old_key = str(rec.get("target_key") or "")
        new_key = build_target_key(rec.get("target_en", ""))
        if new_key and new_key != old_key:
            rec["target_key"] = new_key
            stats["fixed_key"] += 1

        old_date = str(rec.get("published_at") or "")
        new_date = normalize_upload_date(old_date)
        if new_date != old_date:
            rec["published_at"] = new_date
            stats["fixed_date"] += 1

        if not isinstance(rec.get("i18n"), dict):
            rec["i18n"] = {}
        if not isinstance(rec.get("members"), list):
            rec["members"] = []

        if group_rules:
            orig_title = rec.get("original_title", "")
            old_group = str(rec.get("group") or "")
            new_group = resolve_group_str(orig_title, group_rules)
            if new_group != old_group:
                rec["group"] = new_group
                stats["fixed_group"] += 1

            if member_rules:
                old_members = rec.get("members", [])
                new_members = resolve_members_list(orig_title, new_group, old_members, member_rules)
                if new_members != old_members:
                    rec["members"] = new_members
                    stats["fixed_members"] += 1

        by_vid[rec.get("video_id")].append(rec)

    final_spots = []
    for vid, sp_list in by_vid.items():
        deduped, removed = dedupe_spots_for_video(sp_list, verbose=True)
        final_spots.extend(deduped)
        stats["deduped"] += removed

    stats["fixed_id"] = ensure_unique_spot_ids(final_spots)
    index_data["spots"] = final_spots
    return stats


# ============================================================
# CLI・メイン処理
# ============================================================
def parse_args():
    parser = argparse.ArgumentParser(
        description="raw_subs / video_*.json から place/food/fashion の英語ハブ＋多言語JSONを生成します。"
    )
    parser.add_argument(
        "--source",
        choices=["auto", "raw_sub", "video"],
        default="auto",
        help="字幕読み込み元（auto: 両方統合・video優先 / raw_sub: raw_subsのみ / video: transcriptsのみ）",
    )
    parser.add_argument("--themes", nargs="+", help="抽出テーマ限定（place food fashion）")
    parser.add_argument("--rescan", nargs="+", help="指定テーマの既存結果とフラグを消して再抽出")
    parser.add_argument("--video-ids", nargs="+", help="指定した動画IDのみ処理")
    parser.add_argument("--limit", type=int, default=None, help="今回抽出する最大動画本数")
    parser.add_argument("--upgrade-from-raw", action="store_true", help="raw_subで走査済みの動画のうち video_*.json が揃ったものを再抽出して更新")
    parser.add_argument("--skip-translate", action="store_true", help="Phase 1（英語ハブ抽出）のみ実行し、翻訳をスキップ")
    parser.add_argument("--translate-only", action="store_true", help="Phase 2（未翻訳 i18n 翻訳）のみ実行")
    parser.add_argument("--langs", nargs="+", default=TARGET_LANGS, help="翻訳先言語コード（例: ja ko zh-TW id pt th）")
    parser.add_argument("--dry-run", action="store_true", help="APIを呼ばず見積もりのみ表示")
    parser.add_argument("--clean", action="store_true", help="APIを呼ばず既存JSONのキー整形・重複統合のみ実施")
    return parser.parse_args()


def main():
    args = parse_args()
    index_data = load_spot_index(OUTPUT_JSON_PATH)
    group_rules, member_rules = load_member_group_rules(TAGS_JSON_PATH)

    if args.clean:
        before = len(index_data["spots"])
        print(f"🧹 既存データ整形開始: {OUTPUT_JSON_PATH} ({before}件)")
        stats = clean_existing_index(index_data, group_rules, member_rules)
        save_spot_index(OUTPUT_JSON_PATH, index_data)
        after = len(index_data["spots"])
        print(
            f"✅ 完了: {before}件 → {after}件 "
            f"(target_key修正: {stats['fixed_key']} / 日付修正: {stats['fixed_date']} / "
            f"group修正: {stats['fixed_group']} / members修正: {stats['fixed_members']} / "
            f"ID補正: {stats['fixed_id']} / 重複統合: {stats['deduped']})"
        )
        return

    if args.translate_only:
        if not args.dry_run:
            init_api_keys()
        translate_missing_i18n(index_data, args.langs, dry_run=args.dry_run)
        return

    all_defined_themes = set(THEME_DEFINITIONS.keys())
    for name_list, flag in [(args.themes, "--themes"), (args.rescan, "--rescan")]:
        if name_list:
            unknown = [t for t in name_list if t not in all_defined_themes]
            if unknown:
                print(f"❌ {flag} に未定義のテーマが含まれています: {', '.join(unknown)}")
                print(f"   定義済み: {', '.join(sorted(all_defined_themes))}")
                return

    if args.themes:
        target_themes = set(args.themes)
    elif args.rescan:
        target_themes = set(args.rescan)
    else:
        target_themes = set(all_defined_themes)

    if not args.dry_run:
        init_api_keys()

    print(
        f"🚀 聖地・グルメ・ファッション抽出開始 "
        f"(モデル: {MODEL_NAME} / source: {args.source} / テーマ: {', '.join(sorted(target_themes))})"
    )

    catalog = scan_available_files(RAW_SUBS_DIR, TRANSCRIPTS_DIR)
    if not catalog:
        print(f"❌ 対象ファイルが見つかりません: {RAW_SUBS_DIR} / {TRANSCRIPTS_DIR}")
        return

    videos_meta_map = load_videos_meta_map(VIDEOS_JSON_PATH)
    status_map = load_status_map(STATUS_FILE_PATH)
    scanned_map = index_data["scanned"]
    spots_list = index_data["spots"]

    if args.rescan:
        rescan_set = set(args.rescan)
        before_cnt = len(spots_list)
        spots_list = [sp for sp in spots_list if sp.get("category") not in rescan_set]
        index_data["spots"] = spots_list
        for vid in list(scanned_map.keys()):
            remaining = [t for t in scanned_map[vid]["themes"] if t not in rescan_set]
            if remaining:
                scanned_map[vid]["themes"] = remaining
            else:
                del scanned_map[vid]
        print(f"♻️ 再スキャン準備: {', '.join(sorted(rescan_set))} を削除 ({before_cnt - len(spots_list)}件)")
        if not args.dry_run:
            save_spot_index(OUTPUT_JSON_PATH, index_data)

    target_vids = list(args.video_ids) if args.video_ids else list(catalog.keys())

    def get_priority(vid):
        entry = status_map.get(vid)
        if isinstance(entry, dict):
            p = entry.get("priority")
            if isinstance(p, int) and not isinstance(p, bool):
                return p
        return 999999

    target_vids.sort(key=lambda v: (get_priority(v), v))

    single_pass_groups = defaultdict(list)
    long_entries = []
    stats = {
        "skipped_missing_src": 0,
        "skipped_hidden": 0,
        "skipped_done": 0,
        "skipped_empty": 0,
        "skipped_short": 0,
        "src_raw_sub": 0,
        "src_video": 0,
        "upgrade_vids": set(),
    }
    queued_count = 0

    for vid in target_vids:
        paths = catalog.get(vid)
        if not paths:
            stats["skipped_missing_src"] += 1
            continue

        done_info = scanned_map.get(vid, {"source": "", "themes": []})
        done_themes = set(done_info.get("themes", []))
        is_upgrade = (
            args.upgrade_from_raw
            and done_info.get("source") == "raw_sub"
            and "video" in paths
            and args.source in ("auto", "video")
        )

        if is_upgrade:
            missing_themes = sorted(target_themes)
            stats["upgrade_vids"].add(vid)
        else:
            missing_themes = sorted(target_themes - done_themes)
            if not missing_themes:
                stats["skipped_done"] += 1
                continue

        bundle = load_video_bundle(vid, paths, args.source, videos_meta_map, status_map)
        if bundle is None:
            stats["skipped_missing_src"] += 1
            continue
        if bundle["hidden"]:
            stats["skipped_hidden"] += 1
            continue

        items = bundle["items"]
        if not items:
            stats["skipped_empty"] += 1
            continue

        total_chars = sum(len(x["text"]) for x in items)
        if total_chars < MIN_TRANSCRIPT_CHARS:
            stats["skipped_short"] += 1
            if MARK_SHORT_VIDEO_AS_SCANNED and not args.dry_run and not is_upgrade:
                scanned_map[vid] = {
                    "source": bundle["source_type"],
                    "themes": sorted(done_themes | set(missing_themes)),
                }
            continue

        if args.limit is not None and queued_count >= args.limit:
            break

        block = build_video_block(bundle["meta"], items)
        entry = {
            "vid": vid,
            "source_type": bundle["source_type"],
            "meta": bundle["meta"],
            "items": items,
            "block": block,
            "missing": tuple(missing_themes),
            "is_upgrade": is_upgrade,
        }
        if bundle["source_type"] == "raw_sub":
            stats["src_raw_sub"] += 1
        else:
            stats["src_video"] += 1

        if len(block) > SINGLE_PASS_CHAR_LIMIT:
            long_entries.append(entry)
        else:
            single_pass_groups[tuple(missing_themes)].append(entry)
        queued_count += 1

    if stats["skipped_short"] > 0 and MARK_SHORT_VIDEO_AS_SCANNED and not args.dry_run:
        save_spot_index(OUTPUT_JSON_PATH, index_data)

    planned_batches = []
    for missing_tuple, entries in single_pass_groups.items():
        for batch in pack_entries_into_batches(entries, PACK_CHAR_LIMIT):
            planned_batches.append((list(missing_tuple), batch))

    total_long_chunks = sum(
        len(split_items_into_chunks(e["items"], CHUNK_CHAR_LIMIT, CHUNK_OVERLAP_LINES))
        for e in long_entries
    )
    est_requests = len(planned_batches) + total_long_chunks
    est_sec = int(est_requests * API_SLEEP_SECONDS)

    print(
        f"📊 対象集計: API走査予定 {queued_count}本 "
        f"(raw_sub: {stats['src_raw_sub']}本 / video: {stats['src_video']}本 / "
        f"パッキング {len(planned_batches)}バッチ / 超長尺 {len(long_entries)}本・{total_long_chunks}チャンク)"
    )
    if stats["upgrade_vids"]:
        print(f"   うち raw_sub → video 差し替え更新対象: {len(stats['upgrade_vids'])}本")
    print(
        f"   スキップ内訳: 走査済み {stats['skipped_done']}本 / #HIDDEN {stats['skipped_hidden']}本 / "
        f"字幕空 {stats['skipped_empty']}本 / 極短 {stats['skipped_short']}本 / 指定ソースなし {stats['skipped_missing_src']}本"
    )
    print(f"   想定APIリクエスト数（Phase 1抽出）: 約 {est_requests} 回（待機時間のみで約 {est_sec // 60}分{est_sec % 60}秒）")

    if args.dry_run:
        if not args.skip_translate:
            translate_missing_i18n(index_data, args.langs, dry_run=True)
        print("🔍 --dry-run のためAPI通信は行わず終了します。")
        return

    added_total = 0
    done_video_total = 0

    try:
        for b_idx, (theme_keys, batch_entries) in enumerate(planned_batches, start=1):
            vids_preview = ", ".join(f"{e['vid']}({e['source_type'][0]})" for e in batch_entries)
            total_chars = sum(len(e["block"]) for e in batch_entries)
            print(
                f"\n📦 バッチ {b_idx}/{len(planned_batches)} "
                f"({len(batch_entries)}本 / {total_chars:,}文字 / テーマ: {', '.join(theme_keys)})"
            )
            print(f"   動画ID: {vids_preview}")

            succeeded_vids, new_spots = process_batch_with_fallback(
                batch_entries, theme_keys, group_rules, member_rules
            )
            if succeeded_vids:
                upgraded_now = {
                    e["vid"] for e in batch_entries
                    if e["is_upgrade"] and e["vid"] in succeeded_vids
                }
                if upgraded_now:
                    spots_list = [sp for sp in spots_list if sp.get("video_id") not in upgraded_now]

                spots_list, added_net = merge_and_dedupe_spots(spots_list, new_spots, verbose=True)
                index_data["spots"] = spots_list

                src_by_vid = {e["vid"]: e["source_type"] for e in batch_entries}
                for vid in succeeded_vids:
                    if vid in upgraded_now:
                        scanned_map[vid] = {"source": src_by_vid[vid], "themes": sorted(theme_keys)}
                    else:
                        prev = set(scanned_map.get(vid, {}).get("themes", []))
                        scanned_map[vid] = {
                            "source": src_by_vid[vid],
                            "themes": sorted(prev | set(theme_keys)),
                        }

                save_spot_index(OUTPUT_JSON_PATH, index_data)
                done_video_total += len(succeeded_vids)
                added_total += added_net
                print(f"   ✅ 完了: {len(succeeded_vids)}/{len(batch_entries)}本 / 増減 {added_net:+d}件")

        for entry in long_entries:
            theme_keys = list(entry["missing"])
            all_ok, new_spots = process_long_video(
                entry, theme_keys, group_rules, member_rules
            )
            if all_ok and entry["is_upgrade"]:
                spots_list = [sp for sp in spots_list if sp.get("video_id") != entry["vid"]]

            if new_spots or (all_ok and entry["is_upgrade"]):
                spots_list, added_net = merge_and_dedupe_spots(spots_list, new_spots, verbose=True)
                index_data["spots"] = spots_list
            else:
                added_net = 0

            if all_ok:
                if entry["is_upgrade"]:
                    scanned_map[entry["vid"]] = {"source": entry["source_type"], "themes": sorted(theme_keys)}
                else:
                    prev = set(scanned_map.get(entry["vid"], {}).get("themes", []))
                    scanned_map[entry["vid"]] = {
                        "source": entry["source_type"],
                        "themes": sorted(prev | set(theme_keys)),
                    }
                done_video_total += 1

            if all_ok or added_net != 0:
                save_spot_index(OUTPUT_JSON_PATH, index_data)
            added_total += added_net
            status_str = "全チャンク完了" if all_ok else "一部失敗（成功分のみ保存）"
            print(f"   ✅ {status_str}: 増減 {added_net:+d}件")

        print(
            f"\n🎉 Phase 1（英語ハブ抽出）終了: 完了 {done_video_total}本 / "
            f"増減 {added_total:+d}件 / 累計 {len(index_data['spots'])}件"
        )

        if not args.skip_translate:
            print("\n🌐 Phase 2（多言語 i18n 翻訳）を開始します...")
            tr_cnt = translate_missing_i18n(index_data, args.langs, dry_run=False)
            print(f"🎉 Phase 2 終了: 翻訳更新 {tr_cnt}件")

    except RuntimeError as re_err:
        print(f"\n{re_err}")
    except Exception as e:
        print(f"\n❌ 予期せぬエラー: {e}")


if __name__ == "__main__":
    main()