# Payments spec

`charge(amount)` takes an amount in cents and returns a `Charge` with the amount, the fee and the
total the customer pays.

- The fee is 2.9% of the amount plus 30 cents.
- Fractions of a cent are always rounded down. We never round a fee up in our own favour.
- The amount must be a positive whole number of cents. Anything else raises `ValueError`.
