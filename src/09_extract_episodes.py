#使い方（コマンド例）
#まずは件数とAPI回数の見積もりだけ確認（API消費ゼロ）
#
#Bash
#python 09_extract_episodes.py --dry-run

#数本だけテスト実行して抽出粒度を確認
#
#Bash
#python 09_extract_episodes.py --limit 5

#全件を差分スキャン（中断しても再実行で続きから再開）
#
#Bash
#python 09_extract_episodes.py

#あとから追加したテーマだけを全動画で走査
#THEME_DEFINITIONS に新キー（例："food"）を追加してから以下を実行します（--themes を省いても未走査のテーマだけが自動で走ります）。
#
#Bash
#python 09_extract_episodes.py --themes food

#プロンプトやマスターリスト修正後、特定テーマだけやり直し
#
#Bash
#python 09_extract_episodes.py --rescan song

import os
import json
import time
import re
import argparse
import unicodedata
from collections import defaultdict
from google import genai
from google.genai import types
from dotenv import load_dotenv

# .envの読み込み
load_dotenv()

# === パス設定（07_generate_summaries.py と共通） ===
VIDEOS_JSON_PATH = '../data/videos.json'
TRANSCRIPTS_DIR = '../data/transcripts'
STATUS_FILE_PATH = '../pipeline_status.json'
OUTPUT_JSON_PATH = '../data/09_episode_index.json'

# === モデル・レート制限設定 ===
MODEL_NAME = "gemini-3.5-flash-lite"
API_SLEEP_SECONDS = 4.0  # 1分に15回以内 = 最低4秒間隔

# === 文字数・抽出設定 ===
PACK_CHAR_LIMIT = 35000          # 短〜中尺動画をまとめる上限文字数
SINGLE_PASS_CHAR_LIMIT = 45000   # 単独処理の最大文字数
CHUNK_CHAR_LIMIT = 15000         # 超長尺動画のチャンクサイズ
CHUNK_OVERLAP_LINES = 5          # チャンク境界の重複行数

MIN_TRANSCRIPT_CHARS = 200
MARK_SHORT_VIDEO_AS_SCANNED = True
MAX_DIALOGUE_LINES = 6

# === 精度調整フラグ・しきい値 ===
FILTER_SINGING_EPISODES = True       # song カテゴリーの歌唱マーカー区間を自動除外
MEMBER_CHECK_MODE = "drop"           # "drop": 根拠なしを除外 / "warn": needs_checkフラグを付けて残す / "off": 無効
MEMBER_CHECK_CONTEXT_LINES = 20      # メンバー名の根拠を探す前後行数（±N行）

DEDUPE_TEASER_DUPLICATES = True      # 冒頭ダイジェストと本編の重複を統合
TEASER_MAX_START_SEC = 120.0         # 冒頭ダイジェストとみなす最大開始秒
MAIN_BODY_MIN_START_SEC = 180.0      # 本編とみなす最小開始秒
TEASER_SUMMARY_OVERLAP_TH = 0.33     # 要約2-gramのOverlap係数しきい値
GENERAL_SUMMARY_JACCARD_TH = 0.55    # 通常重複の2-gram Jaccard係数しきい値

# === 楽曲マスターリスト（全30曲） ===
KNOWN_SONGS = [
    # --- PERSES 楽曲・参加曲 ---
    "MY TIME",
    "TOUCHDOWN (ใกล้ดาว)",
    "Catch the Night",
    "BOUNCE",
    "มีเธอมีฉัน (Safe Zone)",
    "น่ารักน้อยลงหน่อย (Cuteless)",
    "คนใกล้ที่คิดไกล (Far Too Close)",
    "Beautiful",
    "BODYGUARD",
    "อย่าฝืน (Over)",
    "เล่นใจป้ะ? (Prompt Play)",
    "ONE SHOT",
    "เม้นหยอกๆ (Comment)",
    "ใจถึง (SPOIL!)",
    "ห้ามขยับจับนะ (FREEZE)",
    "KITTY SWAG",
    "อยู่คนเดียวยังไงไหว (OUR TIME)",
    "WAKE UP, DON'T WAIT (ไปกันต่อ)",
    "TURN ME ON",
    "ไม่แพ้ใคร (Hotter than ur X)",
    "NO PAIN NO GAIN",
    "Free Wifi",
    "บางกรอบ",
    "SMOOSH (บดส์)",

    # --- メンバー ソロ・コラボ・OST企画曲 ---
    "FLY",
    "YES ME, BABY (คืนนี้อยากได้กี่ครั้ง)",
    "ยกมือขึ้น",
    "Wanna Taste (ใจละลาย)",
    "CYCLE (การเริ่มต้นใหม่ ความรัก และการจากลา)",
    "Colorblind",
]

# 手動エイリアス（日本語訳・カタカナ・中国語版・自動字幕の誤記など）
SONG_ALIASES = {
    "マイタイム": "MY TIME",
    "マイ・タイム": "MY TIME",
    "タッチダウン": "TOUCHDOWN (ใกล้ดาว)",
    "キャッチザナイト": "Catch the Night",
    "キャッチ・ザ・ナイト": "Catch the Night",
    "バウンス": "BOUNCE",
    "セーフゾーン": "มีเธอมีฉัน (Safe Zone)",
    "ช่วยน่ารักน้อยลงหน่อย": "น่ารักน้อยลงหน่อย (Cuteless)",
    "你怎么这么可爱": "น่ารักน้อยลงหน่อย (Cuteless)",
    "cuteless chinese ver": "น่ารักน้อยลงหน่อย (Cuteless)",
    "キューティーレス": "น่ารักน้อยลงหน่อย (Cuteless)",
    "キュートレス": "น่ารักน้อยลงหน่อย (Cuteless)",
    "近づくほど遠くなる": "คนใกล้ที่คิดไกล (Far Too Close)",
    "ビューティフル": "Beautiful",
    "ボディガード": "BODYGUARD",
    "body": "BODYGUARD",
    "プロンプトプレイ": "เล่นใจป้ะ? (Prompt Play)",
    "ワンショット": "ONE SHOT",
    "เม้นหยอก": "เม้นหยอกๆ (Comment)",
    "コメント": "เม้นหยอกๆ (Comment)",
    "ห้ามขยับจับนาน": "ห้ามขยับจับนะ (FREEZE)",
    "フリーズ": "ห้ามขยับจับนะ (FREEZE)",
    "キティスワッグ": "KITTY SWAG",
    "キティースワッグ": "KITTY SWAG",
    "アワータイム": "อยู่คนเดียวยังไงไหว (OUR TIME)",
    "wake up don't wait": "WAKE UP, DON'T WAIT (ไปกันต่อ)",
    "wake up": "WAKE UP, DON'T WAIT (ไปกันต่อ)",
    "ターンミーオン": "TURN ME ON",
    "hotter than your x": "ไม่แพ้ใคร (Hotter than ur X)",
    "ノーペインノーゲイン": "NO PAIN NO GAIN",
    "free wi-fi": "Free Wifi",
    "フリーワイファイ": "Free Wifi",
    "スムーシュ": "SMOOSH (บดส์)",
    "スムッシュ": "SMOOSH (บดส์)",
    "yes me baby": "YES ME, BABY (คืนนี้อยากได้กี่ครั้ง)",
    "カラーブラインド": "Colorblind",
    "color blind": "Colorblind",
}

# 部分一致に使わず「完全一致のみ」で名寄せする曖昧な英単語
AMBIGUOUS_EXACT_ONLY_KEYS = {
    "beautiful", "body", "bounce", "comment", "cycle", "fly",
    "free wifi", "free wi-fi", "over", "spoil", "wake up",
}

# 6文字以下でも誤爆しにくいため部分一致を許可する固有名
SAFE_SHORT_CONTAIN_KEYS = {"smoosh"}

# === メンバー定義・エイリアス・根拠チェック用正規表現 ===
KNOWN_MEMBERS = ["JUNG", "NAY", "KRITTIN", "PALM", "PLUGGY"]

MEMBER_EXACT_ALIASES = {
    "JUNG": [
        "jung", "ジャン", "จั๋ง", "วิกร",
        "p'jung", "p' jung", "พี่จั๋ง",
        "ピジャン", "ピ・ジャン",
        "n'jung", "n' jung", "nong jung", "น้องจั๋ง",
        "ノンジャン", "ノン・ジャン",
    ],
    "NAY": [
        "nay", "ネー", "ネイ", "เน", "ณรัณ",
        "p'nay", "p' nay", "พี่เน",
        "ピネー", "ピ・ネー", "ピネイ", "ピ・ネイ",
        "n'nay", "n' nay", "nong nay", "น้องเน",
        "ノンネー", "ノン・ネー", "ノンネイ", "ノン・ネイ",
    ],
    "KRITTIN": [
        "krittin", "krit", "クリッティン", "クリット", "กฤติน",
        "p'krittin", "p' krittin", "p'krit", "p' krit", "พี่กฤติน", "พี่กฤต",
        "ピクリッティン", "ピ・クリッティン", "ピクリット", "ピ・クリット",
        "n'krittin", "n' krittin", "n'krit", "n' krit",
        "nong krittin", "nong krit", "น้องกฤติน", "น้องกฤต",
        "ノンクリッティン", "ノン・クリッティン", "ノンクリット", "ノン・クリット",
    ],
    "PALM": [
        "palm", "パーム", "ปาล์ม", "พีรวิชญ์",
        "n'palm", "n' palm", "nong palm", "น้องปาล์ม", "ノンパーム", "ノン・パーム",
        "p'palm", "p' palm", "พี่ปาล์ม", "ピパーム", "ピ・パーム",
    ],
    "PLUGGY": [
        "pluggy", "プラッギー", "プラグギー", "ปลั๊กกี้", "ธรากร",
        "ギー", "กี้",
        "n'pluggy", "n' pluggy", "nong pluggy", "น้องปลั๊กกี้",
        "ノンプラッギー", "ノン・プラッギー", "ノンプラグギー", "ノン・プラグギー",
        "p'pluggy", "p' pluggy", "พี่ปลั๊กกี้",
        "ピプラッギー", "ピ・プラッギー", "ピプラグギー", "ピ・プラグギー",
    ],
}

# 「ジャンル」「エネルギー」「คุกกี้」などの誤一致を防ぐ境界付きパターン
MEMBER_EVIDENCE_PATTERNS = {
    "JUNG": re.compile(
        r'(?<![a-z0-9])jung(?![a-z0-9])|(?<![ァ-ヴー])(?:(?:ピ|ノン)・?)?ジャン(?![ァ-ヴー])|จั๋ง|วิกร',
        re.IGNORECASE
    ),
    "NAY": re.compile(
        r'(?<![a-z0-9])nay(?![a-z0-9])|(?<![ァ-ヴー])(?:(?:ピ|ノン)・?)?(?:ネー|ネイ)(?![ァ-ヴー])|(?<![ก-๛])เน(?![ก-๛])|พี่เน|น้องเน|คุณเน|ณรัณ',
        re.IGNORECASE
    ),
    "KRITTIN": re.compile(
        r'(?<![a-z0-9])(?:krittin|krit)(?![a-z0-9])|クリッティン|クリット|กฤติน|พี่กฤต|น้องกฤต',
        re.IGNORECASE
    ),
    "PALM": re.compile(
        r'(?<![a-z0-9])palm(?![a-z0-9])|(?<![ァ-ヴー])(?:(?:ピ|ノン)・?)?パーム(?![ァ-ヴー])|ปาล์ม|พีรวิชญ์',
        re.IGNORECASE
    ),
    "PLUGGY": re.compile(
        r'(?<![a-z0-9])pluggy(?![a-z0-9])|プラッギー|プラグギー|ปลั๊กกี้|ธรากร|(?<![ァ-ヴー])ギー(?![ァ-ヴー])|พี่กี้|น้องกี้|(?<![ก-๛])กี้(?![ก-๛])',
        re.IGNORECASE
    ),
}

# 歌唱・歌詞パート検出用正規表現（「歌う」「歌詞」などのトーク表現には反応しない）
SINGING_LINE_RE = re.compile(
    r'(?:[♪🎵🎶]|(?:歌|唄)\s*[:：]|[(?:music|singing|song)]|（(?:音楽|歌唱?|BGM)）|\((?:music\vert{}singing)\))',
    re.IGNORECASE
)

# === テーマ定義マスター（あとからここにキーを足すだけで差分スキャン可能） ===
THEME_DEFINITIONS = {
    "song": {
        "description": (
            "楽曲に関する具体的なトーク（制作秘話、レコーディング、振り付けの苦労、MV撮影、ライブ中の裏話、曲への思い入れ・好きな理由など）。"
            "※歌唱・歌詞そのものや、ステージで歌っている最中の字幕は絶対に除外すること"
        ),
        "target_rule": (
            "タイ語・英語・日本語訳・略称のいずれかで言及されていても、次の正式表記に統一すること"
            "（リスト外の新曲・カバー曲は正式表記）"
        ),
        "normalize_list": KNOWN_SONGS,
    },
    "place": {
        "description": "メンバーが訪れた店・レストラン・カフェ・施設・国・地域・ロケ地に関する具体的な話",
        "target_rule": "店名や場所名（例：「サイアムのカフェ」「チェンマイ」「渋谷」など具体的に）",
        "normalize_list": None,
    },
    "member": {
        "description": "特定メンバーの個性・習慣・裏話・家族・趣味・メンバー間の関係性がわかるエピソード",
        "target_rule": (
            "該当するメンバー名1名（会話ログの前後文脈または動画タイトルに名前が明記されているメンバーのみ。"
            "話者が特定できない発言に推測で他メンバー名を割り当てないこと）"
        ),
        "normalize_list": KNOWN_MEMBERS,
    },
    "food": {
        "description": (
            "メンバーの好きな食べ物・苦手な食べ物・アレルギー・飲み物の好み・定番メニュー・料理や自炊・差し入れに関する具体的なエピソード。"
            "※単なる「お腹すいた」「ご飯を食べよう」「おいしい！」だけの一言や、店・場所の紹介自体が主役のトークは除外すること"
        ),
        "target_rule": (
            "料理名・飲み物名・食材名（一般的な表記に統一。例：「タイティー」「トムヤムクン」「コーヒー」など具体的に。"
            "特定の料理名がない食習慣トークの場合は「激辛」「自炊」「間食」のような短い食テーマ名）"
        ),
        "normalize_list": None,
    },
    "fashion": {
        "description": (
            "ステージ衣装・私服・靴・アクセサリー・ヘアメイク・ヘアカラー・タトゥー・スキンケア・スタイリングへのこだわりや裏話。"
            "※単なる「今日の服かわいい」「かっこいい」だけの短い褒め言葉は除外すること"
        ),
        "target_rule": (
            "アイテム名・要素名・コンセプト名（例：「ステージ衣装」「スニーカー」「タトゥー」「ヘアカラー」「私服」など。"
            "集計しやすさを保つため、メンバー名は入れないこと）"
        ),
        "normalize_list": None,
    },
    # ▼ あとから追加するテーマ候補（使いたい項目のコメントを外して実行）
    # 例: python 09_extract_episodes.py --themes pieces happening --dry-run

    # "pieces": {
    #     "description": (
    #         "ファン（PIECES）との交流・プレゼント・手紙・応援メッセージ・声援・イベントでの思い出・"
    #         "ファンへの感謝やお願い・線引きに関する具体的なエピソード。"
    #         "※動画冒頭や締めの定型挨拶（「ありがとう」「応援してね」だけの一言）は除外すること"
    #     ),
    #     "target_rule": (
    #         "話題の分類名に統一すること（例：「プレゼント」「感謝・絆」「ライブ・声援」「お願い・境界線」「イベント交流」など）"
    #     ),
    #     "normalize_list": None,
    # },
    # "happening": {
    #     "description": (
    #         "ライブ・フェス・海外遠征・撮影・練習・移動中・日常で起きたハプニング、トラブル、失敗談、"
    #         "珍事件、勘違い、体調アクシデントに関する具体的なエピソード。"
    #         "※単なる軽いツッコミや言い間違いだけの場面は除外すること"
    #     ),
    #     "target_rule": (
    #         "起きた場面の分類名に統一すること（例：「ライブ」「海外遠征」「撮影」「練習」「移動」「日常」など）"
    #     ),
    #     "normalize_list": None,
    # },
    # "collab": {
    #     "description": (
    #         "他アーティスト・共演者・先輩後輩・事務所仲間・友人・家族・スタッフなど、"
    #         "PERSESメンバー以外の人との交流やコラボ裏話、教えてもらったこと・影響を受けたことに関する具体的な話。"
    #         "※メンバー同士だけのやり取りや関係性は除外すること"
    #     ),
    #     "target_rule": (
    #         "相手のグループ名・個人名・または関係性（例：「家族」「友人」「スタッフ」「先輩アーティスト」など）"
    #     ),
    #     "normalize_list": None,
    # },
    # "japan": {
    #     "description": (
    #         "日本に関する具体的な言及（日本での公演・滞在・旅行・行ってみたい場所、日本食、"
    #         "日本のアニメ・音楽・カルチャー、日本語のフレーズ、日本のファンへのメッセージなど）。"
    #         "※短い日本語の挨拶（「こんにちは」「ありがとう」だけ等）は除外すること"
    #     ),
    #     "target_rule": (
    #         "話題の分類名または固有名詞（例：「日本の場所」「日本食」「日本語」「日本のエンタメ」「日本公演」「日本のファン」など）"
    #     ),
    #     "normalize_list": None,
    # },
    # # ※ japan と両方有効にすると日本関連が重複しやすいため、片方だけ使うのがおすすめ
    # "global": {
    #     "description": (
    #         "海外公演・海外遠征・旅行・滞在先での体験、異文化エピソード、現地のファンや街の印象、"
    #         "外国語でのやり取りに関する具体的な話。"
    #         "※単なる空港名や地名の読み上げだけは除外すること"
    #     ),
    #     "target_rule": (
    #         "国名・地域名（一般的な日本語表記または英語表記に統一。例：「日本」「中国」「台湾」「韓国」「インドネシア」など）"
    #     ),
    #     "normalize_list": None,
    # },
    # "culture": {
    #     "description": (
    #         "好きな映画・ドラマ・アニメ・漫画・本・ゲーム・アート・PERSES以外の音楽など、"
    #         "エンタメやカルチャーに関する好み・感想・影響を受けた作品の具体的な話。"
    #         "※単なるBGMやタイトルの一瞬の言及だけは除外すること"
    #     ),
    #     "target_rule": (
    #         "ジャンル名または作品名（例：「映画」「ドラマ」「アニメ」「漫画」「本」「ゲーム」「音楽」など、"
    #         "集計しやすさを優先するならジャンル名で統一すること）"
    #     ),
    #     "normalize_list": None,
    # },
    # "history": {
    #     "description": (
    #         "デビュー前の経歴・学生時代・モデルや練習生時代・グループ結成や初ライブの記憶、"
    #         "過去の挫折と乗り越えた経験・価値観が変わった転機・将来の夢やバケットリストに関する具体的な話。"
    #         "※現在の日常や単発イベントの感想は除外すること"
    #     ),
    #     "target_rule": (
    #         "時期・節目の分類名に統一すること（例：「デビュー前」「学生時代」「ターニングポイント」「挫折・転機」「将来の夢」など）"
    #     ),
    #     "normalize_list": None,
    # },
    # "lifestyle": {
    #     "description": (
    #         "休日の過ごし方・日常ルーティン・部屋のインテリアや模様替え・買い物やストレス発散法・"
    #         "筋トレや運動・睡眠・ペット・メンタルや体調管理など、私生活や習慣の具体的なエピソード。"
    #         "※食事の好みは food、衣服・メイク・タトゥー・スキンケアは fashion で扱うため除外すること"
    #     ),
    #     "target_rule": (
    #         "生活ジャンルの短いラベルに統一すること（例：「インテリア」「買い物」「筋トレ」「休日」「睡眠」「ペット」「ルーティン」など）"
    #     ),
    #     "normalize_list": None,
    # },
    # "language": {
    #     "description": (
    #         "タイ語のスラング・独特の言い回し・言葉遊び・あだ名の由来・言い間違いや誤解・"
    #         "英語や日本語や中国語など外国語に関するやり取りや学習トーク。"
    #         "※普通の会話や短い挨拶だけの箇所は除外すること"
    #     ),
    #     "target_rule": (
    #         "分類名（例：「スラング」「言葉遊び」「あだ名」「英語」「日本語」「中国語」など）"
    #     ),
    #     "normalize_list": None,
    # },
    # "work": {
    #     "description": (
    #         "楽曲制作・レコーディング・MV撮影以外の仕事に関する裏話や感想"
    #         "（CM・広告・アンバサダー・モデル・俳優・MC・バラエティ企画・フェス・ファンコンの準備や舞台裏など）。"
    #         "※曲そのものの制作秘話や振り付け裏話は song で扱うため除外すること"
    #     ),
    #     "target_rule": (
    #         "仕事種別の短い分類名に統一すること（例：「CM・PR」「モデル」「俳優」「MC」「バラエティ」「フェス」「ファンコン」「雑誌」など）"
    #     ),
    #     "normalize_list": None,
    # },
}

# === APIキー管理 ===
API_KEYS = []
current_key_index = 0
exhausted_keys = set()
last_api_call_time = 0.0


# === 正規化・マッチャー構築 ===
def clean_lookup_key(raw):
    text = unicodedata.normalize("NFKC", str(raw or ""))
    text = text.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    text = text.strip().strip("「」『』\"'・:：-–—")
    text = re.sub(r'\s+', ' ', text).strip()
    return text.lower()


def is_primarily_ascii(text):
    alpha = [c for c in text if c.isalpha()]
    if not alpha:
        return False
    ascii_alpha = [c for c in alpha if ord(c) < 128]
    return len(ascii_alpha) / len(alpha) >= 0.7


def build_song_matcher():
    exact_map = {}
    contain_candidates = {}

    def register_key(key_raw, canonical, allow_contain=True):
        k = clean_lookup_key(key_raw)
        if not k:
            return
        exact_map[k] = canonical
        k_nopunct = re.sub(r'[!?.,]+$', '', k).strip()
        if k_nopunct:
            exact_map[k_nopunct] = canonical

        if not allow_contain:
            return
        for cand in (k, k_nopunct):
            if not cand or cand in AMBIGUOUS_EXACT_ONLY_KEYS:
                continue
            if cand in SAFE_SHORT_CONTAIN_KEYS:
                contain_candidates[cand] = canonical
            elif is_primarily_ascii(cand):
                if len(cand) >= 7 or (' ' in cand and len(cand) >= 6):
                    contain_candidates[cand] = canonical
            else:
                # タイ語・日本語・中国語は5文字以上を部分一致対象にする
                if len(cand) >= 5:
                    contain_candidates[cand] = canonical

    for song in KNOWN_SONGS:
        register_key(song, song, allow_contain=True)
        # カッコ前のメイン名とカッコ内サブ名を自動登録
        m = re.match(r'^(.+?)\s*\((.+?)\)\s*$', song)
        if m:
            register_key(m.group(1), song, allow_contain=True)
            register_key(m.group(2), song, allow_contain=True)

    for alias, canonical in SONG_ALIASES.items():
        if canonical in KNOWN_SONGS:
            register_key(alias, canonical, allow_contain=True)

    contain_rules = []
    for key in sorted(contain_candidates.keys(), key=len, reverse=True):
        canonical = contain_candidates[key]
        if is_primarily_ascii(key):
            pat = re.compile(rf'(?<![a-z0-9]){re.escape(key)}(?![a-z0-9])', re.IGNORECASE)
        else:
            pat = re.compile(re.escape(key), re.IGNORECASE)
        contain_rules.append((pat, canonical))

    return exact_map, contain_rules


SONG_EXACT_MAP, SONG_CONTAIN_RULES = build_song_matcher()

MEMBER_EXACT_MAP = {}
for canonical_member, aliases in MEMBER_EXACT_ALIASES.items():
    for al in aliases:
        MEMBER_EXACT_MAP[clean_lookup_key(al)] = canonical_member


def normalize_song_target(raw_target):
    cleaned = clean_lookup_key(raw_target)
    if not cleaned:
        return ""

    # 1. 完全一致（記号除去含む）
    for cand in (cleaned, re.sub(r'[!?.,]+$', '', cleaned).strip()):
        if cand in SONG_EXACT_MAP:
            return SONG_EXACT_MAP[cand]

    # 2. カッコ内の英語名やカッコ前タイトルの完全一致（例: ช่วยน่ารักน้อยลงหน่อย (Cuteless)）
    m = re.match(r'^(.+?)\s*\((.+?)\)\s*$', cleaned)
    if m:
        for part in (m.group(2), m.group(1)):
            p_clean = part.strip()
            p_nopunct = re.sub(r'[!?.,]+$', '', p_clean).strip()
            if p_clean in SONG_EXACT_MAP:
                return SONG_EXACT_MAP[p_clean]
            if p_nopunct in SONG_EXACT_MAP:
                return SONG_EXACT_MAP[p_nopunct]

    # 3. 安全な部分一致（最長一致優先）
    for pat, canonical in SONG_CONTAIN_RULES:
        if pat.search(cleaned):
            return canonical

    # リスト外の新曲・カバー曲は元の表記（整形済み）を返す
    return re.sub(r'\s+', ' ', unicodedata.normalize("NFKC", str(raw_target or "")).strip().strip("「」『』"))


def normalize_member_target(raw_target):
    cleaned = clean_lookup_key(raw_target)
    if not cleaned:
        return ""
    if cleaned in MEMBER_EXACT_MAP:
        return MEMBER_EXACT_MAP[cleaned]
    upper = cleaned.upper()
    if upper in KNOWN_MEMBERS:
        return upper
    return str(raw_target or "").strip()


def normalize_target(raw_target, category):
    if category == "song":
        return normalize_song_target(raw_target)
    if category == "member":
        return normalize_member_target(raw_target)
    return re.sub(r'\s+', ' ', str(raw_target or "")).strip()


# === 根拠チェック・歌唱チェック・重複判定 ===
def is_singing_episode(start_id, end_id, items=None, dialogue_text=""):
    """songカテゴリー向け：歌唱・歌詞マーカー（歌：、♪ 等）が主体の区間を判定する"""
    if items is not None and 0 <= start_id <= end_id < len(items):
        span_len = end_id - start_id + 1
        hits = 0
        for i in range(start_id, end_id + 1):
            t = items[i].get("text", "")
            o = items[i].get("orig", "")
            if SINGING_LINE_RE.search(t) or SINGING_LINE_RE.search(o):
                hits += 1
        if hits >= 2 or (span_len > 0 and hits / span_len >= 0.4):
            return True

    if dialogue_text:
        matches = SINGING_LINE_RE.findall(dialogue_text)
        if len(matches) >= 2:
            return True
    return False


def has_member_evidence(member_name, original_title, start_id, end_id, items=None, dialogue_text=""):
    """指定メンバーの名前・愛称がタイトル、または該当シーン前後±N行に存在するか確認する"""
    pat = MEMBER_EVIDENCE_PATTERNS.get(member_name)
    if not pat:
        return False

    if pat.search(str(original_title or "")):
        return True
    if pat.search(str(dialogue_text or "")):
        return True

    if items and len(items) > 0:
        lo = max(0, int(start_id) - MEMBER_CHECK_CONTEXT_LINES)
        hi = min(len(items) - 1, int(end_id) + MEMBER_CHECK_CONTEXT_LINES)
        for i in range(lo, hi + 1):
            if pat.search(items[i].get("text", "")) or pat.search(items[i].get("orig", "")):
                return True
    return False


_STOP_PHRASES_RE = re.compile(
    r'(?:ている|ており|ていた|という|ことが|ことに|ことで|について|に関して|語っている|振り返っている|話している|紹介している)'
)


def make_char_bigrams(text):
    t = unicodedata.normalize("NFKC", str(text or "")).lower()
    t = _STOP_PHRASES_RE.sub("", t)
    t = re.sub(r'[\s、。・「」『』（）()\[\]【】!?！？,.…・:：\-–—]+', '', t)
    if len(t) < 2:
        return set()
    return {t[i:i + 2] for i in range(len(t) - 1)}


def summary_overlap_coeff(s1, s2):
    g1 = make_char_bigrams(s1)
    g2 = make_char_bigrams(s2)
    min_len = min(len(g1), len(g2))
    if min_len < 10:
        return 0.0
    return len(g1 & g2) / min_len


def summary_jaccard(s1, s2):
    g1 = make_char_bigrams(s1)
    g2 = make_char_bigrams(s2)
    union = len(g1 | g2)
    if union == 0:
        return 0.0
    return len(g1 & g2) / union


def choose_better_episode(ep_a, ep_b):
    """重複している2件のうち残す方を返す"""
    sa = float(ep_a.get("start") or 0.0)
    sb = float(ep_b.get("start") or 0.0)
    # 一方が冒頭ダイジェスト、もう一方が本編なら本編側（開始が遅い方）を優先
    if (sa <= TEASER_MAX_START_SEC and sb >= MAIN_BODY_MIN_START_SEC):
        return ep_b
    if (sb <= TEASER_MAX_START_SEC and sa >= MAIN_BODY_MIN_START_SEC):
        return ep_a
    # それ以外はセリフ量が詳しい方（同程度なら早い方）を採用
    da = len(str(ep_a.get("dialogue") or ""))
    db = len(str(ep_b.get("dialogue") or ""))
    if db > da:
        return ep_b
    return ep_a


def dedupe_episodes_for_video(video_episodes, verbose=False):
    """1動画内のエピソードからID重複・冒頭ダイジェスト重複・酷似要約を統合する"""
    if len(video_episodes) <= 1:
        return video_episodes, 0

    kept = []
    removed_count = 0

    # 開始秒の降順（本編側を先に見る）で判定するとティーザーを落としやすい
    ordered = sorted(video_episodes, key=lambda e: float(e.get("start") or 0.0), reverse=True)

    for cand in ordered:
        cand_cat = cand.get("category")
        cand_target = str(cand.get("target") or "").strip().lower()
        cand_s_id = int(cand.get("start_id", -1))
        cand_e_id = int(cand.get("end_id", -1))
        cand_start = float(cand.get("start") or 0.0)
        cand_sum = cand.get("summary", "")

        matched_idx = None
        reason = ""

        for idx, ex in enumerate(kept):
            if ex.get("category") != cand_cat:
                continue
            if str(ex.get("target") or "").strip().lower() != cand_target:
                continue

            ex_s_id = int(ex.get("start_id", -1))
            ex_e_id = int(ex.get("end_id", -1))
            ex_start = float(ex.get("start") or 0.0)
            ex_sum = ex.get("summary", "")

            # 1. ID範囲の重なり（チャンクオーバーラップ等）
            if cand_s_id >= 0 and ex_s_id >= 0 and not (cand_e_id < ex_s_id or cand_s_id > ex_e_id):
                matched_idx = idx
                reason = "ID重複"
                break

            # 2. 冒頭ダイジェスト（<=120s）と本編（>=180s）の重複
            if DEDUPE_TEASER_DUPLICATES:
                is_teaser_pair = (
                    (cand_start <= TEASER_MAX_START_SEC and ex_start >= MAIN_BODY_MIN_START_SEC)
                    or (ex_start <= TEASER_MAX_START_SEC and cand_start >= MAIN_BODY_MIN_START_SEC)
                )
                if is_teaser_pair and summary_overlap_coeff(cand_sum, ex_sum) >= TEASER_SUMMARY_OVERLAP_TH:
                    matched_idx = idx
                    reason = "冒頭ダイジェスト重複"
                    break

            # 3. 同一動画内のほぼ同一な要約重複
            if summary_jaccard(cand_sum, ex_sum) >= GENERAL_SUMMARY_JACCARD_TH:
                matched_idx = idx
                reason = "要約重複"
                break

        if matched_idx is not None:
            winner = choose_better_episode(kept[matched_idx], cand)
            loser = cand if winner is kept[matched_idx] else kept[matched_idx]
            kept[matched_idx] = winner
            removed_count += 1
            if verbose:
                print(
                    f"   🧹 [{cand.get('video_id')}] {reason}を統合: "
                    f"除外 {loser.get('timestamp')} ({loser.get('target')}) "
                    f"→ 採用 {winner.get('timestamp')}"
                )
        else:
            kept.append(cand)

    kept.sort(key=lambda e: float(e.get("start") or 0.0))
    return kept, removed_count


# === APIキー・ファイル入出力 ===
def init_api_keys():
    global API_KEYS
    api_keys_str = os.getenv("GEMINI_API_KEYS")
    if not api_keys_str:
        raise ValueError("エラー: .envファイルに GEMINI_API_KEYS が設定されていません。")
    normalized_keys_str = api_keys_str.replace("\\n", "\n")
    API_KEYS = [
        k.strip(' "\'')
        for k in re.split(r'[,\r\n]+', normalized_keys_str)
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


def load_json(path, default_val=None):
    if not os.path.exists(path):
        return default_val if default_val is not None else {}
    with open(path, 'r', encoding='utf-8') as f:
        return json.load(f)


def load_episode_index(path):
    data = load_json(path, {})
    if not isinstance(data, dict):
        return {"scanned": {}, "episodes": []}
    scanned = data.get("scanned") if isinstance(data.get("scanned"), dict) else {}
    episodes = data.get("episodes") if isinstance(data.get("episodes"), list) else []
    return {"scanned": scanned, "episodes": episodes}


def save_episode_index(path, index_data):
    """scannedとepisodesを整列し、一時ファイル経由で安全に保存する"""
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    sorted_scanned = {
        vid: sorted(set(str(t) for t in themes))
        for vid, themes in sorted(index_data["scanned"].items())
    }
    episodes = list(index_data["episodes"])
    episodes.sort(key=lambda ep: (str(ep.get("video_id") or ""), float(ep.get("start") or 0.0)))
    episodes.sort(key=lambda ep: str(ep.get("published_at") or ""), reverse=True)

    out = {"scanned": sorted_scanned, "episodes": episodes}
    tmp_path = path + ".tmp"
    with open(tmp_path, 'w', encoding='utf-8') as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    os.replace(tmp_path, path)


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

    candidates = [text, re.sub(r',\s*([}\]])', r'\1', text)]
    brace_start = text.find("{")
    brace_end = text.rfind("}")
    if brace_start != -1 and brace_end > brace_start:
        sliced = text[brace_start:brace_end + 1]
        candidates.append(sliced)
        candidates.append(re.sub(r',\s*([}\]])', r'\1', sliced))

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


def format_timestamp(seconds):
    total_sec = max(0, int(round(float(seconds))))
    h = total_sec // 3600
    m = (total_sec % 3600) // 60
    s = total_sec % 60
    if h > 0:
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m:02d}:{s:02d}"


def extract_transcript_items(video_id):
    t_path = os.path.join(TRANSCRIPTS_DIR, f"video_{video_id}.json")
    if not os.path.exists(t_path):
        return []
    data = load_json(t_path, {})
    transcript = data.get("transcript", [])
    items = []
    for item in transcript:
        trans = item.get("translations", {})
        ja_text = trans.get("ja", "").strip()
        orig_text = item.get("text", "").strip()
        display_text = ja_text if ja_text else orig_text
        if not display_text:
            continue
        try:
            start_sec = float(item.get("start", 0))
        except (ValueError, TypeError):
            start_sec = 0.0
        items.append({
            "id": len(items),
            "start": start_sec,
            "orig": orig_text,
            "text": display_text,
        })
    return items


def build_video_block(video_id, original_title, items):
    lines = []
    for x in items:
        is_sing = SINGING_LINE_RE.search(x["text"]) or SINGING_LINE_RE.search(x["orig"])
        tag = " 【歌唱/歌詞→song抽出禁止】" if is_sing else ""
        lines.append(f"[ID: {x['id']}] ({format_timestamp(x['start'])}) {x['text']}{tag}")
    log_text = "\n".join(lines)
    return (
        f"=== VIDEO_START: {video_id} | TITLE: {original_title} ===\n"
        f"{log_text}\n"
        f"=== VIDEO_END: {video_id} ==="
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
            line = f"[ID: {x['id']}] ({format_timestamp(x['start'])}) {x['text']}"
            line_len = len(line) + 1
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


# === プロンプト生成・抽出 ===
def build_extraction_prompt(batch_text, theme_keys):
    category_lines = []
    for idx, key in enumerate(theme_keys, start=1):
        t_def = THEME_DEFINITIONS[key]
        rule_text = t_def["target_rule"]
        norm_list = t_def.get("normalize_list")
        if norm_list:
            rule_text += f"：[{', '.join(norm_list)}]"
        category_lines.append(
            f'{idx}. "{key}" : {t_def["description"]}\n'
            f'   - `target`: {rule_text}'
        )
    categories_block = "\n".join(category_lines)
    category_union = " | ".join(theme_keys)

    return f"""あなたはタイの5人組ボーイズグループ「PERSES」のアーカイブデータベース構築担当です。
以下のID付き会話ログ（複数動画が含まれる場合あり）から、指定されたカテゴリーに該当する**具体的なトーク・エピソード**だけを抽出し、JSON形式のみで出力してください。

【今回抽出するカテゴリー（category）】
{categories_block}

【厳守ルール（ノイズ・誤抽出の防止）】
1. **歌唱・歌詞パートの徹底除外（最重要）**:
   - ライブやステージで歌っているだけの字幕、`【歌唱/歌詞→song抽出禁止】` タグ付きの行、歌詞そのものが並んでいる区間は**絶対に `song` として抽出しないこと**。
   - 歌詞が流れているだけの場面を「歌詞や世界観について語っている」「楽曲のパフォーマンスを披露した」と言い換えて出力することも禁止。
   - 抽出してよいのは、曲の**制作秘話・レコーディング・振り付けの苦労・MV撮影・ライブ後の振り返り・感想・思い入れ**など、話し言葉で語っているトーク場面のみ。
2. **冒頭ダイジェスト（予告）と本編の重複回避**:
   - 動画の冒頭（開始直後〜2分程度）にあるハイライト・予告切り抜き（ティーザー）シーンは抽出せず、本編側で詳しく話している箇所のみを1回だけ抽出すること。
   - 同一動画内で実質的に同じエピソードを2回以上出力しないこと。
3. **メンバー名の推測禁止（最重要）**:
   - `member` カテゴリーの `target` には、該当発言の前後文脈または動画タイトルに名前が明記されているメンバーのみを指定すること。
   - 名前が不明な発言に推測や消去法で他メンバーの名前を割り当てないこと（例：特定メンバーのソロインタビュー動画で他メンバー名が出ていないのに別メンバー名にする等）。迷う場合は出力しないこと。
4. **一般ルール**:
   - 挨拶や単なる曲紹介（「次は〇〇を歌います」だけ等）は除外すること。
   - 今回指定されていないカテゴリーは出力しないこと。該当が1件もない動画は出力に含めないこと（全体で0件なら `"episodes": []`）。
   - ログにない事実の捏造は絶対にしないこと。
   - 固有名詞は英語表記で統一すること（PERSES, PIECES, JUNG, NAY, KRITTIN, PALM, PLUGGY）。
   - `video_id` は `VIDEO_START:` の直後に書かれたIDをそのまま転記すること。
   - `start_id` と `end_id` は該当動画ログにある実在の行番号（最大{MAX_DIALOGUE_LINES}行程度）を指定すること。

【出力JSONフォーマット】
{{
  "episodes": [
    {{
      "video_id": "動画ID",
      "category": "{category_union}",
      "target": "正規化した対象名",
      "summary": "どんなエピソードか（40〜80文字程度で具体的に）",
      "start_id": 12,
      "end_id": 16
    }}
  ]
}}

【会話ログ】
{batch_text}
"""


def extract_episodes_from_text(batch_text, theme_keys):
    prompt = build_extraction_prompt(batch_text, theme_keys)
    raw = call_gemini_with_retry(prompt, response_mime_type="application/json")
    parsed = parse_and_fix_json(raw)
    if not isinstance(parsed, dict):
        return None
    episodes = parsed.get("episodes")
    if not isinstance(episodes, list):
        return None
    return episodes


def build_episode_record(ep_raw, meta_map, items_map, allowed_themes):
    if not isinstance(ep_raw, dict):
        return None

    vid = str(ep_raw.get("video_id") or "").strip()
    if vid not in meta_map or vid not in items_map:
        return None

    category = str(ep_raw.get("category") or "").strip().lower()
    if category not in allowed_themes:
        return None

    target = normalize_target(ep_raw.get("target"), category)
    summary = re.sub(r'\s+', ' ', str(ep_raw.get("summary") or "")).strip()
    if not target or not summary:
        return None

    # member は正規の5名のみ許可
    if category == "member" and target not in KNOWN_MEMBERS:
        print(f"   ⏭️ [{vid}] 未定義のmember対象を除外: {target}")
        return None

    start_id = ep_raw.get("start_id")
    end_id = ep_raw.get("end_id")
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

    quote_parts = []
    orig_parts = []
    for i in range(start_id, end_id + 1):
        line_text = items[i]["text"].strip().strip("「」")
        if line_text:
            quote_parts.append(f"「{line_text}」")
        orig_text = items[i]["orig"].strip().strip("「」")
        if orig_text:
            orig_parts.append(f"「{orig_text}」")
    if not quote_parts:
        return None

    dialogue_str = "".join(quote_parts)
    orig_dialogue_str = "".join(orig_parts)
    meta = meta_map[vid]

    # 歌唱・歌詞パートの後段ガード
    if FILTER_SINGING_EPISODES and category == "song":
        if is_singing_episode(start_id, end_id, items=items, dialogue_text=dialogue_str):
            print(f"   🎵 [{vid}] 歌唱・歌詞パートを除外: {format_timestamp(items[start_id]['start'])} ({target})")
            return None

    # メンバー根拠チェック（タイトルまたは前後±20行）
    needs_check = False
    if category == "member" and MEMBER_CHECK_MODE != "off":
        ok = has_member_evidence(target, meta["original_title"], start_id, end_id, items=items, dialogue_text=dialogue_str)
        if not ok:
            if MEMBER_CHECK_MODE == "drop":
                print(f"   👤 [{vid}] 名前根拠が見つからないmember割当を除外: {format_timestamp(items[start_id]['start'])} ({target})")
                return None
            elif MEMBER_CHECK_MODE == "warn":
                print(f"   ⚠️ [{vid}] 名前根拠未確認 (要確認フラグ付与): {format_timestamp(items[start_id]['start'])} ({target})")
                needs_check = True

    chosen_start = items[start_id]["start"]
    rec = {
        "video_id": vid,
        "published_at": meta["published_at"],
        "original_title": meta["original_title"],
        "category": category,
        "target": target,
        "summary": summary,
        "timestamp": format_timestamp(chosen_start),
        "start": round(chosen_start, 2),
        "start_id": start_id,
        "end_id": end_id,
        "dialogue": dialogue_str,
        "orig_dialogue": orig_dialogue_str,
    }
    if needs_check:
        rec["needs_check"] = True
    return rec


def merge_and_dedupe_episodes(existing_episodes, new_episodes, verbose=True):
    """新規抽出分を既存リストへ統合し、対象動画単位で重複整理する"""
    by_vid = defaultdict(list)
    affected_vids = set()

    for ep in existing_episodes:
        by_vid[ep.get("video_id")].append(ep)
    for ep in new_episodes:
        vid = ep.get("video_id")
        by_vid[vid].append(ep)
        affected_vids.add(vid)

    merged_list = []
    before_affected = sum(len(ep_list) for vid, ep_list in by_vid.items() if vid in affected_vids)
    # ※正確な新規純増数は別途計算
    prev_total = len(existing_episodes)

    for vid, ep_list in by_vid.items():
        if vid in affected_vids:
            deduped, _ = dedupe_episodes_for_video(ep_list, verbose=verbose)
            merged_list.extend(deduped)
        else:
            merged_list.extend(ep_list)

    added_net = len(merged_list) - prev_total
    return merged_list, added_net


def pack_entries_into_batches(entries, max_chars=PACK_CHAR_LIMIT):
    batches = []
    current_batch = []
    current_len = 0
    for entry in entries:
        block_len = len(entry["block"]) + 2
        if current_batch and (current_len + block_len > max_chars):
            batches.append(current_batch)
            current_batch = [entry]
            current_len = block_len
        else:
            current_batch.append(entry)
            current_len += block_len
    if current_batch:
        batches.append(current_batch)
    return batches


def process_batch_with_fallback(batch_entries, theme_keys):
    batch_text = "\n\n".join(e["block"] for e in batch_entries)
    raw_episodes = extract_episodes_from_text(batch_text, theme_keys)

    if raw_episodes is None:
        if len(batch_entries) > 1:
            mid = len(batch_entries) // 2
            print(f"   ⚠️ JSON解析に失敗したため、バッチを {mid}本 / {len(batch_entries) - mid}本 に分割して再試行します...")
            ok_left, eps_left = process_batch_with_fallback(batch_entries[:mid], theme_keys)
            ok_right, eps_right = process_batch_with_fallback(batch_entries[mid:], theme_keys)
            return ok_left | ok_right, eps_left + eps_right
        else:
            vid = batch_entries[0]["vid"]
            print(f"   ⚠️ [{vid}] の抽出またはJSONパースに失敗しました（次回再試行対象）。")
            return set(), []

    meta_map = {e["vid"]: e["meta"] for e in batch_entries}
    items_map = {e["vid"]: e["items"] for e in batch_entries}
    allowed = set(theme_keys)

    valid_episodes = []
    for ep_raw in raw_episodes:
        rec = build_episode_record(ep_raw, meta_map, items_map, allowed)
        if rec:
            valid_episodes.append(rec)

    succeeded_vids = {e["vid"] for e in batch_entries}
    return succeeded_vids, valid_episodes


def process_long_video(entry, theme_keys):
    vid = entry["vid"]
    meta = entry["meta"]
    items = entry["items"]
    chunks = split_items_into_chunks(items, CHUNK_CHAR_LIMIT, CHUNK_OVERLAP_LINES)
    print(f"\n📚 超長尺動画 [{vid}] {meta['original_title']} ({len(entry['block']):,}文字 -> {len(chunks)}チャンク)")

    meta_map = {vid: meta}
    items_map = {vid: items}
    allowed = set(theme_keys)

    valid_episodes = []
    all_chunks_ok = True

    for idx, chunk_items in enumerate(chunks, start=1):
        print(f"   - チャンク {idx}/{len(chunks)} を解析中 (ID {chunk_items[0]['id']}〜{chunk_items[-1]['id']})...")
        chunk_block = build_video_block(vid, meta["original_title"], chunk_items)
        raw_episodes = extract_episodes_from_text(chunk_block, theme_keys)
        if raw_episodes is None:
            print(f"   ⚠️ チャンク {idx}/{len(chunks)} の抽出に失敗しました（動画全体は未走査扱いで再試行可能）。")
            all_chunks_ok = False
            continue
        for ep_raw in raw_episodes:
            rec = build_episode_record(ep_raw, meta_map, items_map, allowed)
            if rec:
                valid_episodes.append(rec)

    return all_chunks_ok, valid_episodes


def clean_existing_index(index_data):
    """API通信ゼロで既存 09_episode_index.json に名寄せ・歌唱除外・根拠チェック・重複統合を適用する"""
    episodes = index_data["episodes"]
    items_cache = {}
    cleaned = []

    stats = {
        "normalized_target": 0,
        "dropped_singing": 0,
        "dropped_member_invalid": 0,
        "dropped_member_evidence": 0,
        "flagged_member_check": 0,
        "added_orig_dialogue": 0,
        "deduped": 0,
    }

    for ep in episodes:
        rec = dict(ep)
        vid = str(rec.get("video_id") or "")
        cat = str(rec.get("category") or "").strip().lower()
        old_target = str(rec.get("target") or "").strip()
        new_target = normalize_target(old_target, cat)
        if new_target != old_target:
            print(f"   🏷️ [{vid}] 名寄せ: {old_target} → {new_target}")
            rec["target"] = new_target
            stats["normalized_target"] += 1

        if vid not in items_cache:
            items_cache[vid] = extract_transcript_items(vid)
        items = items_cache[vid]

        s_id = int(rec.get("start_id", -1))
        e_id = int(rec.get("end_id", -1))
        dialogue_str = str(rec.get("dialogue") or "")

        # orig_dialogue の補完
        if not rec.get("orig_dialogue") and items and 0 <= s_id <= e_id < len(items):
            orig_parts = [
                f"「{items[i]['orig'].strip().strip('「」')}」"
                for i in range(s_id, e_id + 1)
                if items[i]["orig"].strip().strip("「」")
            ]
            if orig_parts:
                rec["orig_dialogue"] = "".join(orig_parts)
                stats["added_orig_dialogue"] += 1

        # 歌唱・歌詞除外
        if FILTER_SINGING_EPISODES and cat == "song":
            if is_singing_episode(s_id, e_id, items=items, dialogue_text=dialogue_str):
                print(f"   🎵 [{vid}] 歌唱・歌詞除外: {rec.get('timestamp')} ({rec['target']})")
                stats["dropped_singing"] += 1
                continue

        # メンバー検証・根拠チェック
        if cat == "member":
            if rec["target"] not in KNOWN_MEMBERS:
                print(f"   ⏭️ [{vid}] 未定義member除外: {rec['target']}")
                stats["dropped_member_invalid"] += 1
                continue
            if MEMBER_CHECK_MODE != "off":
                ok = has_member_evidence(
                    rec["target"], rec.get("original_title", ""),
                    s_id, e_id, items=items, dialogue_text=dialogue_str
                )
                if not ok:
                    if MEMBER_CHECK_MODE == "drop":
                        print(f"   👤 [{vid}] member根拠なし除外: {rec.get('timestamp')} ({rec['target']})")
                        stats["dropped_member_evidence"] += 1
                        continue
                    elif MEMBER_CHECK_MODE == "warn":
                        rec["needs_check"] = True
                        stats["flagged_member_check"] += 1

        cleaned.append(rec)

    # 動画ごとに重複統合
    by_vid = defaultdict(list)
    for rec in cleaned:
        by_vid[rec.get("video_id")].append(rec)

    final_episodes = []
    for vid, ep_list in by_vid.items():
        deduped, removed = dedupe_episodes_for_video(ep_list, verbose=True)
        final_episodes.extend(deduped)
        stats["deduped"] += removed

    index_data["episodes"] = final_episodes
    return stats


def parse_args():
    parser = argparse.ArgumentParser(
        description="PERSES transcript からテーマ別エピソードを差分抽出して台帳JSONに蓄積します。"
    )
    parser.add_argument("--themes", nargs="+", help="走査対象テーマを限定（例: --themes song place）")
    parser.add_argument("--rescan", nargs="+", help="指定テーマの既存結果とフラグを削除して再抽出（例: --rescan song member）")
    parser.add_argument("--limit", type=int, default=None, help="今回の実行で走査する最大動画本数")
    parser.add_argument("--dry-run", action="store_true", help="APIを呼ばず、対象数とバッチ数の見積もりのみ表示")
    parser.add_argument("--clean", action="store_true", help="APIを呼ばず、既存09_episode_index.jsonへ名寄せ・除外・重複統合のみ適用")
    return parser.parse_args()


def main():
    args = parse_args()
    index_data = load_episode_index(OUTPUT_JSON_PATH)

    # --clean: API消費ゼロで既存データを整備
    if args.clean:
        before_count = len(index_data["episodes"])
        print(f"🧹 既存データクリーニング開始: {OUTPUT_JSON_PATH} ({before_count}件)")
        stats = clean_existing_index(index_data)
        save_episode_index(OUTPUT_JSON_PATH, index_data)
        after_count = len(index_data["episodes"])
        print(
            f"✅ クリーニング完了: {before_count}件 → {after_count}件\n"
            f"   名寄せ修正: {stats['normalized_target']}件 / "
            f"orig補完: {stats['added_orig_dialogue']}件 / "
            f"歌唱除外: {stats['dropped_singing']}件 / "
            f"member根拠なし除外: {stats['dropped_member_evidence']}件 / "
            f"未定義member除外: {stats['dropped_member_invalid']}件 / "
            f"要確認フラグ: {stats['flagged_member_check']}件 / "
            f"重複統合: {stats['deduped']}件"
        )
        return

    all_defined_themes = set(THEME_DEFINITIONS.keys())
    for name_list, flag in [(args.themes, "--themes"), (args.rescan, "--rescan")]:
        if name_list:
            unknown = [t for t in name_list if t not in all_defined_themes]
            if unknown:
                print(f"❌ {flag} に未定義のテーマが含まれています: {', '.join(unknown)}")
                print(f"   定義済みテーマ: {', '.join(sorted(all_defined_themes))}")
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
        f"🚀 テーマ別エピソード差分抽出を開始します "
        f"(モデル: {MODEL_NAME} / 対象テーマ: {', '.join(sorted(target_themes))})"
    )

    videos = load_json(VIDEOS_JSON_PATH, [])
    if not videos:
        print(f"❌ {VIDEOS_JSON_PATH} が見つからないか空です。")
        return

    status_data = load_json(STATUS_FILE_PATH, {})
    videos_status = status_data.get("videos", {})

    scanned_map = index_data["scanned"]
    episodes_list = index_data["episodes"]

    if args.rescan:
        rescan_set = set(args.rescan)
        before_ep_count = len(episodes_list)
        episodes_list = [ep for ep in episodes_list if ep.get("category") not in rescan_set]
        index_data["episodes"] = episodes_list
        for vid in list(scanned_map.keys()):
            remaining = [t for t in scanned_map[vid] if t not in rescan_set]
            if remaining:
                scanned_map[vid] = remaining
            else:
                del scanned_map[vid]
        print(
            f"♻️ 再スキャン準備: {', '.join(sorted(rescan_set))} をリセット "
            f"(削除エピソード: {before_ep_count - len(episodes_list)}件)"
        )
        if not args.dry_run:
            save_episode_index(OUTPUT_JSON_PATH, index_data)

    def get_priority(v):
        return videos_status.get(v.get("id", ""), {}).get("priority", 999999)

    sorted_videos = sorted(videos, key=get_priority)

    single_pass_groups = defaultdict(list)
    long_video_entries = []
    skipped_hidden = 0
    skipped_done = 0
    skipped_empty = 0
    skipped_short = 0
    queued_count = 0

    for video in sorted_videos:
        vid = video.get("id")
        if not vid:
            continue
        if "#HIDDEN" in video.get("keywords", []):
            skipped_hidden += 1
            continue

        done_themes = set(scanned_map.get(vid, []))
        missing_themes = sorted(target_themes - done_themes)
        if not missing_themes:
            skipped_done += 1
            continue

        items = extract_transcript_items(vid)
        if not items:
            skipped_empty += 1
            continue

        total_chars = sum(len(x["text"]) for x in items)
        if total_chars < MIN_TRANSCRIPT_CHARS:
            skipped_short += 1
            if MARK_SHORT_VIDEO_AS_SCANNED and not args.dry_run:
                scanned_map[vid] = sorted(done_themes | set(missing_themes))
            continue

        if args.limit is not None and queued_count >= args.limit:
            break

        meta = {
            "id": vid,
            "published_at": video.get("published_at") or "",
            "original_title": video.get("original_title", ""),
        }
        block = build_video_block(vid, meta["original_title"], items)
        entry = {
            "vid": vid,
            "meta": meta,
            "items": items,
            "block": block,
            "missing": tuple(missing_themes),
        }

        if len(block) > SINGLE_PASS_CHAR_LIMIT:
            long_video_entries.append(entry)
        else:
            single_pass_groups[tuple(missing_themes)].append(entry)
        queued_count += 1

    if skipped_short > 0 and MARK_SHORT_VIDEO_AS_SCANNED and not args.dry_run:
        save_episode_index(OUTPUT_JSON_PATH, index_data)

    planned_batches = []
    for missing_tuple, entries in single_pass_groups.items():
        for batch in pack_entries_into_batches(entries, PACK_CHAR_LIMIT):
            planned_batches.append((list(missing_tuple), batch))

    total_long_chunks = sum(
        len(split_items_into_chunks(e["items"], CHUNK_CHAR_LIMIT, CHUNK_OVERLAP_LINES))
        for e in long_video_entries
    )
    est_requests = len(planned_batches) + total_long_chunks
    est_seconds = int(est_requests * API_SLEEP_SECONDS)

    print(
        f"📊 対象集計: API走査予定 {queued_count}本 "
        f"(パッキング {len(planned_batches)}バッチ / 超長尺 {len(long_video_entries)}本・{total_long_chunks}チャンク)"
    )
    print(
        f"   スキップ内訳: 走査済み {skipped_done}本 / #HIDDEN {skipped_hidden}本 / "
        f"字幕空 {skipped_empty}本 / 極短 {skipped_short}本"
    )
    print(f"   想定APIリクエスト数: 約 {est_requests} 回（待機時間のみで約 {est_seconds // 60}分{est_seconds % 60}秒）")

    if args.dry_run:
        print("🔍 --dry-run のためAPI通信は行わず終了します。")
        return
    if queued_count == 0:
        print("✨ 未走査の対象動画はありません。")
        return

    added_ep_total = 0
    done_video_total = 0

    try:
        for b_idx, (theme_keys, batch_entries) in enumerate(planned_batches, start=1):
            vids_preview = ", ".join(e["vid"] for e in batch_entries)
            total_chars = sum(len(e["block"]) for e in batch_entries)
            print(
                f"\n📦 バッチ {b_idx}/{len(planned_batches)} "
                f"({len(batch_entries)}本 / {total_chars:,}文字 / テーマ: {', '.join(theme_keys)})"
            )
            print(f"   動画ID: {vids_preview}")

            succeeded_vids, new_eps = process_batch_with_fallback(batch_entries, theme_keys)
            if new_eps:
                episodes_list, added_net = merge_and_dedupe_episodes(episodes_list, new_eps, verbose=True)
                index_data["episodes"] = episodes_list
            else:
                added_net = 0

            for vid in succeeded_vids:
                current_done = set(scanned_map.get(vid, []))
                scanned_map[vid] = sorted(current_done | set(theme_keys))

            if succeeded_vids:
                save_episode_index(OUTPUT_JSON_PATH, index_data)
                done_video_total += len(succeeded_vids)
                added_ep_total += added_net
                print(f"   ✅ 完了: {len(succeeded_vids)}/{len(batch_entries)}本 / 抽出増減 {added_net:+d}件")

        for entry in long_video_entries:
            theme_keys = list(entry["missing"])
            all_ok, new_eps = process_long_video(entry, theme_keys)
            if new_eps:
                episodes_list, added_net = merge_and_dedupe_episodes(episodes_list, new_eps, verbose=True)
                index_data["episodes"] = episodes_list
            else:
                added_net = 0

            if all_ok:
                current_done = set(scanned_map.get(entry["vid"], []))
                scanned_map[entry["vid"]] = sorted(current_done | set(theme_keys))
                done_video_total += 1

            if all_ok or added_net != 0:
                save_episode_index(OUTPUT_JSON_PATH, index_data)
                added_ep_total += added_net
                status_str = "全チャンク完了" if all_ok else "一部チャンク失敗（成功分のみ保存）"
                print(f"   ✅ {status_str}: 抽出増減 {added_net:+d}件")

    except RuntimeError as re_err:
        print(f"\n{re_err}")
    except Exception as e:
        print(f"\n❌ 予期せぬエラー: {e}")

    print(
        f"\n🎉 処理終了: 完了動画 {done_video_total}本 / "
        f"増減合計 {added_ep_total:+d}件 / 台帳累計 {len(index_data['episodes'])}件"
    )


if __name__ == "__main__":
    main()