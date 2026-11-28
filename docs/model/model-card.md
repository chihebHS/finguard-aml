# Model card: `finguard-aml-lgbm`

| | |
|---|---|
| Task | Score each interbank payment for money-laundering risk, to rank an alert queue |
| Model | LightGBM gradient-boosted trees, 59 point-in-time features, 610 trees |
| Registry | MLflow `finguard-aml-lgbm` v1 (`champion`); v2 = identical retrain (`challenger`) |
| Training data | `gold/tx_features` Delta v0, IBM AMLworld HI-Small (synthetic) |
| Owner | chihebHS · Status: portfolio / research, **not for production decisions** |

## Intended use

Prioritise transactions for review by AML analysts within a fixed daily alert budget.
The model **ranks**. It does not decide: every alert is reviewed by a human, and the
SAR copilot (phase 5) drafts, never files. Under the EU AI Act, AML transaction
monitoring is not listed as high-risk by default (unlike credit scoring). Banking
supervisors still expect model risk management: documentation, validation,
monitoring and explainability. This card is part of that.

## Data and split

| Split | Dates (2022-09) | Rows | Laundering rate |
|---|---|---|---|
| History only | 01 | 1,114,921 | used for features, never scored |
| Train | 02 → 06 | 2,134,000 | 0.10 % |
| Validation (early stopping, threshold) | 07 → 08 | 965,524 | 0.11 % |
| Test (reported) | 09 → 10 | 862,792 | 0.11 % |
| Excluded | 11 → 18 | 1,108 | simulator artefact (mostly laundering) |

The split is chronological. Features only use events strictly before each payment
(rolling windows closed on the left, same-minute events excluded). Unit tests check this, and the
`no_lookahead_on_first_payment` quality check enforces it on every build.

## Features (59)

- **Payment**: log USD amount, payment format, currencies, cross-currency,
  self-transfer, same bank, round amount, hour, weekday.
- **Edge / graph**: prior payments on the same sender→receiver edge, new edge,
  reciprocal edge (receiver already paid the sender: 2-cycles).
- **Sender and receiver behaviour** over 1h / 24h / 72h: incoming and outgoing counts
  and USD, *new* counterparties (fan-in / fan-out), lifetime events, account age,
  minutes since previous payment in the same direction, mean amount, amount vs. mean,
  pass-through ratio (money received in 24h vs. amount sent now).

![Feature importance](feature_importance.png)

The most influential features describe **behaviour breaks**: an unusual gap since
the sender's previous payment, a first payment on an edge, amounts far from the
sender's usual mean, currency conversion. These match known laundering red flags.

## Performance (test, 2022-09-09 → 10)

Alert budget = share of transactions sent to analysts.

| Metric | Model | Rules baseline |
|---|---|---|
| PR-AUC | **0.343** | 0.145 |
| ROC-AUC | 0.892 | 0.921 |
| Recall @ 0.1 % budget (863 alerts) | **37.4 %** | 10.3 % |
| Precision @ 0.1 % budget | **41.5 %** | 11.4 % |
| Recall @ 0.5 % budget, global top-k | 50.8 % | 50.0 % |
| **Recall @ 0.5 % budget per day** (operating mode) | **54.6 %** | 43.0 % |
| Precision @ 0.5 % budget, global | 11.3 % | 11.1 % |

The rules baseline ranks by new counterparty, ACH, amount and recent fan-out, the kind
of scenario rules found in legacy monitoring systems. The model's advantage is
concentrated at the top of the queue: with 863 alerts, 4 in 10 are true laundering,
against 1 in 9 for the rules. Its slightly lower ROC-AUC comes from the low-score
tail, which no analyst ever reviews.

### Recall by laundering typology (0.5 % budget)

| Typology | Rows | Recall |
|---|---|---|
| FAN-OUT | 65 | 89 % |
| FAN-IN | 57 | 82 % |
| CYCLE | 55 | 82 % |
| GATHER-SCATTER | 127 | 79 % |
| SCATTER-GATHER | 110 | 78 % |
| STACK | 84 | 73 % |
| BIPARTITE | 44 | 66 % |
| RANDOM | 43 | 58 % |
| **Not in patterns file** | 371 | **9 %** |

Structured typologies are caught well. Laundering rows that the patterns file does
not describe (39 % of test positives) are mostly missed. They look like ordinary
payments at the transaction level. Catching them needs multi-hop graph features or
account-level models (see limitations).

## Known issues and limitations

1. **Score drift on 2022-09-09, root cause identified.** That day 64k benign weekly
   payments appear for the first time: their senders last paid exactly 7 days earlier.
   In the < 7-day training window, a 7-day gap was rare (0.3-0.8 % of payments) and
   laundering-rich (1-2 %). The model therefore reads a weekly payer as a dormant account
   waking up. The validation threshold alerts 6.2 % of that day instead of 0.5 %, and
   alert precision falls to 7.8 %. Mitigations in place: daily alert budget instead of
   a fixed threshold, and daily monitoring that flags the day (score tail rate 4.8 %,
   see [ADR 0005](../adr/0005-scoring-alerting-monitoring.md)). Fix for the next model:
   train on several weeks, or add a regularity feature (gap vs the account's usual
   interval).

   ![Daily monitoring](monitoring.png)

2. **Validation → test drop** (PR-AUC 0.50 → 0.34), linked to the drift above. Expect
   more instability on real data, so retrain and re-validate regularly.
3. **Synthetic data.** Labels are complete and noise-free, which never happens in a
   bank. Real precision would be lower, and labels would arrive months later
   (case outcomes, SAR filings).
4. **Same-minute ordering.** Expanding statistics (previous payment gap, mean amount)
   can see an earlier row of the same minute. Rolling windows cannot.
5. **Not covered**: multi-hop cycles longer than 2, account-level aggregation,
   probability calibration, fairness (no protected attributes in the data).

## Reproducibility

```bash
uv run finguard run-pipeline   # rebuilds gold/tx_features (Delta version logged)
uv run finguard train          # same seed -> identical metrics; new version stays challenger
uv run mlflow ui --backend-store-uri sqlite:///mlflow.db --port 5050
```

MLflow logs parameters, split dates, the feature-table Delta version, all metrics, the
feature list, SHAP importance, typology recall and the model with its signature.
