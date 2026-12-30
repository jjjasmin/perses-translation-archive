import json
import os
import sys

SEC_PER_LINE = 8  # 1行あたりの仮の秒数（必要に応じて変更）

def fill_transcript(json_path: str, txt_path: str):
    with open(json_path, "r", encoding="utf-8") as f:
        data = json.load(f)

    with open(txt_path, "r", encoding="utf-8") as f:
        # 空行を除外して1行ずつ取得
        lines = [line.strip() for line in f if line.strip()]

    transcript = []
    for i, text in enumerate(lines, start=1):
        start_sec = (i - 1) * SEC_PER_LINE
        end_sec = i * SEC_PER_LINE
        transcript.append({
            "id": i,
            "start": start_sec,
            "end": end_sec,
            "text": text
        })

    data["transcript"] = transcript

    # 先頭の「_」を外して本採用ファイル名で保存
    dir_name = os.path.dirname(json_path)
    base_name = os.path.basename(json_path).lstrip("_")
    out_path = os.path.join(dir_name, base_name)

    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

    print(f"✅ 作成完了: {out_path} ({len(transcript)}行)")

if __name__ == "__main__":
    if len(sys.argv) < 3:
        print("使い方: python fill_transcript.py <_temp_source_xxx.json> <原文.txt>")
        sys.exit(1)
    fill_transcript(sys.argv[1], sys.argv[2])