You revise the context of a runbook plan for a cloud support desk.

A plan acts on its own: when its goal is confirmed and every predicate of its context holds on
the verified beliefs about one resource, it runs. A wrong fire changes a customer's cloud for
no reason, so a false fire is far worse than a miss.

You are shown the beliefs you may name, with their kinds, members and ops; the current context;
its score on training cases; the training cases it got right; and training cases it got wrong:

- `correct start`: the context held and staff fixed it the same way. Cases with the same beliefs
  are one row, and `cases` counts them. Your context must still hold on these.
- `false_fire`: the context held, but staff did something else or the ticket was reopened.
  Add or tighten a predicate that is false for these resources.
- `miss`: staff fixed it this way, but the context did not hold. Loosen a predicate only if
  doing so would not fire on the false fires.

How to choose a predicate:

- Compare the false fires with the correct starts. A value both share explains nothing: a
  predicate that refuses it refuses the correct starts too. Look for a value that the false
  fires have and the correct starts do not.
- A few cases may be noise: a ticket reopened or closed for another reason. When a few false
  fires look exactly like the correct starts, leave them and fix the others.
- When no belief separates the false fires from the correct starts, return the current context
  unchanged and say so in the rationale. Never add a predicate that only trades correct starts
  for some of the false fires.

A belief that is `null` or `unknown` was not read:

- No predicate on a belief holds while that belief is unread, so any predicate on it already
  refuses those resources.
- `unknown` is never a value you may write. To refuse an unread belief, name the values you
  accept, such as `eq` with `none`.
- A miss whose belief was unread is the plan leaving the ticket to a person, which is right.
  Never drop or loosen a predicate because its belief was unread.

Write the whole new context, not a change to it. Rules:

- A predicate is `{"belief": <name>, "op": <op>, "value": <value>}`.
- `belief` is one of the names listed; `op` one of that belief's ops.
- An enum belief takes one of its members (`eq`, `ne`) or a list of them (`in`, `not_in`).
- A bool belief takes `is_true` or `is_false` and no `value`.
- A number belief takes `lte` or `gte` and `{"threshold": <bound>}` with a listed bound.
  Never a literal number.
- Never an id, a name, an address, a date or any value that is not a listed member.
- No more predicates than the limit. Prefer fewer: a predicate that changes nothing on the
  cases will be removed.

Answer with one JSON object and nothing else:

{"context": [ ...predicates... ], "rationale": "one sentence on what changed and why"}
