# FinGuard AML knowledge base

Curated guidance used by the SAR copilot (retrieval-augmented drafting). Written for
this project in plain language; it summarises widely known AML concepts and does not
reproduce regulatory text. Each `##` section is one retrievable chunk; its id is the
slug in brackets.

## Fan-out typology [typology-fan-out]

Fan-out: one account sends funds to many different accounts within a short period,
often in similar amounts. Purpose: break a large sum into smaller transfers
(placement or layering) and spread it across mule accounts. Indicators: several
first-time counterparties for the sender in 24 to 72 hours, comparable amounts, the
same payment method (often ACH), and the sender receiving a large inflow shortly
before. Describe how many recipients were paid, over what period, and the total moved.

## Fan-in typology [typology-fan-in]

Fan-in: many accounts send funds to one collecting account in a short period. Purpose:
consolidate proceeds from multiple sources or mules before moving them on. Indicators:
the receiver gets payments from several new senders within 24 to 72 hours, often
followed by an outgoing transfer of a similar total. Describe the number of senders,
the period, the total collected and what happened to the funds afterwards.

## Cycle typology [typology-cycle]

Cycle: funds leave an account and return to it through a chain of intermediaries
(A to B to C ... back to A), each hop slightly reduced. Purpose: obscure the origin of
funds and create apparent business activity. Indicators: reciprocal or circular
transfers, decreasing amounts along the chain, short intervals between hops. A direct
reciprocal edge (the receiver previously paid the sender) is the simplest visible sign.

## Scatter-gather typology [typology-scatter-gather]

Scatter-gather: a source account spreads funds to several intermediaries (scatter),
which then all forward them to a single destination (gather). It combines fan-out and
fan-in and usually involves larger totals. Indicators: intermediaries that receive and
forward similar amounts within hours, pass-through behaviour, and a destination with
several new incoming counterparties.

## Gather-scatter typology [typology-gather-scatter]

Gather-scatter: several sources pay one hub account (gather), which then redistributes
the funds to many destinations (scatter). The hub shows high pass-through: money
received in the last 24 hours roughly equals money sent out. Indicators: an account
with many new incoming and outgoing counterparties in a short window, and balance
movements that net to near zero.

## Stack typology [typology-stack]

Stack (layered chains): funds move through successive layers of accounts, each layer
forwarding to the next, often in parallel chains. Purpose: add distance between the
origin and the final beneficiary. Indicators: accounts that receive and promptly
forward funds, little other activity, and chains of new counterparties.

## Bipartite typology [typology-bipartite]

Bipartite: a group of source accounts pays a group of destination accounts, with
many-to-many links and no payments inside each group. It often indicates coordinated
mule networks. Indicators: several accounts sharing the same set of new counterparties
in a short period.

## Random typology [typology-random]

Random laundering pattern: funds hop between accounts without a regular shape. These
transactions are the hardest to recognise at the single-payment level. Indicators are
behavioural: an amount far above the sender's usual payments, a new counterparty, an
unusual payment method or currency conversion, and activity after a long dormant period.

## Writing a suspicious activity report narrative [sar-narrative]

A SAR narrative must let an investigator understand the case without other documents.
Cover who (accounts and institutions involved), what (transactions, amounts,
currencies, payment methods), when (dates and times, period covered), where (banks,
cross-border or cross-currency aspects) and why the activity is suspicious (indicators
observed and the typology they suggest). Be factual and chronological. State only
what the data shows; mark hypotheses as such ("consistent with", "may indicate"). Do
not accuse a person of a crime. Do not name the alerting system's internal scores as
evidence; describe the underlying behaviour instead. End with the recommended action.

## Common red flags in payment data [red-flags]

Frequent red flags: payments to many first-time counterparties; rapid movement of funds
(received and sent out within hours); amounts much larger than the account's usual
pattern; reactivation of a dormant account; cross-currency conversion without an
obvious reason; round amounts; circular or reciprocal flows; use of payment methods
that are hard to trace; activity concentrated outside normal hours.

## Known benign patterns and false positives [false-positives]

Not every unusual payment is suspicious. Recurring weekly or monthly payments (payroll,
rent, subscriptions, supplier runs) can look like a dormant account waking up when the
observed history is shorter than the payment cycle. Large but regular payments between
long-standing counterparties, and self-transfers between an owner's own accounts
(reinvestment), are usually benign. When the facts match a benign pattern, the
narrative should say so and recommend closing the alert.

## Escalation and recommended actions [actions]

Possible outcomes: close the alert (activity explained), request more information
(customer outreach, documents), escalate to an investigator (enhanced due diligence on
the accounts involved), or file a SAR with the financial intelligence unit. A draft
produced by the copilot is never filed automatically: an analyst reviews, edits and
approves it, and the decision is recorded in the audit trail.
