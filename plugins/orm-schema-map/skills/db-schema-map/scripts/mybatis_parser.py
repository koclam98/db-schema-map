#!/usr/bin/env python3
"""MyBatis XML 매퍼에서 테이블 중심 스키마 지도를 뽑음.

DB 접속 없이 코드만 읽음. "DB에 뭐가 있나"가 아니라 "코드가 뭘 쓰나"를 답함.
유지보수 진입 시 도메인 구조 파악 + 스키마 변경 영향도 조회가 목적임.

진입점은 schema_map.py 임. 이 모듈은 MyBatis 경로만 담당함.
"""
# `dict | None` 어노테이션을 문자열로 지연 평가시켜 3.10 미만에서도 돌게 함.
# 이거 없으면 PEP 604 유니온이 함수 정의 시점에 평가돼 3.10+ 를 강제함.
from __future__ import annotations

import json
import re
import sys
from collections import defaultdict
from pathlib import Path

# ponytail: 정규식 파싱. XML 파서 대신 쓰는 이유 = MyBatis XML은 <if>/<choose>로
# SQL이 조각나 있어서 트리 구조가 도움이 안 되고, DOCTYPE의 외부 DTD 참조가
# ElementTree에서 걸림. 태그를 지우고 텍스트만 보는 쪽이 짧고 정확함.
# 한계: SQL 파서가 아니므로 서브쿼리 별칭 등은 테이블로 오인할 수 있음 → 알려진 SQL
# 키워드를 걸러냄. 오탐이 문제되면 sqlglot 도입이 업그레이드 경로.

STMT_RE = re.compile(
    r'<(select|insert|update|delete)\s+([^>]*?)>(.*?)</\1>',
    re.DOTALL | re.IGNORECASE,
)
SQL_FRAG_RE = re.compile(r'<sql\s+([^>]*?)>(.*?)</sql>', re.DOTALL | re.IGNORECASE)
ATTR_RE = re.compile(r'(\w+)\s*=\s*"([^"]*)"')
NAMESPACE_RE = re.compile(r'<mapper\s+namespace\s*=\s*"([^"]+)"')
INCLUDE_RE = re.compile(r'<include\s+refid\s*=\s*"([^"]+)"\s*/?>', re.IGNORECASE)
TAG_RE = re.compile(r'<[^>]+>')
COMMENT_RE = re.compile(r'<!--.*?-->', re.DOTALL)
CDATA_RE = re.compile(r'<!\[CDATA\[(.*?)\]\]>', re.DOTALL)
# 키워드를 생성하는 동적 태그들. restore_dynamic_keywords 참고
DYN_SET_RE = re.compile(r'<set\s*>', re.IGNORECASE)
DYN_WHERE_RE = re.compile(r'<where\s*>', re.IGNORECASE)
DYN_TRIM_RE = re.compile(r'<trim\b([^>]*)>', re.IGNORECASE)
PREFIX_ATTR_RE = re.compile(r'prefix\s*=\s*"([^"]*)"', re.IGNORECASE)

FROM_RE = re.compile(r'\bFROM\s+([A-Za-z_][\w.]*)', re.IGNORECASE)
JOIN_RE = re.compile(r'\bJOIN\s+([A-Za-z_][\w.]*)', re.IGNORECASE)
INSERT_RE = re.compile(r'\bINSERT\s+INTO\s+([A-Za-z_][\w.]*)', re.IGNORECASE)
UPDATE_RE = re.compile(r'\bUPDATE\s+([A-Za-z_][\w.]*)', re.IGNORECASE)
DELETE_RE = re.compile(r'\bDELETE\s+FROM\s+([A-Za-z_][\w.]*)', re.IGNORECASE)
INSERT_COLS_RE = re.compile(
    r'\bINSERT\s+INTO\s+[A-Za-z_][\w.]*\s*\(([^)]*)\)', re.IGNORECASE
)
SET_RE = re.compile(r'\bSET\b(.*?)(?:\bWHERE\b|$)', re.IGNORECASE | re.DOTALL)
ASSIGN_RE = re.compile(r'([A-Za-z_]\w*)\s*=')
BIND_RE = re.compile(r'#\{\s*(\w+)')
SUBST_RE = re.compile(r'\$\{\s*([^}]*)\}')
# FROM/JOIN 뒤의 "테이블 별칭" 을 잡음. 별칭이 없으면 group(2)=None
ALIAS_RE = re.compile(
    r'\b(?:FROM|JOIN)\s+([A-Za-z_][\w.]*)(?:\s+(?:AS\s+)?([A-Za-z_]\w*))?',
    re.IGNORECASE,
)
# ON p.tm_id = t.tm_id  →  (p, tm_id, t, tm_id)
ON_RE = re.compile(
    r'\bON\s+([A-Za-z_]\w*)\.(\w+)\s*=\s*([A-Za-z_]\w*)\.(\w+)', re.IGNORECASE
)
# SQL 예약어/힌트가 별칭 자리에 오는 경우 제외
ALIAS_STOP = {
    'on', 'where', 'left', 'right', 'inner', 'outer', 'full', 'cross', 'join',
    'group', 'order', 'having', 'limit', 'offset', 'union', 'set', 'values',
    'as', 'and', 'or', 'using',
}
# #{x, jdbcType=VARCHAR} 같은 바인딩 옵션이 컬럼으로 오탐되는 것 차단
NOT_COLUMN = {'jdbctype', 'javatype', 'typehandler', 'mode', 'resultmap', 'numericscale'}

# FROM/JOIN 뒤에 올 수 있으나 테이블이 아닌 토큰
NOT_TABLE = {
    'select', 'dual', 'lateral', 'unnest', 'values', 'generate_series',
    'table', 'only', 'json_table', 'openjson',
}


def restore_dynamic_keywords(raw: str) -> str:
    """`<set>`/`<where>`/`<trim>` 을 런타임에 만들어질 SQL 키워드로 되돌림.

    이 태그들은 다른 태그와 달리 **키워드 자체를 생성**함. 그냥 지우면 두 군데가
    깨짐:
      1. `<set>` 이 사라지면 UPDATE SET 절 컬럼이 통째로 누락됨
      2. `<where>` 가 사라지면 SET 절 파싱이 끝나는 지점을 못 찾아 조건절 컬럼
         까지 쓰기 컬럼으로 오인함 (1번만 고치면 새로 생기는 문제)
    """
    raw = DYN_SET_RE.sub(' SET ', raw)
    raw = DYN_WHERE_RE.sub(' WHERE ', raw)

    def expand_trim(m):
        p = PREFIX_ATTR_RE.search(m.group(1))
        return ' %s ' % p.group(1) if p else ' '

    return DYN_TRIM_RE.sub(expand_trim, raw)


def strip_sql(raw: str) -> str:
    """XML 조각에서 순수 SQL 텍스트만 남김."""
    raw = COMMENT_RE.sub(' ', raw)
    raw = CDATA_RE.sub(r'\1', raw)
    raw = restore_dynamic_keywords(raw)
    raw = TAG_RE.sub(' ', raw)
    return re.sub(r'\s+', ' ', raw)


def parse_attrs(blob: str) -> dict:
    return dict(ATTR_RE.findall(blob))


def clean_table(name: str) -> str:
    """스키마 접두사 제거. public.foo → foo"""
    return name.split('.')[-1].lower()


def extract_tables(sql: str) -> dict:
    """SQL에서 테이블명을 접근 유형별로 추출."""
    out = defaultdict(set)
    for regex, kind in (
        (FROM_RE, 'SELECT'), (JOIN_RE, 'JOIN'), (INSERT_RE, 'INSERT'),
        (UPDATE_RE, 'UPDATE'), (DELETE_RE, 'DELETE'),
    ):
        for hit in regex.findall(sql):
            tbl = clean_table(hit)
            if tbl and tbl not in NOT_TABLE:
                out[tbl].add(kind)
    return out


def extract_columns(sql: str) -> set:
    """INSERT 컬럼 목록과 UPDATE SET 절에서 컬럼명 추출.

    SELECT 절은 별칭/함수/서브쿼리가 섞여 신뢰도가 낮아 제외함.
    쓰기 경로의 컬럼만 잡아도 스키마 영향도 파악에는 충분함.
    """
    cols = set()
    for blob in INSERT_COLS_RE.findall(sql):
        for c in blob.split(','):
            c = c.strip().lower()
            if re.fullmatch(r'[a-z_]\w*', c) and c not in NOT_COLUMN:
                cols.add(c)
    for blob in SET_RE.findall(sql):
        for c in ASSIGN_RE.findall(blob):
            c = c.lower()
            if re.fullmatch(r'[a-z_]\w*', c) and c not in NOT_COLUMN:
                cols.add(c)
    return cols


def extract_joins(sql: str) -> set:
    """ON 절에서 테이블 간 실제 조인 엣지를 복원.

    FROM/JOIN 절의 별칭→테이블 맵을 만든 뒤 ON 절 양변을 해석함.
    한 구문에 등장한 테이블을 전부 상호 연결로 치면 큰 조인 쿼리 하나가
    노이즈를 만들기 때문에, ON 으로 실제 묶인 쌍만 엣지로 인정함.
    별칭 없이 조인하거나 WHERE 절 암묵 조인은 잡히지 않음.
    """
    alias = {}
    for tbl, al in ALIAS_RE.findall(sql):
        t = clean_table(tbl)
        if t in NOT_TABLE:
            continue
        if al and al.lower() not in ALIAS_STOP:
            alias[al.lower()] = t
    edges = set()
    for la, lc, ra, rc in ON_RE.findall(sql):
        lt, rt = alias.get(la.lower()), alias.get(ra.lower())
        if lt and rt and lt != rt:
            key = lc.lower() if lc.lower() == rc.lower() else f'{lc.lower()}={rc.lower()}'
            edges.add((*sorted((lt, rt)), key))
    return edges


def resolve_includes(sql_body: str, fragments: dict, depth: int = 0) -> str:
    """<include refid> 를 재귀 전개. 순환 참조는 depth로 차단."""
    if depth > 5:
        return sql_body
    def sub(m):
        return resolve_includes(fragments.get(m.group(1), ''), fragments, depth + 1)
    return INCLUDE_RE.sub(sub, sql_body)


def parse_mapper(path: Path) -> dict | None:
    text = path.read_text(encoding='utf-8', errors='replace')
    return parse_mapper_text(text, str(path))


def parse_mapper_text(text: str, source: str = '<memory>') -> dict | None:
    ns_match = NAMESPACE_RE.search(text)
    if not ns_match:
        return None
    namespace = ns_match.group(1)

    fragments = {}
    for attr_blob, body in SQL_FRAG_RE.findall(text):
        fid = parse_attrs(attr_blob).get('id')
        if fid:
            fragments[fid] = body

    statements = []
    for kind, attr_blob, body in STMT_RE.findall(text):
        attrs = parse_attrs(attr_blob)
        sid = attrs.get('id')
        if not sid:
            continue
        expanded = resolve_includes(body, fragments)
        sql = strip_sql(expanded)
        statements.append({
            'id': sid,
            'kind': kind.lower(),
            'sql': sql,
            'tables': {t: sorted(k) for t, k in extract_tables(sql).items()},
            'columns': sorted(extract_columns(sql)),
            'binds': sorted(set(BIND_RE.findall(sql))),
            'substitutions': sorted(set(SUBST_RE.findall(sql))),
            'parameter_type': attrs.get('parameterType'),
            'result_type': attrs.get('resultType') or attrs.get('resultMap'),
            'joins': sorted(extract_joins(sql)),
        })

    return {
        'file': source,
        'namespace': namespace,
        'namespace_is_fqcn': '.' in namespace and namespace[0].islower(),
        'statements': statements,
    }


def find_mappers(root: Path) -> list:
    seen = {}
    for pattern in ('**/mapper/**/*.xml', '**/mappers/**/*.xml', '**/*Mapper.xml'):
        for p in root.glob(pattern):
            if 'build/' in str(p) or 'target/' in str(p):
                continue
            seen[p.resolve()] = p
    return sorted(seen.values())


def build_index(mappers: list) -> dict:
    """테이블 중심 역인덱스 구축."""
    tables = defaultdict(lambda: {
        'access': set(), 'columns': set(), 'used_by': [], 'joins': {},
    })
    for m in mappers:
        dao = m['namespace'].split('.')[-1]
        for st in m['statements']:
            names = list(st['tables'])
            for tbl, kinds in st['tables'].items():
                e = tables[tbl]
                e['access'].update(kinds)
                e['used_by'].append(f"{dao}.{st['id']}")
                # 컬럼은 쓰기문에서만 신뢰. 다중 테이블 문은 귀속이 모호해 건너뜀.
                if st['kind'] in ('insert', 'update') and len(names) == 1:
                    e['columns'].update(st['columns'])
            for a, b, key in st['joins']:
                tables[a]['joins'].setdefault(b, set()).add(key)
                tables[b]['joins'].setdefault(a, set()).add(key)
    return tables


def plural(n: int, word: str) -> str:
    """출력이 영어라 단복수를 맞춰야 함. 1 mapper / 3 mappers."""
    return f'{n} {word}' if n == 1 else f'{n} {word}s'


def report(root: Path, mappers: list, tables: dict, fmt: str) -> str:
    if fmt == 'json':
        return json.dumps({
            'root': str(root),
            'mappers': mappers,
            'tables': {
                t: {
                    'access': sorted(v['access']),
                    'columns': sorted(v['columns']),
                    'used_by': sorted(set(v['used_by'])),
                    'joins': {k: sorted(ks) for k, ks in sorted(v['joins'].items())},
                }
                for t, v in sorted(tables.items())
            },
        }, ensure_ascii=False, indent=2)

    total_stmt = sum(len(m['statements']) for m in mappers)
    subst = [(m, s) for m in mappers for s in m['statements'] if s['substitutions']]
    alias_ns = [m for m in mappers if not m['namespace_is_fqcn']]
    relations = sorted(t for t in tables if re.search(r'_r$|_rel$|_map$', t))

    L = []
    L.append(f'# DB Schema Map — {root.name}\n')
    L.append(f'{plural(len(mappers), "mapper")} / '
             f'{plural(total_stmt, "statement")} / '
             f'{plural(len(tables), "table")}\n')

    L.append('\n## Signals\n')
    L.append(f'- namespace FQCN: {len(mappers) - len(alias_ns)}/{len(mappers)}'
             + ('' if not alias_ns else
                ' — aliases present, DAO matching needs guesswork'))
    L.append(f'- `${{}}` string substitution: {len(subst)}'
             + ('' if not subst else
                ' — **injection risk + SQL cannot be resolved statically**'))
    if relations:
        L.append(f'- Relationship table candidates: {", ".join(relations)}')

    if subst:
        L.append('\n### `${}` call sites\n')
        for m, s in subst:
            L.append(f"- `{m['namespace'].split('.')[-1]}.{s['id']}` "
                     f"→ `${{{'}}, ${{'.join(s['substitutions'])}}}` — {m['file']}")

    L.append('\n## Tables\n')
    for tbl, v in sorted(tables.items(), key=lambda kv: -len(set(kv[1]['used_by']))):
        L.append(f'\n### `{tbl}`  ({"/".join(sorted(v["access"]))})')
        if v['columns']:
            L.append(f'- Columns (write path): {", ".join(sorted(v["columns"]))}')
        if v['joins']:
            L.append('- Joins: ' + ', '.join(
                f'{o}({"/".join(sorted(ks))})' for o, ks in sorted(v['joins'].items())))
        L.append(f'- Call sites ({len(set(v["used_by"]))}): '
                 f'{", ".join(sorted(set(v["used_by"])))}')

    return '\n'.join(L)


def selfcheck():
    """파싱 로직 최소 검증. 의존성 없이 assert 만 씀."""
    xml = '''<mapper namespace="com.x.FooDAO">
      <sql id="base">FROM a_m a LEFT JOIN b_r b ON a.id = b.a_id</sql>
      <select id="list"><include refid="base"/> WHERE a.use_yn = 'Y'</select>
      <insert id="add">INSERT INTO a_m (nm, use_yn) VALUES (#{nm}, 'Y')</insert>
      <update id="mod">UPDATE a_m SET nm = #{nm, jdbcType=VARCHAR} WHERE id = ${raw}</update>
    </mapper>'''
    m = parse_mapper_text(xml)
    ids = {s['id']: s for s in m['statements']}
    assert m['namespace'] == 'com.x.FooDAO', m['namespace']
    assert m['namespace_is_fqcn']
    # include 전개 후 FROM/JOIN 이 잡혀야 함
    assert set(ids['list']['tables']) == {'a_m', 'b_r'}, ids['list']['tables']
    assert 'JOIN' in ids['list']['tables']['b_r']
    assert set(ids['add']['tables']) == {'a_m'}
    assert set(ids['add']['columns']) == {'nm', 'use_yn'}, ids['add']['columns']
    assert ids['add']['binds'] == ['nm']
    # jdbcType 이 컬럼으로 새지 않아야 함
    assert set(ids['mod']['columns']) == {'nm'}, ids['mod']['columns']
    assert ids['mod']['substitutions'] == ['raw']
    # 별칭(a, b)을 해석해 ON 절에서 실제 조인 엣지가 나와야 함
    assert ids['list']['joins'] == [('a_m', 'b_r', 'id=a_id')], ids['list']['joins']
    tables = build_index([m])
    assert tables['a_m']['access'] == {'SELECT', 'INSERT', 'UPDATE'}
    assert tables['b_r']['joins'] == {'a_m': {'id=a_id'}}, tables['b_r']['joins']
    # 조인 안 한 구문의 테이블이 엣지를 만들면 안 됨
    solo = parse_mapper_text('<mapper namespace="c.D"><select id="s">'
                             'SELECT 1 FROM x_m x, y_m y</select></mapper>')
    assert solo['statements'][0]['joins'] == []

    # 동적 태그가 만들어내는 키워드 복원
    dyn = parse_mapper_text('''<mapper namespace="c.D">
      <update id="upd">UPDATE a_m
        <set>
          <if test="nm != null">nm = #{nm},</if>
          mod_dt = CURRENT_TIMESTAMP
        </set>
        <where>del_yn = 'N' AND id = #{id}</where>
      </update>
      <update id="trm">UPDATE b_m
        <trim prefix="SET" suffixOverrides=",">cd = #{cd},</trim>
        WHERE bid = #{bid}</update>
      <select id="sel">SELECT 1 FROM c_m <where>use_yn = 'Y'</where></select>
    </mapper>''')
    ids = {s['id']: s for s in dyn['statements']}
    # <set> 안의 컬럼이 잡혀야 함 (이게 안 되면 UPDATE 전용 컬럼이 통째로 누락)
    assert set(ids['upd']['columns']) == {'nm', 'mod_dt'}, ids['upd']['columns']
    # <where> 안의 컬럼은 쓰기 컬럼이 아님. 경계가 무너지면 del_yn/id 가 섞임
    assert 'del_yn' not in ids['upd']['columns']
    assert 'id' not in ids['upd']['columns']
    # <trim prefix="SET"> 도 SET 으로 취급
    assert set(ids['trm']['columns']) == {'cd'}, ids['trm']['columns']
    # SET 없는 SELECT 의 <where> 가 컬럼을 만들면 안 됨
    assert ids['sel']['columns'] == [], ids['sel']['columns']
    print('selfcheck ok')


def detect(root: Path) -> int:
    """이 프로젝트에 MyBatis 매퍼가 몇 개나 있는지. 디스패처가 ORM 판정에 씀."""
    return len(find_mappers(root))


def run(root: Path, fmt: str, table: str | None) -> int:
    paths = find_mappers(root)
    if not paths:
        print(f'No mapper XML found: {root}', file=sys.stderr)
        return 1

    mappers = [m for m in (parse_mapper(p) for p in paths) if m]
    tables = build_index(mappers)

    if table:
        key = table.lower()
        if key not in tables:
            near = [t for t in tables if key in t]
            print(f'`{key}` not found.'
                  + (f' Similar: {", ".join(near)}' if near else ''))
            return 1
        v = tables[key]
        print(f'# `{key}` impact\n')
        print(f'- Access: {"/".join(sorted(v["access"]))}')
        if v['columns']:
            print(f'- Columns (write path): {", ".join(sorted(v["columns"]))}')
        if v['joins']:
            print('- Joins: ' + ', '.join(
                f'{o}({"/".join(sorted(ks))})' for o, ks in sorted(v['joins'].items())))
        print(f'\n## Touched by {plural(len(set(v["used_by"])), "statement")}\n')
        for u in sorted(set(v['used_by'])):
            print(f'- `{u}`')
        return 0

    print(report(root, mappers, tables, fmt))
    return 0
