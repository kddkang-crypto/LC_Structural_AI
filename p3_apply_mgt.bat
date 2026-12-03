@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ============================================
echo  LC_Structural_AI  P3: MGT(Spectrum.txt) 내용을 API 로 모델에 입력
echo  - 고유치 조건, 스펙트럼 함수, 스펙트럼 하중케이스만 대상
echo  - 바뀌는 내용을 먼저 보여주고, Y 를 입력해야 적용됩니다
echo  - 적용 전 현재 값은 runs 폴더에 백업됩니다
echo ============================================
echo.
set TXT=C:\TXT\Spectrum.txt
if not "%~1"=="" set TXT=%~1
echo 입력 파일: %TXT%
echo.
python -m lcs midas apply-mgt --txt "%TXT%" --interactive --verify-endpoints
echo.
echo 완료. Claude 에게 "실행했어" 라고 알려주세요.
pause
