# Progress

## 1. New `eval.json` Contract

**Schema 2.1** is backward compatible with schema 2.0.

### Key changes

- **`scoring_weights`** *(optional)*: Allows projects to override scoring
  weights. The default weights reduce false negatives caused by paraphrasing:
  0.50 for concepts, 0.25 for paths, and 0.25 for Yeny similarity.
- **`language`** *(optional)*: Defines the expected answer language (`"en"` or
  `"es"`) so `start` can tell the agent.
- **Aliases in `key_concepts`**: Each item may be a string or a list of strings,
  such as `["alias1", "alias2"]`. Mentioning any alias marks the concept as
  covered.

```json
{
  "schema_version": "2.1",
  "project": "agent-cold-start",
  "language": "en",
  "time_limit_seconds": 180,
  "healthy_threshold": 80.0,
  "degraded_threshold": 60.0,
  "scoring_weights": {
    "concepts": 0.50,
    "paths": 0.25,
    "similarity": 0.25
  },
  "questions": [
    {
      "id": "q1",
      "category": "architecture",
      "question": "What search backend is used for similarity evaluation and how is persistence configured?",
      "expected_answer": "The project uses yeny as an in-memory pure-Python full-text search backend with persist=False for zero disk footprint.",
      "weight": 1.5,
      "key_concepts": [
        "yeny",
        ["in-memory", "in memory", "RAM"],
        ["persist=False", "no persistence", "zero disk"]
      ],
      "forbidden": [
        "elasticsearch",
        "sqlite"
      ],
      "expected_paths": [
        "src/agent_cold_start/backends.py"
      ],
      "max_words": 60
    }
  ]
}
```

## 2. Progress Checklist

- [x] **Step 1 — Schema and validation (`validate`)**
  - Accept schema versions `"2.0"` and `"2.1"`.
  - Add optional support for `language` and `scoring_weights`.
  - Validate that `concepts + paths + similarity == 1.0`, allowing a floating
    point tolerance of `1e-6`, and that all values are non-negative.
  - Support `key_concepts` as `list[str | list[str]]`.

- [x] **Step 2 — Scoring engine (concepts, paths, and similarity)**
  - Apply the new default weights (`0.50 / 0.25 / 0.25`) or project-defined
    `scoring_weights`.
  - When a question has no `expected_paths`, redistribute the path weight
    proportionally between concepts and similarity so points are neither given
    away nor unfairly withheld.
  - Update `key_concepts` matching so any alias in a list counts as a match, and
    report the first alias as the canonical label in concept gaps.

- [x] **Step 3 — Time bonus guard**
  - Keep the penalty for exceeding `time_limit_seconds`.
  - Award a positive time bonus only when `understanding_score >=
    stable_threshold` (default: `70.0%`).

- [x] **Step 4 — `start` output and `SKILL.md`**
  - Include `language` when it is defined.
  - Add a brief instruction to the sanitized payload: the agent must explicitly
    cite the paths of files consulted in every answer.

- [x] **Step 5 — Tests and documentation**
  - Add unit tests for aliases, weight redistribution, `scoring_weights`
    validation, the time-bonus guard, and backward compatibility with
    `eval.json` v2.0.
  - Update `README.md` and the example `eval.json`.
