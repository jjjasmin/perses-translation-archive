# 使い方（コマンド例）
# 1) 対象件数だけ確認（通信なし）
#    python 11_resolve_maps_urls.py --dry-run
#
# 2) maps_url があり、lat / lng が未設定のものだけ解決して保存
#    python 11_resolve_maps_urls.py
#
# 3) 件数を絞ってテスト実行
#    python 11_resolve_maps_urls.py --limit 5
#
# 4) すでに lat / lng が入っているものも含めて maps_url から再取得
#    python 11_resolve_maps_urls.py --overwrite
#
# 5) 既存JSON（10_spot_index.json）にも lat/lng/approx/map_category を書き戻す場合
#    python 11_resolve_maps_urls.py --sync-index

import argparse
import html
import json
import os
import re
import time
import urllib.parse
import urllib.request

# === パス設定（main/src/ 配置想定） ===
COORDS_PATH = "../data/place_coords.json"
SPOT_INDEX_PATH = "../data/10_spot_index.json"

# === 通信設定 ===
REQUEST_SLEEP_SECONDS = 1.0
REQUEST_TIMEOUT_SEC = 15
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/124.0.0.0 Safari/537.36"
)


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


def has_valid_coords(entry):
    if not isinstance(entry, dict):
        return False
    lat = entry.get("lat")
    lng = entry.get("lng")
    if lat is None or lng is None:
        return False
    try:
        la = float(lat)
        ln = float(lng)
        return -90.0 <= la <= 90.0 and -180.0 <= ln <= 180.0
    except (TypeError, ValueError):
        return False


def is_valid_lat_lng(lat, lng):
    try:
        la = float(lat)
        ln = float(lng)
        return -90.0 <= la <= 90.0 and -180.0 <= ln <= 180.0
    except (TypeError, ValueError):
        return False


# ============================================================
# URL 展開・座標抽出
# ============================================================
def extract_coords_from_text(text):
    """
    GoogleマップURLやHTMLから (lat, lng) を抽出する。
    ピンの実座標 (!3d...!4d...) を画面中心 (@lat,lng) より優先する。
    """
    if not text:
        return None

    decoded = urllib.parse.unquote(html.unescape(text))

    # 1. Googleマップのピン実座標（最優先）
    patterns = [
        r"!3d(-?\d{1,3}\.\d+)!4d(-?\d{1,3}\.\d+)",
        r"[?&](?:q|ll|center|query)=(-?\d{1,3}\.\d+)[,\s]+(-?\d{1,3}\.\d+)",
        r"/search/(-?\d{1,3}\.\d+)[,\s]+(-?\d{1,3}\.\d+)",
        r"@(-?\d{1,3}\.\d+),(-?\d{1,3}\.\d+)",
    ]

    for pat in patterns:
        m = re.search(pat, decoded)
        if m:
            lat, lng = m.group(1), m.group(2)
            if is_valid_lat_lng(lat, lng):
                return round(float(lat), 6), round(float(lng), 6)

    return None


def resolve_maps_url(url):
    """
    短縮URLにアクセスし、リダイレクト先URL（および必要なら本文）から座標を取得する。
    戻り値: (lat, lng, final_url) または (None, None, final_url)
    """
    # すでにURL文字列内に座標が入っている場合は通信せず抽出
    direct = extract_coords_from_text(url)
    if direct:
        return direct[0], direct[1], url

    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept-Language": "en-US,en;q=0.9,ja;q=0.8",
        },
    )

    try:
        with urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT_SEC) as resp:
            final_url = resp.geturl()

            # まず最終リダイレクトURLから抽出
            coords = extract_coords_from_text(final_url)
            if coords:
                return coords[0], coords[1], final_url

            # URLに含まれない場合はレスポンスHTMLの先頭側だけ確認
            raw_body = resp.read(200_000).decode("utf-8", errors="ignore")
            coords = extract_coords_from_text(raw_body)
            if coords:
                return coords[0], coords[1], final_url

            return None, None, final_url
    except Exception as e:
        print(f"    ⚠️ URL展開エラー ({url}): {e}")
        return None, None, ""


# ============================================================
# 10_spot_index.json 書き戻し（オプション）
# ============================================================
def sync_coords_to_index(index_data, coords_map):
    updated = 0
    for sp in index_data.get("spots", []):
        key = str(sp.get("target_key") or "").strip()
        c = coords_map.get(key)
        if not has_valid_coords(c):
            continue
        sp["lat"] = c["lat"]
        sp["lng"] = c["lng"]
        sp["approx"] = bool(c.get("approx", False))
        if c.get("category"):
            sp["map_category"] = c["category"]
        updated += 1
    return updated


# ============================================================
# メイン
# ============================================================
def parse_args():
    parser = argparse.ArgumentParser(
        description="place_coords.json の maps_url を展開して lat/lng を自動入力します。"
    )
    parser.add_argument(
        "--dry-run", action="store_true", help="通信せず対象件数のみ表示"
    )
    parser.add_argument(
        "--limit", type=int, default=None, help="今回処理する最大件数"
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="すでに lat/lng があるエントリも maps_url から再取得して上書き",
    )
    parser.add_argument(
        "--sync-index",
        action="store_true",
        help="place_coords.json の座標を 10_spot_index.json にも書き戻す",
    )
    return parser.parse_args()


def main():
    args = parse_args()

    coords_map = load_json(COORDS_PATH, {})
    if not isinstance(coords_map, dict) or not coords_map:
        print(f"❌ データが見つからないか空です: {COORDS_PATH}")
        return

    targets = []
    for key, entry in coords_map.items():
        if not isinstance(entry, dict):
            continue
        maps_url = str(entry.get("maps_url") or "").strip()
        if not maps_url:
            continue
        if not args.overwrite and has_valid_coords(entry):
            continue
        targets.append((key, maps_url))

    if args.limit is not None:
        targets = targets[: args.limit]

    print(
        f"🔗 URL展開対象: {len(targets)}件 "
        f"(全エントリ {len(coords_map)}件 / 対象ファイル: {COORDS_PATH})"
    )

    if args.dry_run:
        for key, url in targets:
            print(f"  - {key}: {url}")
        print("🔍 --dry-run のため通信せず終了します。")
        return

    if not targets:
        print("✅ 処理対象はありませんでした。")
    else:
        ok_count = 0
        fail_count = 0

        for idx, (key, url) in enumerate(targets, start=1):
            print(f"  [{idx}/{len(targets)}] {key} -> 展開中...")
            lat, lng, final_url = resolve_maps_url(url)

            if lat is not None and lng is not None:
                coords_map[key]["lat"] = lat
                coords_map[key]["lng"] = lng
                coords_map[key]["approx"] = False
                save_json_atomic(COORDS_PATH, coords_map)
                ok_count += 1
                print(f"    ✅ ({lat}, {lng}) に更新しました")
            else:
                fail_count += 1
                short_final = (final_url[:90] + "...") if len(final_url) > 90 else final_url
                print(f"    ⬜ 座標抽出できず (最終URL: {short_final or 'なし'})")

            if idx < len(targets):
                time.sleep(REQUEST_SLEEP_SECONDS)

        print(f"\n🎉 完了: 成功 {ok_count}件 / 失敗 {fail_count}件 / 保存先: {COORDS_PATH}")

    if args.sync_index:
        index_data = load_json(SPOT_INDEX_PATH, {})
        if not index_data.get("spots"):
            print(f"⚠️ {SPOT_INDEX_PATH} が見つからないため書き戻しをスキップしました。")
            return
        synced = sync_coords_to_index(index_data, coords_map)
        save_json_atomic(SPOT_INDEX_PATH, index_data)
        print(f"🔄 {SPOT_INDEX_PATH} へ座標を書き戻しました: {synced}件")


if __name__ == "__main__":
    main()