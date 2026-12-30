import os
import json
import time
import re
from datetime import datetime, timedelta  # ★ 追加
from google import genai
from google.genai import types
from dotenv import load_dotenv

# .envの読み込み
load_dotenv()

# === 設定 ===
VIDEOS_JSON_PATH = '../data/videos.json'
STATUS_FILE_PATH = '../pipeline_status.json'

MODEL_NAME = "gemini-3.5-flash-lite"
#MODEL_NAME = "gemini-3.1-flash-lite"
TARGET_LANGS = ["ja", "en", "ko", "zh-TW", "zh-CN", "id", "vi", "pt", "es"]

# 空リスト [] なら全9言語を翻訳。言語を指定すると、その言語だけ翻訳して既存の title に追記（上書き防止）
ONLY_LANGS = []
#ONLY_LANGS = ["zh-CN", "vi", "es"]

BATCH_SIZE = 5

# === 再翻訳コントロール設定 ===
FORCE_REGENERATE = False     # True: 全件強制再翻訳
FORCE_LATEST_COUNT = 0       # 最新〇件を強制再翻訳（0で無効）
FORCE_YESTERDAY = True       # published_at が昨日の動画を強制再翻訳


# === 曲名・番組名の統一対応表 ===
# 形式:
# {
#     "keywords": [原題に含まれる検索キーワード（大文字小文字区別なし）],
#     "ja": "日本語タイトル用の統一表記（備考を除く全部）",
#     "other": "日本語以外（en, ko, zh-TW, id, pt）用の統一表記（英語＋タイ語アルファベット表記）"
# }
# ※新しい曲や番組を追加したい場合は、このリストに同じ形式で追記してください。
SONG_AND_SHOW_RULES = [
    {
        "keywords": ["MY TIME"],
        "ja": "MY TIME",
        "other": "MY TIME",
    },
    {
        "keywords": ["TOUCHDOWN", "ใกล้ดาว"],
        "ja": "TOUCHDOWN (クライ・ダーウ) | 星の近く",
        "other": "TOUCHDOWN (klai dao) ",
    },
    {
        "keywords": ["Catch the Night"],
        "ja": "Catch the Night",
        "other": "Catch the Night",
    },
    {
        "keywords": ["Cuteless", "น่ารักน้อยลงหน่อย"],
        "ja": "Cuteless (ナーラック・ノーイ・ロン・ノイ) | 可愛いすぎて困る",
        "other": "Cuteless (naarak noi long noi)",
    },
    {
        "keywords": ["Beautiful"],
        "ja": "Beautiful",
        "other": "Beautiful",
    },
    {
        "keywords": ["Far Too Close", "คนใกล้ที่คิดไกล"],
        "ja": "Far Too Close (コン・クライ・ティー・キット・クライ) | 近づくほど遠くなる",
        "other": "Far Too Close (khon klai thi khit klai)",
    },
    {
        "keywords": ["Prompt Play", "เล่นใจป้ะ"],
        "ja": "Prompt Play (レン・チャイ・パ？) | 本気出して遊ばない？",
        "other": "Prompt Play (len chai pa?)",
    },
    {
        "keywords": ["Spoil!"],
        "ja": "Spoil! | 甘やかして！",
        "other": "Spoil!",
    },
    {
        "keywords": ["BODYGUARD"],
        "ja": "BODYGUARD",
        "other": "BODYGUARD",
    },
    {
        "keywords": ["OVER", "อย่าฝืน"],
        "ja": "OVER (ヤー・フーン) | 無理しないで",
        "other": "OVER (ya fuen)",
    },
    {
        "keywords": ["ONE SHOT"],
        "ja": "ONE SHOT (feat. PiXXiE)",
        "other": "ONE SHOT (feat. PiXXiE)",
    },
    {
        "keywords": ["Comment", "เม้นหยอกๆ"],
        "ja": "Comment (メン・ヨックヨック) | 冗談めいたコメント",
        "other": "Comment (men yok yok)",
    },
    {
        "keywords": ["FREEZE", "ห้ามขยับจับนะ"],
        "ja": "FREEZE (ハーム・カヤップ・チャップ・ナ) | 動かないで、逮捕するよ",
        "other": "FREEZE (ham khayap chap na) ",
    },
    {
        "keywords": ["KITTY SWAG"],
        "ja": "KITTY SWAG",
        "other": "KITTY SWAG",
    },
    {
        "keywords": ["OUR TIME", "อยู่คนเดียวยังไงไหว"],
        "ja": "OUR TIME (ユー・コンディァウ・ヤンガイ・ワイ) | 一人きりなんて耐えられないよ",
        "other": "OUR TIME (yu khon diao yangngai wai)",
    },
    {
        "keywords": ["TURN ME ON"],
        "ja": "TURN ME ON (feat. Tobii) | 夢中にさせて",
        "other": "TURN ME ON (feat. Tobii)",
    },
    {
        "keywords": ["Hotter than ur X", "ไม่แพ้ใคร"],
        "ja": "Hotter than ur X (マイ・ペー・クライ) | 誰にも負けない（元カレにも！）",
        "other": "Hotter than ur X (mai phae khrai)",
    },
    {
        "keywords": ["FLY", "JUNG x F.HERO"],
        "ja": "FLY - JUNG x F.HERO",
        "other": "FLY - JUNG x F.HERO",
    },
    {
        "keywords": ["YES ME, BABY", "คืนนี้อยากได้กี่ครั้ง"],
        "ja": "YES ME, BABY (クーン・ニー・ヤーク・ダイ・キー・クラング) - PALM x Hannah 4EVE | 今夜は何回ほしい？",
        "other": "YES ME, BABY (khuen ni yak dai ki khrang) - PALM x Hannah 4EVE",
    },
    {
        "keywords": ["ยกมือขึ้น"],
        "ja": "ヨック・ムー・クン - NAY x TangBadVoice | 手を挙げて",
        "other": "yok mue khuen - NAY x TangBadVoice",
    },
    {
        "keywords": ["NO PAIN NO GAIN"],
        "ja": "NO PAIN NO GAIN (Ost. Mr.Fanboy)",
        "other": "NO PAIN NO GAIN (Ost. Mr.Fanboy)",
    },
    {
        "keywords": ["Free WiFi"],
        "ja": "Free WiFi (feat. Hi Arpaporn)",
        "other": "Free WiFi (feat. Hi Arpaporn)",
    },
    {
        "keywords": ["Wanna Taste", "ใจละลาย"],
        "ja": "Wanna Taste (ジャイ・ララーイ) - PLUGGY x JAY OF DICE | 心がとろけちゃう",
        "other": "Wanna Taste (chai lalai) - PLUGGY x JAY OF DICE",
    },
    {
        "keywords": ["Mashup song CYCLE", "การเริ่มต้นใหม่ ความรัก และการจากลา"],
        "ja": "Mashup song CYCLE (カーン・レーム・トン・マイ、クワーム・ラック、レ・カーン・チャーク・ラー) - KRITTIN | 新しい始まり、愛、そして別れ",
        "other": "Mashup song CYCLE (kan roem ton mai khwam rak lae kan chak la) - KRITTIN",
    },
    {
        "keywords": ["บางกรอบ"],
        "ja": "バンクローブ (POTATO feat. PERSES) | 薄切りクリスプ",
        "other": "bang krop (POTATO feat. PERSES)",
    },
    {
        "keywords": ["Colorblind"],
        "ja": "Colorblind (JUNG PERSES Ft. GENIEPAK) (OST.iQIYI Original Don't Be Too Emotional)",
        "other": "Colorblind (JUNG PERSES Ft. GENIEPAK) ",
    },
    {
        "keywords": ["WAKE UP, DON’T WAIT", "WAKE UP, DON'T WAIT", "ไปกันต่อ"],
        "ja": "WAKE UP, DON'T WAIT (パイ・カン・トー) | さあ、先へ行こう",
        "other": "WAKE UP, DON'T WAIT (pai kan to)",
    },
    {
        "keywords": ["BOUNCE"],
        "ja": "BOUNCE (GMM GRAMMY 40周年記念企画『ซนซน (ソンソン／Playful)』)",
        "other": "BOUNCE (ZonZon (Playful) / Naughty 40 Years of GMM GRAMMY)",
    },
    {
        "keywords": ["Safe Zone"],
        "ja": "Safe Zone (มีเธอมีฉัน) | ミー・トゥー・ミー・チャン | 君がいて僕がいる-GMMグラミー オールスターズ",
        "other": "Safe Zone (มีเธอมีฉัน) | mee thoe mee chan (Safe Zone) - ruam sinlapin GMM Grammy",
    },    
    {
        "keywords": ["SMOOSH (บดส์)"],
        "ja": "SMOOSH (ボッㇲ) | スムッシュ（押しつぶして）",
        "other": "SMOOSH (bot-s) ",
    },
    ## === 公式コンテンツ・オリジナル番組名 === --- 番組名などの追加例（必要に応じて追記してください） ---
    {
        "keywords": ["HEART at TRACK"],
        "ja": "HEART at TRACK",
        "other": "HEART at TRACK",
    },
    {
        "keywords": ["PERSES'S ARCHIVE", "PERSES ARCHIVE"],
        "ja": "PERSES'S ARCHIVE",
        "other": "PERSES'S ARCHIVE",
    },
    {
        "keywords": ["GNEST PLAYROOM", "G'NEST PLAYROOM", "PLAYROOM"],
        "ja": "G'NEST PLAYROOM",
        "other": "G'NEST PLAYROOM",
    },
    {
        "keywords": ["Artist of the Month"],
        "ja": "Artist of the Month",
        "other": "Artist of the Month",
    },
    {
        "keywords": ["ALTER-ROLE"],
        "ja": "ALTER-ROLE",
        "other": "ALTER-ROLE",
    },
    {
        "keywords": ["ALTER-CLASS"],
        "ja": "ALTER-CLASS",
        "other": "ALTER-CLASS",
    },
    {
        "keywords": ["A DAY WITH PERSES", "A Day With"],
        "ja": "A DAY WITH PERSES",
        "other": "A DAY WITH PERSES",
    },
    {
        "keywords": ["G'NEST on Tour"],
        "ja": "G'NEST on Tour",
        "other": "G'NEST on Tour",
    },
    {
        "keywords": ["PERSES Recess"],
        "ja": "PERSES Recess",
        "other": "PERSES Recess",
    },
    {
        "keywords": ["PERSES X%"],
        "ja": "PERSES X%",
        "other": "PERSES X%",
    },
    {
        "keywords": ["G'NEST OFFSTAGE"],
        "ja": "G'NEST OFFSTAGE",
        "other": "G'NEST OFFSTAGE",
    },
    {
        "keywords": ["PERSES MISSION"],
        "ja": "PERSES MISSION",
        "other": "PERSES MISSION",
    },
    {
        "keywords": ["CarOke"],
        "ja": "CarOke",
        "other": "CarOke",
    },
    {
        "keywords": ["GMM KARAOKE"],
        "ja": "GMM KARAOKE",
        "other": "GMM KARAOKE",
    },

    # === コンサート・ファンコン・大型イベント ===
    {
        "keywords": ["ALTERLAND"],
        "ja": "ALTERLAND",
        "other": "ALTERLAND",
    },
    {
        "keywords": ["UNCENSORED"],
        "ja": "UNCENSORED",
        "other": "UNCENSORED",
    },
    {
        "keywords": ["HELLO BOYSSS"],
        "ja": "HELLO BOYSSS",
        "other": "HELLO BOYSSS",
    },
    {
        "keywords": ["OUR PIECES"],
        "ja": "OUR PIECES",
        "other": "OUR PIECES",
    },
]


# === APIキーの設定とローテーション管理（改行・リテラル\n・カンマ区切りに対応） ===
api_keys_str = os.getenv("GEMINI_API_KEYS")
if not api_keys_str:
    raise ValueError("エラー: .envファイルに GEMINI_API_KEYS が設定されていません。")

normalized_keys_str = api_keys_str.replace("\\n", "\n")
API_KEYS = [k.strip(' "\'') for k in re.split(r'[,\r\n]+', normalized_keys_str) if k.strip(' "\'')]

if not API_KEYS:
    raise ValueError("エラー: 有効なAPIキーが1つも読み込めませんでした。")

current_key_index = 0
exhausted_keys = set()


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


def load_json(path, default_val=None):
    if not os.path.exists(path):
        return default_val if default_val is not None else {}
    with open(path, 'r', encoding='utf-8') as f:
        return json.load(f)


def save_json(path, data):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def parse_and_fix_json(raw_text):
    """不完全なJSONやマークダウン装飾を修復してパースする"""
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

    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass

    fixed = re.sub(r',\s*([}\]])', r'\1', text)
    try:
        return json.loads(fixed)
    except json.JSONDecodeError:
        return None


def call_gemini_with_retry(prompt, response_mime_type="application/json"):
    """429ローテーション・503リトライ付きのGemini呼び出し"""
    max_retries = len(API_KEYS) * 2 + 2
    for attempt in range(max_retries):
        try:
            client = get_client()
            config = types.GenerateContentConfig(
                temperature=0.15,
                response_mime_type=response_mime_type,
            )
            response = client.models.generate_content(
                model=MODEL_NAME,
                contents=prompt,
                config=config
            )
            return response.text
        except Exception as e:
            err_msg = str(e)
            if "429" in err_msg or "RESOURCE_EXHAUSTED" in err_msg:
                rotate_key()
                time.sleep(1)
            elif "503" in err_msg or "UNAVAILABLE" in err_msg or "500" in err_msg:
                print(f"⚠️ サーバー一時エラー ({attempt + 1}/{max_retries})。5秒待機します...")
                time.sleep(5)
            else:
                print(f"⚠️ APIエラー: {e}")
                time.sleep(3)
    return None


def is_title_valid(video_obj):
    """9言語すべてのタイトルが正常に埋まっているか検証（過去のゴミデータ混入も検知）"""
    title_obj = video_obj.get("title")
    if not isinstance(title_obj, dict):
        return False
    for lang in TARGET_LANGS:
        val = title_obj.get(lang)
        if not isinstance(val, str) or not val.strip():
            return False
        # 過去のパース崩れゴミ文字列（"translation:" 等）が混入していないかチェック
        if "translation:" in val or val.strip().startswith("{"):
            return False
    return True


def extract_series_signature(original_title):
    """類似タイトルをグルーピング・検索するための特徴キー（番組名・シリーズ名・主要トークン）を抽出"""
    if not original_title:
        return ""
    # パイプ '|' の後ろに番組名や企画名が入るケースが多い（例: "... | FIVE ME EP.40"）
    parts = [p.strip() for p in re.split(r'[|｜]', original_title) if p.strip()]
    if len(parts) >= 2:
        # EP番号や日付・数字を除いた番組名ベースをキーにする
        tail = re.sub(r'\b(EP\.?|#)\s*\d+.*$', '', parts[-1], flags=re.IGNORECASE).strip()
        if tail:
            return tail.lower()

    # パイプがない場合は先頭の英数字・タイ語フレーズ（括弧や数字より前）をキーにする
    head = re.split(r'[\[\(（|｜\-–—:]', original_title)[0].strip()
    head = re.sub(r'\b(EP\.?|#)\s*\d+.*$', '', head, flags=re.IGNORECASE).strip()
    return head.lower() if head else original_title[:20].lower()


def extract_tokens(text):
    """類似度計算用の単語・フレーズ集合を抽出"""
    # 英単語（2文字以上）およびタイ語連続文字列（3文字以上）を抽出
    tokens = set(re.findall(r'[A-Za-z0-9_]{2,}|[\u0E00-\u0E7F]{3,}', text.lower()))
    # 汎用的すぎる語は除外
    stopwords = {"perses", "the", "and", "for", "with", "official", "ep"}
    return tokens - stopwords


def find_similar_translated_examples(batch_items, all_videos, exclude_ids, max_examples=4):
    """バッチ内の動画と共通の番組名・フレーズを持つ翻訳済みタイトルを参考例として抽出"""
    batch_signatures = {extract_series_signature(item["original_title"]) for item in batch_items}
    batch_signatures.discard("")
    batch_tokens = set()
    for item in batch_items:
        batch_tokens |= extract_tokens(item["original_title"])

    scored_candidates = []
    for v in all_videos:
        vid = v.get("id")
        if vid in exclude_ids:
            continue
        if not is_title_valid(v):
            continue

        orig = v.get("original_title", "")
        if not orig:
            continue

        score = 0
        sig = extract_series_signature(orig)
        if sig and sig in batch_signatures:
            score += 10

        v_tokens = extract_tokens(orig)
        overlap = len(batch_tokens & v_tokens)
        score += overlap * 2

        if score > 0:
            scored_candidates.append((score, v))

    scored_candidates.sort(key=lambda x: x[0], reverse=True)
    return [v for _, v in scored_candidates[:max_examples]]


def get_relevant_song_rules(batch_items):
    """バッチ内の原題にマッチする曲名・番組名ルールを優先抽出（全体ルールも併記）"""
    matched = []
    for rule in SONG_AND_SHOW_RULES:
        for item in batch_items:
            orig_lower = item["original_title"].lower()
            if any(kw.lower() in orig_lower for kw in rule["keywords"]):
                matched.append(rule)
                break
    return matched


def build_translation_prompt(batch_items, reference_videos, target_langs):
    """指定された言語リストのタイトル翻訳用プロンプトを構築"""
    matched_rules = get_relevant_song_rules(batch_items)
    langs_str = ", ".join(f'"{l}"' for l in target_langs)
    other_langs = [l for l in target_langs if l != "ja"]

    # 該当する曲名ルールを強調表示
    matched_rules_text = ""
    if matched_rules:
        lines = []
        for r in matched_rules:
            parts = []
            if "ja" in target_langs:
                parts.append(f"      ja（日本語）      -> 「{r['ja']}」")
            if other_langs:
                parts.append(f"      {'/'.join(other_langs)} -> 「{r['other']}」")
            lines.append(f"  - 原題キーワード {r['keywords']} を含む場合:\n" + "\n".join(parts))
        matched_rules_text = "【★今回の対象タイトルに該当する必須の曲名・番組名指定】\n" + "\n".join(lines) + "\n\n"

    # 全曲名ルール一覧
    all_rules_lines = [
        f"  - {', '.join(r['keywords'])} => ja: 「{r['ja']}」 / 他言語: 「{r['other']}」"
        for r in SONG_AND_SHOW_RULES
    ]
    all_rules_text = "\n".join(all_rules_lines)

    # 参考用の既存翻訳例
    ref_text = ""
    if reference_videos:
        ref_lines = []
        for rv in reference_videos:
            t = rv["title"]
            t_str = " | ".join(f"{l}: {t.get(l, '')}" for l in target_langs if t.get(l))
            ref_lines.append(f"  - 原題: {rv['original_title']}\n    {t_str}")
        ref_text = (
            "【参考：過去の翻訳済み類似タイトル（同じシリーズ・番組名がある場合は訳語や語順を揃えること）】\n"
            + "\n".join(ref_lines)
            + "\n\n"
        )

    # 今回の翻訳対象リスト（既存の ja / en があれば参考として添えると統一感が上がる）
    target_lines = []
    for item in batch_items:
        hint = ""
        if item.get("existing_en") or item.get("existing_ja"):
            hint = f" (既存参考 en: {item.get('existing_en', '')} / ja: {item.get('existing_ja', '')})"
        target_lines.append(f'  - "{item["id"]}": "{item["original_title"]}"{hint}')
    targets_text = "\n".join(target_lines)

    json_example_fields = ",\n".join(f'    "{l}": "..."' for l in target_langs)

    prompt = f"""あなたはタイの5人組ボーイズグループ「PERSES」の多言語ファンアーカイブの翻訳者です。
以下の動画の原題（original_title）リストを、元の雰囲気・テンション・記号（|、EP.xx、[MV]など）を保ったまま、指定された言語（{langs_str}）に翻訳してください。

【絶対厳守ルール】
1. グループ名・ファンダム名:
   - すべての言語（ja含む）で必ず英語表記に統一すること（PERSES, PIECES）。
2. メンバー名の表記:
   - 日本語（"ja"）のみカタカナ表記: JUNG -> ジャン / NAY -> ネー / KRITTIN -> クリッティン / PALM -> パーム / PLUGGY -> プラッギー
   - 日本語以外はすべて英語大文字表記: JUNG, NAY, KRITTIN, PALM, PLUGGY
3. 曲名・番組名の統一:
   - 原題に下記の対応表の曲名・番組名が含まれる場合は、指定された文字列をそのまま使用すること。
4. 既存翻訳との統一感:
   - 「既存参考 en / ja」が付いている動画は、その訳語・ニュアンス・記号スタイルに揃えて翻訳すること。
5. 出力フォーマット:
   - 動画IDをキーとし、値に指定された言語（{langs_str}）の辞書を持つ純粋なJSONオブジェクトのみを出力すること。

{matched_rules_text}【曲名・番組名 統一対応表（全リスト）】
{all_rules_text}

{ref_text}【今回翻訳する動画リスト】
{targets_text}

【出力JSONフォーマット例】
{{
  "動画ID_1": {{
{json_example_fields}
  }}
}}
"""
    return prompt


def main():
    active_langs = ONLY_LANGS if ONLY_LANGS else TARGET_LANGS

    print(f"🚀 多言語タイトル生成を開始します (使用モデル: {MODEL_NAME} / APIキー数: {len(API_KEYS)}個)")
    print(f"   対象言語: {active_langs}")
    print(f"   設定: FORCE_REGENERATE={FORCE_REGENERATE} / FORCE_LATEST_COUNT={FORCE_LATEST_COUNT} / FORCE_YESTERDAY={FORCE_YESTERDAY}")

    videos = load_json(VIDEOS_JSON_PATH, [])
    if not videos:
        print(f"❌ {VIDEOS_JSON_PATH} が見つからないか空です。")
        return

    status_data = load_json(STATUS_FILE_PATH, {})
    videos_status = status_data.get("videos", {})

    def get_priority(v):
        vid = v.get("id", "")
        return videos_status.get(vid, {}).get("priority", 999999)

    # --- 強制再翻訳対象のインデックスを特定 ---
    force_indices = set()

    if FORCE_LATEST_COUNT > 0:
        valid_indices = [
            i for i, v in enumerate(videos)
            if v.get("original_title", "").strip()
        ]
        latest_indices = valid_indices[-FORCE_LATEST_COUNT:]
        force_indices.update(latest_indices)

    yesterday_str = (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d")
    if FORCE_YESTERDAY:
        for i, v in enumerate(videos):
            pub = str(v.get("published_at", "")).strip()
            if pub.startswith(yesterday_str):
                force_indices.add(i)

    # --- 対象動画の抽出（active_langs が1つでも空のものを対象にする） ---
    target_indices = []
    force_target_ids = set()
    skipped_count = 0

    for idx, v in enumerate(videos):
        orig = v.get("original_title", "").strip()
        if not orig:
            skipped_count += 1
            continue

        is_forced = FORCE_REGENERATE or (idx in force_indices)

        existing_title = v.get("title") if isinstance(v.get("title"), dict) else {}
        is_complete = all(
            isinstance(existing_title.get(l), str)
            and existing_title.get(l).strip()
            and "translation:" not in existing_title.get(l)
            for l in active_langs
        )

        if not is_forced and is_complete:
            skipped_count += 1
            continue

        target_indices.append(idx)
        if is_forced:
            force_target_ids.add(v.get("id"))

    if not target_indices:
        print(f"🎉 翻訳対象の動画はありませんでした（スキップ: {skipped_count} 件）。")
        return

    # 類似タイトル（同じシリーズ・カテゴリ）ごとにグループ化し、グループ内の最高priority順でソート
    series_groups = {}
    for idx in target_indices:
        sig = extract_series_signature(videos[idx]["original_title"])
        series_groups.setdefault(sig, []).append(idx)

    sorted_groups = sorted(
        series_groups.values(),
        key=lambda grp: min(get_priority(videos[i]) for i in grp)
    )
    ordered_indices = []
    for grp in sorted_groups:
        grp_sorted = sorted(grp, key=lambda i: videos[i]["original_title"])
        ordered_indices.extend(grp_sorted)

    print(f"📋 翻訳対象: {len(ordered_indices)} 件（うち強制再翻訳: {len(force_target_ids)} 件） / スキップ: {skipped_count} 件")

    newly_translated_ids = set()
    updated_count = 0

    for start in range(0, len(ordered_indices), BATCH_SIZE):
        batch_idx_slice = ordered_indices[start:start + BATCH_SIZE]
        batch_items = [
            {
                "idx": i,
                "id": videos[i]["id"],
                "original_title": videos[i]["original_title"],
                "existing_ja": (videos[i].get("title") or {}).get("ja", ""),
                "existing_en": (videos[i].get("title") or {}).get("en", ""),
            }
            for i in batch_idx_slice
        ]

        print(f"\n📦 バッチ処理中 ({start + 1}〜{start + len(batch_items)} / {len(ordered_indices)} 件):")
        for item in batch_items:
            tag = " [FORCE]" if item["id"] in force_target_ids else ""
            print(f"   - [{item['id']}]{tag} {item['original_title']}")

        exclude_ids = {item["id"] for item in batch_items} | (force_target_ids - newly_translated_ids)

        ref_videos = find_similar_translated_examples(batch_items, videos, exclude_ids, max_examples=4)
        if ref_videos:
            print(f"   🔗 統一感のため過去翻訳 {len(ref_videos)} 件を参考例として参照します")

        prompt = build_translation_prompt(batch_items, ref_videos, active_langs)

        try:
            raw_res = call_gemini_with_retry(prompt, response_mime_type="application/json")
            parsed = parse_and_fix_json(raw_res)

            if not isinstance(parsed, dict):
                print("⚠️ JSONのパースに失敗したため、このバッチをスキップします。")
                continue

            batch_updated = 0
            for item in batch_items:
                vid = item["id"]
                idx = item["idx"]
                res_obj = parsed.get(vid)

                if not isinstance(res_obj, dict):
                    print(f"   ⚠️ [{vid}] の結果がレスポンスに含まれていませんでした。")
                    continue

                cleaned_title = {}
                valid = True
                for lang in active_langs:
                    val = res_obj.get(lang)
                    if not isinstance(val, str) or not val.strip():
                        valid = False
                        break
                    cleaned_title[lang] = val.strip()

                if valid:
                    if not isinstance(videos[idx].get("title"), dict):
                        videos[idx]["title"] = {}
                    videos[idx]["title"].update(cleaned_title)  # 既存の6言語を残して追記
                    newly_translated_ids.add(vid)
                    updated_count += 1
                    batch_updated += 1
                    preview = " | ".join(f"{l}: {cleaned_title[l]}" for l in active_langs[:2])
                    print(f"   ✅ [{vid}] {preview}")
                else:
                    print(f"   ⚠️ [{vid}] 一部の言語が空だったため保存をスキップしました。")

            if batch_updated > 0:
                save_json(VIDEOS_JSON_PATH, videos)

            time.sleep(1.5)

        except RuntimeError as re_err:
            print(f"\n{re_err}")
            break
        except Exception as e:
            print(f"❌ バッチ処理中に予期せぬエラー: {e}")

    print(f"\n🎉 処理終了: 更新 {updated_count} 件 / スキップ {skipped_count} 件")


if __name__ == "__main__":
    main()