# Logistics Operations Hub 0.2.0

[![CI](https://github.com/Hojin-LIM1/logistics-operations-hub/actions/workflows/ci.yml/badge.svg)](https://github.com/Hojin-LIM1/logistics-operations-hub/actions/workflows/ci.yml)
[![Portfolio Preview](https://img.shields.io/badge/release-0.2.0%20portfolio-0F766E)](VERSION.txt)

한 대의 Windows PC에서 출퇴근 자동화, 반품 운영, PMS–EzAdmin 입고 대조, X밴드 반납을 실행하고 이력을 확인하는 포트폴리오 프리뷰입니다.

이 프로젝트의 통합 수준은 **하나의 프로세스로 재작성한 제품**이 아니라 **독립 업무 모듈을 일관된 설치·실행·감사 화면으로 묶은 로컬 운영 허브**입니다. Excel COM, Python 데이터 처리, Django 트랜잭션, ESP32 펌웨어의 기술 경계를 보존하면서 사용자는 하나의 런처에서 업무를 시작합니다.

## 핵심 개선점

- 반품 업무에 로그인 기반 운영 UI와 접수→회수→입고→검수→환불 수직 흐름 추가
- Django 개발 서버 대신 loopback 전용 Waitress 1-thread 로컬 프로필 사용
- SQLite 쓰기 트랜잭션을 `IMMEDIATE`로 직렬화하고 단일 PC·단일 서버 계약을 명시
- 설치별 무작위 Secret Key와 `%LocalAppData%\LogisticsOperationsHub` 외부 데이터 폴더 사용
- 출퇴근·반품·입고·런처의 개인정보 최소화 JSONL 실행 이력 통합
- 입고 파일의 내용 해시 중복, 파일 날짜·내부 작업일자 불일치 검증
- 입고 매칭을 전수 탐색에서 복합키 인덱스로 변경
- X밴드 실물 빌드의 상태 조작용 시리얼 명령 차단 및 반납 상태 NVS 저장
- 익명 시연 데이터는 명시적 관리 명령으로만 생성하고 비밀번호는 코드에 저장하지 않음

## 빠른 시작

1. `LogisticsUnifiedApp.exe`를 실행합니다.
2. `최초 설치 / 복구`로 Python 3.12 공용 환경을 준비합니다.
3. `관리자 설정`으로 로컬 반품 관리자 계정을 만듭니다.
4. 각 업무 카드 또는 X밴드 탭에서 모듈을 실행합니다.
5. `통합 실행 이력` 탭에서 성공·실패·요약을 확인합니다.

상세 사용법은 [사용설명서.md](사용설명서.md), 설계 판단과 경계는 [ARCHITECTURE.md](ARCHITECTURE.md), 검증 결과는 [통합_테스트_결과.md](통합_테스트_결과.md)를 참고합니다.

## 포트폴리오 범위

반품 PG·택배·OTP, X밴드 Wi-Fi 동기화, 실제 ESP32/센서 반복 시험은 포함하지 않습니다. PostgreSQL 동시성 검증이 필요한 서버형 배포와 한 PC에서 한 명이 사용하는 SQLite 로컬 배포를 같은 보장 수준으로 주장하지 않습니다.

이 버전은 `0.2.0 Portfolio Preview`이며, 각 하위 모듈의 alpha/PoC 성숙도를 숨기지 않습니다.

## 저장소와 배포 파일

저장소에는 재현 가능한 소스, 테스트, 문서와 로컬 설치 편의를 위한 검증된 소형 실행 파일이 함께 들어 있습니다. 배포 ZIP과 시연 영상은 GitHub Releases에서 버전별로 관리하며, 포함된 바이너리는 `BUILD-MANIFEST.sha256`으로 무결성을 확인할 수 있습니다.
