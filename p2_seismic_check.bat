@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ============================================
echo  LC_Structural_AI  지진하중 결과 점검 (조회 전용)
echo  해석이 끝난 모델이 열려 있어야 합니다.
echo ============================================
echo.
python -m lcs seismic check
echo.
echo 완료. 상세 결과는 runs 폴더의 results.json 에 있습니다.
pause
