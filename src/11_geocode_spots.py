# 使い方（コマンド例）
# 1) 対象件数と見積もりだけ確認（API消費ゼロ）
#    python 11_geocode_spots.py --dry-run
#
# 2) ハイブリッド実行（Nominatim → 取れなかった分だけ Gemini で仮座標 approx: true）
#    python 11_geocode_spots.py
#
# 3) 件数を絞ってテスト実行
#    python 11_geocode_spots.py --limit 10
#
# 4) Nominatim だけ / Gemini だけ回す
#    python 11_geocode_spots.py --nominatim-only
#    python 11_geocode_spots.py --gemini-only
#
# 5) 既存JSON（10_spot_index.json）にも lat/lng/approx/map_category を書き戻す場合
#    python 11_geocode_spots.py --sync-index
#
#
#
#デフォルト対象は place のみ（food は料理名が中心なので外しています。店名も含めたい場合は --categories place food で実行できます）。
#
#Nominatim でヒットしたものは approx: false、Gemini で補完したものは approx: true を自動付与します。
#
#HTML側（testmap_2.html）からそのまま spot_coords.json を読むことも、--sync-index で 10_spot_index.json に書き戻すこともできます。

import argparse
import json
import os
import re
import time
import urllib.parse
import urllib.request
from dotenv import load_dotenv
from google import genai
from google.genai import types

load_dotenv()

# === パス設定（main/src/ 配置想定） ===
SPOT_INDEX_PATH = "../data/10_spot_index.json"
COORDS_OUTPUT_PATH = "../data/spot_coords.json"

# === Nominatim（OpenStreetMap）設定 ===
NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
NOMINATIM_USER_AGENT = "tpop-pilgrimage-map/1.0 (local geocoding script)"
NOMINATIM_SLEEP_SECONDS = 1.1  # 利用規約: 最低1秒1リクエスト
NOMINATIM_TIMEOUT_SEC = 10

# === Gemini API 設定 ===
MODEL_NAME = "gemini-3.5-flash-lite"
API_SLEEP_SECONDS = 4.0
GEMINI_BATCH_SIZE = 25

# === APIキー管理 ===
API_KEYS = []
current_key_index = 0
exhausted_keys = set()
last_api_call_time = 0.0
last_nominatim_call_time = 0.0


# ============================================================
# JSON 読み書き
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


def save_json_atomic(path, data):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp_path = path + ".tmp"
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp_path, path)


# ============================================================
# APIキー管理・Gemini 呼び出し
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
    b_start = text.find("{")
    b_end = text.rfind("}")
    if b_start != -1 and b_end > b_start:
        sliced = text[b_start:b_end + 1]
        candidates.append(sliced)
        candidates.append(re.sub(r",\s*([}\]])", r"\1", sliced))

    for cand in candidates:
        try:
            return json.loads(cand)
        except json.JSONDecodeError:
            continue
    return None


def call_gemini_with_retry(prompt):
    global last_api_call_time
    max_retries = len(API_KEYS) * 2 + 2
    for attempt in range(max_retries):
        try:
            wait_for_rate_limit()
            client = get_client()
            config = types.GenerateContentConfig(
                temperature=0.1,
                response_mime_type="application/json",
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
# Nominatim ジオコーディング
# ============================================================
def wait_for_nominatim():
    global last_nominatim_call_time
    if last_nominatim_call_time > 0:
        elapsed = time.time() - last_nominatim_call_time
        if elapsed < NOMINATIM_SLEEP_SECONDS:
            time.sleep(NOMINATIM_SLEEP_SECONDS - elapsed)
    last_nominatim_call_time = time.time()


def query_nominatim(query_text):
    if not query_text.strip():
        return None
    wait_for_nominatim()
    params = urllib.parse.urlencode({
        "q": query_text,
        "format": "jsonv2",
        "limit": 1,
        "addressdetails": 1,
    })
    url = f"{NOMINATIM_URL}?{params}"
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": NOMINATIM_USER_AGENT,
            "Accept-Language": "en",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=NOMINATIM_TIMEOUT_SEC) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            if isinstance(data, list) and data:
                return data[0]
    except Exception as e:
        print(f"    ⚠️ Nominatim通信エラー ({query_text}): {e}")
    return None


def classify_nominatim_result(hit, source_category):
    if source_category == "food":
        return "food"
    addresstype = str(hit.get("addresstype") or hit.get("type") or "").lower()
    osm_class = str(hit.get("class") or "").lower()
    if addresstype in {"country", "state", "province", "region", "county", "city", "town", "municipality"}:
        return "area"
    if osm_class == "boundary" and addresstype in {"administrative", "suburb", "district", "quarter"}:
        return "area"
    if addresstype in {"stadium", "arena", "concert_hall", "theatre", "convention_centre", "events_venue"}:
        return "venue"
    return "spot"


def geocode_via_nominatim(item):
    target_en = item["target_en"]
    target_native = item["target_native"]
    area = item["location_area"]

    queries = []
    if area:
        queries.append(f"{target_en}, {area}")
    else:
        queries.append(target_en)
    if target_native and target_native.lower() != target_en.lower():
        if area:
            queries.append(f"{target_native}, {area}")
        else:
            queries.append(target_native)

    for q in queries:
        hit = query_nominatim(q)
        if hit and hit.get("lat") is not None and hit.get("lon") is not None:
            try:
                lat = round(float(hit["lat"]), 6)
                lng = round(float(hit["lon"]), 6)
            except (TypeError, ValueError):
                continue
            return {
                "lat": lat,
                "lng": lng,
                "approx": False,
                "source": "nominatim",
                "category": classify_nominatim_result(hit, item["category"]),
                "query": q,
                "display_name": str(hit.get("display_name") or ""),
            }
    return None


# ============================================================
# Gemini 仮座標フォールバック
# ============================================================
def is_valid_lat_lng(lat, lng):
    try:
        la = float(lat)
        ln = float(lng)
        return -90.0 <= la <= 90.0 and -180.0 <= ln <= 180.0
    except (TypeError, ValueError):
        return False


def build_gemini_prompt(batch_items):
    payload_json = json.dumps(batch_items, ensure_ascii=False, indent=2)
    return f"""You are estimating approximate map coordinates (latitude/longitude) and map marker category for a T-POP pilgrimage map.
For each item in the input list, return your best-effort coordinates and category.

[CATEGORY OPTIONS]
- "area": Broad regions, countries, provinces, cities, or districts (e.g., "Chiang Mai", "South Korea", "Bangkok").
- "venue": Concert halls, arenas, stadiums, convention centers, theaters, or event venues.
- "food": Restaurants, cafes, street-food stalls, markets, or dessert shops.
- "spot": Specific landmarks, malls, piers, temples, parks, studios, streets, or other visitable spots.

[RULES]
1. Preserve `target_key` exactly as provided.
2. If you can reasonably identify the place (or its city/area center), return numeric `lat` and `lng` (5-6 decimal places).
3. If the item is completely unlocatable (e.g., a generic dish name with no venue or city), return `lat: null, lng: null`.
4. Output ONLY valid JSON.

[OUTPUT JSON FORMAT]
{{
  "results": [
    {{
      "target_key": "EXACT_TARGET_KEY",
      "lat": 13.7462,
      "lng": 100.5347,
      "category": "area | venue | food | spot"
    }}
  ]
}}

[INPUT ITEMS]
{payload_json}
"""


def geocode_via_gemini(items, coords_map, dry_run=False):
    batches = [items[i:i + GEMINI_BATCH_SIZE] for i in range(0, len(items), GEMINI_BATCH_SIZE)]
    print(f"🤖 Gemini 仮座標フォールバック対象: {len(items)}件 ({len(batches)}バッチ)")
    if dry_run or not items:
        return 0, 0

    added = 0
    unresolved = 0
    valid_cats = {"area", "venue", "food", "spot"}

    for b_idx, batch in enumerate(batches, start=1):
        payload = [
            {
                "target_key": it["target_key"],
                "target_en": it["target_en"],
                "target_native": it["target_native"],
                "location_area": it["location_area"],
                "source_category": it["category"],
            }
            for it in batch
        ]
        print(f"  - Gemini バッチ {b_idx}/{len(batches)} ({len(batch)}件)...")
        raw = call_gemini_with_retry(build_gemini_prompt(payload))
        parsed = parse_and_fix_json(raw)
        if not isinstance(parsed, dict) or not isinstance(parsed.get("results"), list):
            print(f"  ⚠️ バッチ {b_idx} のJSON解析に失敗しました（次回再実行で補完可能）。")
            continue

        batch_ok = 0
        for row in parsed["results"]:
            if not isinstance(row, dict):
                continue
            key = str(row.get("target_key") or "").strip()
            if not key or key in coords_map:
                continue
            lat = row.get("lat")
            lng = row.get("lng")
            cat = str(row.get("category") or "spot").strip().lower()
            if cat not in valid_cats:
                cat = "spot"
            if lat is not None and lng is not None and is_valid_lat_lng(lat, lng):
                coords_map[key] = {
                    "lat": round(float(lat), 6),
                    "lng": round(float(lng), 6),
                    "approx": True,
                    "source": "gemini",
                    "category": cat,
                }
                batch_ok += 1
                added += 1
            else:
                unresolved += 1

        save_json_atomic(COORDS_OUTPUT_PATH, coords_map)
        print(f"  ✅ 保存完了: {batch_ok}/{len(batch)}件（仮座標 approx: true）")

    return added, unresolved


# ============================================================
# target_key 収集・書き戻し
# ============================================================
def collect_unique_targets(index_data, allowed_categories):
    targets = {}
    for sp in index_data.get("spots", []):
        cat = str(sp.get("category") or "").strip().lower()
        if cat not in allowed_categories:
            continue
        key = str(sp.get("target_key") or "").strip()
        target_en = str(sp.get("target_en") or "").strip()
        if not key or not target_en:
            continue
        if key not in targets:
            targets[key] = {
                "target_key": key,
                "target_en": target_en,
                "target_native": str(sp.get("target_native") or "").strip(),
                "location_area": str(sp.get("location_area") or "").strip(),
                "category": cat,
            }
        else:
            # 空欄があれば他レコードから補完
            if not targets[key]["target_native"] and sp.get("target_native"):
                targets[key]["target_native"] = str(sp["target_native"]).strip()
            if not targets[key]["location_area"] and sp.get("location_area"):
                targets[key]["location_area"] = str(sp["location_area"]).strip()
    return sorted(targets.values(), key=lambda x: x["target_key"])


def sync_coords_to_index(index_data, coords_map):
    updated = 0
    for sp in index_data.get("spots", []):
        key = str(sp.get("target_key") or "").strip()
        c = coords_map.get(key)
        if not isinstance(c, dict):
            continue
        if c.get("lat") is not None and c.get("lng") is not None:
            sp["lat"] = c["lat"]
            sp["lng"] = c["lng"]
            sp["approx"] = bool(c.get("approx", True))
            if c.get("category"):
                sp["map_category"] = c["category"]
            updated += 1
    return updated


# ============================================================
# メイン
# ============================================================
def parse_args():
    parser = argparse.ArgumentParser(
        description="10_spot_index.json の未設定スポットに Nominatim → Gemini で座標を自動入力します。"
    )
    parser.add_argument(
        "--categories",
        nargs="+",
        default=["place"],
        help="対象カテゴリ（デフォルト: place。食べ物店も含めるなら place food）",
    )
    parser.add_argument("--limit", type=int, default=None, help="今回処理する最大ユニーク件数")
    parser.add_argument("--nominatim-only", action="store_true", help="Nominatim のみ実行")
    parser.add_argument("--gemini-only", action="store_true", help="Gemini のみ実行")
    parser.add_argument("--dry-run", action="store_true", help="APIを呼ばず対象件数のみ表示")
    parser.add_argument(
        "--sync-index",
        action="store_true",
        help="spot_coords.json の座標を 10_spot_index.json にも書き戻す",
    )
    return parser.parse_args()


def main():
    args = parse_args()
    index_data = load_json(SPOT_INDEX_PATH, {})
    if not index_data.get("spots"):
        print(f"❌ データが見つかりません: {SPOT_INDEX_PATH}")
        return

    coords_map = load_json(COORDS_OUTPUT_PATH, {})
    if not isinstance(coords_map, dict):
        coords_map = {}

    if args.sync_index and args.dry_run:
        hit_cnt = sum(1 for sp in index_data["spots"] if sp.get("target_key") in coords_map)
        print(f"🔍 --sync-index 予定: {hit_cnt}件（dry-run）")
        return

    allowed_cats = {c.lower() for c in args.categories}
    all_targets = collect_unique_targets(index_data, allowed_cats)
    pending = [t for t in all_targets if t["target_key"] not in coords_map]

    if args.limit is not None:
        pending = pending[:args.limit]

    print(
        f"📍 座標取得対象: 未設定 {len(pending)}件 "
        f"(全ユニーク {len(all_targets)}件 / 取得済み {len(coords_map)}件 / カテゴリ: {', '.join(sorted(allowed_cats))})"
    )

    if args.dry_run:
        print("🔍 --dry-run のため通信せず終了します。")
        return

    nom_added = 0
    gem_added = 0
    gem_unresolved = 0
    remaining_for_gemini = []

    # 1. Nominatim
    if not args.gemini_only and pending:
        print(f"\n🗺️ Step 1: Nominatim API で検索開始 ({len(pending)}件)...")
        for idx, item in enumerate(pending, start=1):
            res = geocode_via_nominatim(item)
            if res:
                coords_map[item["target_key"]] = res
                nom_added += 1
                print(
                    f"  [{idx}/{len(pending)}] ✅ {item['target_en']} "
                    f"-> ({res['lat']}, {res['lng']}) [{res['category']}]"
                )
                save_json_atomic(COORDS_OUTPUT_PATH, coords_map)
            else:
                remaining_for_gemini.append(item)
                print(f"  [{idx}/{len(pending)}] ⬜ 未ヒット: {item['target_en']}")
    else:
        remaining_for_gemini = list(pending)

    # 2. Gemini フォールバック
    if not args.nominatim_only and remaining_for_gemini:
        print("\n✨ Step 2: Nominatim 未ヒット分を Gemini で仮座標補完...")
        try:
            init_api_keys()
            gem_added, gem_unresolved = geocode_via_gemini(remaining_for_gemini, coords_map)
        except Exception as e:
            print(f"❌ Gemini 処理中に停止しました: {e}")

    print(
        f"\n🎉 完了: Nominatim {nom_added}件 / Gemini仮座標 {gem_added}件 / "
        f"特定不可 {gem_unresolved}件 / 保存先: {COORDS_OUTPUT_PATH}"
    )

    if args.sync_index:
        synced = sync_coords_to_index(index_data, coords_map)
        save_json_atomic(SPOT_INDEX_PATH, index_data)
        print(f"🔄 {SPOT_INDEX_PATH} へ座標を書き戻しました: {synced}件")


if __name__ == "__main__":
    main()