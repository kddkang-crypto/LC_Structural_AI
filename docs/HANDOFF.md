# 작업 인계 (2026-12-03 기준, v0.7.0)

Claude Code 등에서 이 저장소를 이어서 작업할 때 **가장 먼저 읽는 문서**.
세부 근거는 `docs/decisions.md`(공학 결정), `docs/api_verification.md`(API 실측), `CLAUDE.md`(작업 규칙).

---

## 1. 목표

MIDAS GEN NX 의 구조 설계 업무를 AI 가 수행하고 결과를 사용자(구조기술사)와 기술적으로 논의하는 시스템.
1단계: 기존 지진하중 프로그램(`legacy/Pushover_Seismic_Loads.py` + 엑셀 VBA)을
**MIDAS NX API + 엑셀 COM** 으로 다시 만든다. API 가 없는 곳만 화면 자동조작을 쓴다 (현재 MGT Command Shell 하나).
엑셀 VBA 계산은 그대로 쓰고, 결과는 기존 엑셀 양식 + AI 용 JSON 으로 남긴다.

## 2. 진행 상황

| 단계 | 내용 | 상태 |
| --- | --- | --- |
| P1 | 공통 API 모듈 (접속·조회·기록·오류 분류), CLI | 완료 |
| P2 | 해석 실행, 결과 표(질량참여율·층전단력) 조회, 고차모드 판정 — 기존 엑셀과 값 일치 | 완료 |
| P3 | 모델 쓰기 (계획 → 승인 → 백업 → 적용 → 재조회 확인 → 복원), MGT→JSON 변환 | 완료 |
| P3 | G3 기본값 API 입력 (패널존·질량·설계기준·φ), 질량·적설 규칙 | 완료 |
| P3 | 유효강성 하중케이스 입력: MGT Command Shell 화면 자동조작 (`apply-effstiff`) | 완료 — verified (run 20261203-160016). 삭제 후 재입력 시험 통과 (api_verification.md) |
| P5-1 | 엑셀 연결: 시트 배치를 API 데이터로 재현, 엑셀 판정 = Python 판정 (실측 일치) | 완료 |
| P5-2 | 전체 흐름 `seismic run` (혼합 승인) | 완료 — 실측 run 20261203-154413 (Eigen 12, 질량 100%, 고차모드 없음 → 비선형정적, 엑셀 = Python) |
| P5-3 | 기존 프로그램 결과와 동등성(L4) 비교 | 완료 — 같은 모델에서 기존 프로그램 결과와 동일 (2026-12-03 사용자 확인, run 20261203-154413) |
| P6 | bat 메뉴 통합, GUI, Claude Code 시험 | 완료 — GUI(`p6_gui.bat`)·메뉴(`lcs_menu.bat`)·`excel set-input`. 사용자 GUI 사용(전체 실행 run 20261203-170306). 에이전트 승인 실행은 P5 에서 1회 성공(run 20261203-154413) |
| **1차 완료** | **지진하중 입력 프로그램** | **2026-12-09 사용자 확인: 완성** |
| P7 | 푸시오버 해석 `pushover run` (기존 C:\midas_auto\Pushover.py 의 API 판) | 완료 — 검증 실행 성공 run 20261209-151418 (7단계 55초, 성능점 Step 15·V 1062 kN·D 15.2 mm). Ie 1.2·1.5 입력은 미확인. 성능수준 `--performance IO/LS/CP` + GUI 푸시오버 탭 추가(2026-12-09): *SEISMIC-EVALUATION-METHOD 를 Command Shell 로 입력 — 실기 미시험. 하중 방향 `--direction X+/X-/Y+/Y-`(GUI 하중 방향): 하중케이스 1개를 PUT /db/POLC 로 이름·DX/DY·최대변위 부호·패턴(Ex_*/Ey_*) 변경, 음방향 = 패턴 +1·변위 음수 (사용자 협의 2026-12-09). PUT /db/POLC candidate — 첫 실행이 검증 실행 |
| 이후 | 푸시오버 하중(#16), 선형동적절차 적용조건(#19), C:\midas_auto 01~04 이전 | 대기 |

## 3. 다음 할 일 (순서대로)

**큰 방향 (2026-12-09 사용자)**: 보조 프로그램을 여러 개 만들고, 최종적으로 하나의 프로그램으로 통합한다.
1차 지진하중 입력 프로그램은 완성. 통합을 위해 보조 프로그램마다 같은 틀을 따른다:
- 업무 로직: `lcs/workflows/<업무>/` (공학 판정은 기존 VBA·Python 결과와 대조 검증)
- 명령: `python -m lcs <업무> ...` (CLI 그룹 하나, 같은 JSON 출력·runs 기록·계획→승인 규칙)
- 화면: `lcs/gui.py` 에 업무별 탭/구역으로 추가 (지금은 지진하중 화면 하나). 버튼 = 승인(#24)
- MIDAS 접속·쓰기·엑셀은 공통 모듈(`lcs/midas`, `lcs/excel`) 재사용. 화면 자동조작은 API 가 없을 때만, registry 규칙 따름

다음 보조 프로그램 후보 (사용자가 순서 결정):
1. 푸시오버 하중(#16): 원본 `legacy/vba/Module2.bas` (기준 파일 C:\midas_auto\xlsx\Pushover_Seismic_Loads.xlsm, *LOADCOMB 포함). 입력 셀 고차모드!L10~M13·L14~L17·P17·Q17.
   협의 필요: SEIS 파라미터 고정값, PUSHOVER-CTRL `DL,1 / LL,0.25` 고정(#21 과 다름), 층하중 조합 3 방식의 기본값
2. C:\midas_auto 기존 프로그램 (00 launcher.py 가 묶어 실행, 모두 화면 자동조작 기반 → API 이전 대상):
   - 01 Pushover_Performance_Point_Formation.py (2304줄) + xlsx\Performance.xlsx — 푸시오버 성능점
   - 02 Story_Member_Performance.py (928줄) + xlsx\Story_Member_Performance.xlsm — 층별 부재 성능
   - 03 Story_Drift_Ratio_Performance.py (423줄) + xlsx\Story_Drift_Ratio_Performance.xlsm — 층간변위비 성능
   - 04 Pushover_Reaction.py (1218줄) + xlsx\Pushover_Reaction.xlsm — 푸시오버 반력(기초)
3. 선형동적절차 적용조건(#19)
4. GitHub 반영: `git_save.bat` (로컬 main 이 GitHub 보다 앞섬)
5. 단위시험 간헐 실패 1건 원인 확인 (2026-12-03, 30여 회 중 2회, 재현 안 됨)

참고 (Command Shell): 버튼을 못 찾으면 `gui_fail.png` 를 보고 `lcs/midas/gui_png/` 이미지를 현재 화면에서 다시 캡처한다.

참고 (P5 실행 메모):
- Eigen 은 12 유지(2026-12-03 사용자 결정): `seismic run --eigen 12` 가 엑셀 F1 을 12 로 맞춘다.
- 15 로 실행한 run 20261203-153747 은 해석 뒤 EIGV 가 12 로 돌아가 2차에서 멈춤 — 실행 중 다른 파일을 열어서 생긴 일(사용자 확인).
  실행 중에는 MIDAS 에서 파일을 열거나 바꾸지 않는다.
- 실행 결과는 `runs\<시각>_seismic_run\` 의 `run_summary.json`, 단계별 하위 폴더(`01_1차_apply` …)에서 확인.

## 4. 사용법 (PC: C:\LC_Structural_AI)

사용자는 bat 파일을 더블클릭해 실행하고, 끝나면 "실행했어"라고 알려준다. 결과는 `runs\` 에 남는다.

| bat | 하는 일 | 모델 변경 |
| --- | --- | --- |
| p1_check.bat | 설정·접속 확인 | 없음 |
| p3_g3_probe.bat | G3 관련 현재값 조회 | 없음 |
| p3_apply_g3.bat | G3 기본값 입력 (φ 기준·적설 Pf 입력) | 승인 후 |
| p3_check_effstiff.bat | 유효강성 하중케이스가 규칙대로인지 확인 (MGT 내보내기 비교) | 없음 |
| p3_apply_effstiff.bat | 유효강성 하중케이스 입력 (MGT Command Shell 화면 자동조작, 실행 중 마우스·키보드 사용 금지) | 승인 후 |
| p3_export_mgt.bat | 모델을 MGT 로 내보내기 | 없음 |
| p3_apply_mgt.bat / p3_restore_last.bat | MGT(Spectrum.txt) 적용 / 마지막 적용 되돌리기 | 승인 후 |
| p5_excel_test.bat / p5_excel_fill.bat | 엑셀 연결 시험 / 해석 결과를 엑셀에 쓰고 판정 비교 | 해석만 (승인 후) |
| **p5_seismic_run.bat** | **지진하중 전체 실행** | 승인 1회 + 필요 시 질문 |
| **p6_gui.bat** | **GUI**: 입력값(R 포함) 읽기·저장, 접속 확인, 기본값 입력(=G3: 패널존·질량·설계기준·φ), 유효강성, 전체 실행, 결과 점검. **푸시오버 탭**: 재현주기·성능수준 선택 → 준비 확인 / 푸시오버 실행. 끝나면 결과(완료·바꿀 항목 없음·취소)를 창으로 알림. 버튼 = 승인(#24), 실행 중 판단 질문만 묻는다 | 버튼 누르면 |
| p7_pushover_run.bat | 푸시오버 해석: 구조해석·푸시오버 해석(API) + 힌지 초기화/갱신·성능곡선(화면). 재현주기 → Ie 1.0/1.2/1.5 | 승인 후 |
| lcs_menu.bat | 위 bat 들을 번호로 고르는 메뉴 | — |
| git_save.bat | Git 저장 + GitHub 올리기 | — |

CLI 전체: `python -m lcs --help`. 명령마다 JSON 한 개를 출력한다:
`{status: ok|failed|needs_approval|cancelled, step, run_id, run_dir, version, data, warnings, error}`,
종료 코드 0 성공 / 1 실패 / 2 승인 필요.

## 5. 코드 구조

```
lcs/
  cli.py                      명령 정의·출력 형식 (python -m lcs ...)
  core/config.py, runlog.py   설정(키는 환경변수), 실행 기록 (runs/<시각>_<명령>/, 단계별 StepLog)
  midas/
    client.py                 HTTP 클라이언트. 모든 호출을 registry 로 검사하고 api_log 에 기록
    registry.py               config/endpoints.json — 엔드포인트별 kind(read/write/analysis)·status(candidate/verified/rejected)
    errors.py                 오류 코드 (MIDAS_NOT_CONNECTED, MIDAS_NO_ANALYSIS_RESULT, ENDPOINT_BLOCKED …)
    mgt.py                    MGT 텍스트 → JSON (EIGV, SPFC, SPLC)
    services/
      connection.py           status(단위·층·모델 지문), probe
      analysis.py             해석 계획·실행 (/doc/ANAL, 결과 생길 때까지 확인)
      results.py              /post/TABLE: 질량참여율(EIGENVALUEMODE SUB_TABLES), 층전단력(STORY_SHEAR_FOR_RS)
      model_write.py          모델 쓰기: 계획(현재→변경) · 백업 · 적용 · 재조회 · 계획 밖 변경(side_effects) · 복원
      mgt_io.py               MGT 내보내기(/doc/EXPORTMXT) · 블록 비교 · 블록 쓰기(Command Shell). 가져오기(IMPORTMXT)는 사용 금지
      doc_save.py             모델 파일 저장 (/doc/SAVE, /doc/SAVEAS — candidate)
    gui_shell.py              MGT Command Shell 화면 자동조작 (Ctrl+F12 → 붙여넣기 → Run/Close 이미지 클릭), gui_png\ 버튼 이미지
  excel/
    layouts.py                MIDAS 표 → 기존 엑셀 붙여넣기 배치 (Mode_Shape·Story·Input), 셀 단위 일치 검증됨
    workbook.py               엑셀 COM (입력 셀·normalize_inputs·set_inputs, G3~G7 단계 플래그, 매크로 실행, 쓰기 후 재확인)
  gui.py                      P6 GUI (tkinter). cli.run() 을 부르고 승인 질문(cli.CONFIRM·ASK)을 대화상자로 바꿔 끼움
  workflows/seismic_loads/
    judge.py                  공학 판정: 질량참여율 90%, Eigen 재시도 50~500, 고차모드 1.30
    mass_source.py            질량·유효강성 하중케이스 규칙 (창고·영구설비·적설)
    g3.py                     G3 기본값 → API 레코드 (패널존, LTOM, DCON, SRDF φ)
    excel_sync.py             결과를 엑셀에 쓰고 엑셀 판정 vs Python 판정 비교
    check.py                  해석 결과 점검 → results.json (AI 용)
    run.py                    전체 흐름 (계획 → 1차 → 질량/Eigen 재시도 → 2차 → 고차모드)
  workflows/pushover/
    run.py                    푸시오버: 준비 확인(POGD·POLC·PHGE) → 해석 API(/doc/ANAL, TYPE Pushover) + 화면 단계, check
    screen.py                 API 가 없는 단계의 화면 자동조작 (2nd Eval·힌지 초기화/갱신·Pushover Curve), 이미지 gui_png\pushover\
tests/unit/test_p1.py         가짜 MIDAS 서버 + 실측 응답(fixtures)으로 MIDAS 없이 실행: python -m pytest -q tests
                              (함수형 test_* 도 ModuleFunctionTests 로 unittest 에서 돈다. 2026-12-09 72개)
                              (pytest 가 없으면 python -m unittest discover -s tests/unit -t .)
tests/fixtures/               실측 응답·기존 엑셀 결과 (검증 기준)
legacy/                       기존 프로그램 (수정 금지): Pushover_Seismic_Loads.py, vba/Module1~3.bas (cp949)
```

## 6. 확정된 공학 규칙 (요약, 원문은 decisions.md)

- 질량참여율: X·Y·비틀림 모두 누적 90% 이상. 미달 시 Eigen 50→100→…→500, 500 으로도 미달이면 중단 (#1, #2)
- 고차모드: 층별 (90% 모드 층전단력 ÷ 1차 모드 층전단력) **> 1.30** 이면 고차모드, 정확히 1.30 은 저차 (#6, #6-1)
- PO 케이스: 방향별 질량참여 최대 모드 1개 (#5). Fv 80% 는 S4 지반만 (#3)
- 평가절차: ① 고차모드 없음 → 비선형정적 ② 고차모드 + 선형동적 가능 → 선형동적만 ③ 둘 다 불가 → 비선형정적(다축가진 미반영) + 선형동적(m×1.33) (#19, 미구현)
- 질량: 고정하중 ×1.0, 설명 "창고" ×0.25, "영구설비" ×1.0, 적설은 Pf > 1.5 kN/m² 일 때만 ×0.2, 그 외 제외 (#20, #22)
- 유효강성 검토용 중력하중: 고정하중 전부 ×1.0 + 활하중 전부 ×0.25 + 적설 전부 ×0.2 (#21, #22)
- φ: 설계기준(0.85,0.7,0.65,0.75) / 진단기준(1,0.85,0.8,0.8) / 내진기준(1,1,1,1) — 엑셀 C7 선택
- 전체 실행 승인: 1회 승인, Eigen 재시도·계획 밖 변경·엑셀≠Python·모델 변경 시 멈추고 질문 (#23)

## 7. MIDAS API 실측에서 알게 된 것 (중요)

- MIDAS 가 꺼져 있거나 API Settings 가 Disconnected 이면 404 `client does not exist` (둘을 구분할 수 없음)
- `/doc/ANAL` 은 해석이 끝난 뒤 응답 (동기). 결과 없으면 표 조회가 "no analysis result"
- 질량참여율은 EIGENVALUEMODE 응답의 `SUB_TABLES` 안에 있다
- **EIGV iFREQ 를 늘리면 MIDAS 가 모든 SPLC 의 aUSEMODE 에 새 모드를 bUSE=True 로 자동 추가** → PO 케이스가 조용히 바뀜.
  적용 후 계획 밖 변경을 side_effects 로 보고하고, 흐름에서는 2차에서 SPLC 를 다시 쓴다
- **`/doc/IMPORTMXT`(MGT 가져오기) 사용 금지**: 블록 하나만 가져와도 세션이 끊기고 Masonry Infill Strut 할당 삭제 오류.
  MGT Command Shell 과 다르게 동작. registry 에 rejected 로 막아 둠. 공식 매뉴얼(2026-12-03 확인)에 Command Shell 전용 엔드포인트는 없음
  → 유효강성 하중케이스는 MGT Command Shell 화면 자동조작(`apply-effstiff`, registry `GUI MGT_COMMAND_SHELL` verified, run 20261203-160016)으로 입력.
  보내는 텍스트는 Spectrum.txt 형식(현재 *UNIT + 블록, CRLF). 적용 전후 MGT 내보내기로 대상 블록·나머지 블록을 비교
- `/doc/EXPORTMXT` 는 안전 (0.2초, cp949). JSON API 가 없는 설정을 읽는 데 쓴다
- 응답 키가 경로와 다른 것: SRDF → `SRDFRC`, DCO → `DCORC`, /DESIGN/RC/DRC → `DCON`
- 푸시오버: `/db/POGD`·`/db/POLC`·`/db/PHGE` 조회 가능, `-M1` 형식은 404, `/post/TEXT` PO_DISP 는 STEP 필수(없으면 "Wrong Field").
  API 푸시오버 해석 뒤 일반 Pushover Curve 창 2개가 자동으로 뜸 → 닫고 Seismic Perform. > Pushover Curve 로 성능평가 창을 연다.
  GEN NX 2026 Evaluation Type 목록: Linear Eval. / m-Factor / Pushover.
  힌지 초기화/갱신·평가 단계·성능곡선 대화상자는 JSON API 가 없어 화면 자동조작 (api_verification.md)
- pywin32 에서 `Range.Resize(n, m)` 는 한 칸에만 써진다 → 시작·끝 셀로 범위를 만든다 (workbook.write_rows)

## 8. 지켜야 할 것

- MAPI-Key 는 환경변수 `MIDAS_MAPI_KEY` 로만. 파일·로그·커밋·채팅에 남기지 않는다
- 모델 변경은 계획을 보여주고 **사용자 승인 후에만**. 에이전트는 `--interactive` 를 쓰지 않고 `--approve` 를 승인 받은 뒤 실행
- `legacy/`, `C:\midas_auto` 는 수정하지 않는다 (비교 기준)
- 공학 기준 변경은 사용자와 협의 → `docs/decisions.md` 기록
- 쓰기 API 를 verified 로 바꾸려면 `docs/api_verification.md` 에 run_id·날짜 근거를 먼저 기록
- `config/settings.json`, `runs/`, `work/`, PDF 원문은 git 제외
- 저장: `git_save.bat` (main 브랜치, GitHub kddkang-crypto/LC_Structural_AI 비공개)
