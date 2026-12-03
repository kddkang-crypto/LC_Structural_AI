@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ============================================
echo  LC_Structural_AI  P5-1 엑셀 연결 시험
echo  1) 원본 엑셀을 work 폴더로 복사  2) 입력값 읽기
echo  3) Spectrum_Function 실행 (C:\TXT\Spectrum.txt 갱신, MIDAS 변경 없음)
echo  4) 해석 (계획 확인 후 Y)  5) 해석 결과를 엑셀에 쓰고 고차모드_판정 실행, Python 판정과 비교
echo ============================================
echo.
echo [1/5] 엑셀 준비
python -m lcs excel prepare
echo.
echo [2/5] 입력값 읽기
python -m lcs excel check
echo.
echo [3/5] Spectrum_Function (1차)
python -m lcs excel spectrum --stage 1
echo.
echo [4/5] 해석 - 계획을 보고 Y 를 입력하세요 (결과가 이미 있으면 N 도 됩니다)
python -m lcs midas analyze --interactive
echo.
echo [5/5] 해석 결과를 엑셀에 쓰기
python -m lcs excel fill-results
echo.
echo 완료. Claude 에게 "실행했어" 라고 알려주세요.
pause
