# support-logs: Observatory's golden example

A tiny support tool. A support engineer asks which deployment is running in
production, and the app asks a model to find the deployment ID in recent log
records (`app/lookup.py`). The model must answer `{"deployment_id": ...}`, or
`null` when no single record answers the question.

The hard part is the logs: staging deployments often have IDs that differ from
production by one character, and they appear more recently.

`.observatory/` holds what Observatory works from:

- `workloads.yaml`: the one workload, `deployment-lookup`
- `cases/deployment-lookup.yaml`: confirmed cases, split by service into dev and holdout
- `deployments.yaml`: the incumbent and two candidates, all offline (scripted), so the
  example runs without keys or cost
