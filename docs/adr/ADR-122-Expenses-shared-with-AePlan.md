# ADR-122: The month's expenses, shared with the ÆPlan app

## Status
**Accepted** (2026-12-25). Requested by the owner: ÆPlan is an ordinary Android app with no agent in it, and Aurora changes its data from outside, through ÆHub.

## Context
- ÆPlan keeps a month's budget, what is planned and what was spent on the phone. It must work with the computer off and with no network.
- The owner chose to keep the data on their own computer, not on an online service.
- ÆHub already has what a phone needs: a key per device (ADR-089), a versioned client API, and tools that pass through the Tool Gateway.

## Decision
- **ÆHub keeps a copy of the records**, in `planner_records`: categories, budgets, planned items, expenses and quick expenses, in whole cents. The phone keeps its own full copy.
- **One route, `POST /api/v1/planner/sync`.** The device sends what changed on it and the number of the last change it has seen; it gets what changed here since. The owner only, with a device key; the route is in the pinned client contract.
- **Of two changes to the same record, the later one stays.** A time in the future counts as now, so a phone with a wrong clock does not win against later changes. A deleted record stays without data, so a device that was away learns of it.
- **Nothing is lost when the two sides disagree.** The reply says how many records are here. A device that counts a different number, after a restored backup for example, sends and asks for everything again.
- **Seven tools for Aurora**, the `planner` skill: read a month, record an expense, add or pay a planned item, set the budget, correct, delete. They exist only once a device has sent its expenses, as the home tools do. Deleting is HIGH risk: by voice, or after reading outside content, it waits for the owner's yes.
- **No page in the Control Plane.** The app is the interface to this data. The tools' switches are in TOOLS, like the others.

## Consequences
- The phone sees Aurora's changes at its next exchange, not at once: when the app opens, comes back to the front, or changes something.
- ÆHub still listens on loopback only. The phone reaches it through the owner's own private network (guide, section 9).
- The sums are worked out twice, in `app/planner/ledger.py` and in the app's `lib/model.dart`. A change to one needs the other.
- The encrypted backup of ÆHub includes the expenses.
