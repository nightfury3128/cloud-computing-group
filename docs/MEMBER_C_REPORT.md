## Machine Learning Overview

Linear Regression predicts a numerical value by learning a linear relationship between inputs and an outcome. In this project, the inputs include earlier spending and shopping frequency, while the outcome is later spending.

Random Forest combines predictions from many decision trees. It can capture more complex patterns, such as differences between frequent shoppers and occasional shoppers.

Gradient Boosting builds decision trees in sequence. Each new tree helps correct errors made by the earlier trees, allowing the model to learn more detailed relationships.

We compared these models using five-fold cross-validation on the training households and selected the model with the lowest average absolute error. We then evaluated it on separate test households. Our target is net spending in the selected August–December 2019 windows, using features from the corresponding 2018 windows. This provides a limited customer-value estimate rather than a complete lifetime forecast.


## CLV Method and Results

We used shopping records from the selected August–December 2018
windows to predict household net spending in the corresponding
2019 windows. The inputs were earlier net spending, basket count,
shopping-day count, category count, and average positive basket
spending. Returns were retained when calculating net spending.

The analysis included 335 households with positive purchase history
in 2018. We used 268 households for training and reserved 67 for
testing. Five-fold cross-validation on the training households
selected Linear Regression, with a mean absolute error of $183.66.
Random Forest and Gradient Boosting produced cross-validation
errors of $193.20 and $199.97, respectively.

On the separate test households, Linear Regression achieved an MAE
of $167.21 and an RMSE of $226.95. A baseline that repeated each
household's 2018 spending performed slightly better, with an MAE
of $160.01 and an RMSE of $226.23. Therefore, the more complex
model did not improve on this simple baseline in our test.

The estimates may help identify households with higher expected
spending, but they should support rather than determine marketing
decisions.

### Example Household

Household 10 had predicted spending of $392.18 and observed spending
of $412.09. It belonged to the training group, so this example
illustrates the application output rather than independent
prediction performance.

### Limitations

The prediction target covers only the selected transaction windows,
not full-year revenue or complete customer lifetime value.
Households without positive 2018 purchase history were excluded.
An observed target of zero means no recorded spending in the
selected 2019 windows; it does not establish that the household
stopped shopping.

![CLV predictions for held-out households](figures/clv_actual_vs_predicted.png)

## Basket Analysis and Recommendations

We analyzed 8,201 shopping baskets using 84,233 positive purchase
lines from the permitted 2018 and 2019 transaction windows. Returns
and nonpositive spending or unit records were excluded.

We used the 40 most frequently purchased commodity categories.
Apriori identified frequent category pairs, and association rules
were retained when support was at least 2%, confidence was at least
20%, and lift was at least 1.10. This produced 261 directional rules.

One strong relationship was between beef and sausage. These
categories appeared together in 231 baskets. The beef-to-sausage
rule had 23.7% confidence and a lift of 3.39. Canned goods and dry
goods appeared together in 556 baskets, with 44.9% confidence for
the canned-goods-to-dry-goods rule and a lift of 2.81.

Retailers could use these patterns to test relevant product
suggestions or paired promotions. They should evaluate whether
these actions actually improve customer experience or sales.

The recommendation process used each household's recorded category
history to suggest categories it had not purchased in the selected
windows. A popular real product represented each suggested
category. Overall, 271 households received recommendations.

For household 10, the system suggested product 85894 in the
BEVERAGE - WATER category based on its beef purchase history.
The supporting category rule had 22.2% confidence and a lift of 1.81.

These are retrospective suggestions based on combined 2018–2019
history. Future recommendation accuracy and promotion effectiveness
have not been evaluated. The analysis excludes less common
categories outside the selected top 40.

![Strongest category rules](figures/basket_top_rules.png)

## Private-Label Savings Scenario

We explored a hypothetical scenario in which comparable national-brand
purchases could be replaced by private-label products at a 22% discount.
This percentage is an illustrative assumption, not a discount measured
from the dataset.

Positive national-brand purchase spending totaled $226,352.74, while
positive private-label spending totaled $92,267.44. Applying the assumed
discount to all national-brand spending produced hypothetical savings
of $49,797.60.

For household 10, national-brand spending was $672.95. A complete switch
under the same assumption would produce potential savings of $148.05.
Its private-label spending was $65.18; the hypothetical equivalent
national-brand cost would be $83.56, a difference of $18.38.

These figures describe a scenario, not verified savings. They assume
equivalent products are available and that customers are willing to
switch. Package sizes, quality, availability, and customer preferences
were not matched. Returns and nonpositive purchases were excluded.

## Holiday Data and Demand Forecasting

We combined retail transactions with Thanksgiving and Christmas
dates from the U.S. Office of Personnel Management's 2018 and 2019
holiday schedules. This was our single external data source.

We selected GROCERY STAPLE because it appeared in the most distinct
2018 baskets. Daily positive purchased units were used as a proxy
for demand. Holiday features identified dates within three calendar
days before or after Thanksgiving or Christmas.

We trained the models on 34 observed dates in the selected 2018
windows and evaluated them on 34 observed dates in the selected
2019 windows. Dates without any retail records were excluded
rather than assumed to have zero demand.

The training-mean baseline achieved a test MAE of 94.68 units.
A model using month and weekday reduced MAE to 81.85 units.
Adding holiday features reduced it slightly further to 81.35 units.
RMSE changed from 100.56 to 100.41 units. The holiday features
therefore provided only a small improvement in this experiment.

Average purchases were lower near the selected holidays in both
years. In 2018, the averages were 344.20 units near holidays and
406.38 units on other observed dates. In 2019, they were 392.89
and 421.52 units, respectively.

These descriptive differences do not establish that holidays caused
lower purchases. The groups contain different dates and weekdays,
and the sample is small. The selected windows also omit much of
the pre-holiday shopping period.

The analysis demonstrates how external calendar information can
support inventory planning. However, this model needs more history
and validation before being used for operational decisions.
Purchased units may also combine different package sizes, and
recorded sales do not capture unmet demand.

![Holiday demand predictions](figures/holiday_forecast.png)

![Purchasing near holidays](figures/holiday_purchase_comparison.png)


## References
U.S. Office of Personnel Management. (n.d.). Federal holidays:
2018 and 2019 holiday schedules.
https://www.opm.gov/policy-data-oversight/pay-leave/federal-holidays/

Thanksgiving and Christmas dates were manually transcribed into
data/external/holidays.csv.