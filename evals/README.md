# Evals

Cases for measuring the coach's LLM calls (issue #81).

```sh
python3 evals/run.py --set-key               # once: the evals' own OpenRouter key, typed hidden
python3 evals/run.py                         # every case, 3 answers each, from main's version and this checkout's
python3 evals/run.py --runs 5 bottom-item    # only this case
python3 evals/run.py --alone                 # only this checkout's version
./python.sh -m unittest discover evals       # the scoring itself, no key needed
```

`python.sh` has the PyYAML it needs; `run.py` switches to it by itself. It asks through the server's own client, so with the server's prompt, model and zero-retention routing.

**Both versions are asked in the same run, and no old scores are kept.** Answers vary from run to run and a provider can change a model, so an old score may differ for reasons that have nothing to do with the change.

**A meal the two versions seem to differ on is asked 3 times as often again** before it is reported. The same code got a case right 1 time in 3 and then 3 in 3, so a meal counts as better or worse only if chance alone would give such a difference less than 1 time in 20. Other differences are listed apart. With 40 meals, still expect one or two false ones now and then: ask those again with `--runs 20 CASE`.

**`checks.yaml` says what a failed check does:** `block` stops the change if a single answer fails it, `warn` only reports it, `off` ignores it. A run uses the file as it is on `main`, so a change can't loosen a check to get itself through.

**Calories may be 10% under to 40% over.** Estimates run high on purpose, so there is more room above. More meals under than on `main` is reported as worse, even if the average improves.

**The key is limited to $10 a month,** and any other key is refused, so evals can't use up the server's money. It is in `~/.config/coach/evals-key`. The factory can't run the evals.

**Before a PR that changes `server/coach/openrouter.py`,** commit, run every case, open the PR, then put the comparison on it with `.claude/hooks/eval-check.py comment PR`. That hook keeps a Claude session from opening such a PR without a run in which nothing blocked, and from merging it without the comparison.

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
| `expected.dish` | `{"right", "general", "wrong"}`, for a dish that is easily mistaken: its name, names that are true but general, and the dishes it is mistaken for. A wrong name counts more than a general one. `right` is null when nobody could tell from the photo: then the general name is the right answer |
| `expected.kcal` | The known calories, or null when there is no trusted figure; then calories aren't scored. With `notes` that don't touch the portions, the total the meal should stay near |
| `expected.share` | `{"of", "fraction"}`: the answer must be about this fraction of what the same model says for the same photo with the words `of` (the whole dish), taking the median of the runs. Tests the share, not the calories |
| `source` | Where `expected.kcal` comes from: the page, its words, the portion and any arithmetic. Published figures only, never a model's estimate |
| `credit` | Where an openly licensed photo came from, its licence and what was changed |
| `why` | What the case tests |

This repo is public. A real meal goes in here only when the person who logged it asks for it to be published, without its id or time. Other real meals stay local and untracked.
