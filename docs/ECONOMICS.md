# Economics on one page

Full version, sources and method: `docs/commercial/PROFITABILITY.md`. ESTIMATE, not a forecast for any person.

<!-- table:stamp -->
Inputs `3a3d3749e110`, seed 7, 2,000 trials, 360 days. Cells are p10 / p50 / p90.
<!-- /table -->

**A clip costs cents to make and dollars to check.** Electricity is about 1 cent. Twelve minutes of a person's attention is about $4.40 at $22 an hour. The middle campaign result pays 10 cents a clip.

<!-- table:economics -->
| Day 1 to 180 | Campaigns, 10 clips a day | Retainer service | Original Shorts, 1 a day |
|---|---|---|---|
| Received per clip | $0.00 / $0.10 / $2.39 | $8.77 / $13.19 / $17.18 | $0.00 / $0.00 / $0.00 |
| Cash cost per clip | $0.24 / $0.34 / $0.46 | $1.38 / $3.48 / $13.29 | $2.11 / $2.96 / $4.00 |
| Full cost per clip, time included | $4.05 / $6.68 / $10.74 | $21.10 / $44.60 / $135.86 | $9.53 / $12.24 / $16.32 |
| Received per 1,000 qualified views | $0.00 / $0.32 / $0.63 | n/a | $0.00 / $0.00 / $0.00 |
| Received per GPU hour | $0.00 / $0.90 / $43.41 | $20.82 / $136.02 / $735.70 | $0.00 / $0.00 / $0.00 |
| Received per human hour | $0.00 / $0.41 / $10.63 | $0.00 / $7.82 / $18.15 | $0.00 / $0.00 / $0.00 |
| Received by day 180 | $0 / $172 / $4,310 | $0 / $1,544 / $4,642 | $0 / $0 / $0 |
| First money, day | 50 / 80 / never (83%) | 60 / 90 / 260 (94%) | never / never / never (0%) |
| Cash break-even, day | 60 / never / never (39%) | 70 / 120 / 330 (91%) | never / never / never (0%) |
<!-- /table -->

The service column assumes the offer sells at 0.2 to 1.5 new clients a month. Nobody has shown that yet.

## What follows

- Making clips faster or cheaper changes nothing. Checking them faster does.
- Keep volume at 5 clips a day or fewer. More volume adds hours, not money.
- Paid campaigns are worth a small, capped test, not a plan.
- A retainer pays for finished, checked work, so it is the only stream where quality turns directly into price.
- YouTube ad income on Shorts is $0 until 20M views in 90 days, and stops again below 10M.

## Three measurements that would change the answer

| # | Measure | How | It changes the answer if |
|---|---|---|---|
| 1 | Average views per post on a new account | 30 or more posts, read after 30 days | The average is above 15,000. That is where campaigns begin to pay for the time at 5 clips a day; about 1,000 covers cash costs |
| 2 | Human minutes per finished clip, everything included | Time every clip in the first 50 | The median is 10 or less: five clients then cover the time they take. At 15 they do not. Above 25, stop |
| 3 | Paying clients per 60 to 100 tailored offers | Count signed, paid trials | Two or more clients in 60 days. None after 100 offers ends the service idea |

These three replace guesses. Everything else in the model moves the result far less.

The figures come from `python -m clipfactory.finance.profitability`. Replace a range in `data/financial_assumptions.json` with a measured one and run it again.
