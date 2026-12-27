import json
import shutil
from pathlib import Path

PIPELINE_PATH = Path("pipeline_status.json")
VIDEOS_PATH = Path("data/videos.json")
BACKUP_PATH = Path("pipeline_status.json.bak")

# 追加時のデフォルト設定
# ※ 翻訳済み扱いでスキップしたい場合は "completed"、これから処理したい場合は "pending" に変更
DEFAULT_GENERATE = "completed"
DEFAULT_PRIORITY = 3  # 2 = 指定なし

pipeline = json.loads(PIPELINE_PATH.read_text(encoding="utf-8"))
vraw = json.loads(VIDEOS_PATH.read_text(encoding="utf-8"))

# data/videos.json の構造を自動判別して {id: item} の辞書にする
if isinstance(vraw, dict) and not isinstance(vraw.get("videos"), list):
    videos_map = vraw
else:
    items = vraw.get("videos", []) if isinstance(vraw, dict) else vraw
    videos_map = {}
    for x in items:
        if isinstance(x, str):
            videos_map[x] = {}
        elif isinstance(x, dict):
            vid = x.get("id") or x.get("video_id") or x.get("videoId")
            if vid:
                videos_map[vid] = x

missing = sorted(vid for vid in videos_map.keys() if vid not in pipeline)
print(f"追加対象: {len(missing)} 件")

if missing:
    shutil.copy2(PIPELINE_PATH, BACKUP_PATH)
    for vid in missing:
        item = videos_map[vid] if isinstance(videos_map[vid], dict) else {}
        raw_title = item.get("title", {})

        # title が辞書ならそのままコピー、文字列なら {"ja": ...} に入れる
        if isinstance(raw_title, dict):
            title_obj = dict(raw_title)
        elif isinstance(raw_title, str) and raw_title:
            title_obj = {"ja": raw_title}
        else:
            title_obj = {}

        pipeline[vid] = {
            "title": title_obj,
            "priority": item.get("priority", DEFAULT_PRIORITY),
            "status": {
                "ja": {"generate": DEFAULT_GENERATE, "mode": "lite","last_processed_chunk": 1,"total_chunks": 1}
            }
        }

    PIPELINE_PATH.write_text(
        json.dumps(pipeline, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"完了: {len(pipeline)} 件になりました（バックアップ: {BACKUP_PATH}）")
else:
    print("追加対象はありませんでした。")