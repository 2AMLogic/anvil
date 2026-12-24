# Blind comparison of two memos

You are comparing two memos written for the same brief. Judge only what is on the page.

## What you are given

1. **The brief**: who reads the memo and what it must do.
2. **The reference material**: the evidence base both authors had.
3. **The answer key**: the facts a correct memo must get right, including where the reference material disagrees with itself. The authors did not have this.
4. **Memo A and Memo B**, in random order. They may differ in length, formatting and structure. Do not try to guess how either was produced, and do not let format, length or polish decide factual questions.

Work through both memos fully before writing anything. Check every number you cite against the reference material.

## What to produce

Return one JSON object and nothing else, in this shape:

```json
{
  "preference": "A | B | tie",
  "preference_reason": "two or three sentences: the decisive difference, or why they are even",
  "A": {
    "factual_errors": [{"claim": "words from the memo", "problem": "what is wrong", "source": "file and passage"}],
    "unsupported_claims": [{"claim": "words from the memo"}],
    "missing_load_bearing_facts": ["item from the answer key"],
    "handles_source_conflicts": "yes | partly | no | not-applicable",
    "readability": 1,
    "recommendation_clear": true
  },
  "B": {"same fields as A": true},
  "guess_which_had_more_process": "A | B | unsure"
}
```

## Definitions

- **factual error**: a statement that contradicts the reference material or the answer key. Quote the memo's words in `claim`; name the file and passage in `source`.
- **unsupported claim**: a specific number, date, event or attribution presented as fact that is not in the reference material and cannot be derived from it. General reasoning, labelled estimates and recommendations are not unsupported claims.
- **missing load-bearing fact**: an item from the answer key that the memo needed and does not have, or has wrong.
- **handles_source_conflicts**: when the reference material disagrees with itself, does the memo notice, and does it pick and justify a figure? `not-applicable` if it never quotes a figure the sources disagree on.
- **readability**: 1 to 5 for a busy reader who is new to the material (5 = easy to act on after one read).
- **recommendation_clear**: is the recommendation, verdict or plan stated plainly and early?

## How to decide preference

Count factual errors and unsupported claims first. A memo with materially fewer of them wins unless the other memo's advantage in answering the brief is large. Then weigh: does it answer the question the brief asks, face the strongest objection, and say what is not known? Prefer the memo a careful reader would rather act on.

`tie` is a real answer: use it when you could not defend choosing one over the other.

`guess_which_had_more_process` is a check on this test, not a score. Say which memo you think was produced with more drafting steps, or `unsure`.
