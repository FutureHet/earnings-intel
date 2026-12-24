# Test Fixtures

Unit tests in this directory use **clearly labeled synthetic fixtures** so CI runs completely offline with zero live SEC EDGAR calls and zero fabricated claims about real issuers.

To record real SEC EDGAR fixtures locally once `SEC_USER_AGENT` is configured in `.env`:

```bash
export SEC_USER_AGENT="Your Name your.email@domain.com"
make seed
```

Raw downloaded JSON and HTML files are cached under `.cache/sec/` (gitignored).
