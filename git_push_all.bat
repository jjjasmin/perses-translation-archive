@echo off
chcp 65001 > nul
cd /d "%~dp0"
echo 🚀 全ファイルの変更を main ブランチへプッシュします...
echo.

:: ▼ 今回のエラー（Deletion of directory...）の元凶である自動ゴミ掃除を無効化
git config --local gc.auto 0

:: すべての変更をステージング
git add .

:: コミット（変更がない場合はスキップされます）
git commit -m "manual: push all changes to main"

:: mainブランチへプッシュ（確認プロンプトが出ずにそのまま完了します）
git push origin main

echo.
echo ------------------------------------------
if not "%AUTO_RUN%"=="1" (
    echo 処理が完了しました。何かキーを押すと閉じます。
    pause > nul
)