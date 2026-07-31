# orm-schema-map

**MyBatis XML** 또는 **JPA/Hibernate 엔티티**만 읽어 테이블 중심 스키마 지도를 뽑는 Claude Code 플러그인. DB 접속 불필요.

낯선 Spring 프로젝트에 진입할 때 "이 코드가 어떤 테이블을 쓰나"를 코드만 보고 답함. 프로젝트의 ORM 을 **자동 감지**해 알맞은 파서로 분기함.

- **도메인 지도** — 테이블 목록, 사용 빈도순 정렬, 관계(FK/조인) 그래프
- **영향도 역조회** — 특정 테이블 스키마를 바꾸면 어느 DAO·Repository·구문이 깨지는지
- **위험 신호** — 정적 분석 사각지대, 인젝션 위험, N+1 위험 지점

## 설치

```
/plugin marketplace add koclam98/db-schema-map
/plugin install orm-schema-map@koclam98-tools
```

## 사용

```
/orm-schema-map:db-schema-map
```

스킬이 알아서 프로젝트 루트를 잡아 스크립트를 돌림. 직접 돌리려면:

```bash
# 전체 스키마 지도 (ORM 자동 감지)
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/schema_map.py" <프로젝트루트>

# 특정 테이블 영향도 — 스키마 변경 전에 이것부터
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/schema_map.py" <루트> --table dsu_prj_m

# 기계 판독용 JSON (원본 SQL / 엔티티 선언 포함)
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/schema_map.py" <루트> --format json

# 자동 감지 무시하고 강제 지정
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/schema_map.py" <루트> --orm jpa

# 파서 자체 검증 (양쪽 파서 모두)
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/schema_map.py" --selfcheck
```

한 프로젝트에 MyBatis 와 JPA 가 둘 다 있으면(마이그레이션 중인 레거시에서 흔함) 양쪽 지도를 이어서 출력함.

## 업데이트

새 버전을 받으려면 **두 단계**임. 마켓플레이스 카탈로그 갱신과 플러그인 갱신이 별개로 동작함.

```
/plugin marketplace update koclam98-tools
/plugin update orm-schema-map
```

`/plugin update` 는 인자 없이 쓰면 설치된 플러그인 전부를 갱신함.

### 이름이 네 개라 헷갈리는 지점

명령마다 넣어야 하는 이름이 달라서 아래를 참고할 것.

| 자리 | 값 | 쓰이는 명령 |
|---|---|---|
| 리포(마켓플레이스 소스) | `koclam98/db-schema-map` | `marketplace add` |
| 마켓플레이스명 | `koclam98-tools` | `install` 의 `@` 뒤, `marketplace update` |
| 플러그인명 | `orm-schema-map` | `install`, `update` |
| 스킬명 | `db-schema-map` | 실제 호출 (`/orm-schema-map:db-schema-map`) |

### 관리

```
/plugin                                       # 설치 목록·상태 확인
/plugin uninstall orm-schema-map@koclam98-tools
/plugin marketplace remove koclam98-tools     # 마켓플레이스 제거 (설치분도 같이 삭제됨)
```

터미널에서는 `/plugin ...` 대신 `claude plugin ...` 으로 동일하게 동작함.

### 포크해서 고칠 때

`plugin.json` 과 `marketplace.json` 의 `version` 을 **같이** 올려야 함. 값이 그대로면 Claude Code 가 "이미 최신"으로 보고 업데이트를 건너뜀.

로컬 경로를 마켓플레이스로 걸면 push 없이 테스트할 수 있음:

```
/plugin marketplace add ./                    # 리포 루트에서
/plugin validate .                            # marketplace.json·plugin.json·SKILL.md 검증
```

## 출력 예시

MyBatis 프로젝트:

```
# DB 스키마 지도 — dsulveup

매퍼 16개 / 구문 97개 / 테이블 33개

## 신호
- namespace FQCN: 16/16
- `${}` 문자열 치환: 0건
- 관계 테이블 후보: dsu_chl_data_r, dsu_post_file_r, ...

### `dsu_cd_dtl_m`  (INSERT/JOIN/SELECT/UPDATE)
- 컬럼(쓰기 경로): cd_desc, cd_nm, cd_val, grp_cd_no, ...
- 조인: dsu_cd_grp_m(grp_cd_no), dsu_chl_m(stat_cd_id=dtl_cd_id), ...
- 사용처(25): DsuCdDAO.countDsuCdByUseYn, DsuCdDAO.insertDsuCd, ...
```

JPA 프로젝트:

```
# DB 스키마 지도 (JPA) — server

엔티티 3개 / 테이블 4개 / 리포지토리 3개

## 신호
- 테이블명 명시: 3/3
- 컬럼명 명시: 3/19 — 나머지는 유도한 추정치
- 네이밍 전략: 설정 없음 → Spring Boot 기본값 기준으로 유도함
- ddl-auto: `update` — 엔티티가 곧 스키마라 이 지도가 실 DB와 일치함
- EAGER 페치 2건 — N+1 위험: Participant.profile, Profile.participant
- 관계 테이블(@JoinTable): meeting_participants

### `profiles`  (Profile — DELETE/INSERT/SELECT/UPDATE)
- `id` — String, PK, 자동생성, 이름 유도
- `image_url` — String, TEXT, 이름 유도
- `participant_id` — FK→Participant
- 관계: participants(participant_id)
- 사용처(2): ProfileRepository.<CRUD 기본>, ProfileRepository.findByParticipantId
```

## 요구사항

- **Python 3.8 이상**
- 외부 의존성 없음. 표준 라이브러리만 사용

3.8 / 3.9 / 3.10 / 3.11 / 3.13 / 3.14 에서 실제로 실행해 검증했고, 여섯 버전 모두 출력이 바이트 단위로 동일함. 3.8 미만이면 알아볼 수 있는 메시지를 내고 종료함.

## 한계

정직하게 적음. 이 도구는 컴파일러가 아니라 정규식 + 스캔 기반임.

**공통**
- MyBatis / JPA 전용. 그 외 ORM 은 지원 안 함
- FK 제약·인덱스·실제 컬럼 타입을 DB에서 확인하진 않음

**MyBatis**
- 서브쿼리 별칭이 테이블로 오인될 수 있음 (알려진 SQL 키워드는 필터함)
- 조인은 **별칭이 붙은 ON 절만** 잡음. WHERE 절 암묵 조인·별칭 없는 조인은 누락
- 컬럼은 쓰기 경로(INSERT 컬럼, UPDATE SET)에서만 수집. SELECT 절은 제외
- `${}`로 테이블명을 조립하면 테이블 추출 자체가 불가 — 신호 섹션의 사용처를 수동 확인할 것

**JPA**
- `@Table`/`@Column` 의 `name` 을 생략하면 실제 이름이 소스에 없음. Spring Boot 기본 전략(`SpringPhysicalNamingStrategy`)을 복제해 유도하지만 **추정치**임. 커스텀 전략이 설정돼 있으면 신호 섹션이 경고함
- **QueryDSL / Criteria API / Specification 쿼리는 안 잡힘.** 건수만 사각지대로 표시함
- 깊게 중첩된 제네릭 필드 타입은 놓칠 수 있음
- 상속은 `@MappedSuperclass` 와 `SINGLE_TABLE` 만 병합 처리함
- Flyway/Liquibase 마이그레이션이 있으면 그쪽이 진짜 DDL 임 — 감지되면 신호 섹션이 알려줌

## 만든 사람

**한칸** — [hankan.app](https://hankan.app)

작업한 내용들을 여기에 정리해 두고 있음.

## 라이선스

MIT — Copyright (c) 2026 한칸. 전문은 [LICENSE](LICENSE) 참조.
