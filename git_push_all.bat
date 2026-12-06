@echo off
chcp 65001 > nul
cd /d "%~dp0"
echo 🚀 全ファイルの変更を main ブランチへプッシュします...
echo.

:: すべての変更をステージング
git add .

:: コミット（変更がない場合はスキップされます）
git commit -m "manual: push all changes to main"

:: mainブランチへプッシュ（ロックエラー時は自動応答して1回リトライ）
echo y | git push origin main
if %errorlevel% neq 0 (
    echo ⚠️ プッシュが失敗しました。3秒後に再試行します...
    timeout /t 3 /nobreak > nul
    echo y | git push origin main
)

echo.
echo ------------------------------------------
if not "%AUTO_RUN%"=="1" (
    echo 処理が完了しました。何かキーを押すと閉じます。
    pause > nul
)