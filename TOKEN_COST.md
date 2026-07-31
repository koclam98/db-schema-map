# Token cost

**English** | [한국어](TOKEN_COST.ko.md)

Measured numbers for how much context one call to this plugin consumes inside Claude Code.
It varies a lot with project size, so examples are given per size tier.

## Summary

| Project size | MyBatis | JPA |
|---|---|---|
| Small (15 tables) | ~1.2k tokens | ~3k tokens |
| Medium (60) | ~8k tokens | ~12k tokens |
| Large (200) | ~35k tokens | ~40k tokens |
| Very large (500) | ~119k tokens | — |

On top of that, the skill's own load cost of **~2.4k tokens** (`SKILL.md` + one Bash call) applies every time.

## Fixed cost

| Item | Tokens |
|---|---|
| Loading `SKILL.md` | ~2.3k |
| One Bash call | ~0.1k |

You pay this the moment you invoke the skill. The actual map output stacks on top.

## MyBatis — full map

| Size | Tables / mappers / SQL statements | Output size | Tokens |
|---|---|---|---|
| Small | 15 / 8 / 48 | 3.2KB | ~1.2k |
| Medium | 60 / 40 / 480 | 22KB | ~8k |
| Large | 200 / 150 / 2,250 | 98KB | ~35k |
| Very large | 500 / 400 / 8,000 | 340KB | ~119k |

**Rule of thumb: 1 SQL statement ≈ 15 tokens**

Cost is driven by **statement count**, not table count, because every table's `call sites` line lists all of its statement IDs.
A project with 200 tables but only 500 statements lands around ~8k.

## JPA — full map

| Size | Entities | Output size | Tokens |
|---|---|---|---|
| Small | 15 | 9KB | ~3k |
| Medium | 60 | 35KB | ~12k |
| Large | 200 | 117KB | ~40k |

**Rule of thumb: 1 entity ≈ 200 tokens** (assuming 8 columns per entity)

JPA costs more per table because every column prints its type, PK flag, NOT NULL, and length.
If wide entities (20+ columns) are common in your project, budget at least double the numbers above.

## Ways to cut the cost

| Mode | Tokens | When to use |
|---|---|---|
| `--table <name>` | 60 – 250 | When you only need one table's blast radius. **1/200th** the cost of a full map |
| Full map | See tables above | First entry into a project, understanding the domain |
| `--format json` | Roughly **15×** a full map | Don't put it in context (see below) |

### A warning about `--format json`

It contains every raw SQL statement and entity declaration in full — not a human-readable size.

| Size | JSON size |
|---|---|
| Small | 38KB |
| Medium | 327KB |
| Large | 1.5MB |
| Very large | 5.3MB |

Use it only as a file to hand to another tool. Never pipe it straight into context:

```bash
python3 schema_map.py <project> --format json > schema.json
```

## Practical guidance

- **Large (200+ tables)** — one full map eats a sizable chunk of context. **Generate it once and paste the summary into the project's `CLAUDE.md`.** Later sessions then never need to regenerate it
- **Very large (500)** — a full map is ~119k tokens, over half your context gone. Use repeated `--table` lookups from the start
- **Checking impact before a schema change** — always `--table`. There's no reason to generate the full map
- **From the terminal** — context cost is zero. For big projects, redirecting to a file is the better read

```bash
python3 schema_map.py <project> > schema-map.md
```

## How this was measured

Synthetic MyBatis mappers and JPA entities were generated per size tier, `schema_map.py` was run for real
against them, and the output character count was converted at 1.3 tokens per Korean character and 3 ASCII characters per token.

Real projects swing about **±30%** because of variance in SQL length, column count, and naming length.
If you need an exact figure, dump the output to a file from the terminal and check its size directly.
