# SmartStock AI — frontend (M9)

React + TypeScript + Tailwind v4, built with Vite. Talks to the backend
over the same HTTP API everything else uses.

## Running it

The backend must be up first (see the repo root `CLAUDE.md`), and there
must be something to look at — run the simulator, which prints the login
it creates:

```bash
npm install
npm run dev      # http://localhost:5173
npm run build    # type-check and production build
```

Then either **create an account** on the login page — that makes a
workspace with you as its admin, starting empty — or sign in with the
email the simulator printed and the password `simulated-hardware-1`,
which comes with a fleet and history already in it.

> Use a real-looking email domain. `example.com` works;
> `.test`, `.invalid` and `.localhost` are rejected as RFC 2606 reserved
> names by the backend's email validation.

## Views

| View | What it does |
|---|---|
| Login | sign in, or create an account and its workspace |
| Dashboard | machine count, units on hand, open and critical alert counts, seven days of takings, recent open alerts |
| Sites | create, edit and delete sites |
| Machines | create, edit and delete machines; a new machine gets its first storage position in the same step |
| Catalogue | create, edit and delete products, including the price each sells at |
| Stock | stock per machine and product, summed across batches |
| Sell | record a sale against a shelf line; recent sales with what each took |
| Procurement | suppliers, and purchase orders through draft → placed → received |
| Alerts | filter by status; acknowledge or resolve |

**Sell asks what came off a shelf, not what is in the catalogue.** A
transaction names one exact stock row — machine, position, product *and
batch* — and the engine deliberately does not choose a batch for you. A
plain product list would have to guess one, and guessing "no batch"
fails outright in a shop whose stock arrived against a lot: the sale
would be recorded against a row holding nothing while the goods sat in
the batch beside it. Picking a real shelf line makes that unsayable,
and stops anyone selling what is not there.

The person types a **positive** number. Ledger quantities are signed
deltas and a sale is negative — that is what keeps a stock level equal
to the sum of its own transactions — but nobody at a counter should
have to know it, so the sign is applied once on the way out.

A product with no price still sells. The sale is recorded without one,
and the day's takings stay untotalled rather than quietly short; the
screen says so at the time, and the Catalogue shows which products are
unpriced.

Only the transitions the backend actually allows are offered — a draft
shows *Place*, a placed order shows *Receive*, a received one shows
nothing. Offering a button that will 409 teaches people the app is
unreliable.

Suppliers deactivate rather than delete: one with orders cannot be
removed without orphaning the history, so the UI does not pretend
otherwise.

## Notes

- **CORS**: the backend allows named origins only, never `*`. The API
  authenticates with a bearer token, so a wildcard would let any page a
  signed-in user visits call it on their behalf. Add origins via
  `CORS_ORIGINS` in the backend `.env`.
- **The app holds no token.** The server sets it in an `httpOnly` cookie,
  which JavaScript cannot read, so an injected script can act as the user
  while the page is open but cannot steal a credential to use later or
  elsewhere. Verified in a browser: `document.cookie` shows only
  `smartstock_csrf`, never the session cookie.
- **Writes carry a CSRF token.** A cookie is ambient — the browser
  attaches it to requests whoever caused them — so cookie auth adds an
  attack bearer tokens never had. `SameSite=Lax` withholds the cookie
  from cross-site writes, and mutating requests must also echo the
  readable `smartstock_csrf` cookie in an `X-CSRF-Token` header. An
  attacker's page can cause the request but cannot read the cookie to
  forge the header.
- **Bearer tokens still work** for the simulator and ml job, which have
  no cookie jar and no XSS to worry about. They skip the CSRF check:
  nothing is ambient about a header attached deliberately.
- **`COOKIE_SECURE` must be true in production.** It defaults to false
  because a `Secure` cookie is not sent over plain HTTP, which is what
  localhost development uses.
- **Login may ask for a tenant id.** Emails are unique per tenant, not
  globally, so the same address can exist twice. The backend answers 409
  in that case and the field appears then, rather than being on the form
  for everyone.
