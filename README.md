# 국내 채용공고 수집과 지원 관리 프로그램

잡코리아·사람인 공개 채용검색을 자동으로 모아 중복을 정리하고, 블라인드 기업 평점과 카카오 API 통근 시간을 붙여
한 화면에서 비교·저장·Excel 정리까지 하는 Windows 데스크톱 프로그램.

- **v1.1** (현재 `main`): exe 배포, Qt(PySide6) 화면, 지도로 지역 선택(시·도 → 시·군·구), 사용법 안내
- **v1.0**: 업무자동화와 파이썬 기말과제 제출본 → [`assignment-v1.0`](../../tree/assignment-v1.0) 브랜치에 그대로 보존

## exe로 실행하기 (Python 필요 없음)
1. GitHub **Releases**(또는 Actions → 최근 `Windows exe 빌드` → Artifacts)에서 `JobManager.exe`를 받습니다.
2. 처음 실행할 때 "Windows의 PC 보호" 창이 뜨면 **추가 정보 → 실행**을 누릅니다 (코드 서명이 없는 exe라서 뜨는 안내).
3. 처음 켜면 사용법 팝업이 뜹니다. 설정에서 검색 조건을 정하고 최신 공고에서 `수집 시작`을 누르면 됩니다.

- PC에 **Chrome**이 설치되어 있어야 하고, 첫 수집 때 Chrome 드라이버를 자동으로 받으므로 인터넷이 필요합니다.
- 키·저장 공고·로그는 `%LOCALAPPDATA%\job-manager`에 저장됩니다. exe를 옮기거나 새 버전으로 바꿔도 기록이 유지됩니다.

## Python으로 실행하기
Windows, Python 3.10 이상, Chrome
```
python -m pip install -r src/requirements.txt
python src/main.py
```
Python으로 실행하면 키·기록은 `data/` 폴더에 저장됩니다 (처음 실행할 때 만들어짐).

### 카카오 API 키 (통근 시간 계산용, 없으면 통근 계산만 꺼짐)
1. https://developers.kakao.com 로그인 → 내 애플리케이션 → 애플리케이션 추가 (**앱은 하나만**: 무료 호출량은 처음 활성화한 앱에만 제공)
2. 앱 → 카카오맵 → 사용 설정 ON
3. [앱] > [플랫폼 키] > **REST API 키** 복사 → 프로그램 **설정**의 `API 키` 칸에 붙여 넣고 `설정 저장`

키는 데이터 폴더의 `api_key.txt`에만 저장되고 코드·DB·로그에는 쓰지 않습니다.

## 화면 사용법
| 화면 | 할 수 있는 것 |
|---|---|
| **설정** | 검색어·수집 사이트·수집 건수·경력, **지역**(`지도에서 선택…` → 시·도 → 시·군·구), 카카오 키·출발지·최대 통근 시간, 블라인드 평점 자동 조회, 데이터 폴더 열기·저장 공고 백업. 바꾼 뒤 다른 화면으로 가면 저장 여부를 묻습니다 |
| **최신 공고** | `수집 시작`/`중지`, 검색칸, 마감 임박순·통근 짧은 순·평점 높은 순, `최대 통근 시간 이내만`, `통근 조회`(고른 공고, 없으면 아직 조회 안 한 10건씩), `평점 조회`. 공고를 고르면 오른쪽에 상세·관심·지원 완료·메모, 두 번 누르면 원문 |
| **저장 공고** | 맨 왼쪽 체크나 관심·지원·메모를 남긴 공고. 다시 실행해도 남아 있음. `저장 취소`, `Excel 내보내기`(18개 열) |
| **사용법** | 왼쪽 메뉴 아래. 처음 실행 때 자동으로 뜨고 '다시 표시하지 않음'으로 끌 수 있음 |

## 폴더 구조
```
├─ src/
│  ├─ main.py          시작점 (--version, --selftest)
│  ├─ config.py        데이터 폴더 위치, 키 읽기·저장, 기본값
│  ├─ models.py        Job, Geo, Commute, Company
│  ├─ scraper/         driver.py(Chrome) · common.py(페이지 반복) · jobkorea.py · saramin.py · blind.py(평점)
│  ├─ filters.py       중복 제거, 마감일 해석, 국내·6개월·지역(시·도/시·군·구)·경력 필터, 정렬
│  ├─ pipeline.py      수집 흐름 (검색어·사이트별 몫, 오류에도 계속 수집)
│  ├─ kakao_api.py     주소/키워드 검색, 대중교통 경로, 하루 호출 수 제한
│  ├─ commute.py       위치 찾기 3단계, 하버사인 직선거리
│  ├─ storage.py       SQLite(jobs.db) 저장 규칙, 손상 시 복구
│  ├─ export.py        Excel 내보내기
│  ├─ errlog.py        오류 기록과 해결 안내
│  ├─ controller.py    화면 로직 (설정, 목록 정렬·필터, 저장, 통근·평점 대상 고르기)
│  ├─ qtui/            Qt 화면: window · pages · table · region_map(+korea_map.json) · guide · theme · dialogs
│  └─ requirements.txt
├─ tests/              단위 테스트(test_*.py) · ui_qt.py(Qt 화면 점검, 스크린샷)
├─ tools/              build_korea_map.py (지역 지도 데이터 만들기)
└─ .github/workflows/  build-windows.yml
```

## 테스트와 자동 빌드
```
python -m unittest discover -s tests -p "test_*.py"   # 단위 테스트
python tests/ui_qt.py                                  # Qt 화면 점검 (PySide6 필요, 스크린샷은 ui-screens/)
```
`main`에 올리면 GitHub Actions(Windows)가 단위 테스트 → 화면 점검 → exe 빌드 → exe 점검(창 없이 Chrome 실행까지)을 하고,
`JobManager.exe`와 화면 스크린샷을 Artifacts로 남깁니다. Release를 발행하면 exe가 그 Release에 첨부됩니다.

## 수집 원칙
- 잡코리아 `/Search/`, `/Recruit/GI_Read/`, 사람인 `/zf_user/search/`, `/zf_user/jobs/relay/view`는 robots.txt(일반 User-agent)에서 허용된 경로만 사용. 요청 사이 1.5초 대기, 검색어당 최대 10페이지.
- 두 사이트에 같이 올라온 공고(회사명·공고명·마감일이 같음)는 하나로 합치고 출처를 `잡코리아+사람인`으로 표시.
- 블라인드는 robots.txt가 막는 검색을 쓰지 않고 기업 페이지만 직접 연다. 리뷰 본문은 수집하지 않는다.
- 대중교통 경로 결과는 카카오 이용 정책(임시 캐싱 금지)에 따라 저장하지 않는다.
- 값이 없거나 조회에 실패하면 0점·0분으로 채우지 않고 상태(확인 필요, 조회 실패 등)를 표시한다.

## 출처
지역 선택 지도: 통계청 SGIS 센서스용 행정구역경계(2018, 공공누리 제1유형)를
[southkorea-maps](https://github.com/southkorea/southkorea-maps)에서 받아 `tools/build_korea_map.py`로 단순화
(인천 미추홀구, 대구 군위군은 현재 행정구역으로 반영).
