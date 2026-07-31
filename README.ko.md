# orm-schema-map

[English](README.md) | **한국어**

**MyBatis XML** 또는 **JPA/Hibernate 엔티티**만 읽어 테이블 중심 스키마 지도를 뽑는 Claude Code 플러그인. DB 접속 불필요.

낯선 Spring 프로젝트에 진입할 때 "이 코드가 어떤 테이블을 쓰나"를 코드만 보고 답함. 프로젝트의 ORM 을 **자동 감지**해 알맞은 파서로 분기함.

- **도메인 지도** — 테이블 목록, 사용 빈도순 정렬, 관계(FK/조인) 그래프
- **영향도 역조회** — 특정 테이블 스키마를 바꾸면 어느 DAO·Repository·구문이 깨지는지
- **위험 신호** — 정적 분석 사각지대, 인젝션 위험, N+1 위험 지점

```console
$ cd ~/projects/my-spring-app && claude
> /orm-schema-map:db-schema-map

# DB Schema Map — sample-shop

3 mappers / 12 statements / 7 tables

## Signals
- namespace FQCN: 3/3
- `${}` string substitution: 0
- Relationship table candidates: shop_order_item_r

### `shop_order_m`  (INSERT/SELECT/UPDATE)
- Columns (write path): member_id, mod_dt, order_no, reg_id, stat_code_id, total_amt
- Joins: shop_code_m(stat_code_id=code_id), shop_member_m(member_id), shop_order_item_r(order_id)
- Call sites (4): OrderDAO.insertOrder, OrderDAO.selectOrderDetail, ...
```

DB 접속 정보도, 설정도, 경로 인자도 필요 없음.

## 설치

```
/plugin marketplace add koclam98/db-schema-map
/plugin install orm-schema-map@koclam98-tools
```

## 사용

### 처음 한 번만 따라하면 됨

**1. 분석할 프로젝트 폴더에서 Claude Code 를 켬**

```bash
cd ~/projects/my-spring-app
claude
```

**2. 이렇게 부름**

```
/orm-schema-map:db-schema-map
```

**3. 끝.** MyBatis 인지 JPA 인지 알아서 판단하고 테이블 지도를 뽑아줌. 경로를 적어줄 필요 없고, DB 접속 정보도 필요 없음.

슬래시 명령을 외우기 싫으면 그냥 말로 해도 됨:

> "이 프로젝트 테이블 구조 정리해줘"
>
> "shop_order_m 테이블 컬럼 바꾸면 어디가 깨져?"

### 상황별로 뭘 물어보면 되나

| 하고 싶은 것 | 이렇게 |
|---|---|
| 프로젝트에 뭐가 있는지 전체 파악 | 그냥 호출 |
| 테이블 하나 고치기 전에 영향 범위 확인 | "`shop_order_m` 영향도 알려줘" |
| 다른 도구에 넘길 데이터로 뽑기 | "json 으로 뽑아줘" |
| MyBatis·JPA 가 섞여 있는데 한쪽만 보고 싶음 | "JPA 쪽만 봐줘" |

### 결과 읽는 순서

한 번에 다 읽지 말고 위에서부터 순서대로 보면 됨. 출력 라벨은 영어임.

1. **`## Signals`** — 이 결과를 얼마나 믿을지부터 판정함. `${}` 나 QueryDSL 이 많으면 도구가 못 본 구멍이 있다는 뜻
2. **상위 5개 테이블** — `Call sites` 가 많은 순으로 정렬돼 있어서, 위 5개가 곧 이 시스템의 중심 도메인임
3. **관계 테이블** — 도메인이 어떻게 이어지는지. 여기서 전체 그림이 나옴
4. 그 다음에야 개별 파일 열기

지도를 한 번 뽑았으면 요약을 프로젝트의 `CLAUDE.md` 에 적어두면 다음부터 다시 안 뽑아도 됨.

큰 프로젝트에서 출력이 컨텍스트를 얼마나 먹는지는 [토큰 소모량](TOKEN_COST.ko.md) 에 규모별로 실측해 둠. 테이블 200개 이상이면 한 번 보고 시작할 것.

### 한 프로젝트에 둘 다 있으면

마이그레이션 중인 레거시에서 흔함. 양쪽 지도를 `<!-- ORM: mybatis -->` 같은 구분자와 함께 이어서 출력함.

### 터미널에서 직접 돌리기

Claude Code 없이 쓰거나 CI 에 걸고 싶을 때. 설치된 스크립트 위치는 이렇게 찾음:

```bash
find ~/.claude/plugins/cache/koclam98-tools -name schema_map.py
```

또는 리포를 그냥 클론해도 됨:

```bash
git clone https://github.com/koclam98/db-schema-map.git
cd db-schema-map/plugins/orm-schema-map/skills/db-schema-map/scripts
```

찾은 경로를 `schema_map.py` 자리에 넣고:

```bash
# 전체 스키마 지도 (ORM 자동 감지)
python3 schema_map.py ~/projects/my-spring-app

# 특정 테이블 영향도 — 스키마 변경 전에 이것부터
python3 schema_map.py ~/projects/my-spring-app --table shop_order_m

# 기계 판독용 JSON (원본 SQL / 엔티티 선언 포함)
python3 schema_map.py ~/projects/my-spring-app --format json

# 자동 감지 무시하고 강제 지정
python3 schema_map.py ~/projects/my-spring-app --orm jpa

# 파서 자체 검증
python3 schema_map.py --selfcheck
```

출력이 길면 파일로 빼거나 페이저에 태울 것:

```bash
python3 schema_map.py <프로젝트> > schema-map.md
python3 schema_map.py <프로젝트> | less
```

> `SKILL.md` 안에는 경로가 `${CLAUDE_PLUGIN_ROOT}` 로 적혀 있는데, 이건 Claude Code 가 스킬을 실행할 때만 채워주는 값임. **터미널에 그대로 붙여넣으면 빈 경로가 되니** 위처럼 실제 경로를 쓸 것.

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

아래는 예시용 샘플 프로젝트를 실제로 돌린 출력임.

MyBatis 프로젝트:

```
# DB Schema Map — sample-shop

3 mappers / 12 statements / 7 tables

## Signals
- namespace FQCN: 3/3
- `${}` string substitution: 0
- Relationship table candidates: shop_order_item_r

### `shop_code_m`  (INSERT/JOIN/SELECT/UPDATE)
- Columns (write path): code_desc, code_nm, code_val, grp_no, mod_dt, reg_id, sort_ord
- Joins: shop_code_grp_m(grp_no), shop_order_m(stat_code_id=code_id)
- Call sites (5): CodeDAO.insertCode, CodeDAO.selectCodeById, CodeDAO.selectCodeList, ...

### `shop_order_m`  (INSERT/SELECT/UPDATE)
- Columns (write path): member_id, mod_dt, order_no, reg_id, stat_code_id, total_amt
- Joins: shop_code_m(stat_code_id=code_id), shop_member_m(member_id), shop_order_item_r(order_id)
- Call sites (4): OrderDAO.insertOrder, OrderDAO.selectOrderDetail, ...
```

JPA 프로젝트:

```
# DB Schema Map (JPA) — sample-blog

3 entities / 4 tables / 2 repositories

## Signals
- Explicit table names: 3/3
- Explicit column names: 3/12 — the rest are derived estimates
- Naming strategy: not configured → derived using the Spring Boot default
- ddl-auto: `validate` — entities are the schema, so this map matches the real DB
- 1 EAGER fetch — N+1 risk: Article.author
- Join tables (@JoinTable): article_tags

### `articles`  (Article — DELETE/INSERT/SELECT/UPDATE)
- `id` — Long, PK, generated, name derived
- `title` — String, NOT NULL, len=200, name derived
- `content` — String, NOT NULL, TEXT, name derived
- `created_at` — LocalDateTime, name derived
- `author_id` — FK→Author
- Relations: article_tags(article_id), authors(author_id)
- Call sites (4): ArticleRepository.<CRUD defaults>, ArticleRepository.findAllByOrderByCreatedAtDesc, ...

### `article_tags`  (join_table — no repository)
- `article_id` — FK
- `tag_id` — FK
- Relations: articles(article_id), tags(tag_id)
- Note: @JoinTable — Article.tags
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
