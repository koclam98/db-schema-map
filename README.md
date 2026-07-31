# mybatis-tools

MyBatis XML 매퍼만 읽어 **테이블 중심 스키마 지도**를 뽑는 Claude Code 플러그인. DB 접속 불필요.

낯선 Spring + MyBatis 프로젝트에 진입할 때 "이 코드가 어떤 테이블을 쓰나"를 코드만 보고 답함.

- **도메인 지도** — 테이블 목록, 사용 빈도순 정렬, 조인 엣지(ON 절 별칭 해석)
- **영향도 역조회** — 특정 테이블 스키마를 바꾸면 어느 DAO·구문이 깨지는지
- **위험 신호** — `${}` 문자열 조립(SQL 인젝션 위험) 사용처, namespace FQCN 비율, 관계 테이블 후보

## 설치

```
/plugin marketplace add koclam98/db-schema-map
/plugin install mybatis-tools@koclam98-tools
```

## 사용

```
/mybatis-tools:db-schema-map
```

스킬이 알아서 프로젝트 루트를 잡아 스크립트를 돌림. 직접 돌리려면:

```bash
# 전체 스키마 지도
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/schema_map.py" <프로젝트루트>

# 특정 테이블 영향도 — 스키마 변경 전에 이것부터
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/schema_map.py" <루트> --table dsu_prj_m

# 기계 판독용 JSON (원본 SQL 포함)
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/schema_map.py" <루트> --format json

# 파서 자체 검증
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/schema_map.py" --selfcheck
```

## 요구사항

- **Python 3.10 이상** (스크립트가 `dict | None` 유니온 문법을 씀)
- 외부 의존성 없음. 표준 라이브러리만 사용

## 한계

- **MyBatis XML 전용.** JPA/Hibernate 프로젝트에는 안 씀
- SQL 파서가 아니라 정규식 기반 — 서브쿼리 별칭이 테이블로 오인될 수 있음 (알려진 SQL 키워드는 필터함)
- 조인은 **별칭이 붙은 ON 절만** 잡음. WHERE 절 암묵 조인·별칭 없는 조인은 누락
- 컬럼은 쓰기 경로(INSERT 컬럼, UPDATE SET)에서만 수집. SELECT 절은 제외
- `${}`로 테이블명을 조립하면 테이블 추출 자체가 불가 — 신호 섹션의 사용처를 수동 확인할 것
- FK 제약·인덱스·컬럼 타입은 못 봄. 그건 실 DB를 직접 조회할 것

## 만든 사람

**한칸** — [hankan.app](https://hankan.app)

작업한 내용들을 여기에 정리해 두고 있음.

## 라이선스

MIT — Copyright (c) 2026 한칸. 전문은 [LICENSE](LICENSE) 참조.
