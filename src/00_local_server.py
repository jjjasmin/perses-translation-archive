import json
import os
import re
import shutil
import time
from pathlib import Path
from typing import List

import uvicorn
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from watchdog.events import FileSystemEventHandler
from watchdog.observers import Observer

# ==========================================
# 設定情報
# ==========================================
# サーバーファイル（00_local_server.py）から見たルートディレクトリを正確に取得
BASE_DIR = Path(__file__).resolve().parent.parent

DATA_DIR = BASE_DIR / "data"                        # main/data
TEMP_DIR = BASE_DIR / "data" / "temp"               # main/data/temp
TRANSCRIPTS_DIR = BASE_DIR / "data" / "transcripts" # main/data/transcripts
RAW_SUBS_DIR = BASE_DIR / "data" / "raw_subs"       # main/data/raw_subs
PIPELINE_STATUS_FILE = BASE_DIR / "pipeline_status.json"  # main/pipeline_status.json

# お使いの環境の「ダウンロード」フォルダパス
DOWNLOADS_DIR = Path.home() / "Downloads"

# ディレクトリの事前作成
DATA_DIR.mkdir(parents=True, exist_ok=True)
TEMP_DIR.mkdir(parents=True, exist_ok=True)
TRANSCRIPTS_DIR.mkdir(parents=True, exist_ok=True)
RAW_SUBS_DIR.mkdir(parents=True, exist_ok=True)

# ==========================================
# 1. 動画IDの抽出ユーティリティ
# ==========================================
def extract_video_id(url: str) -> str | None:
    """YouTubeのURLから11桁の動画IDを取得"""
    patterns = [
        r"(?:v=|\/shorts\/|\/embed\/|\/youtu\.be\/)([a-zA-Z0-9_-]{11})",
    ]
    for pattern in patterns:
        match = re.search(pattern, url)
        if match:
            return match.group(1)
    return None

# ==========================================
# 2. pipeline_status.json 管理クラス
# ==========================================
class PipelineStatusManager:
    def __init__(self, filepath: Path):
        self.filepath = filepath
        self._load()

    def _load(self):
        if self.filepath.exists():
            with open(self.filepath, "r", encoding="utf-8") as f:
                try:
                    self.data = json.load(f)
                except json.JSONDecodeError:
                    self.data = {}
        else:
            self.data = {}
            self._save()

    def _save(self):
        with open(self.filepath, "w", encoding="utf-8") as f:
            json.dump(self.data, f, ensure_ascii=False, indent=2)

    def mark_completed(self, url_or_id: str):
        video_id = extract_video_id(url_or_id) or url_or_id
        self._load()

        if video_id in self.data:
            if isinstance(self.data[video_id], dict):
                self.data[video_id]["pipeline_status"] = "collected"
            self._save()

status_mgr = PipelineStatusManager(PIPELINE_STATUS_FILE)

# ==========================================
# 3. ファイル自動移動処理 (Watchdog & 既存一括移動)
# ==========================================
def move_file(src_path: Path, target_dir: Path, dest_name: str | None = None):
    """ファイルを指定のフォルダへ移動（同名ファイルが存在する場合は上書き）"""
    if not src_path.exists():
        return
    
    # 書き込み完了待ち（ダウンロード直後のファイルロック対策）
    time.sleep(1)
    
    dest_path = target_dir / (dest_name or src_path.name)
    try:
        # 同名ファイルがある場合の上書きに対応
        if dest_path.exists():
            dest_path.unlink()
        shutil.move(str(src_path), str(dest_path))
        print(f"📦 [Watchdog] 移動完了: {src_path.name} -> {dest_path}")
    except Exception as e:
        print(f"❌ [Watchdog] 移動失敗 ({src_path.name}): {e}")

def process_file_by_name(path: Path):
    """ファイル名パターンに応じて移動先を分岐"""
    if path.name.startswith("temp_source_") and path.name.endswith(".json"):
        move_file(path, TEMP_DIR)
    elif path.name.startswith("raw_sub_") and path.name.endswith(".json"):
        move_file(path, RAW_SUBS_DIR)
    elif path.name.startswith("video_") and path.name.endswith(".json"):
        move_file(path, TRANSCRIPTS_DIR)
    elif re.fullmatch(r"place_coords(?: \(\d+\))?\.json", path.name):
        move_file(path, DATA_DIR, dest_name="place_coords.json")

def process_existing_downloads():
    """起動時にDownloadsフォルダに残っている該当ファイルを一括移動"""
    print(f"🧹 [Watchdog] Downloads 内の既存ファイルをチェック中: {DOWNLOADS_DIR}")
    for file_path in DOWNLOADS_DIR.glob("temp_source_*.json"):
        move_file(file_path, TEMP_DIR)
    for file_path in DOWNLOADS_DIR.glob("raw_sub_*.json"):
        move_file(file_path, RAW_SUBS_DIR)
    for file_path in DOWNLOADS_DIR.glob("video_*.json"):
        move_file(file_path, TRANSCRIPTS_DIR)
    for file_path in sorted(DOWNLOADS_DIR.glob("place_coords*.json"), key=lambda p: p.stat().st_mtime):
        if re.fullmatch(r"place_coords(?: \(\d+\))?\.json", file_path.name):
            move_file(file_path, DATA_DIR, dest_name="place_coords.json")

class JsonDownloadHandler(FileSystemEventHandler):
    def on_created(self, event):
        if not event.is_directory:
            process_file_by_name(Path(event.src_path))

    def on_moved(self, event):
        # ブラウザが .crdownload から .json にリネーム（完了）した瞬間を検知
        if not event.is_directory:
            process_file_by_name(Path(event.dest_path))

def start_folder_watchdog():
    # 1. 起動時にまず既存ファイルを処理
    process_existing_downloads()

    # 2. 監視を開始
    event_handler = JsonDownloadHandler()
    observer = Observer()
    observer.schedule(event_handler, str(DOWNLOADS_DIR), recursive=False)
    observer.start()
    print(f"👀 [Watchdog] 監視開始: {DOWNLOADS_DIR}")
    return observer

# ==========================================
# 4. FastAPI サーバー & リクエストモデル
# ==========================================
app = FastAPI(title="YouTube Processing Pipeline API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

class CompleteRequest(BaseModel):
    url: str

@app.post("/collect-urls")
async def collect_urls(request: Request):
    try:
        data = await request.json()
        urls = data.get("urls", [])
        mode = data.get("mode", "auto")  # "auto" or "raw"
    except Exception:
        return {"unprocessed_urls": []}

    existing_ids = set()
    if mode == "raw":
        # raw_subs に既にある動画IDを除外対象にする
        for fp in RAW_SUBS_DIR.glob("raw_sub_*.json"):
            vid = fp.stem.replace("raw_sub_", "")
            if vid:
                existing_ids.add(vid)
    else:
        # 従来どおり pipeline_status.json で重複除外
        if PIPELINE_STATUS_FILE.exists():
            with open(PIPELINE_STATUS_FILE, "r", encoding="utf-8") as f:
                try:
                    status_data = json.load(f)
                    existing_ids = set(status_data.keys())
                except json.JSONDecodeError:
                    existing_ids = set()

    unprocessed_urls = []
    for url in urls:
        video_id = extract_video_id(url)
        if video_id and video_id not in existing_ids:
            unprocessed_urls.append(url)

    print(f"✅ [API:{mode}] 重複チェック完了: 受信 {len(urls)} 件 -> 未処理 {len(unprocessed_urls)} 件")
    return {"unprocessed_urls": unprocessed_urls}

@app.post("/mark-completed")
def mark_completed(req: CompleteRequest):
    status_mgr.mark_completed(req.url)
    print(f"✅ [API] 収集完了: {req.url}")
    return {"status": "success"}

if __name__ == "__main__":
    observer = start_folder_watchdog()
    try:
        uvicorn.run(app, host="127.0.0.1", port=8080, log_level="info")
    finally:
        observer.stop()
        observer.join()