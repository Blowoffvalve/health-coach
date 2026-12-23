# Evals

Cases for measuring the coach's LLM calls (issue #81).

```sh
OPENROUTER_API_KEY=... python3 evals/run.py            # every case, 3 answers each; exits 1 if any is wrong
OPENROUTER_API_KEY=... python3 evals/run.py --runs 5 marked-group-meal
python3 -m unittest discover evals                     # the scoring itself, no key needed
```

It asks through the server's own client, so with the server's prompt, model and zero-retention routing. It doesn't compare with a saved baseline yet: to compare two prompts, run it on each.

`meal-estimates/<case>/` holds one meal: `case.json` and, unless it is words only, its photo. A case may use another case's photo (`"../<case>/photo.jpg"`).

| Field in `case.json` | Meaning |
|---|---|
| `photo`, `mime` | The photo's file name and type |
| `caption` | The user's words, exactly as sent |
| `marked` | `true` when the photo has the user's marks drawn on it, in the app's colour, width and opacity (`PhotoMarks` in the Android app) |
| `notes` | For a "Not right?" case: what the user said was wrong. The model then starts from `first_estimate` |
| `not_eaten` | With `notes`: the items the user took off with "Didn't eat" |
| `first_estimate` | What the model answered when the case was recorded. For reference and as the start for `notes`, never the right answer |
| `expected.item_count` | How many items the estimate should list |
| `expected.must_include` | Foods that must be named; `a\|b` means either name will do |
| `expected.must_not_include` | Words that must not appear in any item's name |
| `expected.kcal` | The known calories, or null when there is no trusted figure; then calories aren't scored. With `notes` that don't touch the portions, the total the meal should stay near |
| `expected.share` | `{"of", "fraction"}`: the answer must be about this fraction of what the same model says for the same photo with the words `of` (the whole dish), taking the median of the runs. Tests the share, not the calories |
| `credit` | Where an openly licensed photo came from, its licence and what was changed |
| `why` | What the case tests |

This repo is public. A real meal goes in here only when the person who logged it asks for it to be published, without its id or time. Other real meals stay local and untracked.
