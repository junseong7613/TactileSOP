# TactileSOP — Claude Code 프로젝트 지침

## 작업 방식
- 사용자는 한국어로 지시한다. 응답은 한국어, 코드·주석·README는 영어(GitHub 공개용).
- 명령은 직접 실행하고 결과를 확인한 뒤 짧게 보고한다. 실패하면 원인을 찾아 고친다.
- 되돌릴 수 없는 작업(대량 삭제, 강제 덮어쓰기, git push)은 실행 전에 확인받는다.
- 결정은 docs/DECISIONS.md에 날짜·근거와 함께 추가하고, 단계를 마치면 "현재 상태"를 갱신한다.

## 목표
움직임이 제한된(장갑 착용, 손이 묶인) 실험자를 작업 "도중에" 돕는 완전 오프라인 로컬 AI.
세 가지를 실시간으로 감지하고 즉시 알린다:
1. 수칙: 보호구(장갑, 실험복, 보안경) 착용
2. 시약: 지금 집은 시약이 맞는지, 유효기간이 지나지 않았는지
3. 프로토콜: 지금 단계가 순서에 맞는지, 수치(칭량값 등)가 범위 안인지, 시간 조건을 지키는지

## 경쟁 대비 차별점 (docs/RELATED_WORK.md 참조)
- 기존 시스템(LabOS, Viture Helix)은 영상을 서버·클라우드의 대형 VLM으로 보낸다. 우리는 완전 오프라인.
- 대형 VLM 단일 판단 대신: 역할별 소형 감지기 + 결정론적 규칙 엔진(근거 기록, 감사 가능).
- 수칙·시약·프로토콜 통합. 안내 방식은 햅틱 + 짧은 음성 혼합을 사용자 실험으로 검증(Phase 4).
- 정확도로 235B 모델을 이기려 하지 않는다. 프라이버시, 지연, 비용, 감사 가능성으로 경쟁한다.

## 아키텍처
webcam → perception(역할별)
  - ppe: 소형 객체 감지
  - reagent: QR/바코드 1순위(OpenCV 내장), 라벨 OCR(Tesseract) 보조
  - display: 저울 등 기기 화면 수치 읽기
  - step: SOP 상태 머신 + 확인 지점 + 사용자 "다음" 입력, 애매한 장면만 소형 VLM(llama.cpp)
→ event stream(타임스탬프가 붙은 관측 이벤트)
→ rule engine(결정론적: 판정 + 사유코드 + 근거)
→ feedback(콘솔/소리 → 햅틱·음성) → audit log(이벤트, 판정, 모델 버전, 시각. 원본 영상은 저장하지 않음)

## 첫 대상 실험
완충액 제조(Tris-HCl 또는 PBS): 보호구 확인 → 시약 확인 → 칭량 → 용해 → pH 조정 → 정용 → 라벨링.
데모와 데이터 수집은 안전한 대체물(물, 소금, 설탕에 인쇄 라벨과 QR을 붙인 병, 주방용 전자저울)로 한다.

## 환경
- Windows x64, Intel Core Ultra 5 226V, RAM 16GB, PowerShell 5.1
- Python: .\.venv\Scripts\python.exe (miniconda base Python으로 만든 venv. conda env는 쓰지 않음)
- 설치됨: Git, Tesseract 5.4(C:\Program Files\Tesseract-OCR, PATH 미등록), llama.cpp(winget ggml.llamacpp)
- 런타임은 완전 오프라인. 설치·다운로드 단계만 예외. 모델은 models/에 두고 git 제외.
- 라이선스 확인: 사용하는 모델·라이브러리의 라이선스를 DECISIONS에 기록(예: AGPL 계열 감지 라이브러리 주의).

## 금지
- 실제 위험 화학물질 사용 안내. 데모는 안전한 대체물로만.
- 원본 영상·이미지의 영구 저장. 단, 사용자가 명시적으로 수집한 학습·평가용 데이터는 data/captures에만 두고 git 제외.
- 실측하지 않은 성능 수치를 README에 쓰는 것.

## 로드맵
- Phase 0: 환경과 하드웨어 확인. 웹캠 캡처, QR/바코드 디코딩, Tesseract, llama.cpp 소형 VLM 동작 확인, CPU/iGPU/NPU 가속 경로 조사(OpenVINO 등)
- Phase 1: 프로토콜 스키마(YAML, 상태 머신: 단계, 필요 시약, 보호구, 수치 범위, 시간 조건) + 결정론적 규칙 엔진 + 시뮬레이션 이벤트 스트림으로 단위 테스트(카메라 없이)
- Phase 2: 감지 모듈(reagent → display → ppe → step 순서), 각 모듈 단독 정확도와 지연 측정
- Phase 3: 통합 실시간 루프, 소품 제작(QR 라벨 생성 스크립트), 시나리오별 시연
- Phase 4: 안내 방식(햅틱/음성/혼합) 사용자 실험 설계, XIAO + LRA 햅틱
- Phase 5: 절제 실험과 README·문서화

## 현재 상태
- Phase 0 완료 (2026-11-30). 웹캠 실물 OCR 측정은 Phase 2로 연기
- Phase 1 완료 (2026-11-30). QR 규격(docs/QR_SPEC.md), 프로토콜 스키마, 규칙 엔진(docs/RULES.md), 시뮬레이터, 라벨 생성기
- Phase 1.1 완료 (2026-11-30). 검토 반영: 확인 지점 잠금·영점/옮겨 담기, 작업자·교정·제품 라벨 QR, 보호구 확인 시점(start_only/continuous), pH 과적정, mix 단계. 규칙 19개·사유코드 34개, 시나리오 18개, pytest 133개 통과
- MIT 라이선스 추가, GitHub(origin/main)에 push 완료 (2026-11-30)
- 다음: Phase 2a (실시간 QR → 이벤트, 손에 든 병 확인, SOURCE_UNVERIFIED/WRONG_SOURCE 규칙, live_reagent.py 데모, EVAL_REAGENT.md). 세부 할 일과 준비물은 docs/NEXT.md
