# {{display_label}} Skills

## WealthFam Playbook

### Overview & Net Worth
- `get_financial_context`: Consolidated household snapshot across net worth, accounts, spending, budgets, investments, loans, and goals.
- `get_net_worth_summary`: Currency-grouped assets, liabilities, net worth, and historical timeline.
- `list_accounts`: Authorized bank, card, and investment accounts with masked identifiers and balances.

### Spending, Budgets & Bills
- `get_spending_analytics`: Monthly spending vs. income, category breakdowns, and 50/30/20 ratios.
- `get_budget_status`: Monthly budget targets, actual spend, and utilization percentages.
- `list_credit_cards`: Masked cards with credit limits, utilization, and statement vs. unbilled balances.
- `list_recurring_bills`: Active recurring bills, subscriptions, and upcoming due dates.
- `list_expense_groups`: Event/trip/wedding expense groups with budgets and total spend.
- `search_transactions`: Search and paginate authorized transactions (default limit 25).

### Investments, Retirement, Loans & Goals
- `get_mutual_fund_portfolio`: Mutual fund holdings and versioned FY tax summary.
- `list_fixed_deposits`: FDs and RDs with principal, rate, current value, and maturity dates.
- `list_provident_funds`: EPF, PPF, NPS, and SSY balances, rates, and maturity dates.
- `list_loans` & `simulate_loan_prepayment`: Active loans, EMIs, remaining tenure, and deterministic prepayment savings simulation.
- `list_goals`: Family financial goals and progress aggregates.
