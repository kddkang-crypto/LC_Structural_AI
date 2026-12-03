@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ============================================
echo  LC_Structural_AI  모델을 MGT 파일로 내보내기 (모델 변경 없음)
echo  run 폴더에 model_export.mgt 로 저장됩니다.
echo ============================================
echo.
python -m lcs midas export-mgt
echo.
echo 완료. Claude 에게 "실행했어" 라고 알려주세요.
pause
