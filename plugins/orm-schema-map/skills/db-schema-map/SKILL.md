---
name: db-schema-map
description: MyBatis XML 매퍼 또는 JPA/Hibernate 엔티티에서 테이블 중심 스키마 지도를 뽑아 프로젝트 데이터 구조를 파악하는 스킬. ORM 자동 감지, DB 접속 불필요
user-invocable: true
---

# db-schema-map 스킬

## 용도

낯선 Spring 프로젝트에 진입할 때, **DB 접속 없이 코드만 읽어** 데이터 구조를 파악함.
MyBatis XML 과 JPA/Hibernate 엔티티를 **자동 감지**해 알맞은 파서로 분기함.

답하는 질문:
- 이 프로젝트가 테이블 몇 개를 쓰나, 어떤 관계인가 (도메인 지도)
- `xxx_m` 테이블 스키마를 바꾸면 어디가 깨지나 (영향도 역조회)
- 이 코드베이스에 정적 분석이 못 보는 사각지대가 있나 (`${}` / QueryDSL)

**"DB에 뭐가 있나"가 아니라 "코드가 뭘 쓰나"를 답함.** 유지보수 관점에선 후자가 더 정확함 — 죽은 테이블에 시간 안 씀.

## 사용법

```bash
# 전체 스키마 지도 (ORM 자동 감지)
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/schema_map.py" <프로젝트루트>

# 특정 테이블 영향도 — 스키마 변경 전에 이것부터
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/schema_map.py" <루트> --table shop_order_m

# 기계 판독용
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/schema_map.py" <루트> --format json

# 자동 감지를 무시하고 강제 지정
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/schema_map.py" <루트> --orm jpa

# 파서 자체 검증 (양쪽 파서 모두)
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/schema_map.py" --selfcheck
```

의존성 없음. Python 3.8+ 표준 라이브러리만 씀 (3.8~3.14 실행 검증됨).

한 프로젝트에 MyBatis 와 JPA 가 **둘 다** 있으면(마이그레이션 중인 레거시에서 흔함) 양쪽 지도를 `<!-- ORM: xxx -->` 구분자와 함께 이어서 출력함.

## 출력

### 신호 섹션 — 코드베이스 성격 판정. 이걸 먼저 읽음

**MyBatis**

| 항목 | 읽는 법 |
|---|---|
| namespace FQCN 비율 | 100%면 DAO↔XML 매칭이 결정적. 별칭 섞였으면 추적에 추측 개입 |
| `${}` 건수 | 0이면 안전. 있으면 **인젝션 위험 + SQL 정적 확정 불가** — 사용처를 개별 출력함 |
| 관계 테이블 후보 | `_r`/`_rel`/`_map` 접미사. 도메인 간 N:N 연결 지점 |

**JPA**

| 항목 | 읽는 법 |
|---|---|
| 테이블명/컬럼명 명시 비율 | 명시가 아닌 건 네이밍 전략으로 **유도한 추정치**. 비율이 낮으면 이름 신뢰도가 낮음 |
| 커스텀 네이밍 전략 | 감지되면 유도한 이름이 실제와 다를 수 있음 — 이 경고가 뜨면 실 DB 확인 필요 |
| `ddl-auto` | `validate`/`update` 면 엔티티가 곧 스키마라 이 지도가 실 DB와 일치함 |
| 정적 분석 사각지대 | QueryDSL/Criteria/Specification 건수. MyBatis 의 `${}` 와 같은 위치의 구멍 |
| EAGER 페치 | N+1 위험 지점. `@ManyToOne`/`@OneToOne` 은 **명시 안 하면 기본이 EAGER** 라 함께 셈 |
| 마이그레이션 | Flyway/Liquibase 가 있으면 **그쪽이 진짜 DDL** 임. 그걸 먼저 볼 것 |
| 관계 테이블 | `@JoinTable` 로 선언된 N:N 조인 테이블 (추측이 아니라 확정) |

### 테이블 섹션 — 사용처 많은 순 정렬

상위 5개가 곧 이 시스템의 중심 도메인임.

- `접근` — SELECT/INSERT/UPDATE/DELETE 중 어느 것으로 쓰이나. JPA 는 `JpaRepository` 상속만으로 CRUD 전체가 열리므로 그 경우 `<CRUD 기본>` 으로 표시함
- `컬럼` — MyBatis 는 쓰기 경로(INSERT 컬럼 + UPDATE SET)에서만 수집. JPA 는 필드 전량 + 타입/PK/NOT NULL/UNIQUE/길이까지
- `관계`/`조인` — MyBatis 는 ON 절 별칭을 해석한 실제 조인 엣지. JPA 는 `@JoinColumn`/`@JoinTable` 선언에서 복원한 FK
- `사용처` — 이 테이블을 건드리는 `DAO.구문id`(MyBatis) 또는 `Repository.메서드`(JPA) 전량

## 분석 순서 권장

1. **신호 섹션** 먼저 — 이 코드베이스가 깔끔한지 지저분한지, 결과를 얼마나 믿을지 판정
2. **상위 5개 테이블** — 중심 도메인 파악
3. **관계 테이블** — 도메인 간 연결 구조. 여기서 시스템 전체 그림이 나옴
4. 그 다음에야 개별 파일 열기

## 한계

**공통**
- SQL 파서/Java 파서가 아니라 정규식 + 스캔 기반. 정확도가 컴파일러 수준은 아님
- JPA/MyBatis 전용. 그 외 ORM 은 지원 안 함

**MyBatis**
- 서브쿼리 별칭이 테이블로 오인될 수 있음 (알려진 SQL 키워드는 필터함)
- `조인`은 **별칭이 붙은 ON 절만** 잡음. WHERE 절 암묵 조인, 별칭 없는 조인은 누락됨
- 컬럼은 쓰기 경로에서만 수집. SELECT 절은 별칭·함수·서브쿼리가 섞여 신뢰도가 낮아 제외함 (`<set>`/`<trim prefix="SET">` 동적 태그는 SET 절로 해석함)
- `${}`로 테이블명을 조립하는 코드는 테이블 추출 자체가 불가 — 신호 섹션에 사용처가 뜨므로 수동 확인할 것

**JPA**
- `@Table`/`@Column` 의 `name` 을 생략하면 실제 이름이 소스에 없음. Spring Boot 기본 전략(`SpringPhysicalNamingStrategy`)을 복제해 유도하지만 **추정치**임. 커스텀 전략이 설정돼 있으면 신호 섹션이 경고함
- QueryDSL / Criteria API / Specification 으로 만든 쿼리는 **안 잡힘**. 건수만 신호로 표시함
- 깊게 중첩된 제네릭 필드 타입은 놓칠 수 있음
- 상속은 `@MappedSuperclass` 와 `SINGLE_TABLE` 만 병합 처리함

누락이 의심되면 `--format json`으로 원본(`statements[].sql` 또는 `entities[]`)을 직접 확인할 것.

## 결과 활용

지도를 뽑았으면 **`CLAUDE.md`에 요약을 박아둘 것**. 도메인 표 + 중심 테이블 + 관계 구조 정도면 충분함. 그래야 다음 세션에서 다시 안 뽑음.
