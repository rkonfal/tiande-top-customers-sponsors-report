# tianDe Top Customers & Sponsors Report

Static GitHub report with:
- TOP 50 customers by revenue over the last 365 days
- TOP 50 sponsors by number of new registrations tied to their sponsor ID
- sponsor rankings for both all-time registrations and last 30 days

## Data sources
- `reporting-v2/data/current/top_50_customers_last_year.json`
- WPJ GraphQL `users` endpoint with `user.data.sponsorID`, `user.data.tiandeID`, and `dateRegistered`

## Build

```bash
npm run build
```
