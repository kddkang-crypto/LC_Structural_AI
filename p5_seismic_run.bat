@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ============================================
echo  LC_Structural_AI  지진하중 전체 실행
echo  입력값은 work\00 Pushover_Seismic_Loads.xlsm 의 지진하중 시트에서 읽습니다.
echo  계획을 보여준 뒤 Y 한 번이면 끝까지 진행하고,
echo  Eigen 재시도 등 판단이 필요할 때만 멈추고 묻습니다.
echo ============================================
echo.
python -m lcs excel prepare
python -m lcs seismic run --interactive
echo.
echo 완료. Claude 에게 "실행했어" 라고 알려주세요.
pause
