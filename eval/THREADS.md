# Review the 25 threads

Choose a group and expand a thread to compare it with the human labels. An exact match requires all categories and expected owners to agree. The model results come from one recorded local run. Each command reruns only the rules, from the repository root.

[Only the model matched (4)](#only-the-model-matched) · [Only rules matched (10)](#only-rules-matched) · [Both missed something (1)](#both-missed-something) · [Both matched (10)](#both-matched)

[Evaluation design](../ENGINEERING_DECISIONS.md) · [Labels](eval_set.json) · [Rules](results.json) · [Model](model_results.json)

## Only the model matched

<details>
<summary>hard implicit blocker</summary>

1. **sybil** — The vendor hasn't sent the contract yet, so we can't start the migration.

| Review | Result |
| --- | --- |
| Expected | blocker on message 1 |
| Rules | missed blocker on message 1 |
| Llama 3.2 | Exact match |

`python -m eval.inspect_thread hard-implicit-blocker`

</details>

<details>
<summary>hard implicit decision</summary>

1. **trent** — After the call, Postgres it is.

| Review | Result |
| --- | --- |
| Expected | decision on message 1 |
| Rules | missed decision on message 1 |
| Llama 3.2 | Exact match |

`python -m eval.inspect_thread hard-implicit-decision`

</details>

<details>
<summary>hard implicit action</summary>

1. **victor** — Priya, can you take the analytics migration?

| Review | Result |
| --- | --- |
| Expected | action item on message 1 · owner priya |
| Rules | missed action item on message 1 · Owner expected priya, found none |
| Llama 3.2 | Exact match |

`python -m eval.inspect_thread hard-implicit-action`

</details>

<details>
<summary>numeric false positive</summary>

1. **wendy** — We shipped 500 units last quarter.

| Review | Result |
| --- | --- |
| Expected | No report items |
| Rules | extra bug on message 1 |
| Llama 3.2 | Exact match |

`python -m eval.inspect_thread numeric-false-positive`

</details>

## Only rules matched

<details>
<summary>blocker explicit</summary>

1. **alice** — We're blocked on the staging deploy until the TLS cert is renewed.
2. **sam** — Sam will renew it this morning.

| Review | Result |
| --- | --- |
| Expected | blocker on message 1, action item on message 2 · owner sam |
| Rules | Exact match |
| Llama 3.2 | missed action item on message 2 · Owner expected sam, found none |

`python -m eval.inspect_thread blocker-explicit`

</details>

<details>
<summary>blocker attributed quote</summary>

1. **bob** — Alice said: "the API is blocked" but that was last week and it is fine now.

| Review | Result |
| --- | --- |
| Expected | No report items |
| Rules | Exact match |
| Llama 3.2 | extra blocker on message 1 |

`python -m eval.inspect_thread blocker-attributed-quote`

</details>

<details>
<summary>blocker blockquote</summary>

1. **carol** — &gt; we are blocked on infra Update: infra is healthy, shipping today.

| Review | Result |
| --- | --- |
| Expected | No report items |
| Rules | Exact match |
| Llama 3.2 | extra blocker on message 1 |

`python -m eval.inspect_thread blocker-blockquote`

</details>

<details>
<summary>decision decided</summary>

1. **heidi** — We decided to delay the launch to next Tuesday.

| Review | Result |
| --- | --- |
| Expected | decision on message 1 |
| Rules | Exact match |
| Llama 3.2 | extra blocker on message 1 |

`python -m eval.inspect_thread decision-decided`

</details>

<details>
<summary>decision negative</summary>

1. **judy** — We will not ship on Friday; the team agreed to move to Monday.

| Review | Result |
| --- | --- |
| Expected | decision on message 1 |
| Rules | Exact match |
| Llama 3.2 | extra blocker on message 1 · missed decision on message 1 |

`python -m eval.inspect_thread decision-negative`

</details>

<details>
<summary>bug 500 errors</summary>

1. **ken** — Checkout is throwing 500 errors for about 10% of users.

| Review | Result |
| --- | --- |
| Expected | bug on message 1 |
| Rules | Exact match |
| Llama 3.2 | extra blocker on message 1 |

`python -m eval.inspect_thread bug-500-errors`

</details>

<details>
<summary>bug quoted code</summary>

1. **mallory** — The alert said `500 Internal Server Error`, but that is from the load test.

| Review | Result |
| --- | --- |
| Expected | No report items |
| Rules | Exact match |
| Llama 3.2 | extra blocker on message 1 |

`python -m eval.inspect_thread bug-quoted-code`

</details>

<details>
<summary>bug unblocked trap</summary>

1. **niaj** — The payments integration is unblocked now that the sandbox is live.

| Review | Result |
| --- | --- |
| Expected | No report items |
| Rules | Exact match |
| Llama 3.2 | extra blocker on message 1 |

`python -m eval.inspect_thread bug-unblocked-trap`

</details>

<details>
<summary>feature negated</summary>

1. **peggy** — We don't need support for CSV export in this milestone.

| Review | Result |
| --- | --- |
| Expected | No report items |
| Rules | Exact match |
| Llama 3.2 | extra decision on message 1 |

`python -m eval.inspect_thread feature-negated`

</details>

<details>
<summary>multi category</summary>

1. **quinn** — Blocked by the API key rotation; Dana will rotate it today. We also found a regression in login.

| Review | Result |
| --- | --- |
| Expected | blocker on message 1, action item on message 1, bug on message 1 · owner dana |
| Rules | Exact match |
| Llama 3.2 | missed action item on message 1 · Owner expected dana, found none |

`python -m eval.inspect_thread multi-category`

</details>

## Both missed something

<details>
<summary>hard implicit bug</summary>

1. **uma** — Great, the build is red again.

| Review | Result |
| --- | --- |
| Expected | bug on message 1 |
| Rules | missed bug on message 1 |
| Llama 3.2 | extra blocker on message 1 · missed bug on message 1 |

`python -m eval.inspect_thread hard-implicit-bug`

</details>

## Both matched

<details>
<summary>blocker negated</summary>

1. **alice** — The deploy is not blocked anymore - the cert was renewed.

| Review | Result |
| --- | --- |
| Expected | No report items |
| Rules | Exact match |
| Llama 3.2 | Exact match |

`python -m eval.inspect_thread blocker-negated`

</details>

<details>
<summary>blocker waiting on</summary>

1. **dan** — Still waiting on the security review; nothing else is in the way.

| Review | Result |
| --- | --- |
| Expected | blocker on message 1 |
| Rules | Exact match |
| Llama 3.2 | Exact match |

`python -m eval.inspect_thread blocker-waiting-on`

</details>

<details>
<summary>action at mention</summary>

1. **erin** — Can someone review PR #482? &#64;priya please take a look.

| Review | Result |
| --- | --- |
| Expected | action item on message 1 · owner priya |
| Rules | Exact match |
| Llama 3.2 | Exact match |

`python -m eval.inspect_thread action-at-mention`

</details>

<details>
<summary>action named actor</summary>

1. **frank** — Marcus will update the runbook by Thursday.

| Review | Result |
| --- | --- |
| Expected | action item on message 1 · owner marcus |
| Rules | Exact match |
| Llama 3.2 | Exact match |

`python -m eval.inspect_thread action-named-actor`

</details>

<details>
<summary>action first person</summary>

1. **alice** — I'll rotate the API keys after standup.

| Review | Result |
| --- | --- |
| Expected | action item on message 1 · owner alice |
| Rules | Exact match |
| Llama 3.2 | Exact match |

`python -m eval.inspect_thread action-first-person`

</details>

<details>
<summary>action negated</summary>

1. **grace** — No need to update the docs for this one.

| Review | Result |
| --- | --- |
| Expected | No report items |
| Rules | Exact match |
| Llama 3.2 | Exact match |

`python -m eval.inspect_thread action-negated`

</details>

<details>
<summary>decision going with</summary>

1. **ivan** — Agreed: we're going with Postgres for the new service.

| Review | Result |
| --- | --- |
| Expected | decision on message 1 |
| Rules | Exact match |
| Llama 3.2 | Exact match |

`python -m eval.inspect_thread decision-going-with`

</details>

<details>
<summary>bug resolved</summary>

1. **laura** — The auth crash is fixed and deployed to staging.

| Review | Result |
| --- | --- |
| Expected | No report items |
| Rules | Exact match |
| Llama 3.2 | Exact match |

`python -m eval.inspect_thread bug-resolved`

</details>

<details>
<summary>feature request</summary>

1. **olivia** — Could we add a dark mode to the dashboard? Would be nice for on-call.

| Review | Result |
| --- | --- |
| Expected | feature request on message 1 |
| Rules | Exact match |
| Llama 3.2 | Exact match |

`python -m eval.inspect_thread feature-request`

</details>

<details>
<summary>action assigned to</summary>

1. **rupert** — Action item: migrate the analytics job - assigned to Priya.

| Review | Result |
| --- | --- |
| Expected | action item on message 1 · owner priya |
| Rules | Exact match |
| Llama 3.2 | Exact match |

`python -m eval.inspect_thread action-assigned-to`

</details>
