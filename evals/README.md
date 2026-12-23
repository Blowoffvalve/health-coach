# Evals

Cases for measuring the coach's LLM calls (issue #81). The command that runs them isn't built yet.

`meal-estimates/<case>/` holds one meal: `case.json` and, unless it is words only, its photo.

| Field in `case.json` | Meaning |
|---|---|
| `photo`, `mime` | The photo's file name and type |
| `caption` | The user's words, exactly as sent |
| `first_estimate` | What the model answered when the case was recorded. For reference, never the right answer |
| `expected.item_count` | How many items the estimate should list |
| `expected.must_include` | Foods that must be named |
| `expected.must_not_include` | Words that must not appear in any item's name |
| `expected.kcal` | The known calories, or null when there is no trusted figure; then calories aren't scored |
| `why` | What the case tests |

This repo is public. A real meal goes in here only when the person who logged it asks for it to be published, without its id or time. Other real meals stay local and untracked.
