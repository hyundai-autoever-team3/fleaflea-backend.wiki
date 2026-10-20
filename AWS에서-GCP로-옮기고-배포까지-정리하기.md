**작업 영역:** 공통 인프라 · **기술 주제:** GCP 이전·Blue/Green 배포·운영 자동화 · **작성자:** [SeungJunS0ng](https://github.com/SeungJunS0ng) · **작성일:** 2026년 10월 12일(KST)

**확인 범위:** 운영 VM과 배포 기록, 백업·복원 및 정리 실행 로그, 알림 수신, 이미지 URL 서명 측정. 화면 전체 로딩 시간과 배포 중 WebSocket 연결의 연속성은 별도 검증이 필요하다.

[팀 Wiki 홈](Home) → 공통 인프라 → 배포·운영

## 서버만 바꾸면 끝날 줄 알았는데

AWS에서 사용하던 백엔드를 GCP로 옮기면서 EC2를 Compute Engine으로, 이미지 저장소인 S3를 Cloud Storage로 바꿨다. 그런데 새 서버에서 애플리케이션이 실행된다고 이전이 끝나는 것은 아니었다. 도메인과 인증서, 배포 경로, DB 백업, 쌓이는 Docker 이미지까지 새 환경에서 계속 관리할 수 있어야 했다.

다음 배포에서도 같은 절차를 쓸 수 있도록 배포와 운영 작업을 정리했다. 이미지가 늦게 보이는 문제도 있어 먼저 URL을 만드는 데 걸리는 시간을 측정했다.

## GCP에서는 이렇게 구성했다

| 역할 | 구성 |
| --- | --- |
| 백엔드 실행 | 서울 리전의 Compute Engine VM, `e2-standard-2` — 2 vCPU·8 GB |
| 외부 요청·HTTPS | Nginx와 Let's Encrypt 인증서 |
| 애플리케이션 | Docker Compose의 Blue·Green 컨테이너 |
| DB·Redis | 같은 VM의 PostgreSQL 16·Redis 7.4 컨테이너 |
| 이미지 저장 | 비공개 Cloud Storage 버킷, V4 서명 URL로 조회 |
| 배포 이미지 저장 | Artifact Registry |
| CI·CD | GitHub Actions, Workload Identity Federation 인증, IAP 경유 SSH |
| 운영 확인 | Cloud Monitoring·Ops Agent·정기 점검 스크립트 |

외부 API 주소는 `api.fleaflea.app`을 유지했다. OAuth 콜백 주소도 같은 도메인을 쓰도록 이어 갔으며, 전환 후 실제 로그인까지 확인했다. GitHub Actions는 장기 서비스 계정 키 파일 대신 Workload Identity Federation으로 인증하고, 운영 설정 값은 서버에서 주입한다.

이 구조에서 Blue와 Green은 서로 다른 VM 두 대가 아니다. **VM 한 대에 애플리케이션 컨테이너 두 개를 두고 Nginx가 요청을 보낼 대상을 바꾸는 방식**이다. DB와 Redis도 공유하므로 애플리케이션 교체에는 대응할 수 있어도, VM 자체가 멈추는 장애까지 해결하는 구성은 아니다.

## 실행 중인 컨테이너를 먼저 내리지 않도록

기존 컨테이너를 내리고 새 컨테이너를 올리면 기동하는 동안 요청을 받을 곳이 없어진다. 그래서 사용하지 않는 슬롯에 새 버전을 먼저 실행하고, 정상 기동을 확인한 뒤 Nginx를 전환하도록 바꿨다.

배포 순서는 다음과 같다.

1. `main`의 CI가 성공하면 해당 커밋으로 이미지를 빌드하고 Artifact Registry에 올린다.
2. 이미지 digest를 기준으로 반대쪽 슬롯을 실행한다. 같은 태그가 바뀌더라도 배포 대상이 달라지지 않도록 하기 위해서다.
3. 새 컨테이너의 상태와 `/actuator/health`를 확인한 뒤 Nginx upstream을 전환한다.
4. 전환 후 60초 동안 상태를 관찰한다. 이 구간에 새 upstream으로 들어온 `/api/` 요청이 20건 이상이고 5xx 비율이 5%를 넘으면 이전 upstream으로 돌린다.
5. 검증을 통과하면 활성 슬롯을 기록하고, 기존 연결을 위해 90초 더 기다린 뒤 이전 컨테이너를 중지한다.

상태 검사나 Nginx 전환에 실패했을 때도 이전 upstream을 복원한다. 동시에 두 배포가 실행되거나 이미지 정리가 배포와 겹치지 않도록 잠금도 사용했다.

여기서 90초 대기는 기존 연결에 시간을 주는 장치다. 오래 유지되는 WebSocket 연결을 끝까지 보장하는 것은 아니므로, 채팅은 프론트의 재접속과 누락 메시지 조회를 함께 확인해야 한다. DB도 두 버전이 공유하니 스키마 변경은 이전 버전과의 호환성을 고려해야 하고, 컨테이너 롤백이 DB 변경까지 되돌려 주지는 않는다.

## 같은 배포 실패여도 원인은 달랐다

처음에는 새 컨테이너가 `healthy`가 되고 Nginx 검사까지 통과했는데도 배포가 실패했다. 로그를 보면 전환 후 API 요청 27건 중 2건이 5xx여서 자동으로 이전 버전으로 돌아간 상황이었다. 비율로는 약 7.4%이니 설정한 5% 기준을 넘었다.

이때 500이 발생한 요청은 `DELETE /api/v1/auth/logout`이었고, 애플리케이션 로그에는 JPA 삭제 작업의 트랜잭션이 없다는 `TransactionRequiredException`이 남았다. 이미지 다운로드나 VM 사양 때문에 배포가 실패한 것은 아니었다. 배포 실패 표시만 보고 같은 원인으로 묶지 않고, 어느 단계에서 어떤 요청이 실패했는지 확인할 필요가 있었다.

그다음 배포는 훨씬 앞에서 멈췄다. 이번에는 컨테이너를 시작하기도 전, `prod-candidate` 태그를 바꾸는 과정에서 아래 오류가 났다.

```text
PERMISSION_DENIED: Permission 'artifactregistry.tags.delete' denied
```

배포 서비스 계정에는 Artifact Registry Writer 역할을 부여해 둔 상태였다. 이미지 업로드와 태그 생성은 가능하니 충분하다고 생각했지만, 사용 중인 `gcloud artifacts docker tags add`는 기존 태그가 있으면 삭제 후 다시 생성한다. Writer에는 그 삭제 권한이 없었던 것이다. 태그가 처음 만들어질 때는 드러나지 않을 수 있는 차이였다.

해결할 때는 프로젝트 전체 관리자 권한을 추가하지 않았다. `artifactregistry.tags.delete` 하나만 포함한 커스텀 역할을 만들고, 해당 Artifact Registry 저장소에 한정해 배포 서비스 계정에 부여했다. 기존 Writer 역할은 유지했다.

재실행에서는 후보 태그 갱신부터 서버 배포, `prod-current`·`prod-rollback` 갱신까지 통과했다. 앞선 5xx 실패 때는 전환 후 롤백했지만, 이번 권한 오류는 SSH 접속 전에 나서 운영 컨테이너가 바뀌지 않았다.

## Docker 이미지가 다시 쌓이지 않게

AWS에서 배포할 때 이전 Docker 이미지가 누적돼 디스크를 차지한 적이 있었다. GCP로 옮겨도 Docker를 사용하는 이상 같은 문제가 생길 수 있어, VM 내부와 Artifact Registry를 나눠 정리하도록 했다.

| 위치 | 정리 기준 | 남기는 대상 |
| --- | --- | --- |
| 운영 VM | 매일 오래되거나 불필요한 로컬 이미지를 정리 | 모든 컨테이너가 참조하는 이미지, Blue·Green 설정의 이미지, 최신 프로젝트 이미지 3개 |
| Artifact Registry | 7일이 지난 `backend` 이미지 버전을 삭제 후보로 지정 | `prod-` 태그가 붙은 버전과 최신 10개 버전 |

로컬 정리는 강제 삭제를 사용하지 않고, 배포와 같은 잠금을 잡도록 했다. DB·Redis의 데이터 볼륨을 지우는 `volume prune`이나 무조건적인 `system prune -a`로 해결하지는 않았다. 실제 정리 실행 기록도 확인했다.

현재 운영용 태그는 세 가지다. `prod-candidate`는 배포 후보, `prod-current`는 현재 버전, `prod-rollback`은 직전 버전을 가리킨다. Registry의 보존 정책과 로컬 이미지 보호는 서로 다른 장치이므로 둘 다 필요했다.

## 백업 파일이 있다는 것과 복원된다는 것은 달랐다

DB 백업은 VM 바깥의 Cloud Storage에 저장하고, 업로드한 파일을 다시 내려받아 체크섬을 확인하도록 했다. 여기에 임시 DB를 만들어 `pg_restore`로 복원하고 주요 테이블을 조회하는 검증도 추가했다. 운영 DB를 덮어쓰지 않고 복원 가능성을 확인하려는 방식이다.

| 작업 | 예약 시각·주기 |
| --- | --- |
| DB 백업 | 매일 오전 3시(KST) |
| 임시 DB 복원 검증 | 일요일 오전 3시 30분(KST) |
| VM 이미지 정리 | 매일 오전 4시(KST) |
| 백업·복원·정리 경과 시간과 컨테이너 상태 점검 | 5분 간격 |

타이머에는 최대 60초의 무작위 지연이 있어 실제 시작 시각은 조금 달라질 수 있다. 오늘은 예약만 등록한 것이 아니라 백업과 복원 검증을 직접 실행했고, 로그의 `backup_completed`·`restore_verified`를 확인했다. 이것이 VM 전체를 새로 만들고 서비스를 복구하는 재해 복구 훈련까지 끝냈다는 뜻은 아니다.

HTTPS 인증서는 Certbot 타이머로 갱신하고, 갱신 후에는 Nginx 설정 검사와 reload를 실행하도록 했다. 외부 HTTPS 상태 검사, 자원 사용량, 컨테이너 상태와 유지보수 실패 알림도 구성했다. 테스트 알림 메일이 실제로 도착한 것까지 확인했으며, 이때 발생시킨 `notification_test` 오류는 실제 서비스 장애가 아니었다.

## 이미지가 느리다고 서버부터 키우지는 않았다

마켓과 도감 이미지가 늦게 보이는 문제를 확인하던 중, 같은 이미지를 조회해도 GCS 서명 URL을 매번 새로 만들고 있다는 점을 찾았다. VM 서비스 계정으로 서명할 때 IAM 호출이 발생하니, 목록의 이미지 수만큼 순서대로 기다리는 비용이 생겼다.

기존 Caffeine 의존성을 사용해 이미지 키별 서명 URL을 최대 10,000개 보관하도록 바꿨다. 기본 유효 기간이 1시간인 URL은 59분 후 다시 생성하며, 서명에 걸린 시간도 캐시 수명에서 차감한다. 같은 키의 동시 조회는 서명 작업 하나를 공유하고, 업로드·삭제·복사 성공 시 해당 키를 무효화한다.

실제 운영 VM의 임시 컨테이너에서 같은 이미지 20개의 URL 생성 시간을 세 번 비교했다. 운영 데이터를 변경하거나 테스트용 앱으로 운영 트래픽을 전환하지 않았으며, 반복 조회는 100회의 평균이다.

| 실행 | 캐시 없이 생성 | 캐시 최초 조회 | 캐시 반복 조회 |
| --- | ---: | ---: | ---: |
| 1회 | 1,662.182ms | 1,363.534ms | 0.172ms |
| 2회 | 1,346.548ms | 1,276.863ms | 0.027ms |
| 3회 | 1,272.843ms | 1,288.348ms | 0.025ms |

반복 조회의 서명 비용은 줄었지만, 이 수치는 **URL 생성 구간만** 측정한 결과다. API 전체 응답 시간이나 브라우저가 이미지를 내려받아 표시하는 시간은 포함하지 않는다. 최초 조회와 새 프로세스의 캐시 미적중에는 기존 비용이 남고, 원본 이미지의 크기도 줄어들지 않는다.

그래서 이번에는 인스턴스를 증설하지 않았다. 이후에도 첫 로딩이 느리다면 썸네일·리사이징과 실제 다운로드 구간을 확인하는 쪽으로 이어 갈 생각이다.

## 오늘 확인한 지점과 다음에 볼 것

작성 시점의 최신 배포는 이미지 캐시가 포함된 `d07d4a1`이다. CI와 CD가 모두 성공했고, 활성 Green 컨테이너·PostgreSQL·Redis가 `healthy`, 외부 `/actuator/health`가 `UP`인 것을 확인했다. Blue·Green 이름은 배포할 때마다 바뀌므로 특정 색을 영구적인 운영 서버로 보면 안 된다.

오늘 정리한 것은 새 서버 실행뿐 아니라 배포 실패 시 되돌아갈 경로, 이미지 보존, 백업 검증과 알림까지였다. 다만 상태 검사 성공만으로 모든 사용자 기능이 정상이라고 볼 수는 없다. 다음에는 프론트 채팅 연동에서 배포 중 재접속·메시지 복구를 확인하고, 이미지 최적화 효과도 실제 화면의 요청 시간으로 살펴보려 한다.

관련 구현과 실행 기록은 아래에서 확인할 수 있다.

- [GCP 인증서 자동 갱신과 기존 AWS 배포 설정 정리 — PR #179](https://github.com/hyundai-autoever-team3/fleaflea-backend/pull/179)
- [운영 보완 변경 — PR #181](https://github.com/hyundai-autoever-team3/fleaflea-backend/pull/181)
- [GCS 이미지 서명 URL 캐시 — PR #185](https://github.com/hyundai-autoever-team3/fleaflea-backend/pull/185)
- [권한 보완 후 성공한 CD 재실행](https://github.com/hyundai-autoever-team3/fleaflea-backend/actions/runs/38220562973)
- [이미지 캐시가 포함된 최신 배포](https://github.com/hyundai-autoever-team3/fleaflea-backend/actions/runs/38222268219)
- [배포 스크립트](https://github.com/hyundai-autoever-team3/fleaflea-backend/blob/d07d4a1c1e16ada7e63f45ce0236d357b5f7f5e7/deploy/gcp/deploy.sh) · [백업·이미지 정리 스크립트](https://github.com/hyundai-autoever-team3/fleaflea-backend/blob/d07d4a1c1e16ada7e63f45ce0236d357b5f7f5e7/deploy/gcp/operations.py)


## 후속 확인 — 2026년 10월 20일

현재 외부 상태 확인 주소는 [https://api.fleaflea.app/readyz](https://api.fleaflea.app/readyz)다. 본문의 배포 버전과 /actuator/health 결과는 10월 12일 당시 기록이다. /readyz는 앱의 요청 수용 상태와 DB 연결을 확인하므로 UP이어도 채팅이나 이미지 업로드까지 정상이라는 뜻은 아니다.

이미지는 이후 목록 썸네일과 상품 상세 원본 URL 제공까지 개선했다. 다만 이 글에서 측정한 것은 URL 생성 시간이어서 화면이 얼마나 빨라졌는지는 아직 수치로 확인하지 못했다.
