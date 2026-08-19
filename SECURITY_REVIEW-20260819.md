# 보안 검토 보고서 — 2026-08-19

## 결론

현재 Windows 단독 PC 실행 경로에서 즉시 악용 가능한 원격 코드 실행, SQL Injection,
저장형 XSS, CSRF 권한 우회는 확인되지 않았다. CSRF, 역할 검사, 템플릿 자동 이스케이프,
API 키 비노출, 요청 ID 응답 정제는 보안 테스트로 통과했다.

다만 패키지에 함께 들어 있는 Docker Compose 설정은 외부 배포에 사용하면 위험한
수준이며, 엑셀/HTTP 업로드의 가용성 방어가 부족하다. 포트폴리오 공개 전에는
`SEC-HIGH-001`과 `SEC-MED-001~005`를 해결하는 것이 좋다.

## 검토 범위와 위협 모델

- Django 재고·입고·유통기한·반품·환불·Outbox
- 식품안전나라 I1250 외부 통신
- Waitress 단독 PC 시작 스크립트와 로컬 보안 설정
- Docker/프로덕션 설정
- C# Excel COM 입고 대조기와 CSV/XLSX 출력
- 공격자: 익명 로컬 프로세스, 권한이 낮은 로그인 사용자, 악성 입고 엑셀 제공자,
  실수로 Docker 프로필을 외부에 띄운 운영자

## 발견 사항

| ID | 등급 | 상태 | 내용 |
|---|---|---|---|
| SEC-HIGH-001 | High | Open | `compose.yaml`이 DEBUG, `runserver 0.0.0.0`, 고정 Django/Postgres 비밀번호, 공개 DB 포트를 함께 제공한다. |
| SEC-MED-001 | Medium | Open | Python XLSX 업로드에 ZIP 엔트리 수·압축률·총 압축해제 크기 사전검사가 없다. |
| SEC-MED-002 | Medium | Open | Waitress 요청 본문 상한을 지정하지 않아 기본 1GB가 적용되고 폼의 20/30MB 검증보다 먼저 큰 요청을 받는다. |
| SEC-MED-003 | Medium | Open | 런타임 의존성 lock/해시가 없어 설치 시점별 버전과 공급망 결과가 달라진다. |
| SEC-MED-004 | Medium | Open | 반품 생성 UI 한 곳이 미들웨어에서 정제한 요청 ID 대신 원본 헤더를 감사 로그에 전달한다. |
| SEC-MED-005 | Medium | Open | C# COM 입력기가 Excel `UsedRange` 전체를 크기 확인 없이 2차원 배열로 할당한다. |
| SEC-LOW-001 | Low | Open | 유통기한 정책 GET 요청이 `get_or_create()`로 DB를 변경한다. |
| SEC-LOW-002 | Low | Open | Outbox 처리의 `next` 값이 외부 URL이면 그대로 리다이렉트한다. |
| SEC-LOW-003 | Low | Open | 로그인 실패 횟수 제한·지연·계정 잠금이 없다. loopback 전용이라 위험은 줄지만 로컬 다중 사용자 환경에서는 유효하다. |
| SEC-LOW-004 | Low | Open | I1250 응답을 크기 제한 없이 `read()` 한다. 목적지가 고정 HTTPS라 가능성은 낮지만 응답 상한이 바람직하다. |
| SEC-INFO-001 | Info | Accepted | 로컬 프로필은 HTTP loopback이므로 HSTS·SSL redirect·Secure cookie를 사용하지 않는다. Django deploy check 경고 4건은 이 배포 계약에서는 의도된 값이다. |

### SEC-HIGH-001 — 안전하지 않은 Compose 기본값

근거: `backend/compose.yaml:7`, `:9`, `:20`, `:23`, `:24`.

`docker compose up`을 실행하면 PostgreSQL이 호스트 전체에 공개되고 알려진 비밀번호를
사용한다. 웹도 개발 서버·DEBUG 설정으로 `0.0.0.0:8000`에 공개된다. Windows의
`실행.cmd` 경로는 `settings_local`과 `127.0.0.1`을 사용하므로 이 결함의 영향을 받지
않지만, 파일 이름과 형태상 배포 예제로 오인될 가능성이 높다.

권고: compose를 개발 전용으로 명시하고 loopback 포트만 바인딩하거나 제거한다.
비밀번호/secret은 필수 환경변수로 받고, 웹은 `settings_production` + Waitress로
기동하며 DB 포트를 외부에 publish하지 않는다.

### SEC-MED-001/002/005 — 입력 기반 가용성 공격

근거:

- `backend/apps/expiry/uploads.py:165,171`
- `backend/apps/inventory/uploads.py:93,95,108,113`
- `scripts/start_hub.ps1:53`
- `modules/inbound/source/ExcelData.cs:263,283`

폼은 압축된 업로드 크기만 검사한다. 작은 XLSX 안에 큰 XML을 넣는 압축폭탄,
과도한 행/열, 큰 CSV는 파서와 메모리를 소진할 수 있다. Waitress CLI의 기본
`max-request-body-size`는 1GB이며 현재 시작 스크립트에서 낮추지 않는다. C# 입력기도
Excel이 보고한 UsedRange 전체를 배열로 복사한다.

권고: 요청 본문 32~35MB 상한, OOXML 엔트리/압축률/총 압축해제 크기 검사, 최대 행·열·셀
수, CSV 행/필드 길이 상한을 파싱 전에 적용한다. C#에도 파일 크기와 UsedRange 상한을
추가한다.

### SEC-MED-003 — 재현 불가능한 의존성 설치

근거: `backend/pyproject.toml:12-15`.

범위 지정만 있고 lock 파일·해시가 없다. 현재 검증 환경은 Django 5.2.17,
openpyxl 3.1.5, Waitress 3.0.2이며 `pip check`는 통과했다. Django 5.2.17은 2026-08-04
보안 릴리스지만, 다음 설치가 같은 조합이라는 보장은 없다.

권고: 운영용 `requirements.lock`을 정확 버전과 SHA-256으로 생성하고 설치 시
`--require-hashes`를 사용한다. Docker base image도 digest로 고정한다.

공식 근거:

- https://docs.djangoproject.com/en/5.2/releases/5.2.17/
- https://github.com/Pylons/waitress/blob/main/HISTORY.txt
- https://openpyxl.readthedocs.io/en/stable/changes.html

### SEC-MED-004 — 요청 ID 정제 우회

근거: `backend/apps/returns/views.py:85`.

`RequestIdMiddleware`는 100자와 안전 문자 집합을 강제하지만 반품 생성 UI만 원본
`X-Request-ID` 헤더를 서비스에 넘긴다. SQLite에서는 100자 초과 문자열이 감사 로그에
들어갈 수 있고, PostgreSQL에서는 길이 오류로 트랜잭션이 실패할 수 있다.

권고: 모든 뷰에서 `_request_id(request)` 또는 `request.request_id`만 사용한다.

### SEC-LOW-001/002 — HTTP 의미와 리다이렉트

- `backend/apps/expiry/views.py:146`: GET에서 정책 레코드 생성
- `backend/apps/returns/views.py:255`: 외부 `next` URL 허용

권고: 정책 기본 객체 생성은 POST/설치 migration으로 옮기고, `next`는
`url_has_allowed_host_and_scheme()`로 검증한다.

## 통과한 보안 통제

- 유통기한 상태 변경 POST의 CSRF 차단
- 비창고 역할의 유통기한 기능 접근 거부
- 상품명·로케이션·검토 메모 저장형 XSS 이스케이프
- 세션 쿠키 HttpOnly + SameSite=Lax
- 응답 요청 ID의 CR/LF·길이 필터
- I1250 목적지 `https://openapi.foodsafetykorea.go.kr` 고정, 필터 percent encoding
- API 키 HTML·도메인 오류 메시지 비노출
- 수동 공식 기준에 보고번호/바코드 요구
- 업로드 확장자 위장과 선언 크기 초과 거부
- C# CSV/Excel 수식 주입 중화, 매크로 자동 실행 차단, 외부 링크 갱신 차단
- 감사·재고 원장 append-only, Outbox lease fencing, 환불/반품 멱등성 회귀

Ruff `S` 보안 규칙은 I1250의 `urllib` 호출 2건을 S310으로 표시했다. URL scheme/host가
상수로 고정되고 이를 회귀 테스트로 확인했으므로 SSRF 발견이 아니라 검토 완료된
경고로 분류했다.

## 새 테스트와 결과

- 파일: `backend/tests/test_security_expiry.py`
- 보안 테스트: 21 passed, 9 strict xfailed
- 전체 Python: 103 passed, 9 xfailed
- C# 입고 대조: 447 checks, UI smoke, 1,500 × 1,500 stress 통과
- C# 비관적 테스트: SAFE 10, EXPOSED 0, POLICY 6
- `pip check`: 통과
- Django local deploy check: loopback HTTP 계약에 따른 경고 4건

strict xfail은 테스트 미완성이 아니라 위 표의 Open 결함을 재현하는 고정 테스트다.
수정 후 해당 테스트가 XPASS하면 전체 테스트가 실패하도록 설정되어 있어 xfail 표식을
제거하고 일반 회귀 테스트로 승격해야 한다.

## 수정 우선순위

1. `SEC-HIGH-001` Compose 제거/하드닝
2. `SEC-MED-001`, `002`, `005` 업로드·UsedRange 상한
3. `SEC-MED-004` 요청 ID 정제 경로 통일
4. `SEC-MED-003` 의존성 lock + 해시
5. GET 부작용, open redirect, 로그인 제한, API 응답 상한

이번 작업은 사용자 요청에 따라 탐색·테스트·보고까지만 수행했으며 운영 코드의 동작은
변경하지 않았다.
