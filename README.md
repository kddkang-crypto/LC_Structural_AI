# LC_Structural_AI

> 진행 상황·다음 할 일·코드 구조는 [docs/HANDOFF.md](docs/HANDOFF.md) 참고.

구조설계 업무 자동화 시스템. 현재 단계는 **P1: MIDAS GEN NX API 통신 기반 (조회 전용)** 이다.
이 단계의 명령은 모델을 바꾸지 않는다.

## 1. 준비 (최초 1회)

1. **Python 3.9 이상**. 추가 설치 패키지는 없다 (표준 라이브러리만 사용).
2. **MIDAS GEN NX API 연결**
   - MIDAS GEN NX 실행 → API Settings → `Connect` → Status 가 `Connected` 인지 확인
   - `Connect API on Startup` 을 켜 두면 다음부터 자동 연결된다
3. **설정 파일**
   - `config\settings.example.json` 을 복사해 `config\settings.json` 으로 저장
   - `midas.base_url` 에 API Settings 의 **Base URL** 을 붙여넣기
4. **MAPI-Key 를 환경변수로 등록** (파일에 적지 않는다)
   ```
   setx MIDAS_MAPI_KEY "API Settings 에서 복사한 MAPI-Key"
   ```
   등록 후 **새 명령 프롬프트 창**을 열어야 적용된다. API Settings 에서 키를 Refresh 하면 다시 등록한다.

## 2. 실행 (프로젝트 폴더에서)

```
cd C:\LC_Structural_AI
python -m lcs config check        :: 설정 확인 (MIDAS 접속 안 함)
python -m lcs midas status        :: 연결, 단위, 층 정보, 모델 지문
python -m lcs midas probe         :: 조회 엔드포인트 응답 구조 기록 (L0/L1 검증용)
python -m lcs midas probe --include-large   :: 절점·요소까지 포함
python -m lcs midas endpoints     :: 엔드포인트 목록과 검증 상태
python -m lcs midas table-probe   :: 결과 표 요청 형식 탐색 (조회 전용)
python -m lcs midas analyze       :: 해석 실행 계획 작성 (승인 필요, 종료 코드 2)
python -m lcs midas analyze --approve <plan_id>   :: 승인된 계획으로 해석 실행
python -m lcs midas analyze --interactive         :: 콘솔에서 Y 로 승인 후 실행
python -m lcs seismic check       :: 질량참여율·층전단력·고차모드 판정 → results.json (조회 전용)
python -m lcs midas apply-mgt --txt C:\TXT\Spectrum.txt   :: MGT 내용 입력 계획 (승인 필요, 종료 코드 2)
python -m lcs midas apply-mgt --approve <plan_id>           :: 승인된 계획 적용 (백업 → 적용 → 재확인)
python -m lcs midas restore --from <적용 run_id>             :: 적용 전 백업으로 되돌리는 계획
```

출력은 모두 같은 형식의 JSON 이다: `status`(ok / failed / needs_approval), `run_id`, `data`, `warnings`, `error`.
종료 코드: 0 성공, 1 실패, 2 승인 필요.

## 3. 실행 기록

명령마다 `runs\<날짜-시각>_<명령>\` 폴더가 생긴다.

| 파일 | 내용 |
| --- | --- |
| `result.json` | 명령의 최종 출력 |
| `api_log.jsonl` | API 요청·응답 요약 (MAPI-Key 는 기록하지 않음) |
| `responses\` | 응답 원문 JSON |

검증 단계에서는 이 run 폴더를 Claude 에게 전달한다.

## 4. 오류 코드

| 코드 | 의미 | 확인할 것 |
| --- | --- | --- |
| `CONFIG_INVALID` | 설정 파일·환경변수 문제 | settings.json, MIDAS_MAPI_KEY |
| `MIDAS_UNREACHABLE` | API 서버 접속 불가 | 인터넷, Base URL |
| `MAPI_KEY_INVALID` | 키 불일치 | API Settings 의 키와 환경변수 |
| `MIDAS_NOT_CONNECTED` | MIDAS 가 API 서버에 미연결 | API Settings 에서 [Connect] → Connected, 키 Refresh 여부 |
| `MIDAS_NO_ANALYSIS_RESULT` | 모델에 해석 결과 없음 | MIDAS 에서 해석(F5) 실행 후 다시 조회 |
| `MIDAS_API_ERROR` | 서버가 오류 응답 | MIDAS 실행·Connected 여부, 모델 열림 여부 |
| `MIDAS_TIMEOUT` | 응답 시간 초과 | timeout_sec |
| `ENDPOINT_BLOCKED` | 검증 안 된 쓰기 호출 차단 | config\endpoints.json 의 status |

## 5. 단위시험 (MIDAS 없이)

```
python -m unittest discover -s tests/unit -t . -v
```

## 6. 폴더 구성

```
config\            settings.json(직접 생성), endpoints.json(엔드포인트·검증 상태)
lcs\core\          설정, 실행 기록
lcs\midas\         client(통신), registry(엔드포인트 관리), errors, services\
tests\unit\        가짜 MIDAS 서버로 하는 단위시험
tests\fixtures\    검증 때 받은 실제 응답 보관
docs\              결정 사항, API 검증 기록
legacy\            기존 프로그램 원본 (참고용, 수정하지 않음)
runs\              실행 기록 (git 제외)
```

## 7. 버전 관리 (Git)

| 파일 | 용도 |
| --- | --- |
| `git_setup.bat` | 처음 한 번: 저장소 만들기 + 첫 기록 |
| `git_connect_github.bat` | 처음 한 번: GitHub 비공개 저장소 연결 + 업로드 |
| `git_save.bat` | 바뀐 내용을 기록하고 GitHub 에 올리기 (메시지 한 줄 입력) |

`runs\`, `config\settings.json`, PDF, MIDAS 모델 파일은 기록하지 않는다 (.gitignore).
