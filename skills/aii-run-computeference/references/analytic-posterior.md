# Compute an analytic posterior

In the same environment, run the documented pure Python API with a synthetic series.

```python
from active_computeference.inference import infer

result = infer("beta_bernoulli", {"alpha": 2, "beta": 3}, [1, 0, 1])
print(result["posterior"]["mean"])
```

Explain the expected result independently. Two successes and one failure update the prior `Beta(2, 3)` to `Beta(4, 4)`, with mean `0.5`. Retain the input, actual posterior value, release identity and any validation diagnostics.

The catalogue evidence record `computeference-public-quickstart` records the source-checkout model binding and analytic results separately from the released-wheel installation procedure.

## Separate one analytic check from an applied action

For the prior Beta(2, 3), compare observation sequences `[1, 0, 1]` and `[0, 1, 1]` using the analytic update. Both should produce Beta(4, 4). A proposed control policy still needs its own execution record. Report the analytic values, plan digest, and action status independently.
