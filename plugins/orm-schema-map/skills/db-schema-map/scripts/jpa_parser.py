#!/usr/bin/env python3
"""JPA/Hibernate 엔티티 선언에서 테이블 중심 스키마 지도를 뽑음.

MyBatis 경로가 SQL 문자열을 훑어 테이블을 "추측"하는 것과 달리, JPA는 엔티티
선언 자체가 스키마라 컬럼 타입·제약·FK 관계가 확정적으로 복원됨.

대신 JPA 고유의 함정이 둘 있고 신호 섹션에 그대로 노출함:
  1. @Table/@Column 의 name 을 생략하면 실제 이름이 소스 어디에도 없음.
     Hibernate 가 런타임에 네이밍 전략으로 만듦 → 여기선 Spring Boot 기본
     전략을 복제해 "유도"하며, 커스텀 전략이 설정돼 있으면 추정치라고 표시함.
  2. QueryDSL/Criteria/Specification 은 정적 분석 불가 → 사각지대를 건수로 표시.

진입점은 schema_map.py 임. 이 모듈은 JPA 경로만 담당함.
"""
# `str | None` 어노테이션을 문자열로 지연 평가시켜 3.10 미만에서도 돌게 함.
from __future__ import annotations

import json
import re
import sys
from collections import defaultdict
from pathlib import Path

# ponytail: 정규식 + 괄호 균형 스캔. javalang 같은 pip 파서를 안 쓰는 이유 =
# "의존성 없음"이 이 도구의 전제이고, 필요한 건 어노테이션과 필드 선언뿐이라
# 전체 Java 문법을 파싱할 이유가 없음. 중첩 어노테이션만 괄호 균형으로 읽음.
# 한계: 제네릭이 깊게 중첩된 필드 타입은 놓칠 수 있음 → sqlglot 급 업그레이드
# 경로는 javalang 도입이지만 그 시점엔 의존성 약속을 깨는 것이므로 별도 판단.

ENTITY_MARKERS = ('@Entity', '@Embeddable', '@MappedSuperclass')

CLASS_RE = re.compile(
    r'\b(?:public\s+|abstract\s+|final\s+)*class\s+(\w+)'
    r'(?:\s+extends\s+([\w.]+))?', re.DOTALL)
# 필드 선언만 잡음. 접근제어자를 요구해서 메서드 내부 지역변수는 걸리지 않고,
# 뒤에 ; 를 요구해서 메서드 시그니처(뒤에 소괄호)도 걸리지 않음.
FIELD_RE = re.compile(
    r'\b(?:private|protected|public)\s+'
    r'((?:(?:static|final|transient|volatile)\s+)*)'
    r'([A-Za-z_][\w.]*(?:\s*<[^<>;{}]*(?:<[^<>;{}]*>)?[^<>;{}]*>)?(?:\s*\[\s*\])?)\s+'
    r'([A-Za-z_]\w*)\s*(?:=[^;]*)?;', re.DOTALL)
GENERIC_RE = re.compile(r'<\s*([A-Za-z_][\w.]*)')
REPO_RE = re.compile(r'\binterface\s+(\w+)\s+extends\s+([^{]+)\{', re.DOTALL)
METHOD_RE = re.compile(
    r'([A-Za-z_][\w.]*(?:\s*<[^<>;{}]*>)?)\s+([A-Za-z_]\w*)\s*\([^)]*\)\s*[;{]')
REPO_BASES = (
    'JpaRepository', 'CrudRepository', 'PagingAndSortingRepository',
    'SimpleJpaRepository', 'ListCrudRepository', 'ListPagingAndSortingRepository',
)
# 이걸 상속하면 save/delete/findAll 이 딸려와 사실상 CRUD 전체가 열림
CRUD_BASES = REPO_BASES
DYNAMIC_MARKERS = {
    'QueryDSL': ('JPAQueryFactory', 'QuerydslPredicateExecutor', 'com.querydsl'),
    'Criteria': ('CriteriaBuilder', 'CriteriaQuery'),
    'Specification': ('Specification<', 'JpaSpecificationExecutor'),
}
# 파생 쿼리 메서드 접두사 → 접근 유형
READ_PREFIX = ('find', 'read', 'get', 'query', 'search', 'stream', 'count', 'exists')
WRITE_PREFIX = ('save', 'insert', 'update', 'persist', 'merge')
DELETE_PREFIX = ('delete', 'remove')
JPQL_FROM_RE = re.compile(r'\b(?:FROM|JOIN)\s+([A-Za-z_][\w.]*)', re.IGNORECASE)
# JPQL 의 조인 경로(u.orders)는 엔티티명이 아니라 필드 경로라 제외해야 함
JPQL_SKIP = {'fetch', 'left', 'inner', 'right', 'outer', 'join'}


def strip_comments(src: str) -> str:
    """주석 제거. 문자열 리터럴 안의 // 나 /* 는 건드리지 않음.

    javadoc 의 @param/@return 이 어노테이션으로 오탐되는 걸 막는 게 주 목적임.
    """
    out = []
    i, n = 0, len(src)
    while i < n:
        c = src[i]
        if c in '"\'':
            quote = c
            out.append(c)
            i += 1
            while i < n:
                if src[i] == '\\':
                    out.append(src[i:i + 2])
                    i += 2
                    continue
                out.append(src[i])
                i += 1
                if src[i - 1] == quote:
                    break
            continue
        if c == '/' and i + 1 < n:
            if src[i + 1] == '/':
                while i < n and src[i] != '\n':
                    i += 1
                continue
            if src[i + 1] == '*':
                end = src.find('*/', i + 2)
                i = n if end < 0 else end + 2
                out.append(' ')
                continue
        out.append(c)
        i += 1
    return ''.join(out)


def read_annotations(src: str) -> list:
    """(이름, 인자문자열, 시작, 끝) 목록. 중첩 괄호를 균형 스캔으로 읽음.

    @JoinTable(joinColumns = @JoinColumn(name = "a")) 처럼 어노테이션 인자
    안에 어노테이션이 또 들어가므로 단순 `\\([^)]*\\)` 로는 잘림.
    """
    out = []
    for m in re.finditer(r'@(\w+)', src):
        j = m.end()
        while j < len(src) and src[j] in ' \t\n\r':
            j += 1
        args, end = '', m.end()
        if j < len(src) and src[j] == '(':
            depth, k = 0, j
            while k < len(src):
                ch = src[k]
                if ch == '"':
                    k += 1
                    while k < len(src) and src[k] != '"':
                        k += 2 if src[k] == '\\' else 1
                elif ch == '(':
                    depth += 1
                elif ch == ')':
                    depth -= 1
                    if depth == 0:
                        break
                k += 1
            args, end = src[j + 1:k], k + 1
        out.append((m.group(1), args, m.start(), end))
    return out


def attr(args: str, key: str) -> str | None:
    """어노테이션 인자에서 문자열 속성 추출. name = "articles" → articles"""
    m = re.search(r'\b' + re.escape(key) + r'\s*=\s*"([^"]*)"', args)
    return m.group(1) if m else None


def attr_raw(args: str, key: str) -> str | None:
    """비문자열 속성 추출. fetch = FetchType.EAGER → EAGER, length = 200 → 200"""
    m = re.search(r'\b' + re.escape(key) + r'\s*=\s*([\w.]+)', args)
    return m.group(1).split('.')[-1] if m else None


def attr_flag(args: str, key: str) -> bool | None:
    m = re.search(r'\b' + re.escape(key) + r'\s*=\s*(true|false)', args)
    return m.group(1) == 'true' if m else None


def nested_column(args: str, key: str) -> str | None:
    """joinColumns = @JoinColumn(name = "article_id") → article_id"""
    m = re.search(r'\b' + re.escape(key) + r'\s*=\s*\{?\s*@JoinColumn\s*\(([^)]*)\)', args)
    return attr(m.group(1), 'name') if m else None


def spring_snake(name: str) -> str:
    """Spring Boot 기본 SpringPhysicalNamingStrategy 와 동일 규칙.

    소문자→대문자→소문자 경계에만 밑줄을 넣음. 이 조건 때문에 URLPath 는
    u_r_l_path 가 아니라 urlpath 가 됨 — 순진한 camel→snake 와 결과가 다름.
    """
    buf = list(name.replace('.', '_'))
    i = 1
    while i < len(buf) - 1:
        if buf[i - 1].islower() and buf[i].isupper() and buf[i + 1].islower():
            buf.insert(i, '_')
            i += 1
        i += 1
    return ''.join(buf).lower()


def read_config(root: Path) -> dict:
    """application.yml/properties 에서 네이밍 전략과 ddl-auto 를 확인.

    커스텀 물리 전략이 걸려 있으면 이 도구가 유도한 이름은 틀릴 수 있음.
    그 사실을 신호로 알리려고 읽음.
    """
    cfg = {'physical': None, 'implicit': None, 'ddl_auto': None, 'files': []}
    for pat in ('**/application*.yml', '**/application*.yaml', '**/application*.properties'):
        for p in root.glob(pat):
            s = str(p)
            if '/build/' in s or '/target/' in s or '/out/' in s:
                continue
            try:
                text = p.read_text(encoding='utf-8', errors='replace')
            except OSError:
                continue
            cfg['files'].append(p)
            for key, field in (('physical-strategy', 'physical'),
                               ('implicit-strategy', 'implicit'),
                               ('ddl-auto', 'ddl_auto')):
                m = re.search(re.escape(key) + r'\s*[:=]\s*([^\s#]+)', text)
                if m and not cfg[field]:
                    cfg[field] = m.group(1).strip()
    return cfg


def java_files(root: Path):
    for p in root.rglob('*.java'):
        s = str(p)
        if '/build/' in s or '/target/' in s or '/out/' in s or '/.git/' in s:
            continue
        yield p


def find_entities(root: Path) -> list:
    out = []
    for p in java_files(root):
        try:
            text = p.read_text(encoding='utf-8', errors='replace')
        except OSError:
            continue
        if any(mark in text for mark in ENTITY_MARKERS):
            out.append((p, text))
    return sorted(out, key=lambda kv: str(kv[0]))


def parse_entity_text(text: str, source: str = '<memory>') -> dict | None:
    src = strip_comments(text)
    cm = CLASS_RE.search(src)
    if not cm:
        return None
    class_name, parent = cm.group(1), cm.group(2)

    head = src[:cm.start()]
    head_ann = {a: (args, s) for a, args, s, _ in read_annotations(head)}
    if not ({'Entity', 'Embeddable', 'MappedSuperclass'} & set(head_ann)):
        return None
    kind = ('entity' if 'Entity' in head_ann
            else 'embeddable' if 'Embeddable' in head_ann else 'mapped_superclass')

    entity_name = attr(head_ann.get('Entity', ('', 0))[0], 'name') or class_name
    tbl_args = head_ann.get('Table', ('', 0))[0]
    explicit_table = attr(tbl_args, 'name')
    inheritance = attr_raw(head_ann.get('Inheritance', ('', 0))[0], 'strategy')

    body = src[cm.end():]
    anns = read_annotations(body)
    columns, relations, embedded, collections = [], [], [], []
    cursor = 0
    for fm in FIELD_RE.finditer(body):
        mods, jtype, fname = fm.group(1) or '', fm.group(2).strip(), fm.group(3)
        own = {a: args for a, args, s, e in anns if cursor <= s and e <= fm.start()}
        cursor = fm.end()
        if 'static' in mods:
            continue
        if 'Transient' in own:
            continue

        rel = next((r for r in ('ManyToOne', 'OneToMany', 'OneToOne', 'ManyToMany')
                    if r in own), None)
        if rel:
            gm = GENERIC_RE.search(jtype)
            target = (gm.group(1) if gm else jtype).split('.')[-1]
            rargs = own[rel]
            jt = own.get('JoinTable')
            relations.append({
                'kind': rel,
                'field': fname,
                'target': target,
                'java_type': jtype,
                'mapped_by': attr(rargs, 'mappedBy'),
                'fetch': attr_raw(rargs, 'fetch'),
                'fk_column': attr(own.get('JoinColumn', ''), 'name'),
                'join_table': attr(jt, 'name') if jt is not None else None,
                'join_col': nested_column(jt, 'joinColumns') if jt is not None else None,
                'inverse_col': (nested_column(jt, 'inverseJoinColumns')
                                if jt is not None else None),
            })
            continue

        if 'Embedded' in own:
            embedded.append({'field': fname, 'target': jtype.split('.')[-1]})
            continue
        if 'ElementCollection' in own:
            ct = own.get('CollectionTable', '')
            collections.append({
                'field': fname,
                'table': attr(ct, 'name') or f'{spring_snake(class_name)}_{spring_snake(fname)}',
                'explicit': attr(ct, 'name') is not None,
            })
            continue

        cargs = own.get('Column', '')
        explicit_col = attr(cargs, 'name')
        columns.append({
            'name': explicit_col or spring_snake(fname),
            'field': fname,
            'java_type': jtype,
            'explicit': explicit_col is not None,
            'pk': 'Id' in own or 'EmbeddedId' in own,
            'generated': 'GeneratedValue' in own,
            'nullable': attr_flag(cargs, 'nullable'),
            'unique': attr_flag(cargs, 'unique'),
            'length': attr_raw(cargs, 'length'),
            'definition': attr(cargs, 'columnDefinition'),
            'enum': attr_raw(own.get('Enumerated', ''), 'value') if 'Enumerated' in own else None,
        })

    return {
        'file': source,
        'class': class_name,
        'kind': kind,
        'entity_name': entity_name,
        'extends': parent.split('.')[-1] if parent else None,
        'table': explicit_table or spring_snake(entity_name),
        'table_explicit': explicit_table is not None,
        'schema': attr(tbl_args, 'schema'),
        'inheritance': inheritance,
        'columns': columns,
        'relations': relations,
        'embedded': embedded,
        'element_collections': collections,
    }


def parse_repositories(root: Path) -> list:
    out = []
    for p in java_files(root):
        try:
            text = p.read_text(encoding='utf-8', errors='replace')
        except OSError:
            continue
        if 'Repository' not in text:
            continue
        src = strip_comments(text)
        for rm in REPO_RE.finditer(src):
            name, bases = rm.group(1), rm.group(2)
            targets, crud = [], False
            for base in REPO_BASES + ('JpaSpecificationExecutor', 'QuerydslPredicateExecutor'):
                for bm in re.finditer(re.escape(base) + r'\s*<\s*([A-Za-z_][\w.]*)', bases):
                    targets.append(bm.group(1).split('.')[-1])
                    if base in CRUD_BASES:
                        crud = True
            body = src[rm.end():]
            anns = read_annotations(body)
            methods, cursor = [], 0
            for mm in METHOD_RE.finditer(body):
                mname = mm.group(2)
                own = {a: args for a, args, s, e in anns if cursor <= s and e <= mm.start()}
                cursor = mm.end()
                if mname in ('if', 'for', 'while', 'switch', 'catch', 'return'):
                    continue
                q = own.get('Query')
                methods.append({
                    'name': mname,
                    # @Query(value = "...") 와 @Query("...") 둘 다 받아야 함
                    'query': (attr(q, 'value') or _first_string(q))
                    if q is not None else None,
                    'native': bool(q is not None and attr_flag(q, 'nativeQuery')),
                })
            out.append({
                'file': str(p), 'name': name, 'targets': targets,
                'crud': crud, 'methods': methods,
            })
    return out


def _first_string(args: str) -> str | None:
    """@Query("...") 처럼 속성명 없이 값만 준 경우를 처리."""
    m = re.search(r'"((?:[^"\\]|\\.)*)"', args or '')
    return m.group(1) if m else None


def method_access(name: str) -> set:
    low = name.lower()
    if low.startswith(DELETE_PREFIX):
        return {'DELETE'}
    if low.startswith(WRITE_PREFIX):
        return {'INSERT', 'UPDATE'}
    if low.startswith(READ_PREFIX):
        return {'SELECT'}
    return set()


def scan_dynamic(root: Path) -> dict:
    """정적 분석이 못 보는 동적 쿼리 API 사용처를 셈."""
    hits = {k: [] for k in DYNAMIC_MARKERS}
    for p in java_files(root):
        try:
            text = p.read_text(encoding='utf-8', errors='replace')
        except OSError:
            continue
        for label, markers in DYNAMIC_MARKERS.items():
            if any(mk in text for mk in markers):
                hits[label].append(p.name)
    return hits


def find_migrations(root: Path) -> list:
    out = []
    for pat in ('**/db/migration/*.sql', '**/db/changelog/**/*.xml',
                '**/db/changelog/**/*.yaml', '**/db/changelog/**/*.yml'):
        for p in root.glob(pat):
            if '/build/' not in str(p) and '/target/' not in str(p):
                out.append(p)
    return sorted(out)


def build_index(entities: list, repos: list) -> tuple:
    """엔티티 → 테이블 역인덱스. 상속·임베더블을 먼저 합친 뒤 관계를 해석함."""
    by_class = {e['class']: e for e in entities}
    supers = {e['class']: e for e in entities if e['kind'] == 'mapped_superclass'}
    embeddables = {e['class']: e for e in entities if e['kind'] == 'embeddable'}
    real = [e for e in entities if e['kind'] == 'entity']

    def inherited_columns(ent, depth=0):
        """@MappedSuperclass 와 SINGLE_TABLE 부모의 컬럼을 물려받음."""
        if depth > 5 or not ent.get('extends'):
            return []
        parent = by_class.get(ent['extends'])
        if not parent:
            return []
        if parent['kind'] == 'mapped_superclass' or parent['kind'] == 'entity':
            return inherited_columns(parent, depth + 1) + parent['columns']
        return []

    def expand_embedded(ent, depth=0):
        cols = []
        if depth > 3:
            return cols
        for emb in ent.get('embedded', []):
            target = embeddables.get(emb['target'])
            if target:
                cols.extend(target['columns'])
                cols.extend(expand_embedded(target, depth + 1))
        return cols

    # SINGLE_TABLE 상속이면 자식이 부모 테이블을 공유함
    table_of = {}
    for e in real:
        owner = e
        depth = 0
        while owner.get('extends') and depth < 5:
            parent = by_class.get(owner['extends'])
            if not parent or parent['kind'] != 'entity':
                break
            if (parent.get('inheritance') or 'SINGLE_TABLE') == 'SINGLE_TABLE' \
                    and not e['table_explicit']:
                owner = parent
            else:
                break
            depth += 1
        table_of[e['class']] = owner['table']

    tables = defaultdict(lambda: {
        'entities': [], 'columns': [], 'access': set(), 'used_by': [],
        'joins': {}, 'notes': [], 'kind': 'entity',
    })

    for e in real:
        tbl = table_of[e['class']]
        t = tables[tbl]
        t['entities'].append(e['class'])
        seen = {c['name'] for c in t['columns']}
        for col in inherited_columns(e) + e['columns'] + expand_embedded(e):
            if col['name'] not in seen:
                seen.add(col['name'])
                t['columns'].append(col)
        if e['schema']:
            t['notes'].append(f"schema: {e['schema']}")
        if e['inheritance']:
            t['notes'].append(f"inheritance strategy: {e['inheritance']}")
        for ec in e['element_collections']:
            tables[ec['table']]['kind'] = 'element_collection'
            tables[ec['table']]['notes'].append(
                f"@ElementCollection — {e['class']}.{ec['field']}")

    def pk_of(cls):
        ent = by_class.get(cls)
        if not ent:
            return 'id'
        for c in ent['columns']:
            if c['pk']:
                return c['name']
        return 'id'

    for e in real:
        tbl = table_of[e['class']]
        for r in e['relations']:
            target_tbl = table_of.get(r['target'])
            if r['join_table']:
                # N:N — 조인 테이블이 실제로 존재하는 물리 테이블임
                jt = tables[r['join_table']]
                jt['kind'] = 'join_table'
                jt['notes'].append(f"@JoinTable — {e['class']}.{r['field']}")
                left = r['join_col'] or f"{spring_snake(e['class'])}_{pk_of(e['class'])}"
                right = r['inverse_col'] or (
                    f"{spring_snake(r['target'])}_{pk_of(r['target'])}")
                for cname in (left, right):
                    if cname not in {c['name'] for c in jt['columns']}:
                        jt['columns'].append({
                            'name': cname, 'field': '', 'java_type': 'FK',
                            'explicit': bool(r['join_col'] or r['inverse_col']),
                            'pk': False, 'generated': False, 'nullable': None,
                            'unique': None, 'length': None, 'definition': None,
                            'enum': None,
                        })
                if target_tbl:
                    jt['joins'].setdefault(tbl, set()).add(left)
                    jt['joins'].setdefault(target_tbl, set()).add(right)
                    tables[tbl]['joins'].setdefault(r['join_table'], set()).add(left)
                    tables[target_tbl]['joins'].setdefault(r['join_table'], set()).add(right)
                continue

            if not target_tbl:
                tables[tbl]['notes'].append(
                    f"{r['field']} → {r['target']} (entity not found)")
                continue
            if r['mapped_by']:
                # 역방향 — 이쪽엔 컬럼이 없음. 소유측 필드를 따라가 실제 FK 이름으로
                # 해석함. 안 그러면 같은 관계가 "owner_id" 와 "mappedBy owner"
                # 두 줄로 중복 출력됨.
                owner_ent = by_class.get(r['target'])
                orel = next((x for x in (owner_ent or {}).get('relations', [])
                             if x['field'] == r['mapped_by']), None)
                if orel and orel['join_table']:
                    continue  # N:N 은 조인 테이블 쪽에서 이미 엣지가 생김
                key = (orel['fk_column'] or
                       f"{spring_snake(orel['field'])}_{pk_of(orel['target'])}") \
                    if orel else f"mappedBy {r['mapped_by']}"
                tables[tbl]['joins'].setdefault(target_tbl, set()).add(key)
                tables[target_tbl]['joins'].setdefault(tbl, set()).add(key)
                continue

            fk = r['fk_column'] or f"{spring_snake(r['field'])}_{pk_of(r['target'])}"
            if r['kind'] == 'OneToMany':
                # 소유측이 없는 단방향 1:N — FK 는 상대 테이블에 생김
                holder, other = target_tbl, tbl
            else:
                holder, other = tbl, target_tbl
            if fk not in {c['name'] for c in tables[holder]['columns']}:
                tables[holder]['columns'].append({
                    'name': fk, 'field': r['field'], 'java_type': f"FK→{r['target']}",
                    'explicit': r['fk_column'] is not None, 'pk': False,
                    'generated': False, 'nullable': None, 'unique': None,
                    'length': None, 'definition': None, 'enum': None,
                })
            tables[holder]['joins'].setdefault(other, set()).add(fk)
            tables[other]['joins'].setdefault(holder, set()).add(fk)

    entity_names = {e['entity_name']: table_of[e['class']] for e in real}
    entity_names.update({e['class']: table_of[e['class']] for e in real})

    for repo in repos:
        for target in repo['targets']:
            tbl = table_of.get(target)
            if not tbl:
                continue
            t = tables[tbl]
            if repo['crud']:
                t['access'].update({'SELECT', 'INSERT', 'UPDATE', 'DELETE'})
                t['used_by'].append(f"{repo['name']}.<CRUD defaults>")
            for m in repo['methods']:
                t['access'].update(method_access(m['name']))
                t['used_by'].append(f"{repo['name']}.{m['name']}")
        for m in repo['methods']:
            if not m['query']:
                continue
            if m['native']:
                hit = _native_tables(m['query'])
            else:
                hit = {entity_names[n] for n in JPQL_FROM_RE.findall(m['query'])
                       if n in entity_names}
            for tbl in hit:
                tables[tbl]['access'].update(method_access(m['name']) or {'SELECT'})
                tables[tbl]['used_by'].append(
                    f"{repo['name']}.{m['name']}"
                    + (' (native)' if m['native'] else ' (@Query)'))
    return tables, table_of


def _native_tables(sql: str) -> set:
    """nativeQuery=true 는 그냥 SQL 이라 MyBatis 쪽 추출기를 재사용함."""
    try:
        from mybatis_parser import extract_tables
    except ImportError:
        return set()
    return set(extract_tables(sql))


def plural(n: int, word: str, many: str | None = None) -> str:
    """출력이 영어라 단복수를 맞춰야 함. entity → entities 처럼 불규칙은 many 로 넘김."""
    return f'{n} {word}' if n == 1 else f'{n} {many or word + "s"}'


def report(root: Path, entities: list, repos: list, tables: dict,
           cfg: dict, dynamic: dict, migrations: list, fmt: str) -> str:
    real = [e for e in entities if e['kind'] == 'entity']
    if fmt == 'json':
        return json.dumps({
            'root': str(root), 'orm': 'jpa',
            'config': {k: v for k, v in cfg.items() if k != 'files'},
            'entities': entities,
            'repositories': repos,
            'dynamic_query_blind_spots': dynamic,
            'migrations': [str(p) for p in migrations],
            'tables': {
                t: {
                    'kind': v['kind'],
                    'entities': v['entities'],
                    'access': sorted(v['access']),
                    'columns': v['columns'],
                    'used_by': sorted(set(v['used_by'])),
                    'joins': {k: sorted(ks) for k, ks in sorted(v['joins'].items())},
                    'notes': sorted(set(v['notes'])),
                }
                for t, v in sorted(tables.items())
            },
        }, ensure_ascii=False, indent=2)

    implicit_tbl = [e['class'] for e in real if not e['table_explicit']]
    all_cols = [c for v in tables.values() for c in v['columns']]
    implicit_col = [c for c in all_cols if not c['explicit']]
    join_tables = sorted(t for t, v in tables.items() if v['kind'] == 'join_table')
    eager = [f"{e['class']}.{r['field']}" for e in real for r in e['relations']
             if r['fetch'] == 'EAGER'
             or (r['kind'] in ('ManyToOne', 'OneToOne') and not r['fetch'])]

    L = []
    L.append(f'# DB Schema Map (JPA) — {root.name}\n')
    L.append(f'{plural(len(real), "entity", "entities")} / '
             f'{plural(len(tables), "table")} / '
             f'{plural(len(repos), "repository", "repositories")}\n')

    L.append('\n## Signals\n')
    L.append(f'- Explicit table names: {len(real) - len(implicit_tbl)}/{len(real)}'
             + ('' if not implicit_tbl
                else f' — {plural(len(implicit_tbl), "implicit name")} '
                     f'({", ".join(implicit_tbl)}) '
                     f'{"is an **estimate**" if len(implicit_tbl) == 1 else "are **estimates**"} '
                     'derived from the naming strategy'))
    L.append(f'- Explicit column names: {len(all_cols) - len(implicit_col)}/{len(all_cols)}'
             + ('' if not implicit_col else ' — the rest are derived estimates'))
    if cfg['physical'] or cfg['implicit']:
        L.append(f'- **Custom naming strategy detected** (physical={cfg["physical"]}, '
                 f'implicit={cfg["implicit"]}) — derived names may not match reality')
    else:
        L.append('- Naming strategy: not configured → derived using the Spring Boot default')
    if cfg['ddl_auto']:
        L.append(f'- ddl-auto: `{cfg["ddl_auto"]}`'
                 + (' — entities are the schema, so this map matches the real DB'
                    if cfg['ddl_auto'] in ('validate', 'create', 'create-drop', 'update')
                    else ''))
    blind = {k: v for k, v in dynamic.items() if v}
    if blind:
        L.append('- **Static-analysis blind spot**: '
                 + ', '.join(f'{k} {len(v)} ({", ".join(sorted(set(v))[:3])})'
                             for k, v in blind.items())
                 + ' — queries on these paths are not detected')
    else:
        L.append('- Dynamic query APIs (QueryDSL/Criteria/Specification): none → no blind spots')
    if eager:
        L.append(f'- {plural(len(eager), "EAGER fetch", "EAGER fetches")} '
                 f'— N+1 risk: {", ".join(eager)}')
    if migrations:
        L.append(f'- {plural(len(migrations), "migration")} found — '
                 f'**those are the real DDL**. e.g. {migrations[0].name}')
    else:
        L.append('- Migrations (Flyway/Liquibase): none')
    if join_tables:
        L.append(f'- Join tables (@JoinTable): {", ".join(join_tables)}')

    L.append('\n## Tables\n')
    for tbl, v in sorted(tables.items(), key=lambda kv: -len(set(kv[1]['used_by']))):
        label = ', '.join(v['entities']) or v['kind']
        acc = '/'.join(sorted(v['access'])) or 'no repository'
        L.append(f'\n### `{tbl}`  ({label} — {acc})')
        for c in v['columns']:
            bits = [c['java_type']]
            if c['pk']:
                bits.append('PK')
            if c['generated']:
                bits.append('generated')
            if c['nullable'] is False:
                bits.append('NOT NULL')
            if c['unique']:
                bits.append('UNIQUE')
            if c['length']:
                bits.append(f"len={c['length']}")
            if c['definition']:
                bits.append(c['definition'])
            if c['enum']:
                bits.append(f"enum:{c['enum']}")
            if not c['explicit']:
                bits.append('name derived')
            L.append(f'- `{c["name"]}` — {", ".join(bits)}')
        if v['joins']:
            L.append('- Relations: ' + ', '.join(
                f'{o}({"/".join(sorted(ks))})' for o, ks in sorted(v['joins'].items())))
        for n in sorted(set(v['notes'])):
            L.append(f'- Note: {n}')
        used = sorted(set(v['used_by']))
        if used:
            L.append(f'- Call sites ({len(used)}): {", ".join(used)}')

    return '\n'.join(L)


def detect(root: Path) -> int:
    """엔티티 파일 수. 디스패처가 ORM 판정에 씀."""
    n = 0
    for p in java_files(root):
        try:
            if any(m in p.read_text(encoding='utf-8', errors='replace')
                   for m in ENTITY_MARKERS):
                n += 1
        except OSError:
            continue
    return n


def run(root: Path, fmt: str, table: str | None) -> int:
    found = find_entities(root)
    if not found:
        print(f'No JPA entities found: {root}', file=sys.stderr)
        return 1
    entities = [e for e in (parse_entity_text(t, str(p)) for p, t in found) if e]
    repos = parse_repositories(root)
    tables, _ = build_index(entities, repos)
    cfg = read_config(root)

    if table:
        key = table.lower()
        if key not in tables:
            near = [t for t in tables if key in t]
            print(f'`{key}` not found.'
                  + (f' Similar: {", ".join(near)}' if near else ''))
            return 1
        v = tables[key]
        print(f'# `{key}` impact\n')
        print(f'- Entities: {", ".join(v["entities"]) or v["kind"]}')
        print(f'- Access: {"/".join(sorted(v["access"])) or "no repository"}')
        if v['columns']:
            print(f'- Columns: {", ".join(c["name"] for c in v["columns"])}')
        if v['joins']:
            print('- Relations: ' + ', '.join(
                f'{o}({"/".join(sorted(ks))})' for o, ks in sorted(v['joins'].items())))
        used = sorted(set(v['used_by']))
        print(f'\n## Touched by {plural(len(used), "code path")}\n')
        for u in used:
            print(f'- `{u}`')
        return 0

    print(report(root, entities, repos, tables, cfg,
                 scan_dynamic(root), find_migrations(root), fmt))
    return 0


def selfcheck():
    """파싱 로직 최소 검증. 의존성 없이 assert 만 씀."""
    # 네이밍 전략은 Spring 규칙과 정확히 같아야 함 (순진한 camel→snake 와 다름)
    assert spring_snake('createdAt') == 'created_at'
    assert spring_snake('Article') == 'article'
    assert spring_snake('ArticleAuthor') == 'article_author'
    assert spring_snake('URLPath') == 'urlpath', spring_snake('URLPath')

    # javadoc 의 @param 이 어노테이션으로 새면 안 됨
    dirty = '/** @param x 설명 @return 값 */ @Entity class A {}'
    assert '@param' not in strip_comments(dirty)
    assert '@Entity' in strip_comments(dirty)
    assert strip_comments('String s = "// 주석 아님"; // 진짜 주석') \
        .strip() == 'String s = "// 주석 아님";'

    # 중첩 어노테이션을 괄호 균형으로 읽어야 함
    ann = dict((n, a) for n, a, _, _ in read_annotations(
        '@JoinTable(name = "m_p", joinColumns = @JoinColumn(name = "m_id"), '
        'inverseJoinColumns = @JoinColumn(name = "p_id"))'))
    assert attr(ann['JoinTable'], 'name') == 'm_p'
    assert nested_column(ann['JoinTable'], 'joinColumns') == 'm_id'
    assert nested_column(ann['JoinTable'], 'inverseJoinColumns') == 'p_id'

    java = '''
    package x;
    import jakarta.persistence.*;
    /** 게시글 엔티티. @param 무시돼야 함 */
    @Entity
    @Table(name = "articles")
    public class Article {
        private static final long serialVersionUID = 1L;
        @Id @GeneratedValue(strategy = GenerationType.UUID)
        private String id;
        @Column(nullable = false, length = 200)
        private String title;
        @Column(updatable = false)
        private LocalDateTime createdAt;
        @Transient
        private String scratch;
        @ManyToOne(fetch = FetchType.LAZY)
        @JoinColumn(name = "owner_id")
        private Author owner;
        @ManyToMany
        @JoinTable(name = "article_authors",
            joinColumns = @JoinColumn(name = "article_id"),
            inverseJoinColumns = @JoinColumn(name = "author_id"))
        private List<Author> authors = new ArrayList<>();
    }'''
    e = parse_entity_text(java)
    assert e['table'] == 'articles' and e['table_explicit']
    cols = {c['name']: c for c in e['columns']}
    # static 상수와 @Transient 는 컬럼이 아님
    assert 'serial_version_uid' not in cols and 'scratch' not in cols
    assert cols['id']['pk'] and cols['id']['generated']
    assert cols['title']['nullable'] is False and cols['title']['length'] == '200'
    # 이름을 안 준 컬럼은 유도되고, 유도했다는 사실이 남아야 함
    assert 'created_at' in cols and not cols['created_at']['explicit']
    rels = {r['field']: r for r in e['relations']}
    assert rels['owner']['kind'] == 'ManyToOne' and rels['owner']['fk_column'] == 'owner_id'
    assert rels['authors']['join_table'] == 'article_authors'
    assert rels['authors']['target'] == 'Author'

    part = '''@Entity public class Author {
        @Id private String id;
        private String name;
        @OneToMany(mappedBy = "owner")
        private List<Article> owned;
    }'''
    p = parse_entity_text(part)
    # @Table 없으면 클래스명에서 유도
    assert p['table'] == 'author' and not p['table_explicit']

    repos = [{
        'file': 'x', 'name': 'ArticleRepository', 'targets': ['Article'],
        'crud': True,
        'methods': [{'name': 'findAllByOrderByUpdatedAtDesc', 'query': None,
                     'native': False},
                    {'name': 'deleteStale', 'query': 'DELETE FROM Article m',
                     'native': False}],
    }]
    tables, table_of = build_index([e, p], repos)
    assert table_of['Article'] == 'articles'
    # N:N 조인 테이블이 물리 테이블로 잡히고 FK 두 개를 가져야 함
    jt = tables['article_authors']
    assert jt['kind'] == 'join_table'
    assert {c['name'] for c in jt['columns']} == {'article_id', 'author_id'}
    # 단방향 @ManyToOne 의 FK 는 소유측 테이블에 있어야 함
    assert 'owner_id' in {c['name'] for c in tables['articles']['columns']}
    assert tables['articles']['joins'].get('author') == {'owner_id'}
    # JpaRepository 상속 → CRUD 전체 열림
    assert tables['articles']['access'] == {'SELECT', 'INSERT', 'UPDATE', 'DELETE'}
    assert any('findAllByOrderByUpdatedAtDesc' in u
               for u in tables['articles']['used_by'])
    # JPQL 의 엔티티명이 테이블로 해석돼야 함
    assert any('deleteStale' in u and '@Query' in u
               for u in tables['articles']['used_by'])

    # 리포지토리 인터페이스 파싱 (제네릭에서 대상 엔티티 추출)
    rsrc = '''@Repository
    public interface ArticleRepository extends JpaRepository<Article, String> {
        /** @return 목록 */
        List<Article> findAllByOrderByUpdatedAtDesc();
        @Query("SELECT m FROM Article m WHERE m.title = :t")
        List<Article> search(String t);
    }'''
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        Path(d, 'ArticleRepository.java').write_text(rsrc, encoding='utf-8')
        parsed = parse_repositories(Path(d))
    assert len(parsed) == 1, parsed
    assert parsed[0]['targets'] == ['Article'] and parsed[0]['crud']
    names = {m['name'] for m in parsed[0]['methods']}
    assert 'findAllByOrderByUpdatedAtDesc' in names and 'search' in names
    q = next(m for m in parsed[0]['methods'] if m['name'] == 'search')
    assert q['query'].startswith('SELECT m FROM Article m'), q['query']

    # @MappedSuperclass 컬럼은 자식 테이블로 내려와야 함
    base = '''@MappedSuperclass public class BaseEntity {
        @Column(nullable = false) private LocalDateTime createdAt;
    }'''
    child = '''@Entity @Table(name = "child_t")
    public class Child extends BaseEntity { @Id private Long id; }'''
    tb, _ = build_index([parse_entity_text(base), parse_entity_text(child)], [])
    assert 'created_at' in {c['name'] for c in tb['child_t']['columns']}
    print('selfcheck ok')
