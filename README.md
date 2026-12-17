# 국내 채용공고 수집과 지원 관리 프로그램

업무자동화와 파이썬 기말과제

잡코리아·사람인 공개 채용검색을 Selenium으로 모아 중복 제거·6개월 마감 필터를 하고,
카카오 API로 근무지까지의 직선거리와 대중교통 소요시간을 계산한다.
관심·지원 완료·메모를 남긴 공고만 SQLite(`data/jobs.db`)에 저장하고 Excel로 내보낸다.

```
job_manager/
├─ README.md
├─ 실행가이드.ipynb   처음 받은 사람이 할 일을 순서대로 실행하는 주피터 노트북
├─ src/               프로그램 코드 (main.py로 실행) + requirements.txt
└─ data/              실행하면 생기는 파일: api_key.txt, jobs.db, logs/
```

## 처음 실행할 때: `실행가이드.ipynb`

주피터 노트북 `실행가이드.ipynb`를 열고 위에서부터 셀을 실행하면 환경 확인 → 라이브러리 설치·버전 확인 → 카카오 키 입력 →
프로그램 실행까지 순서대로 진행된다. 프로그램이 바로 꺼지면 실행 셀이 오류 내용을 보여주고,
마지막 '문제가 생기면' 단계에 증상별 해결 방법과 최근 오류 로그 보기가 있다.
(VS Code의 Jupyter 확장, 또는 `pip install notebook` 후 `jupyter notebook`)

## 설치 (Windows, Python 3.10 이상, Chrome)

```
cd job_manager
python -m pip install -r src/requirements.txt
python src/main.py
```

ChromeDriver는 Selenium이 자동으로 맞춰 준다(별도 설치 불필요).

### 카카오 API 키 (통근 거리 계산용, 없으면 통근 계산만 꺼짐)
1. https://developers.kakao.com 에서 로그인 → 내 애플리케이션 → 애플리케이션 추가 (**앱은 하나만**: 무료 호출량은 처음 활성화한 앱에만 제공)
2. 앱 → 카카오맵 → 사용 설정 ON
3. [앱] > [플랫폼 키] > **REST API 키** 복사
4. `python src/main.py` → **설정** 탭의 `카카오 API 키` 칸에 붙여 넣고 `설정 저장` (바꿀 때도 같은 칸을 고쳐 저장)

키는 `data/api_key.txt`에 저장된다. 메모장으로 이 파일을 열어 `KAKAO_REST_API_KEY=` 뒤에 직접 넣어도 된다.
키는 코드·DB·로그 어디에도 쓰지 않는다.


## 코드 구조 (src/)

```
config.py      폴더 위치, api_key.txt 읽기·저장, 기본 검색어·대기시간·API 한도
models.py      Job, Geo, Commute, Company
scraper/       driver.py(Chrome) · common.py(페이지 반복) · jobkorea.py · saramin.py(목록·상세) · blind.py(평점)
filters.py     중복 제거, 마감일 해석, 국내·6개월·지역·경력 필터, 정렬
kakao_api.py   주소/키워드 검색, 대중교통 경로, 호출 수 제한
commute.py     위치 찾기 3단계, 하버사인 직선거리, 통근 상태 표시
storage.py     jobs.db 저장 규칙
export.py      Excel 내보내기
pipeline.py    수집 흐름 (검색어·사이트별 몫, 오류에도 계속 수집)
gui/           app.py(메인 창·작업 스레드) · tabs.py(3개 탭) · widgets.py(목록·상세 패널) · controller.py(화면 로직)
main.py        화면 실행
errlog.py      오류 기록 (data/logs/error_날짜.log)
requirements.txt  필요한 라이브러리
```

## exe로 실행하기 (dev 브랜치)
Python·Jupyter 없이 쓰려면 `JobManager.exe` 하나만 받으면 됩니다.
1. GitHub의 **Releases**(또는 Actions → 최근 `Windows exe 빌드` → Artifacts)에서 `JobManager.exe`를 받습니다.
2. 처음 실행할 때 "Windows의 PC 보호" 창이 뜨면 **추가 정보 → 실행**을 누릅니다 (코드 서명이 없는 exe라서 뜨는 안내).
3. 처음 화면에서 안내에 따라 설정 탭에 카카오 REST API 키를 넣습니다. 키가 없어도 수집과 블라인드 평점은 쓸 수 있고, 통근 시간만 빠집니다.
- PC에 **Chrome**이 설치되어 있어야 하고, 첫 수집 때 Chrome 드라이버를 자동으로 받으므로 인터넷이 필요합니다.
- 키·저장 공고·로그는 `%LOCALAPPDATA%\job-manager` 폴더에 저장됩니다. exe를 옮기거나 새 버전으로 바꿔도 기록이 유지됩니다.

과제 제출 시점의 코드는 `assignment-v1.0` 브랜치에 그대로 보존되어 있습니다.

지역 선택 지도: 통계청 SGIS 센서스용 행정구역경계(2018, 공공누리 제1유형)를 [southkorea-maps](https://github.com/southkorea/southkorea-maps)에서 받아 `tools/build_korea_map.py`로 단순화해 사용합니다.

## 화면 사용법
1. **설정** 탭: 검색어(= 분야, 공고마다 찾은 검색어가 기록됨)·수집 사이트(잡코리아/사람인)·**수집 건수**(기본 50, 조건에 맞는 공고가 이만큼 모이면 멈춤)·지역·경력·출발지·최대 통근시간을 넣고 저장 (블라인드 평점은 선택)
2. **최신 공고** 탭: `수집 시작` → Chrome이 열려 검색 → 상세(주소·마감 시각) 확인. 설정에서 켜 두면 **블라인드 평점**과 근무지까지 직선거리도 함께 계산
3. 목록 맨 왼쪽 ☐를 누르면 저장(☑), 다시 누르면 저장 취소. 마감은 `12/09 14:00`처럼 날짜와 시각으로 표시
4. 공고를 고르면 아래에서 `관심 있음`/`지원 완료`/메모를 바로 저장 (원문·블라인드·길찾기 버튼). `평점 조회` 버튼은 고른 공고(없으면 목록 전체)를 다시 조회하며, 채용 사이트와 블라인드의 기업명이 다르면 '기업 확인 필요'로 표시
5. `통근 조회`: 고른 공고(없으면 아직 조회하지 않은 위 10건, 다시 누르면 다음 10건)의 대중교통 소요시간 조회 → `통근 짧은 순` 정렬, `최대 통근 시간 이내만` 필터
6. **저장 공고** 탭: 기록 편집, `저장 취소`, `Excel 내보내기`. 다시 실행해도 기록이 남아 있음

## 수집 원칙
- 잡코리아 `/Search/`, `/Recruit/GI_Read/` 경로는 robots.txt(일반 User-agent)에서 허용됨. 요청 사이 1.5초 대기. 사이트·검색어를 돌아가며 한 페이지씩 가져오고 수집 건수가 모이면 멈춤(검색어당 최대 10페이지).
- 사람인 `/zf_user/search/`, `/zf_user/jobs/relay/view`도 robots.txt에서 허용됨. 사람인 상세 페이지가 주는 근무지 좌표를 그대로 써서 카카오 주소 검색을 줄임.
- 두 사이트에 같이 올라온 공고(회사명·공고명·마감일이 같음)는 하나로 합치고 출처를 `잡코리아+사람인`으로 표시.
- 블라인드는 robots.txt가 `/kr/search/`를 막으므로 검색하지 않고 기업 페이지만 직접 연다. 리뷰 본문은 수집하지 않는다.
- 대중교통 경로 결과는 카카오 이용 정책(임시 캐싱 금지)에 따라 저장하지 않는다.
- 값이 없거나 조회에 실패하면 0점·0분으로 채우지 않고 상태(확인 필요, 조회 실패 등)를 표시한다.
