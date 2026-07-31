---
name: db-schema-map
description: Builds a table-centric database schema map by reading MyBatis XML mappers or JPA/Hibernate entities. Auto-detects the ORM; no DB connection needed. Use when exploring an unfamiliar Spring project, listing which tables the code touches, or checking the blast radius of a schema change before altering a table. 테이블 구조 파악, 스키마 지도 추출, 스키마 변경 영향도 조회에도 사용.
user-invocable: true
---

# db-schema-map skill

## Purpose

When entering an unfamiliar Spring project, understand its data structure by **reading code alone, with no DB connection**.
Auto-detects MyBatis XML and JPA/Hibernate entities and dispatches to the right parser.

Questions it answers:
- How many tables does this project use, and how are they related (domain map)
- If I change the schema of `xxx_m`, what breaks (reverse impact lookup)
- Does this codebase have blind spots static analysis can't see (`${}` / QueryDSL)

**It answers "what does the code use?", not "what's in the DB?"** For maintenance work the former is more accurate — you don't spend time on dead tables.

Reply to the user in the language they are writing in; the tool's own output labels are always English.

## Usage

```bash
# Full schema map (ORM auto-detected)
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/schema_map.py" <project-root>

# Impact of one table — run this before any schema change
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/schema_map.py" <root> --table shop_order_m

# Machine-readable
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/schema_map.py" <root> --format json

# Override auto-detection
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/schema_map.py" <root> --orm jpa

# Self-check (both parsers)
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/schema_map.py" --selfcheck
```

No dependencies. Python 3.8+ standard library only (verified on 3.8–3.14).

If a project has **both** MyBatis and JPA (common in legacy code mid-migration), both maps are printed back to back, separated by a `<!-- ORM: xxx -->` marker.

## Output

### `## Signals` — judges the character of the codebase. Read this first

**MyBatis**

| Item | How to read it |
|---|---|
| `namespace FQCN` ratio | 100% means DAO↔XML matching is deterministic. Mixed aliases mean tracing involves guesswork |
| `${} string substitution` count | 0 is safe. Any hits mean **injection risk + SQL can't be resolved statically** — each call site is listed individually |
| `Relationship table candidates` | `_r`/`_rel`/`_map` suffixes. The N:N connection points between domains |

**JPA**

| Item | How to read it |
|---|---|
| `Explicit table/column names` ratio | Anything not explicit is an **estimate** derived from the naming strategy. A low ratio means low confidence in the names |
| `Custom naming strategy detected` | If present, derived names may not match reality — verify against the real DB when this warning appears |
| `ddl-auto` | `validate`/`update` means entities are the schema, so this map matches the real DB |
| `Static-analysis blind spot` | Count of QueryDSL/Criteria/Specification usage. The same kind of hole as MyBatis's `${}` |
| `EAGER fetch` | N+1 risk points. `@ManyToOne`/`@OneToOne` **default to EAGER when unspecified**, so those are counted too |
| `Migrations` | If Flyway/Liquibase exists, **that is the real DDL**. Read it first |
| `Join tables` | N:N join tables declared via `@JoinTable` (confirmed, not guessed) |

### `## Tables` — sorted by number of call sites

The top 5 *are* this system's core domain.

- `Access` — which of SELECT/INSERT/UPDATE/DELETE it's used for. JPA opens all CRUD just by extending `JpaRepository`, shown as `<CRUD defaults>` in that case
- `Columns` — MyBatis collects from write paths only (INSERT columns + UPDATE SET). JPA lists every field plus type/PK/NOT NULL/UNIQUE/length
- `Relations`/`Joins` — MyBatis resolves ON-clause aliases into real join edges. JPA reconstructs FKs from `@JoinColumn`/`@JoinTable` declarations
- `Call sites` — every `DAO.statementId` (MyBatis) or `Repository.method` (JPA) that touches this table

## Recommended reading order

1. **`## Signals` first** — decide whether this codebase is clean or messy, and how much to trust the results
2. **Top 5 tables** — identify the core domain
3. **Relationship tables** — how domains connect. The whole-system picture emerges here
4. Only then start opening individual files

## Limitations

**Both**
- Regex and scanning, not a SQL/Java parser. Accuracy is not compiler-grade
- MyBatis and JPA only. No other ORMs

**MyBatis**
- Subquery aliases can be mistaken for tables (known SQL keywords are filtered out)
- `Joins` are only caught in **aliased ON clauses**. Implicit WHERE-clause joins and unaliased joins are missed
- Columns come from write paths only. SELECT lists are excluded because aliases, functions, and subqueries make them unreliable (the `<set>` and `<trim prefix="SET">` dynamic tags are interpreted as SET clauses)
- Code that assembles table names with `${}` can't have its tables extracted at all — the call sites appear under `## Signals`, so check those manually

**JPA**
- Omitting `name` on `@Table`/`@Column` means the real name isn't in the source. The Spring Boot default strategy (`SpringPhysicalNamingStrategy`) is replicated to derive one, but it's an **estimate**. If a custom strategy is configured, `## Signals` warns about it
- Queries built with QueryDSL / Criteria API / Specification are **not detected**. Only their count is reported as a signal
- Deeply nested generic field types can be missed
- Inheritance is merged for `@MappedSuperclass` and `SINGLE_TABLE` only

If something looks missing, check the raw source directly with `--format json` (`statements[].sql` or `entities[]`).

## Using the results

Once you've generated a map, **paste a summary into `CLAUDE.md`**. A domain table, the core tables, and the relationship structure is enough. That way it doesn't need to be regenerated next session.
