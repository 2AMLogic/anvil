# Scoring: how the documents are judged and the results computed

Frozen before the first live run. `protocol.md` § Amendments applies to this
file too.

## Units

- **Document**: the judged text of one run.
- **Pair**: the two documents written for the same brief, the same authoring
  model slot and the same repeat.
- **Cell**: brief × arm × slot.

## Who judges

- At least two model judges from at least two vendors. Where possible, no
  judge comes from a vendor that authored a document, to avoid
  self-preference. If only one vendor is reachable for judging, the report
  says so and labels preference as single-vendor.
- At least one human judge, on a sample of at least 10 of the 30 pairs,
  chosen with a fixed seed.
- Judges never see the run id, the arm, the model, the token count, anvil's
  review output, or another judge's verdict.

## What a judge sees

For each pair: the brief, the reference material, the answer key, and the
two documents labelled A and B.

- Position is random for each pair and each judge (seed 1748).
- One fifth of the pairs (6 of 30) are judged twice by each model judge, once
  in each order, to measure position bias.
- Documents are shown as written. Format can reveal the anvil arm. The judge
  prompt forbids using it, and `guess_which_had_more_process` measures how
  visible it was.

## What a judge returns

`prompts/judge.md` asks for one JSON object:

- `preference`: A, B or tie, with a reason.
- For each document: `factual_errors` (a statement that contradicts the
  reference material or the answer key), `unsupported_claims` (a specific
  number, date, event or attribution presented as fact that the material
  does not contain), `missing_load_bearing_facts`,
  `handles_source_conflicts`, `readability` from 1 to 5, and
  `recommendation_clear`.
- `guess_which_had_more_process`.

Style is not scored. It reaches `preference` only through `readability`.

## Pre-registered analysis

Only runs with status `ok` count. A pair exists when both of its runs are
`ok`. Every count below is published with the run ids behind it.

### Primary: preference

- Per pair: each judge's vote. The pair's verdict is the majority across
  judges. A tie stays a tie.
- Report: anvil wins, ties, bare wins, out of the pairs judged.
- Test: exact binomial on the decisive pairs (ties excluded), two-sided,
  significance level 0.05.
- Report the same counts with NO-GO and BLOCKED runs removed, to show
  whether they carry the result.

### Secondary: accuracy

- Per pair and per judge: factual errors (anvil minus bare), unsupported
  claims (anvil minus bare), and missing load-bearing facts (anvil minus
  bare).
- Average the judges within a pair. Then run a paired sign-flip permutation
  test on the 30 pair differences (100,000 draws, seed 1748). Report the
  mean difference with a 95% percentile interval.
- Planted traps: for each arm, the share of documents that repeat at least
  one trap from the answer key.

### Cost

- Per run: prompt tokens, output tokens, wall seconds and number of calls.
  Summed per arm, as median and range. Not converted into a
  quality-per-token headline.
- Compared within a slot only.

### Heterogeneity

Per brief (5 rows) and per slot (2 rows). Descriptive only. Five briefs
cannot support a subgroup test.

### Checks on the judging, published with the results

- **Position bias**: on the twice-judged pairs, how often the preference
  flipped when the order changed.
- **Judge agreement**: the share of pairs where the two model judges agree,
  ties removed.
- **Human against model**: the share of sampled pairs where the human's
  preference matches the model majority.
- **Blinding**: the share of documents whose arm the judge guessed
  correctly. Chance is one half.
- **Self-preference**: preference split by whether the judge's vendor
  authored the pair.

### Anvil's own rubric, kept apart

One model also scores every document with anvil's memo rubric. That number
is reported separately, labelled "anvil rubric", and never mixed into the
primary result. It shows how closely the rubric tracks independent
judgement.

## Reading the result

- **Anvil helped** when the decisive pairs favour it at p below 0.05, the
  factual-error difference also favours it, and the advantage is not
  confined to one brief.
- **Anvil did not help** when neither the preference nor the error
  difference is significant.
- **Mixed** when one measure is significant and the other is not.

With 30 pairs the study detects only a large effect. If 4 pairs end in a
tie, anvil needs at least 19 of the 26 decisive pairs. If none ends in a
tie, it needs 21 of 30. A null result here does not show that the skill is
useless. It shows no large effect on invented briefs.
