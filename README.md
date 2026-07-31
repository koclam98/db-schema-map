# orm-schema-map

**English** | [한국어](README.ko.md)

A Claude Code plugin that builds a table-centric schema map by reading only your **MyBatis XML** or **JPA/Hibernate entities**. No database connection required.

When you land in an unfamiliar Spring project, it answers "which tables does this code actually touch?" from source alone. It **auto-detects** the project's ORM and dispatches to the right parser.

- **Domain map** — table list sorted by usage frequency, plus a relationship (FK/join) graph
- **Impact lookup** — if you change one table's schema, which DAOs, repositories, and statements break
- **Signals** — static-analysis blind spots, injection risks, N+1 hotspots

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

No DB credentials, no config, no path arguments.

## Install

```
/plugin marketplace add koclam98/db-schema-map
/plugin install orm-schema-map@koclam98-tools
```

## Usage

### Do this once and you're done

**1. Start Claude Code inside the project you want to analyze**

```bash
cd ~/projects/my-spring-app
claude
```

**2. Call it**

```
/orm-schema-map:db-schema-map
```

**3. That's it.** It figures out whether the project is MyBatis or JPA and prints the table map. No paths to specify, no DB credentials.

If you'd rather not memorize the slash command, plain language works too:

> "Map out the table structure of this project"
>
> "What breaks if I change a column on `shop_order_m`?"

### What to ask, by situation

| What you want | How to ask |
|---|---|
| Full picture of what's in the project | Just call it |
| Check blast radius before touching a table | "Show me the impact of `shop_order_m`" |
| Export for another tool | "Give it to me as JSON" |
| MyBatis and JPA both present, want one side | "Only look at the JPA side" |

### How to read the output

Don't read it all at once. Go top to bottom.

1. **Signals section** — tells you how much to trust the rest. Lots of `${}` or QueryDSL means the tool has blind spots
2. **Top 5 tables** — sorted by number of call sites, so the top 5 *are* this system's core domain
3. **Relationship tables** — how the domains connect. The big picture emerges here
4. Only then start opening individual files

Once you've generated a map, paste the summary into the project's `CLAUDE.md` so you don't have to regenerate it next session.

For how much context the output eats on large projects, [Token cost](TOKEN_COST.md) has measurements by project size. If you have 200+ tables, read it before you start.

### When a project has both

Common in legacy codebases mid-migration. It prints both maps back to back, separated by a marker like `<!-- ORM: mybatis -->`.

### Running it directly from the terminal

For use without Claude Code, or in CI. Find the installed script like this:

```bash
find ~/.claude/plugins/cache/koclam98-tools -name schema_map.py
```

Or just clone the repo:

```bash
git clone https://github.com/koclam98/db-schema-map.git
cd db-schema-map/plugins/orm-schema-map/skills/db-schema-map/scripts
```

Substitute the path you found for `schema_map.py`:

```bash
# Full schema map (ORM auto-detected)
python3 schema_map.py ~/projects/my-spring-app

# Impact of one table — run this before any schema change
python3 schema_map.py ~/projects/my-spring-app --table shop_order_m

# Machine-readable JSON (includes raw SQL / entity declarations)
python3 schema_map.py ~/projects/my-spring-app --format json

# Override auto-detection
python3 schema_map.py ~/projects/my-spring-app --orm jpa

# Self-check the parsers
python3 schema_map.py --selfcheck
```

If the output is long, redirect it to a file or pipe it to a pager:

```bash
python3 schema_map.py <project> > schema-map.md
python3 schema_map.py <project> | less
```

> `SKILL.md` writes the path as `${CLAUDE_PLUGIN_ROOT}`, which only Claude Code fills in at skill-execution time. **Pasting that straight into a terminal yields an empty path** — use a real path as shown above.

## Updating

Getting a new version takes **two steps**. Refreshing the marketplace catalog and updating the plugin are separate operations.

```
/plugin marketplace update koclam98-tools
/plugin update orm-schema-map
```

`/plugin update` with no argument updates every installed plugin.

### The four names that trip people up

Each command wants a different name. Use this table.

| Slot | Value | Used by |
|---|---|---|
| Repo (marketplace source) | `koclam98/db-schema-map` | `marketplace add` |
| Marketplace name | `koclam98-tools` | after `@` in `install`, `marketplace update` |
| Plugin name | `orm-schema-map` | `install`, `update` |
| Skill name | `db-schema-map` | the actual call (`/orm-schema-map:db-schema-map`) |

### Management

```
/plugin                                       # list installed plugins and status
/plugin uninstall orm-schema-map@koclam98-tools
/plugin marketplace remove koclam98-tools     # removes the marketplace and anything installed from it
```

In a terminal, `claude plugin ...` works the same as `/plugin ...`.

### Forking and modifying

Bump the `version` in **both** `plugin.json` and `marketplace.json`. If either stays the same, Claude Code considers it already up to date and skips the update.

Point the marketplace at a local path to test without pushing:

```
/plugin marketplace add ./                    # from the repo root
/plugin validate .                            # validates marketplace.json, plugin.json, SKILL.md
```

## Sample output

Real output from running it against sample projects.

A MyBatis project:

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

A JPA project:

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

## Requirements

- **Python 3.8+**
- No external dependencies. Standard library only

Verified by actually running on 3.8 / 3.9 / 3.10 / 3.11 / 3.13 / 3.14 — output is byte-identical across all six. Below 3.8 it exits with a readable message.

## Limitations

Stated honestly. This is regex and scanning, not a compiler.

**Both**
- MyBatis and JPA only. No other ORMs
- Does not verify FK constraints, indexes, or real column types against a database

**MyBatis**
- Subquery aliases can be mistaken for tables (known SQL keywords are filtered out)
- Joins are only caught in **aliased ON clauses**. Implicit WHERE-clause joins and unaliased joins are missed
- Columns are collected from write paths only (INSERT columns, UPDATE SET). SELECT lists are excluded
- If a table name is assembled with `${}`, table extraction is impossible — check those call sites manually via the Signals section

**JPA**
- Omitting `name` on `@Table`/`@Column` means the real name isn't in the source. It replicates the Spring Boot default strategy (`SpringPhysicalNamingStrategy`) to derive one, but it's an **estimate**. If a custom strategy is configured, the Signals section warns you
- **QueryDSL / Criteria API / Specification queries are not detected.** Only their count is reported as a blind spot
- Deeply nested generic field types can be missed
- Inheritance is merged for `@MappedSuperclass` and `SINGLE_TABLE` only
- If Flyway/Liquibase migrations exist, those are the real DDL — the Signals section says so when detected

## Author

**한칸 (Hankan)** — [hankan.app](https://hankan.app)

Where I write up what I've been building.

## License

MIT — Copyright (c) 2026 한칸. See [LICENSE](LICENSE) for the full text.
