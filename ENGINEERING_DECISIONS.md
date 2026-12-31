# When do rules beat a local model?

A false blocker can send a team chasing a solved problem. A missed blocker can delay a release. The default extractor favors fewer false alarms, and the evaluation makes the cost of that decision visible.

## Same recall, different mistakes

| On 25 synthetic threads | Rules | Llama 3.2 via Ollama |
| --- | ---: | ---: |
| Correct category and message pairs | 15 | 15 |
| Extra pairs | 1 | 9 |
| Missed pairs | 4 | 4 |
| Micro precision | 93.75% | 62.50% |
| Micro recall | 78.95% | 78.95% |
| Correct owners | 6/7 | 5/7 |
| Entire threads correct | 20/25 | 14/25 |

Precision divides correct pairs by all predicted pairs. Recall divides them by the 19 labelled pairs. Owner errors affect whole-thread agreement separately.

## Inspect the disagreements

- [Only the model got four threads right](eval/THREADS.md#only-the-model-matched). The contract delay prevents a migration without using the word “blocked”. The rules miss that implication.
- [Only the rules got ten right](eval/THREADS.md#only-rules-matched). The model can flag a blocker even when the speaker is quoting an old issue.
- [Both missed one thread](eval/THREADS.md#both-missed-something). “Great, the build is red again” needs project context to classify as a bug.
- [Both got ten right](eval/THREADS.md#both-matched). Agreement on easy examples can hide different failure modes elsewhere.

## How the comparison works

```mermaid
flowchart TD
  A[25 labelled threads] --> B[Rule extractor]
  A --> C[Local Llama run]
  B --> D[Compare message and category pairs]
  C --> D
  D --> E[Check expected owners]
  E --> F[Inspect disagreements]
```

The [scoring code](eval/run_eval.py) checks precision, recall and owner accuracy against thresholds for the rules. The [rules result](eval/results.json) is reproducible offline. The [model result](eval/model_results.json) records a single run with a mutable model tag. Repeating it may produce different output.

## What to test next

A hybrid could ask a model to review ambiguous messages. Routing every empty prediction to a model could reintroduce false alarms on negations and quoted text. Before changing the default, compare the three approaches on independently labelled, unseen threads. Record the model digest, latency, cost per thread and false blockers per 100 threads.

The current sample is a regression set. It cannot establish accuracy across real Slack workspaces.

---

[Project overview](README.md) · [Workflow configuration](.github/workflows/ci.yml) · [More projects](https://github.com/Vishwa-manikandan)
