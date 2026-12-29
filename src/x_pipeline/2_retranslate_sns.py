import json
import os
import sys
from dotenv import load_dotenv
from google import genai

# 1_main.py と同じフォルダに置いて実行する想定
from importlib import import_module
main_mod = import_module("1_main")

load_dotenv(dotenv_path=os.path.join(main_mod.BASE_DIR, ".env"))

def retranslate_file(json_path: str):
    if not os.path.exists(json_path):
        print(f"❌ ファイルが見つかりません: {json_path}")
        return

    with open(json_path, "r", encoding="utf-8") as f:
        data = json.load(f)

    key_mgr = main_mod.KeyManager()
    client = key_mgr.get_client()

    # 1) 修正済み speaker を元に日本語訳（ja）を再生成
    items = [
        {
            "id": item.get("id"),
            "speaker": item.get("speaker", ""),
            "text": item.get("text", ""),
        }
        for item in data.get("transcript", [])
    ]

    rules = main_mod.TRANSLATION_RULES.replace("{target_tone}", main_mod.CONFIG["target_tone"]) \
                                      .replace("{extra_prompt}", "") \
                                      .replace("{off_screen_instruction}", "")

    ja_prompt = f"""以下のタイ語字幕リストについて、指定された【speaker（発言者）】のキャラクター・口調ルールを厳守して、自然な日本語訳（ja）に再翻訳してください。
入力の id と順番は変更せず、必ず以下のJSON配列のみで出力してください。

{rules}

【入力データ】
{json.dumps(items, ensure_ascii=False, indent=2)}

【出力JSONフォーマット】
[
  {{ "id": 1, "ja": "修正後の日本語訳" }}
]
"""

    model_name = main_mod.CONFIG["AVAILABLE_MODELS"][0]
    print(f"🇯🇵 日本語訳を話者に合わせて再翻訳中... (model: {model_name})")
    res = client.models.generate_content(
        model=model_name,
        contents=[ja_prompt],
        config={"response_mime_type": "application/json"}
    )
    ja_list = json.loads(res.text.strip())
    ja_map = {row["id"]: row["ja"] for row in ja_list if "id" in row and "ja" in row}

    for item in data.get("transcript", []):
        if item.get("id") in ja_map:
            item.setdefault("translations", {})["ja"] = ja_map[item["id"]]

    # 2) 多言語 (en, ko, zh-TW, id, pt) も更新
    print("🌐 多言語翻訳を更新中...")
    full_data = main_mod.translate_text_fields_with_gemini(
        key_mgr=key_mgr,
        data=data,
        target_langs=["en", "ko", "zh-TW", "zh-CN", "id", "vi", "pt", "es"]
    )

    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(full_data, f, ensure_ascii=False, indent=2)

    print(f"✅ 再翻訳・保存完了: {json_path}")

if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("使い方: python retranslate_sns.py ../../data/tiktok_posts/tiktok_7696477135581482248.json")
        sys.exit(1)
    retranslate_file(sys.argv[1])