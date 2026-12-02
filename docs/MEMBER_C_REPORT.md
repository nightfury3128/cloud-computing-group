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