# PMS Inventory Operations Hub

[![CI](https://github.com/Hojin-LIM1/logistics-operations-hub/actions/workflows/ci.yml/badge.svg)](https://github.com/Hojin-LIM1/logistics-operations-hub/actions/workflows/ci.yml)
[![Version](https://img.shields.io/badge/version-v0.3.0-0F766E)](VERSION.txt)
[![Platform](https://img.shields.io/badge/platform-Windows%2010%2F11-2563EB)](사용설명서.md)
[![Status](https://img.shields.io/badge/status-portfolio%20preview-D97706)](SECURITY_REVIEW-20260819.md)

한 대의 Windows PC에서 사용하는 PMS 중심 재고 운영 포트폴리오 프로젝트입니다. PMS 전체 재고 스냅샷을 기준점으로 삼고, 입고·반품 재입고·출고·조정을 수정 불가능한 재고 이벤트로 기록합니다.

> 현재 버전: **v0.3.0 Inventory & Expiry Preview** · 2026-08-19
> 배포 경계: 단독 PC, 단일 운영자, loopback 전용 로컬 서비스

## v0.3.0에서 달라진 점

기존 `v0.2.0 Logistics Operations Hub`는 출퇴근·반품·입고 대조·X밴드를 한 런처에서 실행하는 통합 프리뷰였습니다. `v0.3.0`은 향후 물류 기능이 누적될 제품 뼈대를 **PMS 기준 재고, 재고 원장, 재고 조회**로 다시 잡았습니다. 출퇴근 자동화와 X밴드 펌웨어는 핵심 제품에서 제외하고 기존 Git 이력으로 보존합니다.

| 버전 | 성격 | 주요 범위 |
|---|---|---|
| **v0.3.0** | Inventory & Expiry Preview | PMS 스냅샷, 불변 재고 원장, 조회, 유통기한 분석, 입고·반품 재입고 |
| v0.2.0 | Logistics Integration Preview | 출퇴근, 반품, 입고 대조, X밴드 실행 허브 |

## 핵심 기능

- PMS 기준 재고 업로드: `.xlsx`, `.csv`, SHA-256 중복 차단
- 재고 조회: 창고·상품·로케이션·LOT·유통기한 단위 조회
- 불변 재고 원장: 직접 수정·삭제 금지, 취소 분개 지원
- PMS 재대조: `직전 예상 재고 ↔ 새 PMS 실제 재고` 차이 기록
- 입고 취합 연결: PMS/EzAdmin 대조 결과의 일치 행을 입고 이벤트로 반영
- 유통기한 분석: 3개월 표본 중앙값·최댓값·온도별 허용일수 기반 이상치 판정
- 기존 `유통기한_표본` 시트 이관과 신규 입고 유통기한 자동 관측
- 식품안전나라 I1250 공식 소비기한 조회와 품목제조보고번호 검증 매핑
- 담당자 검토 상태·메모·판정 당시 근거값 보존
- 검수 완료 반품의 재고 원장 재입고 및 환불 멱등성·Outbox 유지
- 터치 친화형 Windows WinForms 실행 셸

## 재고 계산 원칙

```text
현재 예상 재고 = 최신 PMS 기준 수량 + 최신 PMS 이후 원장 이벤트 합계
다음 PMS 차이 = 새 PMS 실제 수량 - 직전 현재 예상 재고
```

새 PMS 전체 스냅샷이 반영되면 이전 이벤트는 기준값에 흡수되고 미반영 증감은 0에서 다시 시작합니다. 새 파일에서 누락된 기존 재고키는 재고 0으로 처리합니다.

## 구조

```text
PMSInventoryHub.exe        터치형 Windows 실행 셸
backend/                   Django 운영 UI, 재고·반품·유통기한 도메인
modules/inbound/           PMS/EzAdmin 입고 대조 C# 애플리케이션
launcher-source/           WinForms 실행 셸 소스
scripts/                   설치·기동·관리자 생성 스크립트
vendor/                    오프라인 설치용 Waitress 패키지
```

세부 설계 결정은 [ARCHITECTURE.md](ARCHITECTURE.md), 유통기한 데이터와 외부 API 경계는 [EXPIRY_INTEGRATION.md](EXPIRY_INTEGRATION.md)를 참고하세요.

## 빠른 실행

1. `최초설치.cmd`를 실행합니다. Python 3.12와 최초 설치 시 인터넷 연결이 필요합니다.
2. `scripts/create_admin.ps1`을 PowerShell에서 실행해 로컬 관리자 계정을 만듭니다.
3. `실행.cmd` 또는 `PMSInventoryHub.exe`를 실행합니다.
4. `PMS 기준 재고`에서 PMS 전체 재고 파일을 먼저 올립니다.
5. `유통기한 > 표본 엑셀 반영`에서 기존 자동화본을 한 번 이관합니다.
6. 재고 조회, 입고 결과 반영, 유통기한 분석, 반품 운영을 사용합니다.

가변 데이터와 비밀값은 저장소 밖 `%LOCALAPPDATA%\PMSInventoryOperationsHub`에 저장되며, 서비스는 `127.0.0.1:8765`에만 바인딩됩니다. 자세한 운영 절차는 [사용설명서.md](사용설명서.md)에 정리했습니다.

## 식품안전나라 OpenAPI

실시간 소비기한 조회를 사용하려면 식품안전나라 OpenAPI 키를 실행 환경의 `MFDS_API_KEY`에 설정합니다. API 키가 없어도 내부 표본 분석과 수동 공식 기준 연결은 동작합니다. 키는 코드·DB·로그에 저장하지 않습니다.

## 개발 및 검증

```powershell
cd backend
python -m pytest -q
python manage.py check
python manage.py makemigrations --check --dry-run
python -m ruff check .

cd ..\launcher-source
.\build.cmd
cd ..
.\PMSInventoryHub.exe --self-test
```

| 검증 | v0.3.0 결과 |
|---|---|
| Python 회귀 테스트 | 103 passed, 9 strict xfailed |
| 신규 보안 테스트 | 21 passed, 9 strict xfailed |
| 실제 유통기한 표본 파싱 | 8,176 rows, 0 issues |
| C# 입고 대조 | 447 checks + UI smoke + 1,500 × 1,500 stress |
| WinForms 실행 셸 | compile PASS, self-test exit 0 |
| 로컬 서비스 | Waitress 기동·health·DB query·안전 종료 PASS |

전체 실행 근거는 [통합_테스트_결과.md](통합_테스트_결과.md), 보안 검토와 의도적으로 남겨 둔 결함은 [SECURITY_REVIEW-20260819.md](SECURITY_REVIEW-20260819.md)에 공개했습니다.

## 운영 경계와 성숙도

이 프로젝트는 **포트폴리오 프리뷰이며 아직 운영 배포판이 아닙니다.** 단독 PC 프로필은 Waitress 1 thread와 SQLite `BEGIN IMMEDIATE`를 사용하는 단일 writer 계약입니다. `select_for_update()`가 SQLite에서 행 잠금을 제공한다고 주장하지 않습니다.

다중 사용자·다중 프로세스 운영은 `config.settings_production`과 PostgreSQL이 필요하며, production 설정은 SQLite 기동을 거부합니다. 실 PG·택배사·OTP 연동, Food QR 보조 조회, 임의 사이트 크롤링, 다중 창고 이동 워크플로는 현재 범위 밖입니다.

## 배포 파일 무결성

저장소에는 재현 가능한 소스와 테스트, 문서, 로컬 설치 편의를 위한 검증된 소형 실행 파일이 포함됩니다. `BUILD-MANIFEST.sha256`으로 패키지 파일의 SHA-256을 확인할 수 있으며, 배포 ZIP은 GitHub Releases에서 버전별로 관리합니다.
