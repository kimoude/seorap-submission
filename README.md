# 서랍

PDR·SRS의 개인용 자료 검색 프로토타입. 문서·캡처·메모·URL을 보관하고 검색과 2D·3D 지도에서 같은 원문을 연다.

[초기 기획·요구사항](docs/initial-pdr-srs.html) · [개발 과정 복원 기록](docs/서랍-개발-과정-복원.txt) · [Tailscale 설정](docs/TAILSCALE-SETUP.md)

## 시작

Docker Desktop이 실행 중인 Windows PC에서 이 디렉터리에서 실행한다.

```powershell
docker compose up --build -d
```

브라우저에서 [http://127.0.0.1:8765](http://127.0.0.1:8765)를 연다. 빈 화면에서 **예시 자료 넣기**를 선택하면 네 가지 카테고리의 예시를 확인할 수 있다. **자동으로 삭제되는 예시는 아니며**, 상세 화면에서 직접 삭제할 수 있다. 자료가 처리되면 `리뉴얼` 또는 `55000`을 검색한다. 지도에서는 카테고리, 태그, 자료 순으로 들어간다. 3D는 드래그·휠·영역 선택을 지원하며 렌더링에 실패하면 2D로 돌아간다.

Docker 없이 Python 3.11 이상(FTS5 포함)으로 `python run.py`도 실행할 수 있다. PDF·OCR에는 Poppler와 Tesseract(한국어·영어), 3D에는 Three.js 정적 파일이 필요하며 Docker 빌드가 이를 준비한다. 테스트는 `python -m unittest discover -s tests -v`로 실행한다.

## 설계

| 경계 | 책임 |
| --- | --- |
| `library/core.py` | 수집·처리·검색·요약 유스케이스와 Repository, Extractor, Intelligence 포트 |
| `library/store.py` | SQLite 어댑터. 원본, 메타데이터, 구간, 편집 기록, FTS 색인 보관 |
| `library/extract.py` | 문서 변환, OCR, 공개 기사 본문 어댑터 |
| `library/intelligence.py` | 로컬 규칙 기반 분류·발췌와 선택적 OpenAI Responses 어댑터 |
| `library/http.py` · `web/` | HTTP 입력·표현 어댑터와 웹 UI |
| `run.py` | 실제 어댑터를 생성해 Library 생성자에 주입하고 웹 서버와 단일 처리 작업자 실행 |

프레임워크나 DI 컨테이너 없이 조립 지점을 하나로 유지한다. 데이터와 원본 바이트는 같은 SQLite 트랜잭션으로 접수한다. 변환 결과와 색인은 함께 교체한다. 재시작 시 접수 후 처리되지 않은 항목을 다시 읽으며, 사용자가 편집한 제목·분류·태그는 재처리 시 보존한다. Docker Compose의 기본 배포는 실행 인스턴스 하나를 전제로 한다.

## 자료 처리 범위

- DOCX, HWPX, PPTX, XLSX, CSV·TSV, TXT·MD와 공개 기사 본문. PDF·이미지 본문은 Docker 이미지에 설치한 도구로 처리한다.
- 일반 HWP 5.x는 Docker의 본문 추출 도구를 사용한다. 오래된 DOC나 암호화 등으로 읽을 수 없는 자료는 원본과 파일 정보로 보관하고 처리 현황에 사유를 표시한다. Google Docs·Sheets와 YouTube는 링크·메모로 보관한다.
- 대용량 문서는 프로토타입 처리 한도 안에서 색인한다. PDF는 앞 100쪽, 이미지 기반 PDF의 OCR은 앞 12쪽까지 시도한다. XLSX는 저장된 셀 값에 접근하고 수식을 실행하지 않는다.
- 초기 검색은 키워드, 일부 한국어 동의어, 저장일과 형식·분류 필터를 사용한다. 로컬 요약은 관련 본문을 출처별로 발췌한다. 임베딩, Office 파일 내장 편집, Google 권한 연동, YouTube 자막은 후속 범위다.

## 외부 AI 연결

서랍의 **AI 사용 상태 → ChatGPT로 로그인**에서 개인 계정에 로그인하고 구독 사용 권한을 승인한다. [ChatGPT 사용량 설정](https://chatgpt.com/settings/usage)에서 앱 크레딧 사용과 자동 충전을 끈 뒤 서랍에서 확인한다. 구독 활성화 상태는 인증 저장소에서 복원된다.

접근·갱신 토큰은 로컬 실행 시 사용자 프로필의 `.shirab`, Docker에서는 별도 `chatgpt-session` 볼륨에 보관한다. Python으로 실행할 때는 먼저 `python -m pip install -r requirements.txt`로 의존성을 설치하고 `python run.py`로 시작한다.

## 데이터 보관

`docker compose stop`으로 중지한 상태에서 `data/` 전체를 백업한다. 복원할 때는 앱을 멈춘 뒤 기존 디렉터리를 별도로 보관하고 백업 폴더를 같은 경로에 둔 다음 `docker compose up -d`로 재실행한다. 같은 백업에는 원본, 편집 기록, 본문 구간과 검색 데이터가 포함된다.

