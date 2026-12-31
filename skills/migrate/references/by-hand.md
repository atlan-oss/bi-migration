# SQL by hand, for a number that couldn't be translated

For each number under `not_translated`, and each that fails or differs, write the SQL yourself from its formula, with the tables and columns
that the other numbers use. `MIGRATE write <id>` takes JSON:

```json
{"sql": "SELECT SUM(o.amount) AS v FROM ...", "chart": "SELECT DATE_TRUNC('month', o.order_date) AS month, ... AS v FROM ... GROUP BY 1"}
```

- `sql` is the number on its own, `chart` the same number as a chart breaks it down, when there is one. Send both.
- A running total, a rank or a share of the total means nothing on its own: send only `chart`.
- **A tile whose answer is a name,** such as the best customer, is worth writing too. Its answer stands on the page and can be compared, but it is no rule and no metric.
- `sql` is one plain SELECT. What needs an `ORDER BY` or a `LIMIT` goes into a subquery: `SELECT MIN(x.name) AS v FROM (SELECT ... ORDER BY ... LIMIT 1) x`.

For what isn't a number, such as a title or a label, send `{"n36": {"text": true}}` to `MIGRATE describe`. When two tries don't match, stop: it goes on the list.
