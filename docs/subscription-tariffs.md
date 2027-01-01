# Subscription tariffs

The bot and admin API import the single source of truth at `shared/tariff_catalog.py`
(via thin re-exports in `uebot/tariff_catalog.py` and `vpn-admin/app/tariff_catalog.py`).
The owner-editable database catalog is the source of active prices; the public
site and checkout load `/api/tg/tariffs`. Static defaults use the same grid.

| Code | Devices | Monthly RUB | Default monthly Stars |
| --- | ---: | ---: | ---: |
| start | 1 | 59 | 81 |
| plus | 3 | 109 | 149 |
| pro | 5 | 179 | 244 |
| family | 10 | 299 | 407 |
| max | 20 | 499 | 679 |
| ultra | 30 | 699 | 951 |

- The constructor supports every whole device count from 1 through 30.
- Counts matching a preset use its name, including manual selection, renewal
  and upgrades at any duration. All other counts are `deytt./custom`.
- Default intermediate monthly RUB prices interpolate adjacent anchors,
  rounding upward. Stars use the existing `ceil(RUB * 1.36)` conversion per
  month. Duration multiplication and add-ons keep their existing rules.
- Stored device caps and explicit unlimited rights take priority over plan
  codes. An old `ultra` without a cap snapshot means ten devices; new purchases
  always save their actual cap. Never infer unlimited devices from `ultra`.
- Existing finite `ultra` with ten devices displays `deytt./family`, and a
  five-device `custom` displays `deytt./pro`. Display resolution does not
  rewrite purchased caps, expiry dates or payment history.
- Proxy-only access remains `deytt./mt` with zero VPN devices.
- Frozen checkout quotes retain their purchased amounts and entitlements.
  Legacy raw invoice payloads use the historical price grid, not the new
  meaning of `ultra`. Unverifiable paid callbacks require review.
- Catalog schema v2 migrates the recognized old four-plan, ten-device grid
  once under a lock, retaining `previous_prices` and `previous_revision`.
  Subsequent restarts validate the current catalog and preserve owner edits.
- The same migration moves existing ten-device `ultra` promo rewards to
  `family`. Newly created `ultra` rewards grant thirty devices.
- The retired subscription illustrations contain obsolete device counts;
  subscription screens reuse each theme's neutral menu illustration.

Deployment must update backend and bot together, apply the catalog migration,
then publish verified website and Mini App assets. Keep runtime files, public
entry documents and the old database catalog for rollback.
