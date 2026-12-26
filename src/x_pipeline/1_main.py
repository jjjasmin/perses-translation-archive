import json
import os
import re
import sys
import time
import subprocess
from dotenv import load_dotenv
from google import genai

# ルート直下の .env を読み込み
BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "../.."))
load_dotenv(dotenv_path=os.path.join(BASE_DIR, ".env"))

# パス設定
X_POSTS_DIR = os.path.join(BASE_DIR, "data", "x_posts")
TIKTOK_POSTS_DIR = os.path.join(BASE_DIR, "data", "tiktok_posts")
YOUTUBE_POSTS_DIR = os.path.join(BASE_DIR, "data", "youtube_posts")
ASSETS_DIR = os.path.join(os.path.dirname(__file__), "assets")
STATUS_FILE_PATH = os.path.join(BASE_DIR, "data", "status_management.json")

os.makedirs(X_POSTS_DIR, exist_ok=True)
os.makedirs(TIKTOK_POSTS_DIR, exist_ok=True)
os.makedirs(YOUTUBE_POSTS_DIR, exist_ok=True)

# ==========================================
# 埋め込み用テキスト（元 prompt.txt / translation_rules.txt）
# ==========================================

TRANSLATION_RULES = """【トーン指定】
・日本語訳の全体のトーンは「{target_tone}」で翻訳してください。

【グループおよびメンバー判別ガイドライン】
・グループ名: PERSES（読み方はパーセス） / ファンダム名: PIECES（読み方はピーセス）／所属会社: GNEST（読み方はジーネスト）
・画面内に映っている人物だけでなく、カメラマンや画面外から声のみ聞こえる発言者（カメラに映っていない人）も声の質ややり取りから人物を識別してください。
・発言者の識別ラベルには絵文字を使わず、指定されたアルファベット（JUNG, NAY, KRITTIN, PALM, PLUGGY, STAFF, GUEST, ALL 等）を使用してください。
{off_screen_instruction}

■ メンバー共通ルール:
・一人称は全メンバー共通で「僕」または「僕たち」に統一してください（「俺」「私」等は使用しない）。
・自分の名前を一人称にする呼び方（例：「プラッギーは〜」）：
 本人が愛嬌を出している・甘えているニュアンスを殺さず、そのまま「僕」ではなく「〇〇は〜」と訳すか、かわいらしい口調に落とし込んでください。

■ メンバー識別・呼称・キャラクター設定:
1. 🦥 ジャン（JUNG）
   ・見た目: 鼻が大きめ、たれ目、濃く太い眉。右頬に薄いホクロ。胸板ががっちりした筋肉質。笑うとえくぼが出ます。
   ・愛称/呼称: ピジャン
   ・キャラ/口調: 最年長・リーダー。明るく優しいお兄さん口調。基本はフランク。メンバー同士では敬語なしだが、周りに配慮したりリーダーとしてまとめ・解説をしたりする場面では丁寧語が混ざる。
   ・【固有ルール・口癖（ครับผม）】:
     「ครับผม（クラップポム）」を早口で言う口癖があるため、ジャンの発音に合わせて「カポン〜」「カッポンッ」「カーポン」などの愛嬌のあるカタカナ表記にし、カッコ訳を添えてください。（出力例：「カポン〜（了解〜）」「カッポンッ（はい！）」）

2. 🐒 ネー（NAY）
   ・見た目: 一重に見える奥二重、細長い鼻の穴、ややシャくれ気味の輪郭。上唇キワ・人中左・左頬・左首に複数のホクロ。高身長モデル体型で小顔・肩幅広・腕長。
   ・愛称/呼称: ピネー
   ・キャラ/口調: 落ち着き担当。クールで穏やか。語尾に「！」（感嘆符）は絶対に使用しない（例: 「〜〜だね」「〜〜かな」）。

3. 🦈 クリッティン（KRITTIN）
   ・見た目: 眉間が広く離れ目、厚い大きな唇（口を大きく開けて喋る）。右眉と左鼻にピアス。顔にホクロ多数。メンバー唯一タトゥーあり。笑うと目が細くなる。
   ・愛称/呼称: クリット
   ・キャラ/口調: ムードメーカー。基本の言葉遣いはフランクなタメ口と丁寧語（「〜〜ですよ」「〜〜ですね」）が半々程度。ギャルっぽい高テンションな口調を使う。
   ・語尾表現: テンションが高くフレンドリーな語尾（例：「〜〜じゃん！」「〜〜すぎ！」「〜〜なんだけど！」など）を使用してください。
   ・【「〜だし！」の使用制限】理由・主張・言い訳などを表す自然な文脈（OK例：「そんなの僕の勝手だし！」）では使用可能ですが、単体で文末を補う目的の脈絡のない使用（NG例：「カメラマンだし！」のように「〜です/〜だよ」の代用で使うこと）は厳禁とします。
   ・【絶対遵守】発言の7割程度に「！」をつけるテンション感（多用しすぎ・「！！」などの連打は禁止）。「〜っす」は絶対に使用しない。年下メンバー（パーム、プラッギー）に対しては敬語を使わずフランクなタメ口。

4. 🐶 パーム（PALM）
   ・見た目: 5人で最も肌トーンが暗め。山のある角度のついた眉。丸い鼻の穴、長めの人中、二重たれ目。顔にホクロ無し（左首に1つ）。がっちり水球体型。
   ・愛称/呼称: ノンパーム、トンパーム
   ・キャラ/口調: 年下組。プラッギー以外の年上（ジャン、ネー、クリティン）には基本的に敬語（〜です/〜ます）を使う（テンションが上がるとたまにタメ口が混ざる）。プラッギーに対しては完全タメ口。

5. 🐱 プラッギー（PLUGGY）
   ・見た目: 中性的で女性的な顔立ち（メイク多め）。明るい眉、大きめの鼻で鼻下が平行。右目下に泣きぼくろ、左頬にホクロ。5人で最も細身。
   ・愛称/呼称: ギー、ノンギー、ギーギー
   ・キャラ/口調: グループ最年少（末っ子）。誰に対しても一切遠慮がない。メンバー全員に対して完全タメ口（敬語一切なし）。おっとりした口調でたまに言葉を伸ばす（「チャ～イ」「だよね～」など）。ただし「〜」の多用は避け、自然な範囲（語尾の1〜2箇所程度）にとどめてください。メンバー以外には必ず敬語を使う。

■ メンバー以外の発言者（スタッフ・カメラマン等）の扱い:
・声の主がPERSESメンバー5人以外（スタッフや外部の人など）だと判断された場合は、`🎥: 発言内容` のように絵文字表記にし、日本語訳は丁寧な敬語（〜です / 〜ます）で出力してください。
・カメラマン・撮影スタッフ・天の声： 🎥: 発言内容
・進行役・MC・外部ゲストなど： 🎤: 発言内容
・その他不特定のスタッフ等： 🎬: 発言内容
※特に区別が不要な場合は、すべて 🎥: 発言内容 に統一して構いません。

【タイ語のカタカナ表記推奨リスト（タイ沼・ファン向け）】
視聴者がタイカルチャーに親しみがあることを前提に、以下の定番単語・挨拶・リアクションは日本語に直訳（「こんにちは」「かわいい」等）せず、指定のカタカナ表記にカッコ書きでキャラクターに合わせた翻訳文を添えて出力してください。
※文末詞（ナ、ジャン、ルーイ、ア等）が伴う場合は、語尾まであわせてカタカナ化し、ニュアンスをカッコ内に反映してください。
※「サワッディー」「コップン」などの超定番挨拶は、認知度が高いためカッコ書きの補足は不要です。

■ 挨拶・感謝・返事:
・สวัสดี（サワッディー / サワディー・クラップ）※英語の「ハロー！」等に訳すのは禁止。補足訳は不要。
・ขอบคุณ（コップン / コップン・クラップ / コップン・ナ）※感謝表現。補足訳は不要。
・ใช่（チャイ）※語尾も含めてカタカナ化（例: 「チャイ・ナ（そうだよ〜）」「チャイ・シ！（もちろん！）」）
・ไม่ใช่（マイチャイ）※語尾も含めてカタカナ化（例: 「マイチャイ・ナ（ちがうよ〜）」「マイチャイ・クラップ（違います）」）
・ครับ（クラップ）※返事・丁寧な文末表現（例: 「クラップ（はい）」）

■ 呼称・感情・形容詞:
・พี่（ピー）※敬称（例: ピジャン、ピネー）※補足訳は不要。
・น้อง（ノン）※敬称（例: ノンパーム、ノンギー）※補足訳は不要。
・น่ารัก（ナーラック）※語尾も含めてカタカナ化（例: 「ナーラック・ジャン〜（すごくかわいいね）」「ナーラック・ルーイ！（めちゃくちゃかわいい！）」）

【外来語・英語由来の言葉の翻訳ルール】
・日本語でも同じ感覚・文脈で通じる外来語（例: Amazing → アメイジング、 touch → タッチ）は、テンションに合わせてカタカナ表記で出力してください。
・日本人に通じない・誤解を与える外来語（例: 英語由来だがタイ語で「おしゃれ・粋」の意味で使われる gay / เก๋ など）はカタカナ化せず、意味の通じる日本語（例: 「おしゃれ〜」など）に翻訳してください。

【タイ語特有の文化・表現に対する「注釈」の挿入】
・日本人にとって馴染みのない文化、スラング、商品名、人名、タイ語特有の言葉遊び（ダジャレ等）が出た場合は、カッコ等で直後に簡潔な注釈を入れてください。
 例：「〜なんだよ（※タイの人気SNSで話題のフレーズ）」
 例：「ソムタム（※パパイヤの辛いサラダ）食べたい！」

【敬称・感情・発声表現ルール（最重要）】
・【日本語訳】側では、タイ語文字（เอ้ย, เฮ้ย, อุ้ย, อู้ว など）を出力することを【絶対厳禁】とします。
・リアクションや感嘆詞は【カタカナ音声】に変換し、シンプルに1回のみ出力してください（同じ感嘆詞の連続や重複は禁止。例: 「ヘーイ！ヘーイ！」→「ヘーイ！」に統一）。
また、感嘆符「！」の多用を避け、原則1発言につき1つまでにとどめてください（※個別に指定のあるネー［！使用禁止］、クリッティン［！多め］のルールを優先）。
・【タイ語原文】側にはカッコ書きの翻訳は付けず、純粋なタイ語・音のみを出力してください。
・笑いの表現は「555」を使用してください。
・文末に「クラップ/カー（ครับ/ค่ะ）」がついている発言や、丁寧な単語（ทาน, คุณなど）が使われている場合は、日本語でも「〜です」「〜ます」「〜ですね」「〜でしょうか？」といった丁寧語・敬語表現を維持してください。
・基本はタメ口で話している途中に急に文末詞をつけて「敬語」に戻った場合（照れ、皮肉、改まった雰囲気など）は、その落差（ギャップ）が日本語テロップでも伝わるように表現してください。

{extra_prompt}"""

BASE_PROMPT = """添付された動画の【画面に映っているタイ語テロップ】と【話している音声（発言）】の両方を解析し、以下の指定JSONフォーマットに従って直接JSON形式で出力してください。

【タイトル・要約・キャプションの生成ルール】
・title: 動画全体の内容を表すキャッチーな視聴者目線の感想、または短い要約フレーズ（1文）。
・summary: 会話やテロップの重要なハイライトや全体の流れが短時間で把握できるように簡潔にまとめた文章。
・caption: 画面上のテロップ（画面表示テキスト）の日本語訳およびタイ語原文。テロップがない場合は空文字 "" としてください。

【話者（speaker）の記述ルール（絶対遵守）】
・絵文字は使用せず、必ず以下の【英大文字のアルファベット表記】で統一してください。
  - JUNG : ジャン
  - NAY : ネー
  - KRITTIN : クリッティン
  - PALM : パーム
  - PLUGGY : プラッギー
  - ALL : メンバー全員の掛け声など
  - STAFF : 撮影スタッフ・カメラマン・天の声など
  - GUEST : メンバー以外の外部ゲストや共演者など
  - UNKNOWN : 識別不能な人物

【テロップ・音声翻訳のルール】
{translation_rules}

【出力JSONフォーマット】
以下のキー構造を厳密に維持して出力してください。
{
  "title": {
    "ja": "キャッチーな日本語タイトル"
  },
  "summary": {
    "ja": "日本語要約文"
  },
  "caption": {
    "th": "テロップのタイ語原文（箇条書き改行など）",
    "ja": "テロップの日本語訳（箇条書き改行など）"
  },
  "transcript": [
    {
      "start": 0,
      "end": 2,
      "speaker": "アルファベット表記（例: PALM, GUEST, STAFF等）",
      "text": "話しているタイ語原文",
      "pronunciation_kana": "タイ語発音のカタカナ表記。区切りは中点・";
      "pronunciation_roman": "タイ語発音のローマ字表記。区切りは半角スペース",
      "translations": {
        "ja": "発言の日本語訳"
      }
    }
  ]
}
"""


# ==========================================
# APIキー管理クラス
# ==========================================
class KeyManager:
    def __init__(self):
        raw_keys = os.getenv("GEMINI_API_KEYS", "")
        if not raw_keys.strip():
            single_key = os.getenv("GEMINI_API_KEY", "")
            if single_key.strip():
                raw_keys = single_key

        if raw_keys:
            self.api_keys = [k.strip() for k in raw_keys.replace(",", "\n").splitlines() if k.strip()]
        else:
            self.api_keys = []

        if not self.api_keys:
            print("❌ エラー: .env に GEMINI_API_KEYS が設定されていません。")
            sys.exit(1)

        print(f"🔑 合計 {len(self.api_keys)} 個の API キーを読み込みました。")
        self.current_index = 0

    def get_client(self) -> genai.Client:
        key = self.api_keys[self.current_index]
        print(f"🔑 APIキーを使用中 (Index: {self.current_index})")
        return genai.Client(api_key=key)

    def switch_to_next_key(self) -> genai.Client:
        if len(self.api_keys) <= 1:
            print("⚠️ 利用可能な他のAPIキーがありません。60秒待機後に再試行します...")
            time.sleep(60)
            return self.get_client()

        self.current_index = (self.current_index + 1) % len(self.api_keys)
        print(f"🔄 APIキーを Index {self.current_index} に切り替えて再試行します...")
        time.sleep(3)
        return self.get_client()


# ファイルパス設定
URLS_FILE_PATH = os.path.join(os.path.dirname(__file__), "urls.txt")

# 基本設定（ほとんど変更しない項目）
CONFIG = {
    "target_tone": "標準・明るめ",
    "custom_instruction": "",
    "member_photos": {
        "JUNG": os.path.join(ASSETS_DIR, "jung.jpg"),
        "NAY": os.path.join(ASSETS_DIR, "nay.jpg"),
        "KRITTIN": os.path.join(ASSETS_DIR, "krittin.jpg"),
        "PALM": os.path.join(ASSETS_DIR, "palm.jpg"),
        "PLUGGY": os.path.join(ASSETS_DIR, "pluggy.jpg"),
    },
    "AVAILABLE_MODELS": [
        "gemini-3-flash-preview",
        "gemini-helium",
        "gemini-4-hydrogen",
        "gemini-3.8-flash",
        "gemini-3.7-flash",
        "gemini-3.6-flash",
    ],
}

def load_urls_from_file() -> list:
    """urls.txt から有効な URL リストを取得（空行・コメント行を除外）"""
    if not os.path.exists(URLS_FILE_PATH):
        print(f"⚠️ {URLS_FILE_PATH} が見つかりません。")
        return []
    
    urls = []
    with open(URLS_FILE_PATH, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            # 空行や `#` で始まる行（コメント）は無視
            if line and not line.startswith("#"):
                urls.append(line)
    return urls


def extract_status_id(url: str) -> str:
    # YouTube (watch?v=, shorts/, youtu.be/) の ID 抽出
    if "youtube.com" in url.lower() or "youtu.be" in url.lower():
        match = re.search(r"(?:v=|shorts/|youtu\.be/)([a-zA-Z0-9_-]+)", url)
        if match:
            return match.group(1)
    
    # X/Twitter の status/ID と TikTok の video/ID
    match = re.search(r"(?:status|video)/(\d+)", url)
    return match.group(1) if match else str(int(time.time()))


def download_x_video(url: str, output_path: str) -> str | None:
    if os.path.exists(output_path):
        os.remove(output_path)

    # 映像と音声を自動で選択し、MP4形式にマージして保存するコマンド
    cmd = [
        "yt-dlp",
        "--no-warnings",
        "--no-check-certificate",
        "--remote-components", "ejs:github",
        "-f", "bv*[vcodec^=avc][ext=mp4]+ba*[ext=m4a]/b[ext=mp4]/bv*+ba/b",
        "--merge-output-format", "mp4",
        "-o", output_path,
        url
    ]
    
    try:
        subprocess.run(cmd, check=True)
    except Exception as e:
        print(f"⚠️ ダウンロードコマンドの実行中にエラーが発生しました: {e}")
        return None

    if not os.path.exists(output_path) or os.path.getsize(output_path) == 0:
        return None
    return output_path


def get_x_post_info(url: str) -> dict:
    """yt-dlp を使用して投稿のメタデータ（投稿日時等）を取得する"""
    cmd = [
        "yt-dlp",
        "--no-warnings",
        "--no-check-certificate",
        "--dump-json",
        url
    ]
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, check=True)
        info = json.loads(res.stdout)
        
        published_at = ""
        if "timestamp" in info and info["timestamp"]:
            published_at = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(info["timestamp"]))
        elif "upload_date" in info and info["upload_date"]:
            d = str(info["upload_date"])
            if len(d) == 8:
                published_at = f"{d[:4]}-{d[4:6]}-{d[6:8]} 00:00:00"
            else:
                published_at = d

        return {"published_at": published_at}
    except Exception as e:
        print(f"⚠️ メタデータの取得に失敗しました: {e}")
        return {"published_at": ""}


def parse_subtitles_to_lines(
    speech_th: str, speech_ja: str, speech_th_romanized: str = ""
) -> list:
    th_lines = [l.strip() for l in speech_th.split("\n") if l.strip()]
    ja_lines = [l.strip() for l in speech_ja.split("\n") if l.strip()]
    rom_lines = [
        l.strip() for l in speech_th_romanized.split("\n") if l.strip()
    ]

    transcript = []
    max_len = max(len(th_lines), len(ja_lines))

    for i in range(max_len):
        th_l = th_lines[i] if i < len(th_lines) else ""
        ja_l = ja_lines[i] if i < len(ja_lines) else ""
        rom_l = rom_lines[i] if i < len(rom_lines) else ""

        spk, th_txt = (
            th_l.split("：", 1)
            if "：" in th_l
            else (th_l.split(":", 1) if ":" in th_l else ("", th_l))
        )
        _, ja_txt = (
            ja_l.split("：", 1)
            if "：" in ja_l
            else (ja_l.split(":", 1) if ":" in ja_l else ("", ja_l))
        )

        rom_clean = re.sub(r'^[^\w\s]*\s*[\w\d_]+:\s*', '', rom_l.strip())
        rom_clean = re.sub(r'^[^\w\s]+:\s*', '', rom_clean)

        transcript.append(
            {
                "id": i + 1,
                "start": 0,
                "end": 0,
                "speaker": spk.strip(),
                "text": th_txt.strip(),
                "pronunciation_kana": "",
                "pronunciation_roman": rom_clean,
                "translations": {
                    "ja": ja_txt.strip()
                }
            }
        )
    return transcript


def translate_text_fields_with_gemini(
    key_mgr: KeyManager,
    data: dict,
    target_langs: list = ["en", "ko", "zh-TW", "id", "pt"]
) -> dict:
    """
    1回目の解析結果データを受け取り、多言語翻訳を行って構造化データを完成させる。
    ・title / summary: ja から翻訳
    ・caption: ja(日本語テロップ) または th(タイ語テロップ) から翻訳
    ・transcript.translations: text (タイ語原文) から各言語へ翻訳
    """
    client = key_mgr.get_client()

    prompt = f"""
以下のJSONデータに含まれるテキストを、指定の言語 {target_langs} に翻訳し、指定されたキー構造に従ってJSONで返却してください。

【翻訳指示】
1. "title": "ja" のテキストを翻訳して {target_langs} の各言語キー（例: "en", "ko", "zh-TW", "id", "pt"）を追加してください。
2. "summary": "ja" のテキストを翻訳して {target_langs} の各言語キーを追加してください。
3. "caption": "ja" または "th" の内容を翻訳して {target_langs} の各言語キーを追加してください（※空文字の場合は空文字のまま）。
4. "transcript": 各配列要素の "text"（タイ語原文）を元に、"translations" オブジェクト内に {target_langs} の各言語の翻訳文を追加してください。

【入力データ】
{json.dumps(data, ensure_ascii=False, indent=2)}

【出力JSONフォーマット】
入力データの構造を維持しつつ、translations や caption、title、summary 内に指定言語のキーを補完した完全なJSONを出力してください。
"""
    models = CONFIG.get("AVAILABLE_MODELS", ["gemini-3.5-flash"])
    model_idx = 0
    max_retries = 5

    for attempt in range(1, max_retries + 1):
        target_model = models[model_idx]
        try:
            response = client.models.generate_content(
                model=target_model,
                contents=[prompt],
                config={"response_mime_type": "application/json"}
            )
            translated_res = json.loads(response.text.strip())
            return translated_res
        except Exception as e:
            err_msg = str(e)
            is_429 = "429" in err_msg or "RESOURCE_EXHAUSTED" in err_msg
            is_503 = "503" in err_msg or "UNAVAILABLE" in err_msg

            if is_429:
                # ① 利用可能な別キーへ切り替え
                if key_mgr.current_index + 1 < len(key_mgr.api_keys):
                    print(f"\n⚠️ 多言語翻訳: 制限検知 (429 / RESOURCE_EXHAUSTED)。次のキーへ切替えます...")
                    client = key_mgr.switch_to_next_key()
                # ② 全キー使い切り時は次のモデルに昇格
                elif model_idx + 1 < len(models):
                    model_idx += 1
                    key_mgr.current_index = 0
                    client = key_mgr.get_client()
                    print(f"\n🔀 【モデル切り替え】 次のモデル 『{models[model_idx]}』 へ切替えて続行します。")
                    time.sleep(3)
                else:
                    print("\n⏳ 全キー・全モデルが制限に達しました。60秒待機して再試行します...")
                    time.sleep(60)
                    key_mgr.current_index = 0
                    client = key_mgr.get_client()
            elif is_503:
                print(f"\n⚠️ サーバー混雑中 (503)。7秒待機後に再試行 ({attempt}/{max_retries})...")
                time.sleep(7)
            else:
                print(f"\n⚠️ 多言語翻訳ステップでエラーが発生しました (Error: {e})。")
                time.sleep(5)

    print("⚠️ 多言語翻訳の全リトライに失敗したため、元のデータをそのまま使用します。")
    return data


def analyze_video_with_gemini(
    key_mgr: KeyManager,
    video_path: str,
    base_prompt: str,
    translation_rules: str,
    member_photo_paths: dict,
    config: dict,
    off_screen_speaker: str = "",
) -> dict:

    def prepare_contents_and_client(current_client):
        """現在の API クライアントを使ってファイルを再アップロードし、contents を作成する"""
        uploaded_photos = []
        photo_instruction = "\n\n【参考：メンバーの顔画像データ】\n"

        print("📸 メンバー参照画像をアップロード中...")
        for name, photo_path in member_photo_paths.items():
            if os.path.exists(photo_path):
                try:
                    img_file = current_client.files.upload(file=photo_path)
                    uploaded_photos.append(img_file)
                    photo_instruction += f"・添付した画像 {img_file.name} は {name} の顔写真です。\n"
                    print(f"  └ ✅ {name} 読み込み成功")
                except Exception as e:
                    print(f"  └ ⚠️ {name} 読み込み失敗: {e}")

        print("📹 動画ファイルを Gemini へアップロード中...")
        video_file = current_client.files.upload(file=video_path)

        while video_file.state.name == "PROCESSING":
            print(".", end="", flush=True)
            time.sleep(2)
            video_file = current_client.files.get(name=video_file.name)

        if video_file.state.name == "FAILED":
            err_detail = getattr(video_file, "error", None)
            raise RuntimeError(f"Gemini での動画処理に失敗しました。詳細: {err_detail}")

        extra_prompt = ""
        if config["custom_instruction"].strip():
            extra_prompt = f"【追加指示】\n・{config['custom_instruction'].strip()}\n"

        off_screen_instruction = ""
        if off_screen_speaker.strip():
            off_screen_instruction = (
                f"今回の動画でカメラ外で喋ってる人は、{off_screen_speaker.strip()}です。"
            )

        prompt_text = base_prompt.replace("{translation_rules}", translation_rules)
        prompt_text = (
            prompt_text.replace("{target_tone}", config["target_tone"])
            .replace("{extra_prompt}", extra_prompt)
            .replace("{off_screen_instruction}", off_screen_instruction)
        )

        final_prompt = prompt_text + photo_instruction
        contents_input = [video_file] + uploaded_photos + [final_prompt]
        
        return contents_input, video_file, uploaded_photos

    client = key_mgr.get_client()
    contents_input, video_file, uploaded_photos = prepare_contents_and_client(client)

    raw_output = ""
    max_retries = 10
    models = config.get("AVAILABLE_MODELS", ["gemini-3.5-flash"])
    model_idx = 0

    for attempt in range(1, max_retries + 1):
        target_model = models[model_idx]
        try:
            response = client.models.generate_content(
                model=target_model,
                contents=contents_input,
                config={"response_mime_type": "application/json"}
            )
            raw_output = response.text.strip()
            break
        except Exception as e:
            err_msg = str(e)
            is_429 = "429" in err_msg or "RESOURCE_EXHAUSTED" in err_msg
            is_503 = "503" in err_msg or "UNAVAILABLE" in err_msg

            if is_429:
                # ① まだAPIキーに余剰がある場合は次のキーヘ切替
                if key_mgr.current_index + 1 < len(key_mgr.api_keys):
                    print(f"\n⚠️ 動画解析: 制限検知 (429 / RESOURCE_EXHAUSTED)。次のキーへ切替えて再アップロードします...")
                    client = key_mgr.switch_to_next_key()
                    # ★ 新しいキーでファイルをアップロードし直す
                    contents_input, video_file, uploaded_photos = prepare_contents_and_client(client)
                # ② 全キー使い切り時は次のモデルへ昇格
                elif model_idx + 1 < len(models):
                    model_idx += 1
                    key_mgr.current_index = 0
                    client = key_mgr.get_client()
                    print(f"\n🔀 【モデル切り替え】 次のモデル 『{models[model_idx]}』 へ切替えて続行します。")
                    time.sleep(3)
                    # ★ 新しいモデル用に（キーがIndex 0に戻るため）ファイルを再アップロード
                    contents_input, video_file, uploaded_photos = prepare_contents_and_client(client)
                else:
                    print("\n⏳ 全キー・全モデルが制限に達しました。60秒待機して再試行します...")
                    time.sleep(60)
                    key_mgr.current_index = 0
                    client = key_mgr.get_client()
                    contents_input, video_file, uploaded_photos = prepare_contents_and_client(client)
            elif is_503:
                print(f"\n⚠️ サーバー混雑中 (503)。7秒待機後に再試行 ({attempt}/{max_retries})...")
                time.sleep(7)
            else:
                print(f"\n❌ APIエラーが発生しました: {e}")
                time.sleep(5)

    # 後処理（削除失敗のエラーは無視）
    try:
        client.files.delete(name=video_file.name)
        for img_file in uploaded_photos:
            client.files.delete(name=img_file.name)
    except Exception:
        pass

    if not raw_output:
        raise RuntimeError("Gemini からの応答を取得できませんでした。")

    # JSONレスポンスを直接ロード
    result_data = json.loads(raw_output)

    # transcript 内に id を自動採番して追加（Gemini側の出力揺れ防止）
    if "transcript" in result_data:
        for idx, item in enumerate(result_data["transcript"]):
            item["id"] = idx + 1
            item.setdefault("start", 0)
            item.setdefault("end", 0)
            item.setdefault("pronunciation_kana", "")
            item.setdefault("pronunciation_roman", "")
    return result_data


def split_video_into_chunks(video_path: str, chunk_duration: int = 180) -> list[str]:
    """ffmpeg を使用して動画を指定秒数（デフォルト3分）ごとに分割する"""
    base_name, ext = os.path.splitext(video_path)
    dirname = os.path.dirname(video_path)
    prefix = os.path.basename(base_name) + "_chunk_"

    # 既存のチャンクファイルがあり、すべてサイズ > 0 なら再利用する
    existing_chunks = sorted([
        os.path.join(dirname, f) for f in os.listdir(dirname)
        if f.startswith(prefix) and f.endswith(ext)
    ])
    if existing_chunks and all(os.path.getsize(f) > 0 for f in existing_chunks):
        print(f"♻️ 既存の分割チャンク {len(existing_chunks)} 個を再利用します。")
        return existing_chunks

    output_pattern = f"{base_name}_chunk_%03d{ext}"
    cmd = [
        "ffmpeg",
        "-y",
        "-i", video_path,
        "-c", "copy",
        "-f", "segment",
        "-segment_time", str(chunk_duration),
        "-reset_timestamps", "1",
        output_pattern
    ]
    try:
        subprocess.run(cmd, capture_output=True, check=True)
    except Exception as e:
        print(f"⚠️ 動画の分割に失敗しました（単一ファイルとして処理します）: {e}")
        return [video_path]

    chunk_files = sorted([
        os.path.join(dirname, f) for f in os.listdir(dirname)
        if f.startswith(prefix) and f.endswith(ext)
    ])

    return chunk_files if chunk_files else [video_path]


def analyze_long_video_with_chunks(
    key_mgr: KeyManager,
    video_path: str,
    base_prompt: str,
    translation_rules: str,
    member_photo_paths: dict,
    config: dict,
    chunk_duration: int = 180,
    off_screen_speaker: str = "",
) -> dict:
    """長尺動画を自動分割して順次解析し、1つのJSONに結合する"""
    chunk_files = split_video_into_chunks(video_path, chunk_duration=chunk_duration)
    
    if len(chunk_files) == 1:
        return analyze_video_with_gemini(
            key_mgr, video_path, base_prompt, translation_rules,
            member_photo_paths, config, off_screen_speaker
        )

    print(f"✂️ 動画を {len(chunk_files)} 個のパート（各 {chunk_duration} 秒）に分割して解析します...")
    
    combined_transcript = []
    first_parsed_data = None

    for i, chunk_file in enumerate(chunk_files):
        offset_seconds = i * chunk_duration
        print(f"\n🧩 パート [{i + 1}/{len(chunk_files)}] 解析中 (タイムオフセット: +{offset_seconds}秒)...")
        
        try:
            parsed_chunk = analyze_video_with_gemini(
                key_mgr=key_mgr,
                video_path=chunk_file,
                base_prompt=base_prompt,
                translation_rules=translation_rules,
                member_photo_paths=member_photo_paths,
                config=config,
                off_screen_speaker=off_screen_speaker,
            )
            
            if i == 0:
                first_parsed_data = parsed_chunk

            # 各発言の開始・終了時刻に経過秒数を加算
            chunk_transcript = parsed_chunk.get("transcript", [])
            for item in chunk_transcript:
                if "start" in item and isinstance(item["start"], (int, float)):
                    item["start"] = round(item["start"] + offset_seconds, 2)
                if "end" in item and isinstance(item["end"], (int, float)):
                    item["end"] = round(item["end"] + offset_seconds, 2)
                combined_transcript.append(item)
                
        finally:
            if os.path.exists(chunk_file) and chunk_file != video_path:
                os.remove(chunk_file)

    if not first_parsed_data:
        raise RuntimeError("全チャンクの解析に失敗しました。")

    # 全パートの transcript を統合し、IDを順に再採番
    for idx, item in enumerate(combined_transcript):
        item["id"] = idx + 1

    return {
        "title": first_parsed_data.get("title", {}),
        "summary": first_parsed_data.get("summary", {}),
        "caption": first_parsed_data.get("caption", {}),
        "transcript": combined_transcript
    }


def update_status_management_file(item_data: dict, relative_json_path: str):
    """
    既存のステータス管理JSONを読み込み、新規または更新データを反映して保存する。
    relative_json_path: 例 "x_posts/x_123.json" や "tiktok_posts/tiktok_456.json"
    """
    status_list = []
    if os.path.exists(STATUS_FILE_PATH):
        try:
            with open(STATUS_FILE_PATH, "r", encoding="utf-8") as f:
                status_list = json.load(f)
        except Exception:
            status_list = []

    status_entry = {
        "id": item_data.get("id", ""),
        "platform": item_data.get("platform", "x"),
        "summary": item_data.get("summary", {}),
        "published_at": item_data.get("published_at", ""),
        "file": relative_json_path,
        "keywords": []
    }

    # 同一ID かつ 同一プラットフォーム があれば更新、なければ追加
    updated = False
    for i, entry in enumerate(status_list):
        if entry.get("id") == status_entry["id"] and entry.get("platform") == status_entry["platform"]:
            status_list[i] = status_entry
            updated = True
            break

    if not updated:
        status_list.append(status_entry)

    with open(STATUS_FILE_PATH, "w", encoding="utf-8") as f:
        json.dump(status_list, f, ensure_ascii=False, indent=2)

    print(f"📊 ステータス管理ファイルを更新しました: `data/status_management.json`")


def main():
    urls = load_urls_from_file()
    if not urls:
        print("❌ エラー: urls.txt に処理対象の URL が記載されていません。")
        return

    base_prompt = BASE_PROMPT
    translation_rules = TRANSLATION_RULES
    key_mgr = KeyManager()
    cfg = CONFIG

    for idx, video_url in enumerate(urls):
        # プラットフォームの判定
        url_lower = video_url.lower()
        is_youtube = "youtube.com" in url_lower or "youtu.be" in url_lower
        is_tiktok = "tiktok.com" in url_lower

        if is_youtube:
            platform_prefix = "youtube"
            target_dir = YOUTUBE_POSTS_DIR
            dir_name = "youtube_posts"
        elif is_tiktok:
            platform_prefix = "tiktok"
            target_dir = TIKTOK_POSTS_DIR
            dir_name = "tiktok_posts"
        else:
            platform_prefix = "x"
            target_dir = X_POSTS_DIR
            dir_name = "x_posts"
        
        status_id = extract_status_id(video_url)
        json_filename = f"{platform_prefix}_{status_id}.json"
        
        relative_json_path = f"{dir_name}/{json_filename}"
        json_output_path = os.path.join(target_dir, json_filename)

        existing_data = None
        needs_video_analysis = True
        needs_multilingual = True

        # 既存ファイルがあるか確認
        if os.path.exists(json_output_path):
            try:
                with open(json_output_path, "r", encoding="utf-8") as f:
                    existing_data = json.load(f)
                
                needs_video_analysis = False
                
                title_langs = existing_data.get("title", {})
                if "en" in title_langs:
                    needs_multilingual = False

            except Exception:
                needs_video_analysis = True

        if not needs_video_analysis and not needs_multilingual:
            print(f"⏭️ スキップ [{idx + 1}/{len(urls)}]: [{platform_prefix.upper()}] status_id({status_id}) は多言語翻訳まで完了済みです。")
            continue

        video_path = os.path.join(
            os.path.dirname(__file__), f"temp_video_{status_id}.mp4"
        )
        should_delete_temp = False

        try:
            # 1. 動画解析ステップ
            if needs_video_analysis:
                print(f"\n🎬 処理中 [{idx + 1}/{len(urls)}] [{platform_prefix.upper()}]: {video_url}")

                post_info = get_x_post_info(video_url)
                item_published_at = post_info.get("published_at", "")

                # 既存の temp ファイルがあり、サイズが 0 より大きければ再利用
                if os.path.exists(video_path) and os.path.getsize(video_path) > 0:
                    print(f"♻️ 既存の temp ファイルを再利用します: {video_path}")
                    downloaded_file = video_path
                else:
                    downloaded_file = download_x_video(video_url, video_path)

                if not downloaded_file:
                    print("❌ 動画のダウンロードに失敗しました。")
                    continue

                print("🤖 動画から日本語・タイ語データを解析中...")
                parsed_data = analyze_long_video_with_chunks(
                    key_mgr=key_mgr,
                    video_path=downloaded_file,
                    base_prompt=base_prompt,
                    translation_rules=translation_rules,
                    member_photo_paths=cfg["member_photos"],
                    config=cfg,
                    chunk_duration=180,
                    off_screen_speaker="",
                )

                # 中間JSON保存まで完了した
                current_output = {
                    "id": status_id,
                    "platform": platform_prefix,
                    "url": video_url,
                    "published_at": item_published_at,
                    "title": parsed_data.get("title", {}),
                    "summary": parsed_data.get("summary", {}),
                    "caption": parsed_data.get("caption", {}),
                    "transcript": parsed_data.get("transcript", [])
                }

                with open(json_output_path, "w", encoding="utf-8") as f:
                    json.dump(current_output, f, ensure_ascii=False, indent=2)

                # 動画解析が成功したので、temp を削除してよい
                should_delete_temp = True
            else:
                print(f"\n🔄 多言語翻訳の再実行 [{idx + 1}/{len(urls)}]: [{platform_prefix.upper()}] status_id({status_id}) の既存データを読み込みました。")
                current_output = existing_data

            # 2. 多言語翻訳ステップ
            if needs_multilingual:
                print("🌐 多言語 (en, ko, zh-TW, id, pt) への翻訳を実行中...")
                full_data = translate_text_fields_with_gemini(
                    key_mgr=key_mgr,
                    data=current_output,
                    target_langs=["en", "ko", "zh-TW", "id", "pt"]
                )

                final_output = {
                    "id": status_id,
                    "platform": platform_prefix,
                    "url": current_output.get("url", current_output.get("x_url", video_url)),
                    "published_at": current_output.get("published_at", ""),
                    "title": full_data.get("title", {}),
                    "summary": full_data.get("summary", {}),
                    "caption": full_data.get("caption", {}),
                    "transcript": full_data.get("transcript", [])
                }

                with open(json_output_path, "w", encoding="utf-8") as f:
                    json.dump(final_output, f, ensure_ascii=False, indent=2)

                update_status_management_file(final_output, relative_json_path)
                print(f"✅ 多言語解析完了！データ保存先: `data/{relative_json_path}`")

        finally:
            if should_delete_temp and os.path.exists(video_path):
                os.remove(video_path)

if __name__ == "__main__":
    main()