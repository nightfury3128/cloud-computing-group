# Member B — Data Preparation

**Goal:** turn the three raw files into one clean, consistent dataset that the whole team
(database, web application, dashboard and models) uses, filtered to the period the assignment
requires.

Code: `analysis/clean.py`. Output: `data/clean/`.

## 1. Source data

| File | Rows | Contents |
|---|---|---|
| `400_households.csv` | 400 | Demographics and loyalty flag per household |
| `400_products.csv` | 67,284 | Department, commodity, brand type, natural/organic flag |
| `400_transactions.csv` | 922,008 | One line per product per basket, August 2018 – 15 August 2020 |

The raw files had four formatting problems: column names and values were padded with spaces,
missing values were written as the text `"null"`, IDs were zero-padded text (`0010`), and
purchase dates were text (`17-AUG-18`).

## 2. Cleaning steps

1. **Trimmed whitespace** from all column names and values.
2. **Converted `"null"` to real missing values**, so they are counted and excluded correctly
   and load into SQL as `NULL`.
3. **Converted types:** IDs to integers, spend and units to numbers, and `PURCHASE_` to a
   `DATE` column. The original `PURCHASE_` column is kept.
4. **Filtered to the assignment's period:** the last seven days of August, September, October,
   November and December (day ≥ days in month − 6). This keeps **84,609 of 922,008**
   transaction lines from **347 households**. Only 2018 and 2019 remain, because the raw data
   ends on 15 August 2020, before that year's August window.
5. **Joined** transactions with products and households and sorted them by HSHD_NUM →
   BASKET_NUM → DATE → PRODUCT_NUM → DEPARTMENT → COMMODITY, as Requirement 3 specifies.

No rows were removed for quality reasons and no values were filled in. The cleaning only fixes
formats and applies the required time filter, so every analysis starts from the same data.

## 3. Quality checks

All of the following passed on the filtered data:

- No duplicate rows, and no product appears twice in the same basket
- Every basket belongs to exactly one household
- Every product and household in the transactions exists in the product and household files
- The parsed `DATE` always agrees with the `YEAR` column
- Category values are consistent: the 42 commodities have no spelling, case or spacing variants

## 4. Zero and negative lines

The data has no field that records why a line has zero or negative values:

| Condition | Lines |
|---|---|
| SPEND < 0 | 71 |
| SPEND = 0 | 304 (294 of them with UNITS = 1) |
| UNITS < 0 | 42 |
| UNITS = 0 | 9 |

We first labelled every line with SPEND ≤ 0 or UNITS ≤ 0 as a return, but 81% of those lines
have zero spend and positive units, which does not match a return. Because the data cannot
separate returns, refunds and other cases, we **kept these lines unchanged and did not label
them**. Spending totals include them as recorded. Visit counts in the churn analysis use only
lines with positive spend.

## 5. Missing demographics

| Column | Missing (of 400) |
|---|---|
| AGE_RANGE | 61 |
| MARITAL | 67 |
| INCOME_RANGE | 55 |
| HOMEOWNER | 70 |
| HSHD_COMPOSITION | 55 |
| HH_SIZE | 68 |
| CHILDREN | 228 |

55 households (14%) have no demographics at all; analyses show them as "Unknown" rather than
dropping them. Missing values were not filled in. 160 of the 228 missing `CHILDREN` values belong
to households whose composition has no children (for example "2 Adults"), so dropping missing
`CHILDREN` would remove most childless households. To compare households with and without
children, we group by whether `HSHD_COMPOSITION` contains "Kids".

## 6. Sharing the data

The cleaned data is shared in the repository as four files: households, products and
transactions (with `DATE`), plus the joined table for analysis. Member A loaded the three
separate tables into Azure SQL; we verified the database against the files (400 households,
67,284 products, 84,609 transactions, and 137 rows for household 10). The database keeps the
tables separate, rather than the joined file, so that CSV files uploaded through the web
application (Requirement 5) are joined in the query and appear in searches.

# Member B — Customer Churn Analysis (Requirement 8)

**Question:** which customers may be at risk of disengaging, and how can the retailer keep them?

Code: `analysis/churn.py` (scores), `analysis/churn_thresholds.py` (threshold testing),
`analysis/churn_profile.py` (profiling) and `analysis/churn_categories.py` (category changes
per household). Charts: `analysis/figures/`.

## 1. Data and definition

The assignment limits the analysis to the last seven days of August to December, so the data
contains ten one-week windows: five in 2018 and five in 2019. 347 of the 400 households
shopped in at least one window. The other 53 have no transactions in the windows and are
not scored.

A household counts as **active** in a window if it bought at least one item with positive
spend. Because the windows are months apart, churn cannot be defined as "no purchase for
90 days". Instead, disengagement is measured across the windows:

| Label | Rule | Households |
|---|---|---|
| Lost | No purchase in any of the last three windows (Oct–Dec 2019) | 17 (4.9%) |
| High risk | Risk score ≥ 0.40 | 5 (1.4%) |
| Medium risk | Risk score ≥ 0.25 | 20 (5.8%) |
| Low risk | Everything else | 305 (87.9%) |

![Households by churn label](../analysis/figures/churn_labels.png)

## 2. Risk score

Each household gets a score from 0 (safe) to 1 (most at risk), made of three signals:

| Signal | Weight | Measure |
|---|---|---|
| Recency | 50% | Windows since the last purchase, capped at three |
| Frequency trend | 25% | Drop in active windows, 2019 vs 2018 |
| Spend trend | 25% | Drop in net spend, 2019 vs 2018 (same weeks) |

We used a rule-based score rather than a machine-learning classifier because too few households
disengage in the data to train and evaluate a model: 17 are lost, and only 6 stopped shopping
during 2019 (Section 3).

The scores are published per household to the web application
(`data/analytics/churn/<HSHD_NUM>.json`) and shown on each household's page.

## 3. What the score shows, and what it cannot

The score **describes current disengagement**: how long a household has been absent and how much
its visits and spend have fallen. It has not been shown to predict who will leave next.

To test prediction, we scored households as of September 2019 and checked whether they bought
anything in October–December 2019. The test includes only households still shopping in August
or September 2019, because only they can newly stop:

| Label in Sep 2019 | Households | Made no purchase in Oct–Dec 2019 |
|---|---|---|
| High risk | 12 | 0 |
| Medium risk | 19 | 0 |
| Low risk | 290 | 6 |

Only 6 of these 321 households stopped, and the score rated all of them low risk (0 to 0.21).
Six cases are too few to evaluate prediction. Five of the six had shopped in three windows or
fewer, and three first appeared in 2019. The score cannot flag new households: with no 2018
data, their frequency and spend trends count as zero.

Households already absent before September 2019 are excluded on purpose. 11 of the 17 households
with no purchase in October–December 2019 had not shopped since 2018. Counting them would make the
score look predictive when it only recognises an absence that had already happened.

### Choosing the thresholds

| Lost after | High risk at | High-risk households (Dec 2019) | Labelled lost in Sep 2019 that stayed away | New leavers flagged |
|---|---|---|---|---|
| 3 windows | 0.30 | 17 | 8 of 12 (67%) | 0 of 6 |
| 3 windows | 0.35 | 11 | 8 of 12 (67%) | 0 of 6 |
| **3 windows** | **0.40** | **5** | **8 of 12 (67%)** | **0 of 6** |
| 3 windows | 0.45 | 3 | 8 of 12 (67%) | 0 of 6 |
| 3 windows | 0.50 | 1 | 8 of 12 (67%) | 0 of 6 |
| 2 windows | 0.30–0.50 | 0–12 | 11 of 22 (50%) | 0 of 6 |

- **Lost after 3 windows, not 2.** With three windows, 67% of the households labelled lost in
  September 2019 stayed away for the rest of the year; with two windows, only 50% did. The
  three-window label is more often correct.
- **High risk at 0.40 sets the group size.** No threshold flags any of the six new leavers, so the
  data cannot show that one threshold is better than another. The threshold only decides how many
  households are marked high risk: 0.40 marks 5. A retailer can move it to match how many
  households it can contact.

## 4. Who is at risk

**Spend.** Low-risk households spent 10% more in 2019 than in the same weeks of 2018
($143,702 → $158,509). The 25 high- and medium-risk households spent 43% less ($8,543 → $4,893).

**Region.** 21% of households that mainly shop in Central are lost or at risk (19 of 90), against
9% in the other regions combined (23 of 257). The difference is statistically significant
(Fisher's exact test, p = 0.004). Central accounts for 19 of the 42 lost or at-risk households.

![Churn risk by region](../analysis/figures/churn_by_region.png)

**Categories.** As a group, high- and medium-risk households spent 30% to 63% less in each of their
eight largest categories, while stable households spent more in seven of the eight.

![Spend change by category](../analysis/figures/churn_category_change.png)

To check this household by household, we compared each household's 2018 and 2019 spend in every
commodity and sorted the households into three types:

- **Overall cut:** total spend fell at least 10%, and more than half of the household's five main
  categories fell at least 25%. Main categories are the top five by combined 2018–2019 spend,
  among the commodities the household bought in 2018.
- **Category-specific drop:** total spend fell at least 10%, but the drop is in half or fewer of
  its main categories.
- **No decline:** total spend fell less than 10% or grew.

| Label | Overall cut | Category-specific | No decline | No 2018 data |
|---|---|---|---|---|
| Lost | 13 | 0 | 1 | 3 |
| High risk | 3 | 1 | 1 | 0 |
| Medium risk | 12 | 3 | 4 | 1 |
| Low risk | 62 | 36 | 199 | 8 |

![Decline type by churn label](../analysis/figures/churn_decline_type.png)

Of the 24 high- and medium-risk households with 2018 data, 15 made an overall cut and 4 a
category-specific drop. The result holds with other cut-offs: 14 to 16 overall cuts when the
category rule is 20% or 33%, or the total rule is 20%.

**Low-risk households with an overall cut.** 62 low-risk households made an overall cut, and 61 of
them still shopped in December 2019. Because the score weighs visits most, it rates them low
risk, but their spend fell 42% ($36,023 → $20,953). That is $15,070 less, four times the $3,650 drop
of the 25 high- and medium-risk households.

**No significant difference.** At-risk rates are higher for households without a loyalty card
(17% vs 10%) and for single-parent households (15% vs 12%), but neither difference is
statistically significant (p = 0.13 and p = 0.49), so we draw no conclusion from them.

## 5. Recommendations

**1. Investigate the Central region.** It is the only statistically significant pattern, and it
holds 19 of the 42 lost or at-risk households. The data does not show why, so the cause has to be
found at the stores before choosing a response.

**2. Make retention offers cover the whole basket.** 15 of the 24 high- and medium-risk
households with 2018 data cut spend across most of their main categories, not in one or two.
Offers that cover the whole basket, such as a spend threshold, match this pattern better than
discounts on single products. Test the offer against a no-offer group before rolling it out.

**3. Track spend, not only visits.** The 62 low-risk households with an overall cut lost four
times as much spend as the high- and medium-risk households, and the score misses them. Report
spend change next to the score, and include these households in the basket offers above.

**4. Use the score as a monitoring list, not a prediction.** Recalculate it each period and contact
households that cross 0.40, since they have already cut visits and spend. The data could not show
that the score predicts leaving, so test it on continuous data before using it as an early warning.

**5. Give lost households lower priority.** The 17 lost households spent $662 in 2019, against
$4,893 for the 25 high- and medium-risk households who are still shopping.

## 6. Limitations

- The data covers ten one-week windows, not continuous shopping, so a household that shopped
  outside the windows may look inactive.
- Only 42 households are lost or at risk, so only large differences can be detected.
- The December windows have the fewest shoppers in both years, so a missed December counts
  against a household even if the drop is seasonal.
- The score weighs visits most, so a household that keeps visiting but spends much less stays low
  risk. The category analysis is needed to find them.
- The score is descriptive: it could not be shown to predict leaving, and the data cannot tell
  the high-risk thresholds apart.
- The data shows that customers left or cut spend, not why.
